import random
import unittest

from alphalines.mcts import advance, board_hash, search
from game import GameState, PLAYABLE_SQUARES, calculate_scores


class UniformPolicy:
    def __init__(self):
        self.calls = 0

    def analyze_batch(self, positions):
        return [self.analyze(position) for position in positions]

    def analyze(self, position):
        self.calls += 1
        keys = [f'{r},{c}' for r, c in position[2].nonzero().tolist()]
        return tuple(map(int, keys[0].split(','))), {
            'policy': {k: 1 / len(keys) for k in keys},
            'values': {k: 0. for k in keys},
        }


class SearchTests(unittest.TestCase):
    def test_incremental_hash_and_rules(self):
        rng = random.Random(42)
        for _ in range(5):
            game = GameState('HASH')
            key = board_hash(game)
            while not game.game_over:
                x = rng.choice(sorted(game.legal_moves('X')))
                o = x if game.moves_made and rng.random() < .4 else rng.choice(sorted(game.legal_moves('O')))
                child, key = advance(game, key, x, o)
                game.resolve_pair(x, o)
                self.assertEqual(child.board, game.board)
                self.assertEqual(child.removed_squares, game.removed_squares)
                rebuilt = GameState('REBUILT')
                rebuilt.load_position(game.board, game.removed_squares, game.moves_made)
                self.assertEqual(key, board_hash(rebuilt))
        opening = GameState('OPEN')
        later = opening.snapshot()
        later.load_position({}, moves=2)
        self.assertNotEqual(board_hash(opening), board_hash(later))

    def test_terminal_backup_both_perspectives(self):
        game = GameState('END')
        board = {(0, 0): 'X', (1, 1): 'X'}
        game.load_position(board, PLAYABLE_SQUARES - set(board) - {(0, 14)}, moves=10)
        policy = UniformPolicy()
        for player, expected in [('X', 1.), ('O', -1.)]:
            move, result = search(game, policy, player, seconds=2, max_simulations=20)
            self.assertEqual(move, (0, 14))
            self.assertEqual(result['position_value'], expected)
            self.assertEqual(result['policy'], {'0,14': 20})
            self.assertEqual(result['nodes'], 2)
            self.assertEqual(result['simulations'], 20)
        self.assertFalse(game.game_over)

    def test_fresh_search_private_snapshot_and_legal_visits(self):
        game = GameState('TEST')
        game.pending_moves['X'] = (0, 0)
        policy = UniformPolicy()
        first = search(game, policy, seconds=2, max_simulations=30)
        calls = policy.calls
        second = search(game, policy, seconds=2, max_simulations=30)
        self.assertGreater(policy.calls, calls)
        self.assertEqual(first[0], second[0])
        self.assertEqual(first[1]['policy'], second[1]['policy'])
        self.assertEqual(sum(first[1]['policy'].values()), 30)
        self.assertIn(first[0], game.legal_moves('O'))
        self.assertEqual(game.snapshot().pending_moves, {})
        self.assertEqual(game.pending_moves, {'X': (0, 0)})
        self.assertEqual(game.board, {})

    def test_cancel_and_budget(self):
        game = GameState('TEST')
        _, result = search(game, UniformPolicy(), seconds=2, cancelled=lambda: True)
        self.assertEqual(result['simulations'], 0)
        for budget in [0, -1, float('nan'), float('inf')]:
            with self.assertRaises(ValueError):
                search(game, UniformPolicy(), seconds=budget)
