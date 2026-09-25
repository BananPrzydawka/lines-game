// Game state
let socket;
let replay = null;
let replayPath = [];
let replayIndex = 0;
let shownResult = null;
let myPlayer = null;
let selectedCell = null;
let gameStarted = false;
let moveSubmitted = false;
let timerInterval = null;
let clocks = {
    X: { timeLeft: 300, running: false },
    O: { timeLeft: 300, running: false }
};
let lastSyncTimestamp = 0; // Server-side timestamp of the last sync

// Board dimensions
const BOARD_HEIGHT = 10;
const BOARD_WIDTH = 16;

// DOM elements
const gameBoard = document.getElementById('gameBoard');
let latestGame = null;
const boardView = document.getElementById('boardView');
const submitMoveBtn = document.getElementById('submitMoveBtn');
const timerX = document.getElementById('timerX');
const timerO = document.getElementById('timerO');
const scoreX = document.getElementById('scoreX');
const scoreO = document.getElementById('scoreO');
const turnX = document.getElementById('turnX');
const turnO = document.getElementById('turnO');
const moveCount = document.getElementById('moveCount');
const gameOverModal = document.getElementById('gameOverModal');
const gameOverTitle = document.getElementById('gameOverTitle');
const gameOverMessage = document.getElementById('gameOverMessage');

// Initialize the game
function init() {
    document.getElementById('previousMove').addEventListener('click', () => navigateMove('back'));
    document.getElementById('nextMove').addEventListener('click', () => navigateMove('forward'));
    document.getElementById('reviewGame').addEventListener('click', closeResult);
    document.getElementById('closeResult').addEventListener('click', closeResult);
    gameOverModal.addEventListener('click', event => { if (event.target === gameOverModal) closeResult(); });
    document.addEventListener('keydown', event => {
        if (gameOverModal.classList.contains('hidden')) return;
        if (event.key === 'Escape') closeResult();
        if (event.key === 'Tab') {
            const controls = [...gameOverModal.querySelectorAll('button, a[href]')];
            const first = controls[0], last = controls[controls.length - 1];
            if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
            else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
        }
    });
    if (REPLAY_ID) {
        createBoard();
        boardView.addEventListener('change', renderAnalysis);
        loadReplay();
        return;
    }
    // Connect to socket
    socket = io();
    
    // Join the room
    socket.on('connect', () => socket.emit('join_game', {room: ROOM_CODE}));
    socket.on('disconnect', () => {
        gameStarted = false;
        submitMoveBtn.disabled = true;
        renderMoveStatus();
    });
    
    // Set up event listeners
    socket.on('player_assigned', handlePlayerAssigned);
    socket.on('game_start', handleGameStart);
    socket.on('position_restored', data => { gameOverModal.classList.add('hidden'); handleGameStart(data); });
    socket.on('waiting_for_player', handleWaitingForPlayer);
    socket.on('move_submitted', handleMoveSubmitted);
    socket.on('moves_executed', handleMovesExecuted);
    socket.on('invalid_move', handleInvalidMove);
    socket.on('game_over', handleGameOver);
    socket.on('player_left', handlePlayerLeft);
    socket.on('error', handleError);
    socket.on('timer_update', handleTimerUpdate);
    
    // Set up submit button
    submitMoveBtn.addEventListener('click', submitMove);
    
    boardView.addEventListener('change', renderAnalysis);

    // Create the initial board
    createBoard();
}

// Create the game board
function createBoard(gameData = null) {
    gameBoard.innerHTML = '';
    
    // Determine playable squares (where row + col is even)
    for (let row = 0; row < BOARD_HEIGHT; row++) {
        for (let col = 0; col < BOARD_WIDTH; col++) {
            const isPlayable = (row + col) % 2 === 0;
            const cell = document.createElement(isPlayable ? 'button' : 'div');
            cell.className = 'cell';
            cell.dataset.row = row;
            cell.dataset.col = col;
            if (isPlayable) {
                cell.type = 'button';
                cell.setAttribute('aria-label', `Row ${row + 1}, column ${col + 1}`);
            }
            
            if (!isPlayable) {
                cell.classList.add('non-playable');
            } else {
                cell.classList.add('playable');
                cell.addEventListener('click', () => selectCell(row, col));
                cell.addEventListener('dblclick', () => {
                    if (gameStarted && !moveSubmitted && !cell.disabled &&
                        selectedCell?.row === row && selectedCell?.col === col) {
                        submitMove();
                    }
                });
            }
            
            gameBoard.appendChild(cell);
        }
    }
    
    if (gameData) {
        updateBoardState(gameData);
    }
}

