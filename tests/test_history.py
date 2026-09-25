import tempfile
import unittest
from pathlib import Path

from game import GameState
from saved_games import Archive, History


class HistoryTests(unittest.TestCase):
    def test_archive_survives_reopen_and_preserves_branches(self):
        game = GameState('SAVE')
        game.history = History(game)
        game.start()
        game.resolve_pair((0, 0), (0, 8)); game.history.record(game)
        game.time_left = {'X': 850., 'O': 840.}
        game.resolve_pair((1, 1), (1, 9)); game.history.record(game)
        original = dict(game.board)
        game.history.restore(game, 1)
        self.assertEqual(game.moves_made, 1)
        self.assertEqual(game.time_left, {'X': 900., 'O': 900.})
        self.assertEqual(game.history.target('forward'), 2)
        game.history.restore(game, 2)
        self.assertEqual(game.board, original)
        game.history.restore(game, 1)
        game.resolve_pair((2, 2), (2, 10)); game.history.record(game)
        self.assertEqual(len(game.history.frames), 4)
        self.assertEqual(game.history.frames[2]['state']['board'], {f'{r},{c}': p for (r,c),p in original.items()})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'games.sqlite3'
            Archive(path).save(game)
            loaded = Archive(path).get(game.history.id)
            self.assertEqual(len(loaded['frames']), 4)
            self.assertEqual(loaded['cursor'], 3)
            self.assertEqual(loaded['frames'][2]['parent'], 1)
            self.assertEqual(loaded['frames'][3]['parent'], 1)
            self.assertEqual(Archive(path).list()[0]['moves'], 2)

    def test_collision_undo_restores_removed_cells(self):
        game = GameState('UNDO'); game.history = History(game)
        game.resolve_pair((0, 0), (0, 8)); game.history.record(game)
        game.resolve_pair((1, 1), (1, 1)); game.history.record(game)
        self.assertIn((0, 0), game.removed_squares)
        game.history.restore(game, 1)
        self.assertFalse(game.removed_squares)
        self.assertEqual(game.board[(0, 0)], 'X')
        self.assertIn((1, 1), game.legal_moves('X'))
