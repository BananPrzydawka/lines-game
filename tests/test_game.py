import random
import unittest
from unittest.mock import patch

from game import GameState, calculate_scores


class RulesTests(unittest.TestCase):
    def test_opening_and_locked_move(self):
        g = GameState('TEST')
        with self.assertRaises(ValueError): g.submit('X', (0, 0))
        g.start()
        with self.assertRaises(ValueError): g.submit('O', (0, 0))
        g.submit('X', (0, 0))
        with self.assertRaises(ValueError): g.submit('X', (0, 2))
        self.assertIs(g.to_dict()['pending_moves']['X'], True)
        self.assertNotIn('player_x', g.to_dict())
        self.assertTrue(g.submit('O', (0, 8)))
        self.assertFalse(any(g.to_dict()['pending_moves'].values()))

    def test_collision_and_scoring(self):
        g = GameState('TEST'); g.start()
        g.load_position({(0,0):'X', (1,1):'X', (2,2):'X', (2,0):'X', (5,5):'O', (6,6):'O'})
        self.assertEqual(calculate_scores(g), {'X':5, 'O':0})
        g.submit('X', (3,3)); g.submit('O', (3,3))
        self.assertNotIn((2,2), g.board)
        self.assertEqual(len(g.removed_squares), 5)
        self.assertEqual(g.scores['X'], 4)

    def test_timeout_and_reconnect(self):
        with patch('game.monotonic', return_value=100):
            g = GameState('TEST'); g.start(); g.submit('X', (0,0))
        with patch('game.monotonic', return_value=110):
            g.start(); g.update_timers()
        self.assertEqual(g.time_left, {'X':900, 'O':890})
        self.assertFalse(g.clocks_running['X'])
        with patch('game.monotonic', return_value=1001):
            with self.assertRaises(ValueError): g.submit('O', (0,8))
        self.assertEqual(g.winner, 'X')
        self.assertEqual(g.board, {})

    def test_complete_random_games(self):
        rng = random.Random(31)
        for _ in range(20):
            g = GameState('TEST'); g.start()
            while not g.game_over:
                g.submit('X', rng.choice(sorted(g.legal_moves('X'))))
                g.submit('O', rng.choice(sorted(g.legal_moves('O'))))
                self.assertTrue(set(g.board).isdisjoint(g.removed_squares))
            self.assertLessEqual(g.moves_made, 80)
            self.assertFalse(g.legal_moves('X'))
