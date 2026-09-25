document.addEventListener('DOMContentLoaded', function() {
    const createRoomBtn = document.getElementById('createRoomBtn');
    const joinRoomBtn = document.getElementById('joinRoomBtn');
    const roomCodeInput = document.getElementById('roomCodeInput');
    const roomCreated = document.getElementById('roomCreated');
    const createdRoomCode = document.getElementById('createdRoomCode');
    const joinCreatedBtn = document.getElementById('joinCreatedBtn');
    const errorMessage = document.getElementById('errorMessage');
    const createLabel = createRoomBtn.textContent;

    // Create room
    createRoomBtn.addEventListener('click', async function() {
        try {
            createRoomBtn.disabled = true;
            createRoomBtn.textContent = 'Creating…';
            
            const response = await fetch('/create_room', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json'
                }
            });
            
            if (!response.ok) {
                throw new Error('Failed to create room');
            }
            
            const data = await response.json();
            createdRoomCode.textContent = data.room_code;
            roomCreated.classList.remove('hidden');
            
            createRoomBtn.disabled = false;
            createRoomBtn.textContent = createLabel;
            roomCreated.scrollIntoView({behavior: 'smooth', block: 'nearest'});
        } catch (error) {
            showError('Failed to create room. Please try again.');
            createRoomBtn.disabled = false;
            createRoomBtn.textContent = createLabel;
        }
    });

    // Join room
    joinRoomBtn.addEventListener('click', function() {
        const roomCode = roomCodeInput.value.trim().toUpperCase();
        
        if (roomCode.length !== 4) {
            showError('Please enter a valid 4-character room code');
            return;
        }
        
        window.location.href = `/join?room=${roomCode}`;
    });

    // Join the created room
    joinCreatedBtn.addEventListener('click', function() {
        const roomCode = createdRoomCode.textContent;
        window.location.href = `/join?room=${roomCode}`;
    });

    // Allow Enter key to submit room code
    roomCodeInput.addEventListener('keypress', function(e) {
        if (e.key === 'Enter') {
            joinRoomBtn.click();
        }
    });

    function showError(message) {
        errorMessage.textContent = message;
        errorMessage.classList.remove('hidden');
        
        setTimeout(() => {
            errorMessage.classList.add('hidden');
        }, 5000);
    }
});

document.addEventListener('DOMContentLoaded', async () => {
    const select = document.getElementById('checkpointSelect');
    const button = document.getElementById('playAlphaBtn');
    const info = document.getElementById('modelInfo');
    const mode = document.getElementById('searchMode');
    const seconds = document.getElementById('searchSeconds');
    mode.addEventListener('change', () => document.getElementById('searchTimeLabel').classList.toggle('hidden', mode.value !== 'mcts'));
    seconds.addEventListener('keydown', event => {
        if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
        event.preventDefault();
        const current = Number(seconds.value);
        const wholeSecond = event.key === 'ArrowUp' ? Math.floor(current) + 1 : Math.ceil(current) - 1;
        seconds.value = String(Math.min(300, Math.max(0.01, wholeSecond)));
    });
    try {
        const response = await fetch('/checkpoints');
        if (!response.ok) throw new Error('Could not list checkpoints');
        const data = await response.json();
        for (const name of data.checkpoints) select.add(new Option(name, name));
        select.selectedIndex = select.options.length - 1;
        select.disabled = button.disabled = !data.checkpoints.length;
        info.classList.toggle('hidden', Boolean(data.checkpoints.length));
        info.textContent = data.checkpoints.length ? '' : 'Add KLent KataGo .pt checkpoints to checkpoints/ and reload.';
    } catch (error) { info.textContent = error.message; }
    button.addEventListener('click', async () => {
        if (mode.value === 'mcts' && (!seconds.value || !seconds.reportValidity())) return;
        button.disabled = true;
        info.classList.remove('hidden');
        info.textContent = 'Loading model…';
        try {
            const response = await fetch('/create_room', {
                method: 'POST', headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({checkpoint: select.value, mode: mode.value, seconds: mode.value === 'mcts' ? Number(seconds.value) : 1})
            });
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || 'Could not create game');
            window.location.href = `/join?room=${encodeURIComponent(data.room_code)}`;
        } catch (error) { info.textContent = error.message; button.disabled = false; }
    });
});
