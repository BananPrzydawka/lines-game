document.addEventListener('DOMContentLoaded', function() {
    const createRoomBtn = document.getElementById('createRoomBtn');
    const joinRoomBtn = document.getElementById('joinRoomBtn');
    const roomCodeInput = document.getElementById('roomCodeInput');
    const roomCreated = document.getElementById('roomCreated');
    const createdRoomCode = document.getElementById('createdRoomCode');
    const joinCreatedBtn = document.getElementById('joinCreatedBtn');
    const errorMessage = document.getElementById('errorMessage');

    // Create room
    createRoomBtn.addEventListener('click', async function() {
        try {
            createRoomBtn.disabled = true;
            createRoomBtn.textContent = 'Creating...';
            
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
            createRoomBtn.textContent = 'Create New Room';
        } catch (error) {
            showError('Failed to create room. Please try again.');
            createRoomBtn.disabled = false;
            createRoomBtn.textContent = 'Create New Room';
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