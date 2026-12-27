"""Plays 2048. The picture only has to show where tiles are and which colour they have: what they say follows from the moves.

The next move is the one that leaves the best board on average, looking a few moves ahead. All in this program, without Claude."""

from __future__ import annotations

import time
from functools import lru_cache

import numpy as np

MOVES = ("left", "up", "right", "down")
THINK_SECONDS = 0.07  # for one move, while the last one still slides
NEAR = 9  # colours that differ less are the same. A 2 and a 4 are often only 23 apart
UNLIKELY = 0.0005  # what happens less often than that isn't looked at


@lru_cache(None)
def slide(row: tuple) -> tuple:
    """A row after a move to the left. Tiles are 1 for 2, 2 for 4, 3 for 8, and 0 for nothing."""
    out, last = [], 0
    for tile in row:
        if tile and tile == last:
            out[-1], last = tile + 1, 0
        elif tile:
            out.append(tile)
            last = tile
    return (*out, *[0] * (4 - len(out)))


@lru_cache(None)
def worth(row: tuple) -> float:
    """How good a row or a column is: room, neighbours that can join, and large ones in order at one end."""
    joins = sum(a == b and a > 0 for a, b in zip(row, row[1:]))
    down = sum(max(0, b ** 4 - a ** 4) for a, b in zip(row, row[1:]))
    up = sum(max(0, a ** 4 - b ** 4) for a, b in zip(row, row[1:]))
    return 270.0 * row.count(0) + 700.0 * joins - 47.0 * min(down, up) / 4 - 11.0 * sum(t ** 3.5 for t in row) + 200000.0 / 8


def turned(board: tuple) -> tuple:
    return tuple(zip(*board))


def moved(board: tuple, move: str) -> tuple:
    if move == "left":
        return tuple(map(slide, board))
    if move == "right":
        return tuple(slide(row[::-1])[::-1] for row in board)
    return turned(moved(turned(board), "left" if move == "up" else "right"))


def value(board: tuple) -> float:
    return sum(map(worth, board)) + sum(map(worth, turned(board)))


class Thinker:
    def __init__(self, seconds: float = THINK_SECONDS):
        self.seconds = seconds

    def best(self, board: tuple) -> str | None:
        """The best move, or None if there is none."""
        can = [(m, after) for m in MOVES if (after := moved(board, m)) != board]
        if len(can) < 2:
            return can[0][0] if can else None
        self.end, choice = time.perf_counter() + self.seconds, can[0][0]
        for deep in range(1, 9):
            self.seen: dict = {}
            try:
                scores = [(self._after(after, deep, 1.0), m) for m, after in can]
            except TimeoutError:
                break
            choice = max(scores, key=lambda s: s[0])[1]
        return choice

    def _after(self, board: tuple, deep: int, chance: float) -> float:
        """A new tile comes somewhere: a 2 nine times in ten, or a 4."""
        if deep == 0 or chance < UNLIKELY:
            return value(board)
        if (board, deep) in self.seen:
            return self.seen[board, deep]
        if time.perf_counter() > self.end:
            raise TimeoutError
        free = [(r, c) for r in range(4) for c in range(4) if not board[r][c]]
        total = 0.0
        for r, c in free:
            for tile, often in ((1, 0.9), (2, 0.1)):
                row = board[r]
                new = (*board[:r], (*row[:c], tile, *row[c + 1:]), *board[r + 1:])
                total += often * self._move(new, deep - 1, chance * often / len(free))
        self.seen[board, deep] = total = total / len(free)
        return total

    def _move(self, board: tuple, deep: int, chance: float) -> float:
        return max((self._after(after, deep, chance) for m in MOVES if (after := moved(board, m)) != board), default=-100000.0)


def largest(board: tuple) -> int:
    return 2 ** max(max(row) for row in board)


def board_from(text: str) -> tuple:
    """ "2 0 0 4 / 0 0 2 0 / …", as Claude reads it from the picture."""
    numbers = [int(n) for n in "".join(c if c.isdigit() else " " for c in text).split()]
    if len(numbers) != 16 or any(n and (n < 2 or n & (n - 1)) for n in numbers):
        raise ValueError("give all 16 places of the board, row by row, with 0 for an empty one: “0 2 0 0 / 0 0 0 0 / 0 0 4 0 / 0 0 0 0”")
    tiles = [n.bit_length() - 1 if n else 0 for n in numbers]
    return tuple(tuple(tiles[r * 4:r * 4 + 4]) for r in range(4))


class Eyes:
    """Tells the tiles by their colours. It gets to know them while it plays."""

    def __init__(self, board: tuple, picture: np.ndarray):
        self.colours: dict[int, np.ndarray] = {}
        self.learn(board, self.places(picture))

    @staticmethod
    def places(picture: np.ndarray) -> np.ndarray:
        """The colour of each place: what is most usual in it, so a number in the middle doesn't matter."""
        high, wide = picture.shape[0] / 4, picture.shape[1] / 4
        out = np.zeros((4, 4, 3))
        for r in range(4):
            for c in range(4):
                part = picture[round((r + 0.2) * high):round((r + 0.8) * high), round((c + 0.2) * wide):round((c + 0.8) * wide)]
                edge = np.concatenate([part[:max(2, len(part) // 8)].reshape(-1, 3), part[-max(2, len(part) // 8):].reshape(-1, 3)])
                out[r, c] = np.median(edge, 0)
        return out

    def learn(self, board: tuple, seen: np.ndarray) -> None:
        for r in range(4):
            for c in range(4):
                self.colours.setdefault(board[r][c], seen[r, c])

    def after(self, slid: tuple, seen: np.ndarray) -> tuple | None:
        """The board with the one new tile, or None if it isn't what it should be."""
        new = None
        nothing = self.colours[0]
        for r in range(4):
            for c in range(4):
                empty, tile = np.abs(seen[r, c] - nothing).sum() <= NEAR, slid[r][c]
                if tile and (empty or tile in self.colours and np.abs(seen[r, c] - self.colours[tile]).sum() > NEAR):
                    return None
                if not tile and not empty:
                    if new:
                        return None
                    new = r, c, self._small(seen[r, c])
        if not new or not new[2]:
            return None
        r, c, tile = new
        return (*slid[:r], (*slid[r][:c], tile, *slid[r][c + 1:]), *slid[r + 1:])

    def _small(self, colour: np.ndarray) -> int:
        """Is a new tile a 2 or a 4?"""
        far = {tile: np.abs(colour - self.colours[tile]).sum() for tile in (1, 2) if tile in self.colours}
        if not far:
            return 0
        tile = min(far, key=far.get)
        return tile if far[tile] <= NEAR else 3 - tile if len(far) == 1 and far[tile] < 90 else 0
