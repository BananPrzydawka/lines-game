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
        self.time_left = {'X': 300, 'O': 300}  # 5 minutes each in seconds
        self.last_update = datetime.now()
        self.move_start_times = {'X': None, 'O': None}  # When each player started their current move
        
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

@app.route('/join', methods=['GET'])
def join():
    room_code = request.args.get('room')
    if room_code not in games:
        return "Room not found", 404
    return render_template('game.html', room_code=room_code)

@socketio.on('join_game')
def handle_join(data):
    room_code = data['room']
    sid = request.sid
    
    if room_code not in games:
        emit('error', {'message': 'Room not found'})
        return
    
    game = games[room_code]
    join_room(room_code)
    
    # Assign player
    if game.player_x is None:
        game.player_x = sid
        player = 'X'
    elif game.player_o is None:
        game.player_o = sid
        player = 'O'
    else:
        emit('error', {'message': 'Room is full'})
        leave_room(room_code)
        return
    
    emit('player_assigned', {'player': player, 'room': room_code})
    
    # Start game when both players are here
    if game.player_x and game.player_o:
        game.game_started = True
        game.last_update = datetime.now()
        game.move_start_times = {'X': datetime.now(), 'O': datetime.now()}
        emit('game_start', {'game': game.to_dict()}, room=room_code)
    else:
        # Send current state to the joining player
        emit('waiting_for_player', {'game': game.to_dict()})

@socketio.on('submit_move')
def handle_move(data):
    room_code = data['room']
    sid = request.sid
    
    if room_code not in games:
        return
    
    game = games[room_code]
    
    # Determine player
    if sid == game.player_x:
        player = 'X'
    elif sid == game.player_o:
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
    
    # Store pending move
    game.pending_moves[player] = (row, col)
    
    # Notify other player
    other_player = 'O' if player == 'X' else 'X'
    emit('move_submitted', {'player': player}, room=room_code)
    
    # Check if both players have submitted
    if 'X' in game.pending_moves and 'O' in game.pending_moves and \
       game.pending_moves['X'] is not None and game.pending_moves['O'] is not None:
        execute_moves(game, room_code)

def execute_moves(game, room_code):
    """Execute both pending moves and handle collisions"""
    move_x = game.pending_moves['X']
    move_o = game.pending_moves['O']
    
    # Update timers - subtract time spent on this move for each player
    now = datetime.now()
    
    # Update time for player X
    if game.move_start_times['X']:
        elapsed_x = (now - game.move_start_times['X']).total_seconds()
        game.time_left['X'] = max(0, game.time_left['X'] - elapsed_x)
    
    # Update time for player O
    if game.move_start_times['O']:
        elapsed_o = (now - game.move_start_times['O']).total_seconds()
        game.time_left['O'] = max(0, game.time_left['O'] - elapsed_o)
    
    # Check for time outs
    if game.time_left['X'] <= 0:
        game.game_over = True
        game.winner = 'O'
        emit('game_over', {'game': game.to_dict(), 'message': 'Player X ran out of time!'}, room=room_code)
        game.pending_moves = {'X': None, 'O': None}
        return
    if game.time_left['O'] <= 0:
        game.game_over = True
        game.winner = 'X'
        emit('game_over', {'game': game.to_dict(), 'message': 'Player O ran out of time!'}, room=room_code)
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
        if game.scores['X'] > game.scores['O']:
            game.winner = 'X'
        elif game.scores['O'] > game.scores['X']:
            game.winner = 'O'
        else:
            game.winner = 'Draw'
        emit('game_over', {'game': game.to_dict(), 'message': f'Game over! Winner: {game.winner}'}, room=room_code)
    else:
        # Reset move start times for the next turn
        game.move_start_times = {'X': datetime.now(), 'O': datetime.now()}
        emit('moves_executed', {'game': game.to_dict()}, room=room_code)
    
    game.pending_moves = {'X': None, 'O': None}

