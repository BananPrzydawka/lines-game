# Lines Game 🎯

A strategic two-player board game with simultaneous moves, played in a web browser.

## Features

- **Simultaneous Moves**: Both players make their move at the same time, creating strategic uncertainty
- **Collision Mechanic**: If both players choose the same square, it and its 4 diagonal neighbors are removed
- **Chess Clock**: Each player has 10 minutes total - run out of time and you lose!
- **Real-time Scoring**: Points are awarded based on diagonal lines that touch the board edge
- **Room System**: Easy-to-use room codes for playing with friends

## Game Rules

### Board Setup
- The board is 10 squares tall and 16 squares wide
- Players use only one diagonal set of squares (where row + col is even)
- Player X (blue) plays on the left half for the first move
- Player O (purple) plays on the right half for the first move

### Gameplay
1. Both players select a square and submit their move simultaneously
2. Moves are revealed only after both players have locked in their choice
3. If both players choose the same square, a **collision** occurs:
   - The chosen square and its 4 diagonal neighbors are removed from the game
   - Any marks on those squares are lost
4. The game continues until the board is full or 50 moves are made

### Scoring
Points are awarded based on maximum length diagonal lines:
- A line is a sequence of marks on the same diagonal (e.g., top-left to bottom-right)
- Lines must have at least 2 marks to score
- Each line's score equals its length (line of 2 = 2 points, line of 4 = 4 points)
- Lines that intersect are counted separately (e.g., two intersecting lines of length 2 = 4 points)
- A line is scored if it touches the edge OR is connected to another line that touches the edge
- Single marks (not part of any line) give 0 points
- Scores are recalculated after every move (collisions can break lines)

**Example**: If you have a line of 4 marks touching the edge, and another line of 2 marks intersecting it, you get 6 points total.

### Winning
- The player with the most points when the game ends wins
- If a player runs out of time, they lose
- If scores are equal, it's a draw

## Installation

### Prerequisites
- Python 3.14 or higher
- uv (Python package manager)

### Setup

1. Clone or download this project

2. Install dependencies using uv:
```bash
uv install
```

This will automatically install:
- Flask (web framework)
- Flask-SocketIO (real-time communication)
- eventlet (async support)

## Running the Game

Start the development server:

```bash
uv run python app.py
```

The game will be available at: `http://localhost:5000`

## How to Play

### For the Host:
1. Open the game in your browser
2. Click "Create New Room"
3. Share the 4-character room code with your friend
4. Click "Join Now" to enter the game

### For the Guest:
1. Open the game in your browser
2. Enter the room code your friend shared
3. Click "Join Room"

### In-Game:
1. Wait for both players to join
2. Click on a square to select your move
3. Click "Submit Move" to lock in your choice
4. Wait for your opponent to submit their move
5. Both moves are revealed simultaneously
6. Repeat until the game ends!

## Project Structure

```
lines-game/
├── app.py                 # Flask application with game logic
├── main.py               # Entry point
├── pyproject.toml        # Python dependencies
├── templates/
│   ├── index.html        # Landing page
│   └── game.html         # Game page
└── static/
    ├── css/
    │   └── style.css     # Stylesheets
    └── js/
        ├── index.js      # Landing page logic
        └── game.js       # Game logic
```

## Technical Details

### Backend
- **Flask**: Web framework for serving pages
- **Flask-SocketIO**: WebSocket support for real-time communication
- **eventlet**: Async server for handling concurrent connections

### Frontend
- **Vanilla JavaScript**: No framework dependencies
- **Socket.IO Client**: Real-time bidirectional communication
- **CSS3**: Modern styling with animations and responsive design

### Game Logic
- Board state stored in-memory per room
- BFS algorithm for scoring connected components
- Simultaneous move validation and collision detection
- Chess clock with client-side timer updates

## Development

### Adding New Features
- Game logic is in `app.py`
- Frontend logic is in `static/js/game.js`
- Styles are in `static/css/style.css`

### Testing
The game can be tested by opening two browser tabs and joining the same room.

## License

This project is open source and available for personal and educational use.