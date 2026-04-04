from flask import Flask, render_template, request, jsonify
from flask_socketio import SocketIO, emit, join_room, leave_room
import random
import string
from datetime import datetime, timedelta

app = Flask(__name__)
app.config['SECRET_KEY'] = 'lines-game-secret-key'
socketio = SocketIO(app, cors_allowed_origins="*", async_mode='eventlet')

# Game state storage
games = {}
rooms = {}

BOARD_HEIGHT = 10
BOARD_WIDTH = 16

# Generate the playable diagonal squares
def get_playable_squares():
    """Get all squares on one diagonal set"""
    playable = set()
    for row in range(BOARD_HEIGHT):
        for col in range(BOARD_WIDTH):
            # Use squares where (row + col) is even (one diagonal set)
            if (row + col) % 2 == 0:
                playable.add((row, col))
    return playable

PLAYABLE_SQUARES = get_playable_squares()

def generate_room_code():
    """Generate a random 4-character room code"""
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))

class GameState:
    def __init__(self, room_code):
        self.room_code = room_code
        self.board = {}  # {(row, col): 'X' or 'O'}
        self.removed_squares = set()  # Squares removed by collisions
        self.player_x = None
        self.player_o = None
        self.pending_moves = {}  # {'X': (row, col), 'O': (row, col)}
        self.moves_made = 0
        self.scores = {'X': 0, 'O': 0}
        self.game_started = False
        self.game_over = False
        self.winner = None
        self.time_left = {'X': 900.0, 'O': 900.0}  # 5 minutes each in seconds
        self.last_sync_time = None # datetime of last time_left update
        self.clocks_running = {'X': False, 'O': False}

    def update_timers(self):
        if not self.game_started or self.game_over or not self.last_sync_time:
            return

        now = datetime.now()
        elapsed = (now - self.last_sync_time).total_seconds()
        
        for p in ['X', 'O']:
            if self.clocks_running[p]:
                self.time_left[p] = max(0.0, self.time_left[p] - elapsed)
                if self.time_left[p] <= 0:
                    self.game_over = True
                    self.winner = 'O' if p == 'X' else 'X'
        
        self.last_sync_time = now

    def to_dict(self):
        return {
            'board': {f"{r},{c}": val for (r, c), val in self.board.items()},
            'removed_squares': [f"{r},{c}" for r, c in self.removed_squares],
            'player_x': self.player_x,
            'player_o': self.player_o,
            'moves_made': self.moves_made,
            'scores': self.scores,
            'game_started': self.game_started,
            'game_over': self.game_over,
            'winner': self.winner,
            'time_left': self.time_left,
            'clocks_running': self.clocks_running,
            'sync_time': self.last_sync_time.timestamp() if self.last_sync_time else None,
            'pending_moves': {k: f"{v[0]},{v[1]}" if v else None for k, v in self.pending_moves.items()}
        }

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/create_room', methods=['POST'])
def create_room():
    room_code = generate_room_code()
    while room_code in games:
        room_code = generate_room_code()
    
    games[room_code] = GameState(room_code)
    return jsonify({'room_code': room_code})

@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404

@app.route('/join', methods=['GET'])
def join():
    room_code = request.args.get('room')
    if room_code not in games:
        return render_template('not_found.html'), 404
    
    # Get or generate a persistent session ID for the player
    session_id = request.cookies.get('player_session_id')
    if not session_id:
        session_id = ''.join(random.choices(string.ascii_lowercase + string.digits, k=16))
    
    response = app.make_response(render_template('game.html', room_code=room_code, session_id=session_id))
    response.set_cookie('player_session_id', session_id, max_age=86400) # 1 day
    return response

@socketio.on('join_game')
def handle_join(data):
    room_code = data['room']
    session_id = data.get('session_id')
    sid = request.sid
    
    if room_code not in games:
        emit('error', {'message': 'Room not found'})
        return
    
    game = games[room_code]
    join_room(room_code)
    
    # Check if player is rejoining
    if game.player_x == session_id:
        player = 'X'
    elif game.player_o == session_id:
        player = 'O'
    # Assign new player
    elif game.player_x is None:
        game.player_x = session_id
        player = 'X'
    elif game.player_o is None:
        game.player_o = session_id
        player = 'O'
    else:
        emit('error', {'message': 'Room is full'})
        leave_room(room_code)
        return
    
    emit('player_assigned', {'player': player, 'room': room_code})
    
    # Start game when both players are here
    if game.player_x and game.player_o:
        game.game_started = True
        game.last_sync_time = datetime.now()
        game.clocks_running = {'X': True, 'O': True}
        emit('game_start', {'game': game.to_dict()}, room=room_code)
    else:
        # Send current state to the joining player
        emit('waiting_for_player', {'game': game.to_dict()})

