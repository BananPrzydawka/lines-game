"""Durable local game archives, including branches created by takebacks."""
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import uuid


def now():
    return datetime.now(timezone.utc).isoformat()


class Archive:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS games (id TEXT PRIMARY KEY, updated TEXT, payload TEXT NOT NULL)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        try:
            with db:
                yield db
        finally:
            db.close()

    def save(self, game):
        history = game.history
        frame = history.frames[history.cursor]['state']
        if game.analysis is not None:
            frame['analysis'] = deepcopy(game.analysis)
        if game.game_over:
            for key in ('game_over', 'winner', 'end_reason', 'time_left', 'clocks_running'):
                frame[key] = deepcopy(game.to_dict()[key])
        record = dict(id=history.id, created=history.created, updated=now(), room=game.room_code,
                      checkpoint=game.checkpoint, mode=game.search_mode,
                      cursor=history.cursor, frames=history.frames,
                      current=game.to_dict())
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO games VALUES (?, ?, ?)',
                       (history.id, record['updated'], json.dumps(record)))

    def get(self, game_id):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM games WHERE id=?', (game_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self):
        with self.connect() as db:
            rows = db.execute('SELECT payload FROM games ORDER BY updated DESC').fetchall()
        result = []
        for row in rows:
            record = json.loads(row[0])
            state = record.pop('current')
            record.pop('frames')
            result.append(dict(record, moves=state['moves_made'], scores=state['scores'],
                               game_over=state['game_over'], winner=state['winner']))
        return result


class History:
    def __init__(self, game):
        self.id, self.created = uuid.uuid4().hex, now()
        self.frames, self.cursor, self.redo = [], -1, {}
        self.record(game)

    def record(self, game):
        state = deepcopy(game.to_dict())
        parent = self.cursor
        self.cursor = len(self.frames)
        if parent >= 0:
            self.redo[parent] = self.cursor
        self.frames.append(dict(parent=parent, state=state))

    def target(self, direction):
        return self.frames[self.cursor]['parent'] if direction == 'back' else self.redo.get(self.cursor, -1)

    def restore(self, game, target):
        self.cursor = target
        state = self.frames[target]['state']
        game.game_over, game.winner, game.end_reason = False, None, None
        game.load_position({tuple(map(int, k.split(','))): v for k, v in state['board'].items()},
                           {tuple(map(int, k.split(','))) for k in state['removed_squares']}, state['moves_made'])
        game.last_moves = {p: tuple(map(int, k.split(','))) for p, k in state['last_moves'].items()}
        game.time_left = dict(state['time_left'])
        game.game_over, game.winner = state['game_over'], state['winner']
        game.end_reason = state.get('end_reason')
        game.analysis = deepcopy(state['analysis'])
        game.clocks_running = {p: game.game_started and not game.game_over for p in ('X', 'O')}
