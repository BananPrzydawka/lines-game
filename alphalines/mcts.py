"""Timed simultaneous-move PUCT, with a fresh transposition table per search."""
import math
from time import perf_counter

from .inference import encode_position

def board_hash(state):
    return state._native.hash()


def advance(state, key, x, o):
    child = state.snapshot()
    child.resolve_pair(x, o)
    return child, child._native.hash()


class Node:
    def __init__(self, state, key, policy):
        self.state, self.key = state, key
        self.children = {}
        self.total = 0
        self.actions, self.priors, self.initial, self.visits, self.sums = [], [], [], [], []
        if state.game_over:
            self.value = 0.0 if state.winner == 'Draw' else 1.0 if state.winner == 'X' else -1.0
            return
        estimates = []
        evaluations = policy.analyze_batch([encode_position(state, p) for p in ('X', 'O')])
        for player, (_, analysis) in zip(('X', 'O'), evaluations):
            actions = sorted(state.legal_moves(player))
            keys = [f'{r},{c}' for r, c in actions]
            priors = [analysis['policy'][k] for k in keys]
            values = [max(-1., min(1., analysis['values'][k])) for k in keys]
            self.actions.append(actions)
            self.priors.append(priors)
            self.initial.append(values)
            self.visits.append([0] * len(actions))
            self.sums.append([0.] * len(actions))
            estimates.append(sum(p * v for p, v in zip(priors, values)))
        # Both networks see the same public board from opposite perspectives.
        self.value = (estimates[0] - estimates[1]) / 2

    def q(self, player, action):
        n = self.visits[player][action]
        return self.sums[player][action] / n if n else self.initial[player][action]

    def select(self, player, c_puct):
        scale = c_puct * math.sqrt(1 + self.total)
        return max(range(len(self.actions[player])), key=lambda a:
                   self.q(player, a) + scale * self.priors[player][a] / (1 + self.visits[player][a]))


def search(state, policy, player='O', seconds=1.0, c_puct=1.5, *, max_simulations=None,
           progress=None, cancelled=None):
    """Independent PUCT choices for both players, joint transition, zero-sum backup.

    Nodes/sec counts newly expanded unique board states, including terminal states.
    The deadline is checked between simulations; one expansion may overrun it.
    Unvisited actions retain network Q estimates and have zero visits.
    """
    if player not in ('X', 'O') or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError('Search requires a player and a positive finite time budget')
    if not math.isfinite(c_puct) or c_puct <= 0:
        raise ValueError('c_puct must be positive and finite')
    if state.game_over:
        raise ValueError('Cannot search a finished game')
    started = perf_counter()
    root = Node(state.snapshot(), board_hash(state), policy)
    table = {root.key: [root]}
    nodes, simulations, hits = 1, 0, 0
    last_progress = started
    p = 0 if player == 'X' else 1

    def result():
        best = max(range(len(root.actions[p])),
                   key=lambda a: (root.visits[p][a], root.q(p, a), root.priors[p][a]))
        if not simulations:
            best = max(range(len(root.actions[p])), key=lambda a: root.priors[p][a])
        elapsed = perf_counter() - started
        keys = [f'{r},{c}' for r, c in root.actions[p]]
        return root.actions[p][best], {
            'kind': 'mcts', 'position_value': root.q(p, best),
            'policy': dict(zip(keys, root.visits[p])),
            'values': {k: root.q(p, a) for a, k in enumerate(keys)},
            'nodes': nodes, 'simulations': simulations, 'transposition_hits': hits,
            'elapsed_seconds': elapsed, 'nodes_per_second': nodes / elapsed,
        }

    while perf_counter() - started < seconds:
        if max_simulations is not None and simulations >= max_simulations:
            break
        if cancelled and cancelled():
            break
        node, path = root, []
        while not node.state.game_over:
            a, b = node.select(0, c_puct), node.select(1, c_puct)
            path.append((node, a, b))
            pair = (a, b)
            if pair in node.children:
                node = node.children[pair]
                continue
            child_state, key = advance(node.state, node.key, node.actions[0][a], node.actions[1][b])
            # Verify board equality on hash hits, including the opening restriction.
            child = next((n for n in table.get(key, ())
                          if n.state.board == child_state.board
                          and n.state.removed_squares == child_state.removed_squares
                          and (n.state.moves_made == 0) == (child_state.moves_made == 0)), None)
            fresh = child is None
            if fresh:
                child = Node(child_state, key, policy)
                table.setdefault(key, []).append(child)
                nodes += 1
            else:
                hits += 1
            node.children[pair] = child
            node = child
            if fresh:
                break
        value = node.value
        for parent, a, b in reversed(path):
            parent.total += 1
            for side, action, reward in ((0, a, value), (1, b, -value)):
                parent.visits[side][action] += 1
                parent.sums[side][action] += reward
        simulations += 1
        if progress and perf_counter() - last_progress >= .25:
            progress(result()[1])
            last_progress = perf_counter()
    return result()
