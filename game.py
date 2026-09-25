"""Native AlphaLines rules with Python clocks and room metadata."""
from time import monotonic

from alphalines.engine import Board

BOARD_HEIGHT, BOARD_WIDTH = 10, 16
PLAYABLE_SQUARES = frozenset((r, c) for r in range(10) for c in range(16) if (r+c) % 2 == 0)
DIAGONALS = ((-1, -1), (-1, 1), (1, -1), (1, 1))


def calculate_scores(game):
    """Score imported positions with the same Rust scorer used during play."""
    return Board.from_position(game.board, game.removed_squares, game.moves_made).export()[2]


class GameState:
    def __init__(self, room_code, _native=None):
        self._native = Board() if _native is None else _native
        self.room_code = room_code
        self.board = {}
        self.removed_squares = set()
        self.player_x = self.player_o = None
        self.pending_moves = {}
        self.moves_made = 0
        self.scores = {'X': 0, 'O': 0}
        self.game_started = self.game_over = False
        self.winner = None
        self.time_left = {'X': 900.0, 'O': 900.0}
        self.last_sync_time = None
        self.clocks_running = {'X': False, 'O': False}
        self.policy = None
        self.checkpoint = None
        self.ai_thinking = False
        self.end_reason = None
        self.last_moves = {}
        self.analysis = None
        self.search_mode = 'policy'
        self.search_seconds = 1.0
        self.history = None
        self.revision = 0
        self.ai_cancel = None

    def snapshot(self):
        """Public rules state only: never copy a pending simultaneous move."""
        state = GameState(self.room_code, self._native.clone())
        state.board = dict(self.board)
        state.removed_squares = set(self.removed_squares)
        state.moves_made = self.moves_made
        state.scores = dict(self.scores)
        state.game_over, state.winner = self.game_over, self.winner
        return state

    def start(self):
        if not self.game_started:
            self.game_started = True
            self.last_sync_time = monotonic()
            self.clocks_running = {'X': True, 'O': True}

    def finish(self, winner, reason):
        self.game_over, self.winner, self.end_reason = True, winner, reason
        self.clocks_running = {'X': False, 'O': False}
        self.pending_moves.clear()

    def update_timers(self):
        if not self.game_started or self.game_over:
            return
        now = monotonic()
        elapsed = now - self.last_sync_time
        # Earliest deadline wins, even if a delayed update finds both expired.
        expired = [p for p in ('X', 'O') if self.clocks_running[p] and self.time_left[p] <= elapsed]
        if expired:
            loser = min(expired, key=self.time_left.get)
            winner = 'Draw' if len(expired) == 2 and self.time_left['X'] == self.time_left['O'] else ('O' if loser == 'X' else 'X')
        for p in ('X', 'O'):
            if self.clocks_running[p]:
                self.time_left[p] = max(0, self.time_left[p] - elapsed)
        self.last_sync_time = now
        if expired:
            self.finish(winner, 'time')

    def load_position(self, board, removed=(), moves=1):
        """Explicitly import a position; board/removed views must not be mutated."""
        self._native = Board.from_position(board, set(removed), moves)
        self._read_native()
        self.pending_moves.clear()
        self.last_moves = {}
        self.analysis = None

    def _read_native(self):
        self.board, self.removed_squares, self.scores, self.moves_made, finished = self._native.export()
        if finished:
            x, o = self.scores['X'], self.scores['O']
            self.finish('X' if x > o else 'O' if o > x else 'Draw', 'score')

    def legal_moves(self, player):
        return self._native.legal_moves(player)

    def submit(self, player, square):
        self.update_timers()
        if not self.game_started or self.game_over:
            raise ValueError('Game is not active')
        if player in self.pending_moves:
            raise ValueError('Your move is already locked in')
        if square not in self.legal_moves(player):
            raise ValueError('Choose an empty playable square on your half for the first move')
        self.pending_moves[player] = square
        self.clocks_running[player] = False
        if len(self.pending_moves) < 2:
            return False
        self.resolve_pair(self.pending_moves['X'], self.pending_moves['O'])
        if not self.game_over:
            self.clocks_running = {'X': True, 'O': True}
            self.last_sync_time = monotonic()
        return True

    def resolve_pair(self, x, o):
        """Resolve a legal simultaneous pair, without running real-time clocks."""
        if self.game_over:
            raise ValueError('Game is over')
        self._native.step(x, o)
        self.last_moves = {'X': x, 'O': o}
        self.analysis = None
        self.pending_moves.clear()
        self._read_native()

    def to_dict(self):
        return dict(board={f'{r},{c}': p for (r,c),p in self.board.items()},
                    removed_squares=[f'{r},{c}' for r,c in sorted(self.removed_squares)],
                    moves_made=self.moves_made, scores=dict(self.scores), game_started=self.game_started,
                    game_over=self.game_over, winner=self.winner, time_left=dict(self.time_left),
                    clocks_running=dict(self.clocks_running),
                    pending_moves={p: p in self.pending_moves for p in ('X', 'O')},
                    last_moves={p: f'{r},{c}' for p, (r,c) in self.last_moves.items()},
                    revision=self.revision, end_reason=self.end_reason,
                    can_back=bool(self.history and self.history.target('back') >= 0),
                    can_forward=bool(self.history and self.history.target('forward') >= 0),
                    saved_id=self.history.id if self.history else None,
                    search_mode=self.search_mode, search_seconds=self.search_seconds,
                    analysis=self.analysis, checkpoint=self.checkpoint, device=self.policy.device if self.policy else None)