// Update board state from game data
function updateBoardState(gameData) {
    latestGame = gameData;
    // Clear all cell states
    const cells = document.querySelectorAll('.cell');
    cells.forEach(cell => {
        cell.classList.remove('x', 'o', 'removed', 'selected', 'last-move');
        cell.textContent = '';
        if ((Number(cell.dataset.row) + Number(cell.dataset.col)) % 2 === 0) cell.classList.add('playable');
    });
    
    // Update board marks
    if (gameData.board) {
        for (const [key, value] of Object.entries(gameData.board)) {
            const [row, col] = key.split(',').map(Number);
            const cell = getCell(row, col);
            if (cell) {
                cell.classList.add(value.toLowerCase());
                cell.textContent = value;
            }
        }
    }
    
    // Update removed squares
    if (gameData.removed_squares) {
        gameData.removed_squares.forEach(key => {
            const [row, col] = key.split(',').map(Number);
            const cell = getCell(row, col);
            if (cell) {
                cell.classList.add('removed');
                cell.classList.remove('playable');
            }
        });
    }
    
    if (selectedCell && !moveSubmitted) {
        getCell(selectedCell.row, selectedCell.col)?.classList.add('selected');
    }
    clocks.X = {timeLeft: gameData.time_left.X, running: gameData.clocks_running.X};
    clocks.O = {timeLeft: gameData.time_left.O, running: gameData.clocks_running.O};
    lastSyncTimestamp = performance.now() / 1000;
    updateTimers();
    document.getElementById('opponentName').textContent = gameData.checkpoint ? 'alphalines' : 'Player O';
    document.getElementById('opponentName').title = gameData.checkpoint || '';
    document.getElementById('humanName').textContent = gameData.checkpoint ? 'human' : 'Player X';
    for (const key of Object.values(gameData.last_moves || {})) {
        getCell(...key.split(',').map(Number))?.classList.add('last-move');
    }
    cells.forEach(cell => {
        if (cell.tagName !== 'BUTTON') return;
        const row = Number(cell.dataset.row), col = Number(cell.dataset.col);
        const restricted = gameData.moves_made === 0 &&
            ((myPlayer === 'X' && col >= 8) || (myPlayer === 'O' && col < 8));
        const occupied = cell.classList.contains('x') || cell.classList.contains('o') || cell.classList.contains('removed');
        cell.disabled = restricted || occupied;
        cell.setAttribute('aria-disabled', String(!gameStarted || moveSubmitted || cell.disabled));
        cell.classList.toggle('unavailable', gameStarted && restricted);
        const mark = cell.classList.contains('x') ? 'X' : cell.classList.contains('o') ? 'O' : occupied ? 'removed' : 'empty';
        cell.setAttribute('aria-label', `Row ${row + 1}, column ${col + 1}: ${mark}`);
    });
    renderAnalysis();
    // Update scores
    scoreX.textContent = gameData.scores.X;
    scoreO.textContent = gameData.scores.O;
    
    // Update move count
    moveCount.textContent = gameData.moves_made;
    for (const [id, enabled] of [['previousMove', REPLAY_ID ? replayIndex > 0 : gameData.can_back],
                                 ['nextMove', REPLAY_ID ? replayIndex + 1 < replayPath.length : gameData.can_forward]]) {
        const button = document.getElementById(id);
        button.classList.toggle('hidden', !REPLAY_ID && !gameData.checkpoint);
        button.disabled = !enabled;
    }
    renderMoveStatus();
}

// Get cell element by coordinates
function getCell(row, col) {
    return document.querySelector(`.cell[data-row="${row}"][data-col="${col}"]`);
}

// Select a cell
function selectCell(row, col) {
    if (!gameStarted || moveSubmitted) {
        return;
    }
    
    const cell = getCell(row, col);
    
    // Check if cell is valid
    if (!cell.classList.contains('playable')) {
        return;
    }
    
    if (cell.classList.contains('removed')) {
        return;
    }
    
    if (cell.classList.contains('x') || cell.classList.contains('o')) {
        return;
    }
    
    // Check first move restriction
    if (moveCount.textContent === '0') {
        if (myPlayer === 'X' && col >= 8) {
            return;
        }
        if (myPlayer === 'O' && col < 8) {
            return;
        }
    }
    
    // Remove previous selection
    if (selectedCell) {
        const prevCell = getCell(selectedCell.row, selectedCell.col);
        if (prevCell) {
            prevCell.classList.remove('selected');
        }
    }
    
    // Select new cell
    selectedCell = { row, col };
    cell.classList.add('selected');
    submitMoveBtn.disabled = false;
    renderAnalysis();
    renderMoveStatus();
}