@socketio.on('submit_move')
def handle_move(data):
    room_code = data['room']
    session_id = data.get('session_id')
    
    if room_code not in games:
        return
    
    game = games[room_code]
    
    # Determine player
    if session_id == game.player_x:
        player = 'X'
    elif session_id == game.player_o:
        player = 'O'
    else:
        return
    
    if game.game_over:
        return
    
    row = int(data['row'])
    col = int(data['col'])
    
    # Validate move
    if (row, col) not in PLAYABLE_SQUARES:
        emit('invalid_move', {'message': 'Invalid square'})
        return
    
    if (row, col) in game.removed_squares:
        emit('invalid_move', {'message': 'Square has been removed'})
        return
    
    if (row, col) in game.board:
        emit('invalid_move', {'message': 'Square already taken'})
        return
    
    # Check first move restriction
    if game.moves_made == 0:
        if player == 'X' and col >= BOARD_WIDTH // 2:
            emit('invalid_move', {'message': 'First move must be on your half'})
            return
        if player == 'O' and col < BOARD_WIDTH // 2:
            emit('invalid_move', {'message': 'First move must be on your half'})
            return
    
    # Update timers before changing state
    game.update_timers()

    # Store pending move
    game.pending_moves[player] = (row, col)
    game.clocks_running[player] = False # Stop clock for this player
    
    # Notify players of updated clock status
    emit('move_submitted', {
        'player': player,
        'game': game.to_dict()
    }, room=room_code)
    
    # Check if both players have submitted
    if game.pending_moves.get('X') and game.pending_moves.get('O'):
        execute_moves(game, room_code)

def execute_moves(game, room_code):
    """Execute both pending moves and handle collisions"""
    game.update_timers()
    
    move_x = game.pending_moves['X']
    move_o = game.pending_moves['O']
    
    # Check for time outs
    if game.game_over:
        msg = f"Player {game.winner} won on time!" if game.winner != 'Draw' else "Draw!"
        emit('game_over', {'game': game.to_dict(), 'message': msg}, room=room_code)
        game.pending_moves = {'X': None, 'O': None}
        return
    
    # Check for collision
    if move_x == move_o:
        # Collision! Remove the square and 4 diagonal neighbors
        collision_squares = [move_x]
        r, c = move_x
        diagonals = [
            (r-1, c-1), (r-1, c+1), (r+1, c-1), (r+1, c+1)
        ]
        for dr, dc in diagonals:
            if (dr, dc) in PLAYABLE_SQUARES:
                collision_squares.append((dr, dc))
        
        # Remove squares
        for sq in collision_squares:
            if sq in game.board:
                del game.board[sq]
            game.removed_squares.add(sq)
        
        game.moves_made += 1
    else:
        # No collision, place both marks
        game.board[move_x] = 'X'
        game.board[move_o] = 'O'
        game.moves_made += 1
    
    # Recalculate scores
    game.scores = calculate_scores(game)
    
    # Check if game should end (board is full or no playable moves)
    total_playable = len(PLAYABLE_SQUARES) - len(game.removed_squares)
    occupied = len(game.board)
    if occupied >= total_playable or game.moves_made >= 50:  # Limit to 50 moves
        game.game_over = True
        game.clocks_running = {'X': False, 'O': False}
        if game.scores['X'] > game.scores['O']:
            game.winner = 'X'
        elif game.scores['O'] > game.scores['X']:
            game.winner = 'O'
        else:
            game.winner = 'Draw'
        emit('game_over', {'game': game.to_dict(), 'message': f'Game over! Winner: {game.winner}'}, room=room_code)
    else:
        # Resume both clocks
        game.clocks_running = {'X': True, 'O': True}
        game.last_sync_time = datetime.now()
        emit('moves_executed', {'game': game.to_dict()}, room=room_code)
    
    game.pending_moves = {'X': None, 'O': None}

