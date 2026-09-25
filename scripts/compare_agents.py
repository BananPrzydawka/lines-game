"""Sequential, side-balanced MCTS versus legal-policy-argmax comparison."""
import argparse
import math
from pathlib import Path
import random
import sys
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from alphalines.inference import Checkpoints, encode_position
from alphalines.mcts import search
from game import GameState


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--checkpoint', help='Path relative to checkpoints/; default: latest')
    parser.add_argument('--games', type=int, default=100)
    parser.add_argument('--seconds', type=float, default=1.0)
    parser.add_argument('--c-puct', type=float, default=1.5)
    parser.add_argument('--opening-pairs', type=int, default=0,
                        help='Optional random opening pairs; same opening for each side-swapped game pair')
    parser.add_argument('--seed', type=int, default=42)
    args = parser.parse_args()
    if args.games < 2 or args.games % 2:
        parser.error('--games must be positive and even for balanced sides')
    if not math.isfinite(args.seconds) or args.seconds <= 0:
        parser.error('--seconds must be positive and finite')
    if not math.isfinite(args.c_puct) or args.c_puct <= 0:
        parser.error('--c-puct must be positive and finite')
    if not 0 <= args.opening_pairs <= 10:
        parser.error('--opening-pairs must be between 0 and 10')
    registry = Checkpoints(Path(__file__).resolve().parents[1] / 'checkpoints')
    names = list(registry.files())
    if not names:
        parser.error('No checkpoints found')
    name = args.checkpoint or names[-1]
    policy = registry.load(name)
    wins = losses = draws = nodes = 0
    search_time = 0.
    started = perf_counter()
    rng = random.Random(args.seed)
    print(f'{name} | {registry.device_description} | {args.games} games | {args.seconds}s/move | c_puct={args.c_puct}', flush=True)
    print('Fresh search every move. Both agents see the same public board; no pending moves.', flush=True)
    if not args.opening_pairs:
        print('Empty-board starts: deterministic agents may repeat games; these are not independent statistical trials.', flush=True)
    for number in range(args.games):
        if number % 2 == 0:
            opening = GameState('BENCH')
            for _ in range(args.opening_pairs):
                opening.resolve_pair(rng.choice(sorted(opening.legal_moves('X'))),
                                     rng.choice(sorted(opening.legal_moves('O'))))
        game = opening.snapshot()
        mcts_player = 'X' if number % 2 == 0 else 'O'
        opponent = 'O' if mcts_player == 'X' else 'X'
        game_started = perf_counter()
        print(f'Game {number+1}/{args.games} starting | MCTS={mcts_player} | policy={opponent}', flush=True)
        while not game.game_over:
            # Compute both choices before resolving either; clocks are irrelevant here.
            plain_move = policy.choose(encode_position(game, opponent))
            move, stats = search(game, policy, mcts_player, args.seconds, args.c_puct)
            nodes += stats['nodes']
            search_time += stats['elapsed_seconds']
            choices = {mcts_player: move, opponent: plain_move}
            game.resolve_pair(choices['X'], choices['O'])
            print(f'  Move {game.moves_made}: MCTS({mcts_player}) {move}, policy({opponent}) {plain_move} | '
                  f'X {game.scores["X"]} : O {game.scores["O"]} | '
                  f'{stats["nodes"]} nodes, {stats["simulations"]} simulations | '
                  f'{stats["nodes_per_second"]:.0f} nodes/s | {stats["elapsed_seconds"]:.2f}s | '
                  f'value {stats["position_value"]:+.3f}', flush=True)
        if game.winner == 'Draw':
            draws += 1
            outcome = 'DRAW'
        elif game.winner == mcts_player:
            wins += 1
            outcome = 'WIN'
        else:
            losses += 1
            outcome = 'LOSS'
        print(f'Game {number+1}/{args.games}: MCTS({mcts_player}) {outcome} | '
              f'X {game.scores["X"]} : O {game.scores["O"]} | {game.moves_made} pairs | '
              f'{perf_counter()-game_started:.1f}s | W/D/L {wins}/{draws}/{losses} | '
              f'{nodes/search_time:.0f} nodes/s', flush=True)
    rate = wins / args.games
    print(f'Final: {wins} wins, {draws} draws, {losses} losses; win rate {rate:.1%}; '
          f'score rate {(wins + .5*draws)/args.games:.1%}; {perf_counter()-started:.1f}s', flush=True)
    print(f'At least 90% outright wins: {"YES" if rate >= .9 else "NO"}.', flush=True)


if __name__ == '__main__':
    main()