// Submit move
function submitMove() {
    if (!gameStarted || !selectedCell || moveSubmitted) {
        return;
    }
    
    socket.emit('submit_move', {
        room: ROOM_CODE,
        revision: latestGame.revision,
        row: selectedCell.row,
        col: selectedCell.col
    });
    
    document.getElementById("gameError").classList.add("hidden");
    moveSubmitted = true;
    submitMoveBtn.disabled = true;
    renderMoveStatus();
}

// Socket event handlers
function handlePlayerAssigned(data) {
    myPlayer = data.player;
}

function handleGameStart(data) {
    gameStarted = !data.game.game_over;
    moveSubmitted = Boolean(data.game.pending_moves[myPlayer]);
    selectedCell = null;
    submitMoveBtn.disabled = true;
    submitMoveBtn.classList.remove('hidden');
    updateBoardState(data.game);
    startTimer();
}

function handleWaitingForPlayer(data) {
    updateBoardState(data.game);
}

function handleMoveSubmitted(data) {
    moveSubmitted = Boolean(data.game.pending_moves[myPlayer]);
    updateBoardState(data.game);

}

function handleMovesExecuted(data) {
    moveSubmitted = false;
    selectedCell = null;
    submitMoveBtn.disabled = true;
    updateBoardState(data.game);
}

function handleInvalidMove(data) {
    showError(data.message);
    moveSubmitted = false;
    submitMoveBtn.disabled = false;
    renderAnalysis();
    renderMoveStatus();
}

function handleGameOver(data) {
    selectedCell = null;
    moveSubmitted = true;
    submitMoveBtn.disabled = true;
    gameStarted = false;
    clearInterval(timerInterval);
    updateBoardState(data.game);
    
    const resultKey = `${data.game.revision}:${data.game.end_reason}:${data.game.winner}`;
    if (shownResult === resultKey) return;
    shownResult = resultKey;
    const names = data.game.checkpoint ? {X: 'Human', O: 'AlphaLines'} : {X: 'Player X', O: 'Player O'};
    const winner = data.game.winner;
    gameOverTitle.textContent = winner === 'Draw' ? 'A draw' : names[winner] ? `${names[winner]} wins` : 'Game ended';
    gameOverMessage.textContent = {score: 'No moves remain.', time: 'The clock ran out.', left: 'A player left the game.', error: 'AlphaLines could not finish its move.'}[data.game.end_reason] || '';
    for (const player of ['X', 'O']) {
        document.getElementById('resultName' + player).textContent = names[player];
        document.getElementById('resultScore' + player).textContent = data.game.scores[player];
    }
    document.getElementById('resultReplay').href = data.game.saved_id ? `/games/${data.game.saved_id}` : '/games';
    gameOverModal.classList.remove('hidden');
    document.getElementById('closeResult').focus();
}

function handlePlayerLeft(data) {
    gameStarted = false;
    clearInterval(timerInterval);
}

function handleError(data) {
    showError(data.message);
}

function handleTimerUpdate(data) {
    updateBoardState(data.game);
}

// Send ping to server occasionally to keep in sync and handle timeouts
setInterval(() => {
    if (gameStarted) {
        socket.emit('ping_sync', {
            room: ROOM_CODE
        });
    }
}, 2000);

// Update timers display
function updateTimers() {
    const now = performance.now() / 1000;
    const elapsedSinceSync = lastSyncTimestamp ? Math.max(0, now - lastSyncTimestamp) : 0;

    const displayTime = {
        X: clocks.X.timeLeft,
        O: clocks.O.timeLeft
    };

    if (clocks.X.running) displayTime.X = Math.max(0, clocks.X.timeLeft - elapsedSinceSync);
    if (clocks.O.running) displayTime.O = Math.max(0, clocks.O.timeLeft - elapsedSinceSync);

    timerX.textContent = formatTime(displayTime.X);
    timerO.textContent = formatTime(displayTime.O);
    
    // Add warning classes
    timerX.className = 'timer';
    timerO.className = 'timer';
    
    if (displayTime.X <= 60) timerX.classList.add('warning');
    if (displayTime.X <= 30) timerX.classList.add('danger');
    if (displayTime.O <= 60) timerO.classList.add('warning');
    if (displayTime.O <= 30) timerO.classList.add('danger');
    
    // Update turn indicators (active if current player's clock is running)
    turnX.classList.toggle('active', clocks.X.running);
    turnO.classList.toggle('active', clocks.O.running);
}