def calculate_scores(game):
    """Calculate scores based on diagonal lines connected to the edge."""
    scores = {'X': 0, 'O': 0}
    
    def is_on_edge(pos):
        r, c = pos
        return r == 0 or r == BOARD_HEIGHT - 1 or c == 0 or c == BOARD_WIDTH - 1

    def can_reach_edge(start_pos, player_squares):
        """Maze search (BFS) to check if a mark can reach the edge via adjacent marks."""
        if is_on_edge(start_pos):
            return True
        
        queue = [start_pos]
        visited = {start_pos}
        
        while queue:
            r, c = queue.pop(0)
            # Check all 8 directions for adjacency
            for dr in [-1, 0, 1]:
                for dc in [-1, 0, 1]:
                    if dr == 0 and dc == 0:
                        continue
                    nr, nc = r + dr, c + dc
                    if (nr, nc) in player_squares and (nr, nc) not in visited:
                        if is_on_edge((nr, nc)):
                            return True
                        visited.add((nr, nc))
                        queue.append((nr, nc))
        return False

    for player in ['X', 'O']:
        player_squares = {sq for sq, p in game.board.items() if p == player}
        if not player_squares:
            continue
        
        detected_lines = []
        
        # 1. Leftward diagonals (row + col = constant, incrementing by 2)
        # sum of row+col for playable squares is always even.
        # Range of row+col is 0 to (9+15)=24.
        for s in range(0, BOARD_HEIGHT + BOARD_WIDTH, 2):
            current_line = []
            for r in range(BOARD_HEIGHT):
                c = s - r
                if 0 <= c < BOARD_WIDTH:
                    if (r, c) in player_squares:
                        current_line.append((r, c))
                    else:
                        if len(current_line) >= 2:
                            detected_lines.append(list(current_line))
                        current_line = []
            if len(current_line) >= 2:
                detected_lines.append(list(current_line))
                
        # 2. Rightward diagonals (row - col = constant, incrementing by 2)
        # difference row-col for playable squares is always even.
        # Range of row-col is (0-15)=-15 to (9-0)=9.
        # Even constants: -14, -12, ..., 0, ..., 8.
        for d in range(-(BOARD_WIDTH), BOARD_HEIGHT + 1):
            if d % 2 != 0: continue
            current_line = []
            for r in range(BOARD_HEIGHT):
                c = r - d
                if 0 <= c < BOARD_WIDTH:
                    if (r, c) in player_squares:
                        current_line.append((r, c))
                    else:
                        if len(current_line) >= 2:
                            detected_lines.append(list(current_line))
                        current_line = []
            if len(current_line) >= 2:
                detected_lines.append(list(current_line))

        # 3. For each unique line, check if it's connected to the edge
        # Note: Diagonal detection ensures unique max-length segments per diagonal.
        for line in detected_lines:
            # Starting from "top" mark (first in our list as we iterated by row)
            if can_reach_edge(line[0], player_squares):
                scores[player] += len(line)
                
    return scores

@socketio.on('ping_sync')
def handle_ping_sync(data):
    """Regular sync to keep clocks updated and check for timeouts"""
    room_code = data['room']
    if room_code not in games:
        return
    
    game = games[room_code]
    game.update_timers()
    
    if game.game_over:
        msg = f"Player {game.winner} won on time!" if game.winner != 'Draw' else "Draw!"
        emit('game_over', {'game': game.to_dict(), 'message': msg}, room=room_code)
    else:
        emit('timer_update', {'game': game.to_dict()}, room=room_code)

@socketio.on('leave_game')
def handle_leave(data):
    room_code = data['room']
    session_id = data.get('session_id')
    
    if room_code in games:
        game = games[room_code]
        if game.player_x == session_id or game.player_o == session_id:
            leave_room(room_code)
            # Mark game as abandoned
            if not game.game_over:
                game.game_over = True
                emit('player_left', {'message': 'A player left the game'}, room=room_code)

@socketio.on('disconnect')
def handle_disconnect():
    # We no longer end the game immediately on disconnect to allow for rejoining.
    # Rejoining is handled by session_id in handle_join.
    pass

if __name__ == '__main__':
    socketio.run(app, debug=True, host='0.0.0.0', port=5001)