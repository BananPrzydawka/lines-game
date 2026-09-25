"""KLent checkpoint loading and legal policy argmax; no search or compilation."""
import json
import os
from pathlib import Path
from threading import Lock

import torch
import torch.backends.nnpack

# NNPACK is an optional CPU convolution backend. Disable it process-wide before
# warmup/workers: unsupported CPUs otherwise retry initialization on every conv.
# This does not disable other CPU backends or Intel XPU inference.
torch.backends.nnpack.set_flags(False)

from .katago import KataGoNet

DEFAULT_CONFIG = json.loads(Path(__file__).with_name('config.json').read_text())


def encode_position(game, player):
    """Match rust/src/klent.rs: unplayable, empty, removed, own, opponent."""
    board = torch.zeros(1, 5, 10, 16)
    legal = torch.zeros(10, 16, dtype=torch.bool)
    for r in range(10):
        for c in range(16):
            square = (r, c)
            if (r + c) % 2:
                plane = 0
            elif square in game.removed_squares:
                plane = 2
            elif square in game.board:
                plane = 3 if game.board[square] == player else 4
            else:
                plane = 1
            board[0, plane, r, c] = 1
    for r, c in game.legal_moves(player):
        legal[r, c] = True
    opponent = 'O' if player == 'X' else 'X'
    scores = torch.tensor([[game.scores[player], game.scores[opponent]]], dtype=torch.float32)
    return board, scores, legal


class Policy:
    def __init__(self, path, device):
        checkpoint = torch.load(path, map_location='cpu', weights_only=True)
        if checkpoint.get('format_version') != 1 or checkpoint.get('options', {}).get('model') != 'katago':
            raise ValueError('Expected a version 1 KLent KataGo checkpoint')
        self.device = device
        has_mark_classes = any(key.startswith('mark_class_head.') for key in checkpoint['model'])
        has_immediate_scores = any(key.startswith('immediate_score_head.') for key in checkpoint['model'])
        has_discounted_scores = any(key.startswith('discounted_score_head.') for key in checkpoint['model'])
        has_discounted_marks = any(key.startswith('discounted_mark_head.') for key in checkpoint['model'])
        has_opponent_policy = any(key.startswith('opponent_policy_head.') for key in checkpoint['model'])
        self.model = KataGoNet(checkpoint.get('model_config', DEFAULT_CONFIG),
                               mark_classes=has_mark_classes, immediate_scores=has_immediate_scores,
                               discounted_scores=has_discounted_scores, discounted_marks=has_discounted_marks,
                               opponent_policy=has_opponent_policy)
        self.model.load_state_dict(checkpoint['model'], strict=True)
        self.model.to(device).eval().requires_grad_(False)
        self.lock = Lock()
        # Fail at room creation if this device cannot execute the model.
        with torch.inference_mode():
            self.model(torch.zeros(1, 5, 10, 16, device=device), torch.zeros(1, 2, device=device))

    def choose(self, position):
        return self.analyze(position)[0]

    def analyze(self, position):
        return self.analyze_batch([position])[0]

    def analyze_batch(self, positions):
        """Evaluate coupled perspectives in one eager forward pass."""
        if not positions:
            raise ValueError('No positions supplied')
        if any(not legal.any() for _, _, legal in positions):
            raise ValueError('No legal moves remain')
        board = torch.cat([p[0] for p in positions])
        scores = torch.cat([p[1] for p in positions])
        with self.lock, torch.inference_mode():
            logits, values, _, _, _, _, _ = self.model(
                board.to(self.device), scores.to(self.device), auxiliary=False)
            logits, values = logits.float().cpu(), values.float().cpu()
            results = []
            for row, (_, _, legal) in enumerate(positions):
                policy_logits, action_values = logits[row], values[row]
                if not torch.isfinite(policy_logits[legal]).all():
                    raise ValueError('Checkpoint produced non-finite policy logits')
                if not torch.isfinite(action_values[legal]).all():
                    raise ValueError('Checkpoint produced non-finite action values')
                masked = policy_logits.masked_fill(~legal, -torch.inf)
                index = masked.argmax().item()
                probabilities = masked.flatten().softmax(0).reshape(10, 16)
                squares = legal.nonzero().tolist()
                analysis = {
                    'position_value': action_values.flatten()[index].item(),
                    'policy': {f'{r},{c}': probabilities[r,c].item() for r,c in squares},
                    'values': {f'{r},{c}': action_values[r,c].item() for r,c in squares},
                }
                results.append((divmod(index, 16), analysis))
        return results


class Checkpoints:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.lock = Lock()
        self.cached = None
        torch.set_num_threads(int(os.environ.get('ALPHALINES_CPU_THREADS', '2')))
        requested = os.environ.get('ALPHALINES_DEVICE', 'auto')
        if requested not in ('auto', 'cpu', 'xpu'):
            raise ValueError('ALPHALINES_DEVICE must be auto, cpu, or xpu')
        available = torch.xpu.is_available()
        if requested == 'xpu' and not available:
            raise RuntimeError('Intel XPU unavailable: install the XPU PyTorch build and Intel GPU driver')
        self.device = 'xpu' if available and requested != 'cpu' else 'cpu'

    @property
    def device_description(self):
        if self.device == 'xpu':
            return f'XPU — {torch.xpu.get_device_name(0)}'
        if os.environ.get('ALPHALINES_DEVICE') == 'cpu':
            return 'CPU (explicitly selected by ALPHALINES_DEVICE=cpu)'
        return 'CPU (PyTorch cannot detect an Intel XPU device)'

    def files(self):
        return {p.relative_to(self.directory).as_posix(): p for p in sorted(self.directory.rglob('*.pt'))
                if p.resolve().is_relative_to(self.directory)}

    def load(self, name):
        path = self.files().get(name)
        if path is None:
            raise ValueError('Checkpoint not found')
        key = (name, path.stat().st_mtime_ns)
        with self.lock:
            if self.cached is None or self.cached[0] != key:
                self.cached = (key, Policy(path, self.device))
            return self.cached[1]
