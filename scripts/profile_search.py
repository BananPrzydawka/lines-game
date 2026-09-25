"""Profile fixed-work MCTS searches, excluding checkpoint load and warmup."""
import argparse
from collections import defaultdict
from contextlib import ExitStack
import cProfile
import json
from pathlib import Path
import pstats
import sys
from time import perf_counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import torch
from alphalines import mcts
from alphalines.inference import Checkpoints, encode_position
from game import GameState
from alphalines.engine import Board


class Timings:
    """Nested timers report exclusive wall time, so categories do not overlap."""
    def __init__(self):
        self.seconds = defaultdict(float)
        self.calls = defaultdict(int)
        self.stack = []

    def wrap(self, name, function, synchronize=None):
        def measured(*args, **kwargs):
            frame = [0.]
            self.stack.append(frame)
            started = perf_counter()
            try:
                return function(*args, **kwargs)
            finally:
                if synchronize:
                    synchronize()
                elapsed = perf_counter() - started
                self.stack.pop()
                self.seconds[name] += elapsed - frame[0]
                self.calls[name] += 1
                if self.stack:
                    self.stack[-1][0] += elapsed
        return measured

    def install(self, policy, stack):
        sync = torch.xpu.synchronize if policy.device == 'xpu' else None
        targets = [
            (mcts, 'search', 'Traversal, transposition lookup, backup, result'),
            (mcts, 'encode_position', 'Input encoding'),
            (policy, 'analyze_batch', 'Policy processing, transfers and locking'),
            (mcts.Node, '__init__', 'Node initialization (excluding evaluation)'),
            (mcts.Node, 'select', 'PUCT selection'),
            (mcts, 'advance', 'Incremental hash and transition bookkeeping'),
            (mcts, 'board_hash', 'Root Zobrist hash'),
            (GameState, 'snapshot', 'Board copies'),
            (GameState, 'resolve_pair', 'Move metadata and board export'),
            (Board, 'step', 'Rust game step (including FFI)'),
        ]
        for target, attribute, name in targets:
            stack.enter_context(patch.object(target, attribute,
                                             self.wrap(name, getattr(target, attribute))))
        stack.enter_context(patch.object(policy.model, 'forward',
            self.wrap('Model forward', policy.model.forward, sync)))


def positions(policy):
    game = GameState('PROFILE')
    result = []
    for turn in range(21):
        if turn in (0, 10, 20):
            result.append((f'after {turn} move pairs', game.snapshot()))
        if turn == 20 or game.game_over:
            break
        x = policy.choose(encode_position(game, 'X'))
        o = policy.choose(encode_position(game, 'O'))
        game.resolve_pair(x, o)
        if game.game_over:
            break
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint')
    parser.add_argument('--simulations', type=int, default=100)
    parser.add_argument('--repeats', type=int, default=2)
    parser.add_argument('--json', type=Path, help='Write machine-readable timing results')
    parser.add_argument('--cprofile', type=Path, help='Run an additional function-level profile and save it')
    args = parser.parse_args()
    if args.simulations < 1 or args.repeats < 1:
        parser.error('simulations and repeats must be positive')
    registry = Checkpoints(Path(__file__).resolve().parents[1] / 'checkpoints')
    names = list(registry.files())
    if not names:
        parser.error('No checkpoints found')
    name = args.checkpoint or names[-1]
    policy = registry.load(name)
    boards = positions(policy)
    print(f'Device: {policy.device}; torch: {torch.__version__}; CPU threads: {torch.get_num_threads()}\n'
          f'Checkpoint: {name}\n{args.simulations} simulations/search, {args.repeats} repeats/position', flush=True)
    print('Load, warmup and position construction excluded; no browser/socket work. '
          'XPU forward timings synchronize the device.', flush=True)

    def run(state):
        _, stats = mcts.search(state, policy, seconds=3600, max_simulations=args.simulations)
        if stats['simulations'] != args.simulations:
            raise RuntimeError('Search hit safety deadline before completing fixed work')
        return stats

    report = {'device': policy.device, 'torch': torch.__version__, 'checkpoint': name,
              'threads': torch.get_num_threads(), 'simulations': args.simulations,
              'repeats': args.repeats, 'positions': []}
    totals, calls = defaultdict(float), defaultdict(int)
    for label, state in boards:
        run(state)  # Warm the device for this shape/position.
        baseline = [run(state) for _ in range(args.repeats)]
        timings = Timings()
        with ExitStack() as stack:
            timings.install(policy, stack)
            measured = [run(state) for _ in range(args.repeats)]
        duration = sum(timings.seconds.values())
        for category, seconds in timings.seconds.items():
            totals[category] += seconds
            calls[category] += timings.calls[category]
        rate = sum(s['nodes'] for s in baseline) / sum(s['elapsed_seconds'] for s in baseline)
        profiled_rate = sum(s['nodes'] for s in measured) / duration
        print(f'\n{label}: {rate:.1f} nodes/s baseline; {profiled_rate:.1f} nodes/s instrumented', flush=True)
        for category, seconds in sorted(timings.seconds.items(), key=lambda item: -item[1]):
            print(f'  {100*seconds/duration:5.1f}%  {1000*seconds/args.repeats:8.2f} ms/search  {category}', flush=True)
        report['positions'].append({'position': label, 'baseline': baseline,
                                    'instrumented': measured, 'seconds': dict(timings.seconds),
                                    'calls': dict(timings.calls)})
    total = sum(totals.values())
    report['total_seconds'] = total
    report['categories'] = {k: {'seconds': v, 'percent': 100*v/total, 'calls': calls[k],
                               'ms_per_call': 1000*v/calls[k]} for k, v in totals.items()}
    print('\nAggregate exclusive timings:', flush=True)
    for category, entry in sorted(report['categories'].items(), key=lambda item: -item[1]['seconds']):
        print(f'  {entry["percent"]:5.1f}%  {entry["seconds"]:7.3f}s  '
              f'{entry["ms_per_call"]:7.3f} ms/call  {category}', flush=True)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2) + '\n')
    if args.cprofile:
        profiler = cProfile.Profile()
        profiler.enable()
        for _, state in boards:
            run(state)
        profiler.disable()
        profiler.dump_stats(str(args.cprofile))
        print('\nSeparate cProfile run (cumulative times overlap):', flush=True)
        pstats.Stats(profiler).strip_dirs().sort_stats('cumulative').print_stats(25)


if __name__ == '__main__':
    main()