def calculate_scores(game):
    """Calculate scores based on maximum length diagonal lines touching the edge"""
    scores = {'X': 0, 'O': 0}
    
    for player in ['X', 'O']:
        # Get all squares belonging to this player
        player_squares = {sq for sq, p in game.board.items() if p == player}
        if not player_squares:
            continue
        
        # Find all maximum length lines
        # A line is a sequence of marks on the same diagonal
        all_lines = []
        processed = set()
        
        for (row, col) in player_squares:
            if (row, col) in processed:
                continue
            
            # Try each diagonal direction
            directions = [(-1, -1), (-1, 1), (1, -1), (1, 1)]
            
            for dr, dc in directions:
                # Find the longest line in this direction starting from this square
                line = [(row, col)]
                current_r, current_c = row, col
                
                # Extend in one direction
                while True:
                    next_r = current_r + dr
                    next_c = current_c + dc
                    if (next_r, next_c) in player_squares:
                        line.append((next_r, next_c))
                        current_r, current_c = next_r, next_c
                    else:
                        break
                
                # Extend in opposite direction
                current_r, current_c = row, col
                while True:
                    next_r = current_r - dr
                    next_c = current_c - dc
                    if (next_r, next_c) in player_squares:
                        line.insert(0, (next_r, next_c))
                        current_r, current_c = next_r, next_c
                    else:
                        break
                
                # Only add if it's a valid line (length >= 2)
                if len(line) >= 2:
                    # Check if this line is already captured (avoid duplicates)
                    line_tuple = tuple(sorted(line))
                    if line_tuple not in processed:
                        all_lines.append(line)
                        for sq in line:
                            processed.add(sq)
        
        if not all_lines:
            continue
        
        # Now find which lines are connected to edge-touching shapes
        # Build connectivity graph of all lines
        line_graph = {i: set() for i in range(len(all_lines))}
        
        for i in range(len(all_lines)):
            for j in range(i + 1, len(all_lines)):
                # Check if lines intersect (share a square)
                if set(all_lines[i]) & set(all_lines[j]):
                    line_graph[i].add(j)
                    line_graph[j].add(i)
        
        # Find connected components of lines
        visited_lines = set()
        for i in range(len(all_lines)):
            if i in visited_lines:
                continue
            
            # BFS to find connected component
            component_lines = []
            queue = [i]
            visited_lines.add(i)
            
            while queue:
                current = queue.pop(0)
                component_lines.append(current)
                for neighbor in line_graph[current]:
                    if neighbor not in visited_lines:
                        visited_lines.add(neighbor)
                        queue.append(neighbor)
            
            # Check if this component touches the edge
            component_squares = set()
            for line_idx in component_lines:
                component_squares.update(all_lines[line_idx])
            
            touches_edge = False
            for (r, c) in component_squares:
                if r == 0 or r == BOARD_HEIGHT - 1 or c == 0 or c == BOARD_WIDTH - 1:
                    touches_edge = True
                    break
            
            if touches_edge:
                # Score all lines in this component
                for line_idx in component_lines:
                    scores[player] += len(all_lines[line_idx])
    
    return scores

@socketio.on('update_timer')
def handle_timer_update(data):
    """Update the timer when a player makes a move"""
    room_code = data['room']
    sid = request.sid
    
    if room_code not in games:
        return
    
    game = games[room_code]
    
    if sid == game.player_x:
        player = 'X'
    elif sid == game.player_o:
        player = 'O'
    else:
        return
    
    now = datetime.now()
    elapsed = (now - game.last_update).total_seconds()
    game.time_left[player] = max(0, game.time_left[player] - elapsed)
    game.last_update = now
    
    emit('timer_update', {'time_left': game.time_left}, room=room_code)

@socketio.on('leave_game')
def handle_leave(data):
    room_code = data['room']
    sid = request.sid
    
    if room_code in games:
        game = games[room_code]
        if game.player_x == sid or game.player_o == sid:
            leave_room(room_code)
            # Mark game as abandoned
            if not game.game_over:
                game.game_over = True
                emit('player_left', {'message': 'A player left the game'}, room=room_code)

@socketio.on('disconnect')
def handle_disconnect():
    sid = request.sid
    for room_code, game in games.items():
        if game.player_x == sid or game.player_o == sid:
            if not game.game_over:
                game.game_over = True
                emit('player_left', {'message': 'A player disconnected'}, room=room_code)
            break

if __name__ == '__main__':
    socketio.run(app, debug=True, host='0.0.0.0', port=5001)