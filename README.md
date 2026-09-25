# Lines

A local Flask/Socket.IO website for simultaneous Lines, with human opponents or
AlphaLines policy inference. Python 3.12–3.13 and [uv](https://docs.astral.sh/uv/) are required. Rust/Cargo is required to build the native game engine.

## Run

CPU (also useful for testing):

```sh
uv sync --extra cpu
uv run --extra cpu python app.py
```

Intel Arc / Core Ultra integrated graphics:

```sh
uv sync --extra xpu
uv run --extra xpu python app.py
```

Open **http://localhost:5001**. Select a checkpoint and click **Play against
AlphaLines**, or create a room and share its code with another player. Two human
players need separate browser profiles/devices (private browsing works), because
a signed browser session identifies each player. Refreshing preserves your seat
and submitted move.

The XPU extra installs PyTorch from its Intel GPU wheel index. A working Intel
GPU driver/compute runtime is also required; see the
[PyTorch Intel GPU guide](https://docs.pytorch.org/docs/stable/notes/get_start_xpu.html).
The app selects XPU when `torch.xpu.is_available()`, otherwise CPU. Set `ALPHALINES_DEVICE=xpu` to require the GPU and fail
explicitly if unavailable, or `ALPHALINES_DEVICE=cpu` to force CPU. CPU thread
count defaults to 2 (`ALPHALINES_CPU_THREADS` overrides it).

## Checkpoints and inference

Place KLent `cycle-*.pt` files anywhere under `checkpoints/` and reload the menu.
The supplied nine checkpoints have been copied there, preserving their run
folder. Model weights are ignored by Git. `ALPHALINES_CHECKPOINT_DIR` overrides
the directory. Only version 1 KLent **KataGo** snapshots are supported; score-only
training checkpoints are not compatible. The architecture comes from each
checkpoint's `model_config`, with the supplied configuration as a fallback.

The network runs locally in PyTorch eager mode, batch size 1 for policy play and 2 for MCTS leaves, float32, evaluation
and inference mode. Policy mode selects deterministic argmax over **legal policy logits**.
MCTS mode uses timed simultaneous PUCT: each player independently selects an action
with Q + c_puct × prior × sqrt(1 + parent visits) / (1 + action visits), then the pair
is resolved. c_puct defaults to 1.5. Each leaf evaluates both perspectives together
(batch size 2), combines their policy-weighted Q estimates into a zero-sum value,
and backs up that value with opposite signs. Terminal leaves use the actual outcome.
The final move has the most root visits (ties use Q, then prior). Unvisited actions
use their network Q estimates. The UI accepts 0.01–300 seconds per move; the game
clock still applies. Deadlines are checked between simulations, so an in-flight
expansion can slightly exceed the requested time.

Each search creates a fresh transposition table with incremental 64-bit Zobrist
hashes, including the first-move restriction, and verifies board equality on hits.
There is no reuse between moves. The board overlays show network
probabilities/values in policy mode, and raw root visits/backed-up Q in MCTS mode.
Unvisited MCTS values are labelled network estimates in the tooltip. Heatmap colors
stretch across the values in the current position; hover shows the actual estimate.
Selection is pink.
 Inputs match KLent's encoder:
unplayable, empty, removed, own marks, opponent marks; raw scores are ordered own
then opponent and normalized by 80 inside the model. Neither input includes
pending moves. Human is X, AlphaLines is O.

Model loading validates the weights and warms up inference before creating a
room. Each game retains its chosen model; the most recently loaded model is
cached for reuse. Inference runs in a background thread so other games and clocks
can continue. A failed inference ends the room with an error rather than leaving
the player waiting indefinitely.

Everything required at runtime is outside `alpha-lines/`; that original folder
can be deleted after preserving anything else you want from the training project.

## Rules

- 10 × 16 board; only squares with even row + column are playable.
- X opens on the left half; O opens on the right half.
- Both players lock in a move independently, revealed together.
- A collision removes that square and its four diagonal neighbours, including marks.
- Maximal diagonal runs of length at least two score their length if their
  connected component of same-player marks reaches a board edge. Intersecting
  runs score separately.
- Play ends when no empty playable squares remain; highest score wins, ties draw.
- Each player has 15 minutes total. Their clock pauses while their move is locked.

## Code and tests

- `native/`: original AlphaLines Rust rules, incremental scoring and Zobrist hashing, with a small C ABI.
- `alphalines/engine.py`: native board ownership, cloning and Python bindings.
- `game.py`: native-engine integration, simultaneous submission, monotonic clocks and room metadata.
- `app.py`: signed sessions, rooms, socket events, background inference.
- `alphalines/`: standalone network, checkpoint loading and input encoding adapted
  from the supplied AlphaLines `python/models` and `rust/src/klent.rs`.
- `templates/`, `static/css/`, `static/js/`: browser interface.
- `tests/`: rules, timing, input encoding, real checkpoint inference and socket integration.

```sh
uv run --extra cpu python -m unittest discover -s tests -v
```

Live rooms live in memory and disappear on server restart; saved replays persist on disk. Run one server process.
The default server binds only to localhost. For LAN play, change the bind address
in `app.py`; this development server is not a production deployment. Set
`LINES_SECRET_KEY` to a persistent random secret if you want session signatures
to survive restarts (room contents still do not).

## Compare MCTS against policy argmax

Run 100 games sequentially, with one second per MCTS move and alternating sides:

```sh
uv run --extra xpu python scripts/compare_agents.py
```

Use `--extra cpu` for CPU. Both agents use the same checkpoint (latest by default);
`--checkpoint klent/<run>/cycle-000009.pt` selects another. Each move prints immediately, including both moves (zero-based row, column), scores,
node/simulation counts, nodes/sec, search duration, and MCTS value. Each game
outcome prints immediately with running W/D/L. The final report
states the measured win rate and whether it reaches 90% outright wins; greater
strength is an experimental result, not guaranteed by adding search.

Default starts use the empty board, so deterministic agents can repeat trajectories.
For more varied comparisons use `--opening-pairs 1 --seed 42`: each pair of
side-swapped games shares the same random opening. These are optional opening
moves, not changes to either agent's move selection. `--games`, `--seconds`,
and `--c-puct` are also configurable. No 100-game benchmark has been run as
part of implementing this feature.

## Profile search time

Run `uv run --extra xpu python scripts/profile_search.py` to measure searches at
the opening and after 10 and 20 move pairs. Defaults: latest checkpoint, 100
simulations per search, two measured repeats per position. The script prints
uninstrumented throughput and exclusive timings for forward, encoding, output
processing/transfers, selection, rules, board copies, hashing and bookkeeping.
Loading, warmup, position generation, and browser/socket overhead are excluded.
Both player perspectives are evaluated in one batch per expanded node. XPU forward timing synchronizes
the device, which can affect throughput; compare the uninstrumented baseline.
Use `--checkpoint`, `--simulations`, and `--repeats` to customize the run.
`--json report.json` saves timings; `--cprofile search.prof` adds a separate
function-level profile.

The Rust library builds automatically on first use or after source changes, using
`cargo build --release --offline --manifest-path native/Cargo.toml`. It has no
external crate dependencies and does not require `alpha-lines/`. Legality, pair
resolution, collisions, incremental scoring, cloning and hashing use Rust in both
live games and MCTS. Search orchestration and model inference remain in Python.

On Fedora, Intel GPU compute requires `sudo dnf install intel-level-zero oneapi-level-zero`
in addition to the working kernel graphics driver. Restart the server after
installation; startup prints the chosen device. Use `ALPHALINES_DEVICE=xpu` to
require GPU execution instead of allowing a CPU fallback.

## Saved games and takebacks

Every newly created game is saved in `data/games.sqlite3`, including unfinished
human and AlphaLines games. `LINES_ARCHIVE` overrides this path. Each resolved
move pair and game result is committed atomically. The menu's **Saved games**
page lists all archives and opens a replay with back/forward controls, clocks,
scores, latest-move highlights and saved analysis. Replays remain available after
restarting the server; live rooms are not resumed automatically.

In AlphaLines games, arrows beside the move counter undo/redo a complete
simultaneous move pair and restore its clocks. Taking back cancels the old search
and clears pending moves. Playing a different continuation preserves the previous
branch in the saved replay's continuation selector. Pending move coordinates and
player session identities are never archived.

**Submit Move** stops MCTS after the current model evaluation and locks in the
human move. Search uses its best result so far (network
policy if no simulation finished). Stale searches cannot submit into a restored
position. The requested clock-gap option is not enabled.

The final result dialog shows scores and can be dismissed with its X, **View
board**, Escape, or clicking outside, leaving the final position accessible.
