"""Local Lines web server. Rooms live in memory; run one server process."""
import math
import os
import secrets
import string
from pathlib import Path
from threading import Event, RLock
from time import monotonic

from flask import Flask, jsonify, render_template, request, session
from flask_socketio import SocketIO, emit, join_room, leave_room

from alphalines.inference import Checkpoints, encode_position
from game import GameState
from alphalines.mcts import search
from saved_games import Archive, History

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('LINES_SECRET_KEY') or secrets.token_hex(32)
socketio = SocketIO(app, async_mode='threading')
games = {}
connections = {}
state_lock = RLock()
archive = Archive(os.environ.get('LINES_ARCHIVE', str(Path(__file__).parent / 'data' / 'games.sqlite3')))
checkpoints = Checkpoints(os.environ.get('ALPHALINES_CHECKPOINT_DIR', str(Path(__file__).parent / 'checkpoints')))


@app.route('/')
def index():
    return render_template('index.html')


@app.get('/checkpoints')
def list_checkpoints():
    return jsonify(checkpoints=list(checkpoints.files()), device=checkpoints.device)


@app.post('/create_room')
def create_room():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(error='Expected a JSON object'), 400
    name = data.get('checkpoint')
    mode = data.get('mode', 'policy')
    seconds = data.get('seconds', 1.0)
    if mode not in ('policy', 'mcts'):
        return jsonify(error='Choose policy or MCTS mode'), 400
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or not 0.01 <= seconds <= 300:
        return jsonify(error='Search time must be between 0.01 and 300 seconds'), 400
    policy = None
    if name is not None:
        if not isinstance(name, str):
            return jsonify(error='Invalid checkpoint name'), 400
        try:
            policy = checkpoints.load(name)
        except Exception:
            app.logger.exception('Could not load checkpoint %s', name)
            return jsonify(error='Could not load this KLent KataGo checkpoint. Check the server log.'), 400
    with state_lock:
        code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
        while code in games:
            code = ''.join(secrets.choice(string.ascii_uppercase + string.digits) for _ in range(4))
        game = games[code] = GameState(code)
        if policy:
            game.player_x = session.setdefault('player_id', secrets.token_hex(24))
            game.player_o = 'alphalines'
            game.policy, game.checkpoint = policy, name
            game.search_mode, game.search_seconds = mode, seconds
        game.history = History(game)
        archive.save(game)
    return jsonify(room_code=code)


@app.get('/join')
def join():
    code = request.args.get('room', '').upper()
    if code not in games:
        return render_template('not_found.html'), 404
    session.setdefault('player_id', secrets.token_hex(24))
    return render_template('game.html', room_code=code, replay_id=None)


@app.get('/games')
def saved_games_page():
    return render_template('saved_games.html')


@app.get('/api/games')
def saved_games_list():
    return jsonify(games=archive.list())


@app.get('/api/games/<game_id>')
def saved_game_data(game_id):
    record = archive.get(game_id)
    return (jsonify(record) if record else (jsonify(error='Game not found'), 404))


@app.get('/games/<game_id>')
def replay_game(game_id):
    record = archive.get(game_id)
    if not record:
        return render_template('not_found.html'), 404
    return render_template('game.html', room_code=record['room'], replay_id=game_id)


@app.errorhandler(404)
def not_found(error):
    return render_template('404.html'), 404


def broadcast(game, event='timer_update', **extra):
    if game.history and (event != 'timer_update' or game.game_over):
        archive.save(game)
    if game.game_over:
        event = 'game_over'
        reason = {'time': 'Time expired.', 'score': 'No moves remain.', 'left': 'A player left.',
                  'error': 'AlphaLines inference failed. Check the server log.'}.get(game.end_reason, '')
        extra['message'] = f'{reason} Winner: {game.winner}' if game.winner else reason
    socketio.emit(event, dict(game=game.to_dict(), **extra), to=game.room_code)


def schedule_ai(game):
    if not game.policy or game.game_over or game.ai_thinking or 'O' in game.pending_moves:
        return
    game.ai_thinking = True
    cancel = game.ai_cancel = Event()
    revision = game.revision
    # Snapshot only public board state, before inference leaves the lock.
    position = game.snapshot() if game.search_mode == 'mcts' else encode_position(game, 'O')
    socketio.start_background_task(ai_move, game, game.moves_made, position, revision, cancel)


