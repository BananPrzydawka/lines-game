//! Minimal C ABI around the original AlphaLines rules and incremental scorer.
pub mod config {
    pub const GAME_HEIGHT: usize = 10;
    pub const GAME_WIDTH: usize = 16;
}
pub mod game;
pub mod zobrist;
pub use game::Game;
use game::{Scratch, SQUARES};

pub struct Engine {
    game: Game,
    scratch: Scratch,
    hash: u64,
}

fn boxed(game: Game) -> *mut Engine {
    let hash = zobrist::hash(&game.cells);
    Box::into_raw(Box::new(Engine { game, scratch: Scratch::new(), hash }))
}

#[no_mangle]
pub extern "C" fn lines_new() -> *mut Engine { boxed(Game::new()) }

#[no_mangle]
pub unsafe extern "C" fn lines_import(cells: *const u8, moves: u32) -> *mut Engine {
    let mut board = [0; SQUARES];
    board.copy_from_slice(std::slice::from_raw_parts(cells, SQUARES));
    if board.iter().any(|&v| v > 3) { return std::ptr::null_mut(); }
    let mut game = Game::from_cells(board, &mut Scratch::new());
    game.move_count = moves;
    boxed(game)
}

#[no_mangle]
pub unsafe extern "C" fn lines_clone(engine: *const Engine) -> *mut Engine {
    Box::into_raw(Box::new(Engine {
        game: (*engine).game.clone(), scratch: Scratch::new(), hash: (*engine).hash,
    }))
}

#[no_mangle]
pub unsafe extern "C" fn lines_free(engine: *mut Engine) {
    if !engine.is_null() { drop(Box::from_raw(engine)); }
}

#[no_mangle]
pub unsafe extern "C" fn lines_export(engine: *const Engine, cells: *mut u8,
                                      scores: *mut i32, moves: *mut u32) -> bool {
    let game = &(*engine).game;
    std::ptr::copy_nonoverlapping(game.cells.as_ptr(), cells, SQUARES);
    std::ptr::copy_nonoverlapping(game.scores.as_ptr(), scores, 2);
    *moves = game.move_count;
    game.finished
}

#[no_mangle]
pub unsafe extern "C" fn lines_legal(engine: *const Engine, player: usize, words: *mut u64) {
    let legal = (*engine).game.legal_moves(player);
    std::ptr::copy_nonoverlapping(legal.as_ptr(), words, 2);
}

#[no_mangle]
pub unsafe extern "C" fn lines_hash(engine: *const Engine) -> u64 {
    // Opening legality is part of the state, even for imported empty boards.
    (*engine).hash ^ if (*engine).game.move_count == 0 { 0x8c3c010cb4754c91 } else { 0 }
}

#[no_mangle]
pub unsafe extern "C" fn lines_step(engine: *mut Engine, x: usize, o: usize) -> bool {
    let e = &mut *engine;
    if x >= SQUARES || o >= SQUARES || e.game.finished { return false; }
    let lx = e.game.legal_moves(0);
    let lo = e.game.legal_moves(1);
    if lx[x >> 6] & (1 << (x & 63)) == 0 || lo[o >> 6] & (1 << (o & 63)) == 0 { return false; }
    e.hash = zobrist::step(e.hash, &e.game.cells, x, o);
    e.game.action_step(x, o, &mut e.scratch);
    true
}
