// Game state
let socket;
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
const moveStatusText = document.getElementById('moveStatusText');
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
    // Connect to socket
    socket = io();
    
    // Join the room
    socket.emit('join_game', { 
        room: ROOM_CODE,
        session_id: SESSION_ID
    });
    
    // Set up event listeners
    socket.on('player_assigned', handlePlayerAssigned);
    socket.on('game_start', handleGameStart);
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
    
    // Create the initial board
    createBoard();
}

// Create the game board
function createBoard(gameData = null) {
    gameBoard.innerHTML = '';
    
    // Determine playable squares (where row + col is even)
    for (let row = 0; row < BOARD_HEIGHT; row++) {
        for (let col = 0; col < BOARD_WIDTH; col++) {
            const cell = document.createElement('div');
            cell.className = 'cell';
            cell.dataset.row = row;
            cell.dataset.col = col;
            
            const isPlayable = (row + col) % 2 === 0;
            
            if (!isPlayable) {
                cell.classList.add('non-playable');
            } else {
                cell.classList.add('playable');
                cell.addEventListener('click', () => selectCell(row, col));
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
    // Clear all cell states
    const cells = document.querySelectorAll('.cell');
    cells.forEach(cell => {
        cell.classList.remove('x', 'o', 'removed', 'selected');
        cell.textContent = '';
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
    
    // Update scores
    scoreX.textContent = gameData.scores.X;
    scoreO.textContent = gameData.scores.O;
    
    // Update move count
    moveCount.textContent = gameData.moves_made;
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
            updateStatus('First move must be on your half (left side)');
            return;
        }
        if (myPlayer === 'O' && col < 8) {
            updateStatus('First move must be on your half (right side)');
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
    updateStatus('Move selected. Click "Submit Move" to lock in your choice.');
}

// Submit move
function submitMove() {
    if (!selectedCell || moveSubmitted) {
        return;
    }
    
    socket.emit('submit_move', {
        room: ROOM_CODE,
        session_id: SESSION_ID,
        row: selectedCell.row,
        col: selectedCell.col
    });
    
    moveSubmitted = true;
    submitMoveBtn.disabled = true;
    updateStatus('Move submitted! Waiting for opponent...');
}

// Socket event handlers
function handlePlayerAssigned(data) {
    myPlayer = data.player;
}

function handleGameStart(data) {
    gameStarted = true;
    submitMoveBtn.classList.remove('hidden');
    updateBoardState(data.game);
    startTimer();
}

function handleWaitingForPlayer(data) {
    updateBoardState(data.game);
}

function handleMoveSubmitted(data) {
    updateBoardState(data.game);
    if (data.player === myPlayer) {
        updateStatus('Move submitted! Waiting for opponent...');
    } else {
        updateStatus(`Player ${data.player} submitted their move. Waiting...`);
    }
}

function handleMovesExecuted(data) {
    moveSubmitted = false;
    selectedCell = null;
    submitMoveBtn.disabled = true;
    updateBoardState(data.game);
    updateStatus('Both moves revealed! Make your next move.');
}

function handleInvalidMove(data) {
    moveSubmitted = false;
    submitMoveBtn.disabled = false;
    updateStatus(`Invalid move: ${data.message}`);
}

function handleGameOver(data) {
    gameStarted = false;
    clearInterval(timerInterval);
    updateBoardState(data.game);
    
    gameOverTitle.textContent = 'Game Over!';
    gameOverMessage.textContent = data.message;
    gameOverModal.classList.remove('hidden');
}

function handlePlayerLeft(data) {
    gameStarted = false;
    clearInterval(timerInterval);
    updateStatus(data.message);
}

function handleError(data) {
    updateStatus(`Error: ${data.message}`);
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
    const now = Date.now() / 1000;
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

// Global update function for game state in JS
const originalUpdateBoardState = updateBoardState;
updateBoardState = function(gameData) {
    originalUpdateBoardState(gameData);
    
    // Update clock data
    clocks.X.timeLeft = gameData.time_left.X;
    clocks.X.running = gameData.clocks_running.X;
    clocks.O.timeLeft = gameData.time_left.O;
    clocks.O.running = gameData.clocks_running.O;
    
    lastSyncTimestamp = gameData.sync_time;
    
    // Immediate visual update
    updateTimers();
};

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

// Update status
function updateStatus(message) {
    moveStatusText.textContent = message;
}

// Initialize when DOM is ready
document.addEventListener('DOMContentLoaded', init);