def ai_move(game, turn, position, revision, cancel):
    try:
        if game.search_mode == 'mcts':
            def progress(analysis):
                with state_lock:
                    if not game.game_over and game.revision == revision and game.moves_made == turn:
                        game.analysis = dict(analysis, turn=turn)
                        broadcast(game)
            def stop_search():
                with state_lock:
                    if game.revision != revision or game.game_over or cancel.is_set():
                        return True
                    game.update_timers()
                    return game.game_over or game.time_left['O'] <= .1
            move, analysis = search(
                position, game.policy, seconds=min(game.search_seconds, max(.01, game.time_left['O'])),
                progress=progress, cancelled=stop_search)
        else:
            move, analysis = game.policy.analyze(position)
        with state_lock:
            if game.revision != revision:
                return
            game.ai_thinking = False
            if game.game_over:
                broadcast(game)
                return
            if game.moves_made != turn:
                return
            game.analysis = dict(analysis, turn=turn)
            archive.save(game)
            try:
                resolved = game.submit('O', move)
            except ValueError:
                if not game.game_over:
                    raise
                broadcast(game)
                return
            if resolved:
                game.revision += 1
                game.history.record(game)
            broadcast(game, 'moves_executed' if resolved else 'move_submitted', player='O')
            if resolved:
                schedule_ai(game)
    except Exception:
        app.logger.exception('AlphaLines inference failed')
        with state_lock:
            if game.revision != revision:
                return
            game.ai_thinking = False
            if not game.game_over:
                game.finish(None, 'error')
                broadcast(game)


@socketio.on('join_game')
def handle_join(data):
    if not isinstance(data, dict):
        return
    with state_lock:
        game = games.get(data.get('room'))
        identity = session.get('player_id')
        if game is None or not identity:
            emit('error', {'message': 'Open the game page to join a valid room'})
            return
        if game.player_x == identity:
            player = 'X'
        elif game.player_o == identity:
            player = 'O'
        elif game.player_x is None:
            game.player_x, player = identity, 'X'
        elif game.player_o is None:
            game.player_o, player = identity, 'O'
        else:
            emit('error', {'message': 'Room is full'})
            return
        previous = connections.get(request.sid)
        if previous and previous[0] != game.room_code:
            leave_room(previous[0])
        connections[request.sid] = (game.room_code, player)
        join_room(game.room_code)
        emit('player_assigned', {'player': player, 'room': game.room_code})
        if game.player_x and game.player_o:
            was_started = game.game_started
            game.start()
            game.update_timers()
            if was_started and not game.game_over:
                emit('game_start', {'game': game.to_dict()})
            else:
                broadcast(game, 'game_start')
            schedule_ai(game)
        else:
            emit('waiting_for_player', {'game': game.to_dict()})


def joined_game(data):
    if not isinstance(data, dict):
        return None, None
    membership = connections.get(request.sid)
    if membership is None or membership[0] != data.get('room'):
        return None, None
    return games.get(membership[0]), membership[1]


@socketio.on('submit_move')
def handle_move(data):
    with state_lock:
        game, player = joined_game(data)
        if game is None:
            return
        row, col = data.get('row'), data.get('col')
        if type(row) is not int or type(col) is not int:
            emit('invalid_move', {'message': 'Coordinates must be integers'})
            return
        if game.policy and data.get('revision', game.revision) != game.revision:
            return
        archive.save(game)
        try:
            resolved = game.submit(player, (row, col))
        except ValueError as error:
            if game.game_over:
                broadcast(game)
            else:
                emit('invalid_move', {'message': str(error)})
            return
        if game.ai_cancel:
            game.ai_cancel.set()
        if resolved:
            game.revision += 1
            game.history.record(game)
        broadcast(game, 'moves_executed' if resolved else 'move_submitted', player=player)
        if resolved:
            schedule_ai(game)


@socketio.on('navigate_move')
def handle_navigation(data):
    with state_lock:
        game, player = joined_game(data)
        if not game or not game.policy or player != 'X' or data.get('revision') != game.revision:
            return
        direction = data.get('direction')
        if direction not in ('back', 'forward'):
            return
        target = game.history.target(direction)
        if target < 0:
            return
        archive.save(game)
        if game.ai_cancel:
            game.ai_cancel.set()
        game.revision += 1
        game.ai_thinking = False
        game.history.restore(game, target)
        game.last_sync_time = monotonic()
        broadcast(game, 'position_restored')
        schedule_ai(game)


@socketio.on('ping_sync')
def handle_ping(data):
    with state_lock:
        game, _ = joined_game(data)
        if game:
            game.update_timers()
            broadcast(game)


@socketio.on('leave_game')
def handle_leave(data):
    with state_lock:
        game, player = joined_game(data)
        if game:
            if not game.game_over:
                game.finish('O' if player == 'X' else 'X', 'left')
                broadcast(game)
            connections.pop(request.sid, None)
            leave_room(game.room_code)


@socketio.on('disconnect')
def handle_disconnect():
    with state_lock:
        connections.pop(request.sid, None)


def clock_loop():
    while True:
        socketio.sleep(0.5)
        with state_lock:
            for game in list(games.values()):
                if game.game_started and not game.game_over:
                    game.update_timers()
                    if game.game_over:
                        broadcast(game)


if __name__ == '__main__':
    print(f'AlphaLines inference device: {checkpoints.device_description}', flush=True)
    socketio.start_background_task(clock_loop)
    socketio.run(app, host='127.0.0.1', port=5001, allow_unsafe_werkzeug=True)
