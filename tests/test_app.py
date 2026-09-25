import unittest
from unittest.mock import patch

import app


class SocketTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from saved_games import Archive
        self.archive_dir = tempfile.TemporaryDirectory()
        self.archive_patch = patch.object(app, 'archive', Archive(self.archive_dir.name + '/games.sqlite3'))
        self.archive_patch.start()
        self.addCleanup(self.archive_dir.cleanup)
        self.addCleanup(self.archive_patch.stop)
        app.games.clear(); app.connections.clear()
        self.http = [app.app.test_client(), app.app.test_client()]
        self.room = self.http[0].post('/create_room').json['room_code']
        self.clients = []
        for http in self.http:
            http.get('/join?room='+self.room)
            client = app.socketio.test_client(app.app, flask_test_client=http)
            client.emit('join_game', {'room':self.room})
            self.clients.append(client)
        for c in self.clients: c.get_received()

    def tearDown(self):
        for c in self.clients:
            if c.is_connected(): c.disconnect()

    def test_private_moves_and_reconnect(self):
        x, o = self.clients
        x.emit('submit_move', {'room':self.room, 'row':0, 'col':0})
        packet = o.get_received()[-1]['args'][0]['game']
        self.assertEqual(packet['pending_moves'], {'X':True, 'O':False})
        self.assertNotIn('player_x', packet)
        self.assertEqual(packet['last_moves'], {})
        x.emit('join_game', {'room':self.room})
        self.assertFalse(app.games[self.room].clocks_running['X'])
        o.emit('submit_move', {'room':self.room, 'row':0, 'col':8})
        packet = x.get_received()[-1]['args'][0]['game']
        self.assertEqual(packet['board'], {'0,0':'X','0,8':'O'})
        self.assertFalse(any(packet['pending_moves'].values()))
        self.assertEqual(packet['last_moves'], {'X':'0,0', 'O':'0,8'})

    def test_unjoined_and_invalid_messages(self):
        outsider = app.socketio.test_client(app.app)
        outsider.emit('submit_move', {'room':self.room, 'row':0, 'col':0, 'session_id':app.games[self.room].player_x})
        self.assertEqual(app.games[self.room].pending_moves, {})
        outsider.disconnect()
        for value in (None, {}, {'room':self.room, 'row':'bad', 'col':0}):
            self.clients[0].emit('submit_move', value)
        self.assertEqual(app.games[self.room].pending_moves, {})
        self.assertEqual(self.http[0].post('/create_room', json={'checkpoint':'../bad.pt'}).status_code, 400)

    def test_ai_room(self):
        class Policy:
            device = 'cpu'
            def analyze(self, position):
                return divmod(position[2].flatten().nonzero()[0].item(), 16), {'position_value': .25, 'policy': {}, 'values': {}}
        with patch.object(app.checkpoints, 'load', return_value=Policy()):
            room = self.http[0].post('/create_room', json={'checkpoint':'test.pt'}).json['room_code']
        self.clients[0].emit('join_game', {'room':room})
        self.clients[0].emit('submit_move', {'room':room, 'row':0, 'col':0})
        import time
        deadline = time.monotonic()+3
        while app.games[room].moves_made == 0 and time.monotonic() < deadline:
            app.socketio.sleep(.01)
        self.assertEqual(app.games[room].moves_made, 1)
        self.assertEqual(app.games[room].board[(0,8)], 'O')

    def test_search_settings_validation(self):
        for settings in ({'mode': 'bad'}, {'seconds': 0}, {'seconds': True},
                         {'seconds': '1'}, {'seconds': 301}):
            self.assertEqual(self.http[0].post('/create_room', json=settings).status_code, 400)

    def test_mcts_room(self):
        from test_mcts import UniformPolicy
        policy = UniformPolicy()
        policy.device = 'cpu'
        with patch.object(app.checkpoints, 'load', return_value=policy):
            room = self.http[0].post('/create_room', json={
                'checkpoint': 'test.pt', 'mode': 'mcts', 'seconds': .02}).json['room_code']
        self.clients[0].emit('join_game', {'room': room})
        import time
        deadline = time.monotonic() + 3
        while 'O' not in app.games[room].pending_moves and time.monotonic() < deadline:
            app.socketio.sleep(.01)
        game = app.games[room]
        self.assertFalse(game.game_over)
        self.assertEqual(game.search_mode, 'mcts')
        self.assertEqual(game.analysis['kind'], 'mcts')
        self.assertGreater(game.analysis['nodes_per_second'], 0)
        self.assertEqual(game.board, {})
        self.assertEqual(game.to_dict()['pending_moves'], {'X': False, 'O': True})

    def test_saved_replay_and_navigation_rejects_stale_worker(self):
        class Policy:
            device = 'cpu'
            def analyze(self, position):
                return (0, 8), {'position_value': 0, 'policy': {}, 'values': {}}
        with patch.object(app.checkpoints, 'load', return_value=Policy()):
            room = self.http[0].post('/create_room', json={'checkpoint':'test.pt'}).json['room_code']
        tasks = []
        with patch.object(app.socketio, 'start_background_task', side_effect=lambda fn, *args: tasks.append((fn, args))):
            x = self.clients[0]
            x.emit('join_game', {'room': room})
            fn, args = tasks[0]; fn(*args)
            x.emit('submit_move', {'room':room, 'row':0, 'col':0, 'revision':0})
            game = app.games[room]
            self.assertEqual(game.moves_made, 1)
            self.assertFalse(game.game_over)
            stale_fn, stale_args = tasks[-1]
            x.emit('navigate_move', {'room':room, 'direction':'back', 'revision':game.revision})
            self.assertEqual(game.moves_made, 0)
            self.assertEqual(game.board, {})
            stale_fn(*stale_args)
            self.assertEqual(game.pending_moves, {})
            self.assertTrue(game.ai_thinking)  # New task still owns the search.
            x.emit('navigate_move', {'room':room, 'direction':'forward', 'revision':game.revision})
            self.assertEqual(game.moves_made, 1)
            self.assertEqual(game.board, {(0,0):'X', (0,8):'O'})
            self.assertEqual(self.http[0].get('/games').status_code, 200)
            self.assertEqual(self.http[0].get('/games/'+game.history.id).status_code, 200)
            saved = self.http[0].get('/api/games/'+game.history.id).json
            self.assertEqual(len(saved['frames']), 2)
            self.assertNotIn('player_x', saved['current'])
            self.assertEqual(self.http[0].get('/api/games/missing').status_code, 404)
            self.assertGreaterEqual(len(self.http[0].get('/api/games').json['games']), 1)

    def test_mcts_stops_only_after_valid_move_submission(self):
        from test_mcts import UniformPolicy
        policy = UniformPolicy(); policy.device = 'cpu'
        with patch.object(app.checkpoints, 'load', return_value=policy):
            room = self.http[0].post('/create_room', json={'checkpoint':'test.pt', 'mode':'mcts', 'seconds':20}).json['room_code']
        tasks = []
        with patch.object(app.socketio, 'start_background_task', side_effect=lambda fn, *args: tasks.append((fn, args))):
            x = self.clients[0]; x.emit('join_game', {'room':room})
            game = app.games[room]
            x.emit('select_move', {'room':room, 'row':0, 'col':0, 'revision':game.revision})
            self.assertFalse(game.ai_cancel.is_set())
            x.emit('submit_move', {'room':room, 'row':0, 'col':8, 'revision':game.revision})
            self.assertFalse(game.ai_cancel.is_set())
            x.emit('submit_move', {'room':room, 'row':0, 'col':0, 'revision':game.revision})
            self.assertTrue(game.ai_cancel.is_set())
            self.assertEqual(game.pending_moves, {'X':(0,0)})
            fn, args = tasks[0]; fn(*args)
            self.assertEqual(game.moves_made, 1)
            self.assertEqual(game.board[(0,0)], 'X')
            self.assertIn('O', game.board.values())
            saved = app.archive.get(game.history.id)
            self.assertEqual(saved['current']['moves_made'], 1)