// Start timer loop for smooth visual updates
function startTimer() {
    if (timerInterval) clearInterval(timerInterval);
    timerInterval = setInterval(updateTimers, 100);
}

// Format time as MM:SS
function formatTime(seconds) {
    const mins = Math.floor(seconds / 60);
    const secs = Math.floor(seconds % 60);
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
}

// Show actionable errors only
function showError(message) {
    const error = document.getElementById('gameError');
    error.textContent = message;
    error.classList.remove('hidden');
}

function renderMoveStatus() {
    if (!latestGame) return;
    const status = document.getElementById('moveStatus');
    let message;
    if (REPLAY_ID) {
        message = 'Saved game · use the arrows to review moves.';
    } else if (latestGame.game_over) {
        message = 'Game complete.';
    } else if (socket && !socket.connected) {
        message = 'Connection lost. Reconnecting…';
    } else if (!gameStarted) {
        message = 'Waiting for another player to join…';
    } else if (moveSubmitted) {
        message = latestGame.pending_moves?.[myPlayer]
            ? 'Move locked. Waiting for the other move…' : 'Submitting move…';
    } else if (selectedCell) {
        message = `Row ${selectedCell.row + 1}, column ${selectedCell.col + 1} selected. Double-click it or use Submit.`;
    } else {
        message = latestGame.moves_made === 0
            ? 'Choose a square on your half. Double-click to submit.'
            : 'Choose a square. Double-click to submit.';
    }
    if (status.textContent !== message) status.textContent = message;
    submitMoveBtn.textContent = selectedCell && !moveSubmitted
        ? `Submit row ${selectedCell.row + 1}, col ${selectedCell.col + 1}` : 'Submit move';
}

function renderAnalysis() {
    if (!latestGame) return;
    const isAI = Boolean(latestGame.checkpoint);
    const analysis = latestGame.analysis?.turn === latestGame.moves_made ? latestGame.analysis : null;
    document.getElementById('analysisControls').classList.toggle('hidden', !isAI);
    const mcts = latestGame.search_mode === 'mcts';
    if (boardView.dataset.searchMode !== latestGame.search_mode) {
        boardView.options[1].textContent = mcts ? 'MCTS visits' : 'AlphaLines policy';
        boardView.options[2].textContent = mcts ? 'MCTS values' : 'AlphaLines values';
        boardView.dataset.searchMode = latestGame.search_mode;
    }
    const mode = isAI ? boardView.value : 'normal';
    const overlay = mode !== 'normal' && analysis;
    document.getElementById('heatmapLegend').classList.toggle('hidden', mode === 'normal' || !isAI);
    const probabilityView = mode === 'policy';
    const values = Object.values(analysis?.[mode] || {});
    const minimum = values.length ? Math.min(...values) : 0;
    const maximum = values.length ? Math.max(...values) : 1;
    const negativeValues = values.filter(value => value < 0);
    const positiveValues = values.filter(value => value > 0);
    const negativeMin = negativeValues.length ? Math.min(...negativeValues) : 0;
    const negativeMax = negativeValues.length ? Math.max(...negativeValues) : 0;
    const positiveMin = positiveValues.length ? Math.min(...positiveValues) : 0;
    const positiveMax = positiveValues.length ? Math.max(...positiveValues) : 0;
    const mix = (from, to, amount) => `rgb(${from.map((v, i) => Math.round(v + (to[i] - v) * amount)).join(', ')})`;
    const color = intensity => {
        if (probabilityView) {
            return intensity < .5
                ? mix([23, 49, 94], [17, 170, 177], intensity * 2)
                : mix([17, 170, 177], [255, 207, 70], (intensity - .5) * 2);
        }
        const neutral = [224, 225, 230];
        return intensity < 0
            ? mix(neutral, [35, 77, 181], -intensity)
            : mix(neutral, [224, 65, 42], intensity);
    };
    const intensity = value => {
        if (probabilityView) return Math.sqrt(Math.max(0, value) / Math.max(maximum, 1e-12));
        if (value < 0) {
            if (negativeMax === negativeMin) return -1;
            return -(.2 + .8 * Math.pow((negativeMax - value) / (negativeMax - negativeMin), .7));
        }
        if (value > 0) {
            if (positiveMax === positiveMin) return 1;
            return .2 + .8 * Math.pow((value - positiveMin) / (positiveMax - positiveMin), .7);
        }
        return 0;
    };
    document.querySelectorAll('.cell').forEach(cell => {
        cell.style.removeProperty('background-color');
        cell.title = '';
        const key = `${cell.dataset.row},${cell.dataset.col}`;
        if (!overlay || !analysis[mode] || !(key in analysis[mode])) return;
        const value = analysis[mode][key];
        if (!cell.classList.contains('selected')) cell.style.backgroundColor = color(intensity(value));
        cell.title = probabilityView
            ? (mcts ? `Visits: ${value}` : `Policy: ${(value * 100).toFixed(2)}%`)
            : `${mcts ? 'MCTS' : 'AlphaLines'} value: ${signed(value)}${mcts && analysis.policy[key] === 0 ? ' (unvisited: network estimate)' : ''}`;
    });
    document.getElementById('legendDescription').textContent = !analysis
        ? (REPLAY_ID ? 'No analysis saved for this position.' : latestGame.game_over ? 'No current analysis — game finished.' : 'Evaluating position…')
        : mode === 'policy' ? (mcts ? 'MCTS · root visits per move' : 'AlphaLines policy · probability over legal moves')
                           : (mcts ? 'MCTS values · unvisited moves use network estimates' : 'AlphaLines move values · positive favors AlphaLines');
    const gradient = probabilityView
        ? `linear-gradient(to right, ${color(0)}, ${color(.5)}, ${color(1)})`
        : minimum < 0 && maximum > 0
            ? `linear-gradient(to right, ${color(-1)}, ${color(0)} ${(-minimum / (maximum - minimum) * 100).toFixed(1)}%, ${color(1)})`
            : `linear-gradient(to right, ${color(intensity(minimum))}, ${color(intensity(maximum))})`;
    document.getElementById('legendGradient').style.background = gradient;
    document.getElementById('legendLow').textContent = probabilityView ? (mcts ? '0 visits' : '0%') : analysis ? signed(minimum) : '—';
    document.getElementById('legendMid').textContent = !probabilityView && minimum < 0 && maximum > 0 ? '0' : '';
    document.getElementById('legendHigh').textContent = probabilityView
        ? (analysis ? (mcts ? `${Math.round(maximum)} visits` : `${(maximum * 100).toFixed(1)}%`) : '—')
        : analysis ? signed(maximum) : '—';
}

