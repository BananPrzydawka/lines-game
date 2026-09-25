(async () => {
    const status = document.getElementById('savedStatus');
    try {
        const response = await fetch('/api/games');
        if (!response.ok) throw new Error('Could not load saved games');
        const {games} = await response.json();
        status.textContent = games.length ? `${games.length} saved games` : 'No games saved yet.';
        for (const game of games) {
            const link = document.createElement('a');
            link.className = 'card saved-game';
            link.href = `/games/${game.id}`;
            const title = document.createElement('strong');
            title.textContent = `${game.checkpoint ? 'Human vs AlphaLines' : 'Human vs human'} · ${new Date(game.created).toLocaleString()}`;
            const details = document.createElement('p');
            details.textContent = `${game.moves} moves · X ${game.scores.X} : O ${game.scores.O} · ${game.game_over ? (game.winner === 'Draw' ? 'Draw' : game.winner ? game.winner + ' wins' : 'Ended') : 'Unfinished'}`;
            link.append(title, details);
            if (game.checkpoint) {
                const model = document.createElement('p');
                model.textContent = `${game.mode === 'mcts' ? 'MCTS' : 'Policy'} · ${game.checkpoint}`;
                link.append(model);
            }
            document.getElementById('savedGames').append(link);
        }
    } catch (error) { status.textContent = error.message; }
})();
