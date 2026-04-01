// Game state
let socket;
let myPlayer = null;
let selectedCell = null;
let gameStarted = false;
let moveSubmitted = false;
let timerInterval = null;
let myTimeLeft = 600;
let opponentTimeLeft = 600;

// Board dimensions
const BOARD_HEIGHT = 10;
const BOARD_WIDTH = 16;

// DOM elements
const gameBoard = document.getElementById('gameBoard');
const statusText = document.getElementById('statusText');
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
    socket.emit('join_game', { room: ROOM_CODE });
    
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
    scoreX.textContent = gameData.scores.X / 2;
    scoreO.textContent = gameData.scores.O / 2;
    
    // Update move count
    moveCount.textContent = gameData.moves_made;
    
    // Update timers
    updateTimers(gameData.time_left);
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
    statusText.textContent = `You are Player ${myPlayer}. Waiting for opponent...`;
}

function handleGameStart(data) {
    gameStarted = true;
    statusText.textContent = 'Game started! Select your move.';
    submitMoveBtn.classList.remove('hidden');
    updateBoardState(data.game);
    startTimer();
}

function handleWaitingForPlayer(data) {
    statusText.textContent = 'Waiting for another player to join...';
    updateBoardState(data.game);
}

function handleMoveSubmitted(data) {
    const opponent = data.player === 'X' ? 'O' : 'X';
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
    
    // Sync timers with server values
    myTimeLeft = data.game.time_left[myPlayer];
    opponentTimeLeft = data.game.time_left[myPlayer === 'X' ? 'O' : 'X'];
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
    statusText.textContent = data.message;
    updateStatus(data.message);
}

function handleError(data) {
    statusText.textContent = `Error: ${data.message}`;
}

function handleTimerUpdate(data) {
    updateTimers(data.time_left);
}

// Update timers
function updateTimers(timeLeft) {
    myTimeLeft = timeLeft[myPlayer];
    opponentTimeLeft = timeLeft[myPlayer === 'X' ? 'O' : 'X'];
    
    timerX.textContent = formatTime(timeLeft.X);
    timerO.textContent = formatTime(timeLeft.O);
    
    // Add warning classes
    timerX.className = 'timer';
    timerO.className = 'timer';
    
    if (timeLeft.X <= 60) {
        timerX.classList.add('warning');
    }
    if (timeLeft.X <= 30) {
        timerX.classList.add('danger');
    }
    if (timeLeft.O <= 60) {
        timerO.classList.add('warning');
    }
    if (timeLeft.O <= 30) {
        timerO.classList.add('danger');
    }
    
    // Update turn indicators
    turnX.classList.remove('active');
    turnO.classList.remove('active');
    
    if (gameStarted && !moveSubmitted) {
        if (myPlayer === 'X') {
            turnX.classList.add('active');
        } else {
            turnO.classList.add('active');
        }
    }
}

// Start timer
function startTimer() {
    timerInterval = setInterval(() => {
        if (!gameStarted) {
            return;
        }
        
        // Only update my timer if I haven't submitted my move yet
        if (!moveSubmitted) {
            myTimeLeft -= 0.1;
            if (myTimeLeft <= 0) {
                myTimeLeft = 0;
                gameStarted = false;
                clearInterval(timerInterval);
            }
        }
        
        const timeLeft = {
            X: myPlayer === 'X' ? myTimeLeft : opponentTimeLeft,
            O: myPlayer === 'O' ? myTimeLeft : opponentTimeLeft
        };
        
        updateTimers(timeLeft);
    }, 100);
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