function signed(value) {
    return (value >= 0 ? '+' : '') + value.toFixed(3);
}

// Initialize when DOM is ready
document.addEventListener('DOMContentLoaded', init);


function navigateMove(direction) {
    if (REPLAY_ID) {
        replayIndex += direction === 'back' ? -1 : 1;
        replayIndex = Math.max(0, Math.min(replayPath.length - 1, replayIndex));
        showReplayPosition();
    } else {
        socket.emit('navigate_move', {room: ROOM_CODE, direction, revision: latestGame.revision});
    }
}

function chooseReplayBranch(tip) {
    replayPath = [];
    for (let i = tip; i >= 0; i = replay.frames[i].parent) replayPath.unshift(i);
    replayIndex = 0;
    showReplayPosition();
}

function showReplayPosition() {
    const frame = replay.frames[replayPath[replayIndex]].state;
    updateBoardState({...frame, clocks_running: {X: false, O: false},
                      checkpoint: replay.checkpoint, search_mode: replay.mode});
}

async function loadReplay() {
    try {
        const response = await fetch(`/api/games/${REPLAY_ID}`);
        if (!response.ok) throw new Error('Could not load saved game');
        replay = await response.json();
        document.getElementById('replayControls').classList.remove('hidden');
        const branch = document.getElementById('replayBranch');
        const parents = new Set(replay.frames.map(frame => frame.parent));
        const tips = replay.frames.map((_, i) => i).filter(i => !parents.has(i) || i === replay.cursor);
        for (const [n, tip] of tips.entries()) {
            branch.add(new Option(`${tip === replay.cursor ? 'Current' : 'Branch ' + (n + 1)} · ${replay.frames[tip].state.moves_made} moves`, tip));
        }
        branch.value = replay.cursor;
        branch.addEventListener('change', () => chooseReplayBranch(Number(branch.value)));
        chooseReplayBranch(replay.cursor);
    } catch (error) { showError(error.message); }
}

function closeResult() {
    gameOverModal.classList.add('hidden');
    const back = document.getElementById('previousMove');
    if (!back.disabled && !back.classList.contains('hidden')) back.focus();
}
