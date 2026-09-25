"""Owned native AlphaLines boards. Cargo builds the dependency-free library on demand."""
import ctypes as C
from pathlib import Path
import subprocess
import sys
from threading import Lock

_ROOT = Path(__file__).resolve().parents[1] / 'native'
_LIBRARY = None
_LOCK = Lock()
SQUARES = tuple((r, c) for r in range(10) for c in range(16) if (r+c) % 2 == 0)
INDEX = {sq: i for i, sq in enumerate(SQUARES)}
Cells = C.c_uint8 * 80
Scores = C.c_int32 * 2
Words = C.c_uint64 * 2


def library():
    global _LIBRARY
    with _LOCK:
        if _LIBRARY is not None:
            return _LIBRARY
        name = 'lines_native.dll' if sys.platform == 'win32' else (
            'liblines_native.dylib' if sys.platform == 'darwin' else 'liblines_native.so')
        path = _ROOT / 'target' / 'release' / name
        sources = [_ROOT / 'Cargo.toml', *_ROOT.glob('src/*.rs')]
        if not path.exists() or any(p.stat().st_mtime_ns > path.stat().st_mtime_ns for p in sources):
            try:
                subprocess.run(['cargo', 'build', '--release', '--offline',
                                '--manifest-path', str(_ROOT / 'Cargo.toml')], check=True)
            except (OSError, subprocess.CalledProcessError) as error:
                raise RuntimeError('Build the Rust engine with cargo build --release --offline --manifest-path native/Cargo.toml') from error
        lib = C.CDLL(str(path))
        signatures = {
            'lines_new': ([], C.c_void_p),
            'lines_import': ([C.POINTER(C.c_uint8), C.c_uint32], C.c_void_p),
            'lines_clone': ([C.c_void_p], C.c_void_p),
            'lines_free': ([C.c_void_p], None),
            'lines_export': ([C.c_void_p, C.POINTER(C.c_uint8), C.POINTER(C.c_int32), C.POINTER(C.c_uint32)], C.c_bool),
            'lines_legal': ([C.c_void_p, C.c_size_t, C.POINTER(C.c_uint64)], None),
            'lines_hash': ([C.c_void_p], C.c_uint64),
            'lines_step': ([C.c_void_p, C.c_size_t, C.c_size_t], C.c_bool),
        }
        for name, (args, result) in signatures.items():
            getattr(lib, name).argtypes = args
            getattr(lib, name).restype = result
        _LIBRARY = lib
        return lib


class Board:
    def __init__(self, handle=None):
        self.lib = library()
        self.handle = self.lib.lines_new() if handle is None else handle
        if not self.handle:
            raise ValueError('Invalid native board')

    def __del__(self):
        if getattr(self, 'handle', None):
            self.lib.lines_free(self.handle)
            self.handle = None

    @classmethod
    def from_position(cls, board, removed, moves):
        if type(moves) is not int or not 0 <= moves <= 2**32-1:
            raise ValueError('Invalid move count')
        if set(board) & set(removed) or any(sq not in INDEX for sq in set(board) | set(removed)):
            raise ValueError('Invalid board squares')
        if any(p not in ('X', 'O') for p in board.values()):
            raise ValueError('Invalid player mark')
        cells = Cells(*(3 if sq in removed else 1 if board.get(sq) == 'X' else
                        2 if board.get(sq) == 'O' else 0 for sq in SQUARES))
        return cls(library().lines_import(cells, moves))

    def clone(self):
        return Board(self.lib.lines_clone(self.handle))

    def export(self):
        cells, scores, moves = Cells(), Scores(), C.c_uint32()
        finished = self.lib.lines_export(self.handle, cells, scores, C.byref(moves))
        board = {sq: 'X' if v == 1 else 'O' for sq, v in zip(SQUARES, cells) if v in (1, 2)}
        removed = {sq for sq, v in zip(SQUARES, cells) if v == 3}
        return board, removed, {'X': scores[0], 'O': scores[1]}, moves.value, finished

    def legal_moves(self, player):
        if player not in ('X', 'O'):
            raise ValueError('Invalid player')
        words = Words()
        self.lib.lines_legal(self.handle, player == 'O', words)
        result = set()
        for offset, word in enumerate(words):
            while word:
                bit = word & -word
                result.add(SQUARES[offset * 64 + bit.bit_length() - 1])
                word ^= bit
        return result

    def step(self, x, o):
        if x not in INDEX or o not in INDEX or not self.lib.lines_step(self.handle, INDEX[x], INDEX[o]):
            raise ValueError('Illegal move pair')

    def hash(self):
        return self.lib.lines_hash(self.handle)
