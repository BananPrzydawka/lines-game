import unittest
from pathlib import Path

import torch
from alphalines.inference import Checkpoints, encode_position
from game import GameState


class InferenceTests(unittest.TestCase):
    def test_encoding(self):
        g = GameState('TEST')
        g.load_position({(0,0):'X', (0,8):'O'}, {(1,1)})
        g.scores = {'X':3, 'O':7}
        board, scores, legal = encode_position(g, 'O')
        self.assertTrue(torch.equal(board.sum(1), torch.ones(1,10,16)))
        self.assertEqual(board[0,0,0,1], 1)
        self.assertEqual(board[0,4,0,0], 1)
        self.assertEqual(board[0,3,0,8], 1)
        self.assertEqual(board[0,2,1,1], 1)
        self.assertEqual(scores.tolist(), [[7,3]])
        self.assertEqual(int(legal.sum()), 77)

    def test_real_checkpoints(self):
        registry = Checkpoints(Path(__file__).resolve().parents[1] / 'checkpoints')
        if not registry.files(): self.skipTest('No local checkpoints')
        g = GameState('TEST'); g.start()
        for name in registry.files():
            policy = registry.load(name)
            position = encode_position(g, 'O')
            move, analysis = policy.analyze(position)
            self.assertAlmostEqual(sum(analysis["policy"].values()), 1, places=5)
            self.assertEqual(set(analysis["values"]), {f"{r},{c}" for r,c in g.legal_moves("O")})
            self.assertEqual(analysis["position_value"], analysis["values"][f"{move[0]},{move[1]}"])
            self.assertIn(move, g.legal_moves('O'))
            with torch.inference_mode():
                logits, _, marks, immediate_scores, future_scores, discounted_marks, opponent_logits = policy.model(
                    position[0].to(policy.device), position[1].to(policy.device))
            self.assertEqual(marks is not None, policy.model.mark_class_head is not None)
            if marks is not None:
                self.assertEqual(tuple(marks.shape), (1, 6, 10, 16))
            self.assertEqual(immediate_scores is not None, policy.model.immediate_score_head is not None)
            if immediate_scores is not None:
                self.assertEqual(tuple(immediate_scores.shape), (1, 2, 81))
            self.assertEqual(future_scores is not None, policy.model.discounted_score_head is not None)
            self.assertEqual(discounted_marks is not None, policy.model.discounted_mark_head is not None)
            self.assertEqual(opponent_logits is not None, policy.model.opponent_policy_head is not None)
            if future_scores is not None:
                self.assertEqual(tuple(future_scores.shape), (1, 2, 81))
            self.assertNotIn('future_scores', analysis)
            if discounted_marks is not None:
                self.assertEqual(tuple(discounted_marks.shape), (1, 8, 10, 16))
            if opponent_logits is not None:
                self.assertEqual(tuple(opponent_logits.shape), (1, 10, 16))
            self.assertNotIn('opponent_policy', analysis)
            expected = logits.cpu()[0].masked_fill(~position[2], -torch.inf).argmax().item()
            self.assertEqual(move, divmod(expected,16))
        while not g.game_over:
            move = policy.choose(encode_position(g, 'O'))
            g.submit('X', min(g.legal_moves('X')))
            g.submit('O', move)
        self.assertFalse(g.legal_moves('O'))
        with self.assertRaises(ValueError): registry.load('../outside.pt')

    def test_coupled_batch_matches_single_evaluations(self):
        from unittest.mock import patch
        registry = Checkpoints(Path(__file__).resolve().parents[1] / 'checkpoints')
        if not registry.files(): self.skipTest('No local checkpoints')
        policy = registry.load(list(registry.files())[-1])
        game = GameState('BATCH')
        for turn in range(2):
            positions = [encode_position(game, p) for p in ('X', 'O')]
            separate = [policy.analyze(p) for p in positions]
            with patch.object(policy.model, 'forward', wraps=policy.model.forward) as forward:
                together = policy.analyze_batch(positions)
                self.assertEqual(forward.call_count, 1)
                self.assertEqual(forward.call_args.args[0].shape[0], 2)
            for (move_a, a), (move_b, b) in zip(separate, together):
                self.assertEqual(move_a, move_b)
                for field in ('policy', 'values'):
                    self.assertEqual(a[field].keys(), b[field].keys())
                    torch.testing.assert_close(torch.tensor(list(a[field].values())),
                                               torch.tensor(list(b[field].values())),
                                               atol=1e-5, rtol=1e-4)
            if not turn:
                game.resolve_pair(separate[0][0], separate[1][0])
