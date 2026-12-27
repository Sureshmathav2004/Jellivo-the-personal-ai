"""The best move on a board. Claude reads the board from the picture, and this part thinks, because it never overlooks anything and uses nothing of your limit."""

from __future__ import annotations

import re
import time
from functools import cache
from itertools import product
from math import comb

EMPTY = ".-_·*?"
TIC, FOUR, MINES, SUDOKU = GAMES = "tic-tac-toe", "connect four", "minesweeper", "sudoku"
SIZE = {TIC: (3, 3), FOUR: (6, 7), SUDOKU: (9, 9)}
THINK_SECONDS = 1.5
WON = 1000
NOT_YOURS = "it isn't your turn: you have {} and the other one has {}. Look again in a moment"
USUAL = 0.18  # of the squares are mines, if nobody says how many there are

Board = list[list[str]]
Move = tuple[int, int, str]  # row and column from 0, and what goes there


def read(game: str, text: str) -> Board:
    """Rows on lines of their own, or divided by /. The squares may have spaces between them."""
    rows = [line.split() if " " in line.strip() else list(line.strip()) for line in re.split(r"[/\n]+", text) if line.strip(" |")]
    rows = [[c.upper() for c in row if c != "|"] for row in rows]
    if not rows or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError(f"the rows have to be equally long, and they have {', '.join(str(len(r)) for r in rows)} squares. Read the board again")
    if game in SIZE and (len(rows), len(rows[0])) != SIZE[game]:
        raise ValueError("this board needs {} rows of {} squares. Read it again, with . for an empty square".format(*SIZE[game]))
    return rows


# ---- tic-tac-toe -------------------------------------------------------------------
LINES = [(0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6)]


def _winner(squares: str) -> str:
    return next((squares[a] for a, b, c in LINES if squares[a] != "." and squares[a] == squares[b] == squares[c]), "")


@cache
def _value(squares: str, turn: str, waits: str) -> int:
    """For the one whose turn it is. A win that comes sooner is worth more."""
    return -WON if _winner(squares) else _best(squares, turn, waits)[0] if "." in squares else 0


def _best(squares: str, turn: str, waits: str) -> tuple[int, int]:
    options = [(-_value(squares[:n] + turn + squares[n + 1:], waits, turn), n) for n in (4, 0, 2, 6, 8, 1, 3, 5, 7) if squares[n] == "."]
    value, n = max(options, key=lambda o: o[0])
    return value - (value > 0) + (value < 0), n


def _sides(board: Board, me: str) -> tuple[str, str]:
    seen = {c for row in board for c in row if c not in EMPTY}
    if not me or len(seen | {me}) > 2:
        raise ValueError(f"say which one you are, with the letter the board uses. It has {', '.join(sorted(seen)) or 'none yet'}, and it may have only two different ones")
    return me, next(iter(seen - {me}), "O" if me != "O" else "X")


def tic(board: Board, me: str) -> tuple[list[Move], str]:
    me, other = _sides(board, me)
    squares = "".join("." if c in EMPTY else c for row in board for c in row)
    if who := _winner(squares):
        return [], "you have won" if who == me else "the other one has won"
    if "." not in squares:
        return [], "the board is full: a draw"
    if squares.count(me) > squares.count(other):
        return [], NOT_YOURS.format(squares.count(me), squares.count(other))
    value, n = _best(squares, me, other)
    return [(*divmod(n, 3), me)], "you win from here" if value > 0 else "it goes at least to a draw" if value == 0 else "the other one can still win"


# ---- connect four --------------------------------------------------------------------
FOURS = [[(r + i * dr, c + i * dc) for i in range(4)] for r in range(6) for c in range(7) for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1)) if 0 <= r + 3 * dr < 6 and 0 <= c + 3 * dc < 7]
AROUND = {(r, c): [line for line in FOURS if (r, c) in line] for r in range(6) for c in range(7)}
MIDDLE_FIRST = (3, 2, 4, 1, 5, 0, 6)


class _Four:
    def __init__(self, board: Board, me: str, other: str, seconds: float):
        self.b, self.me, self.other, self.end = [["" if c in EMPTY else c for c in row] for row in board], me, other, time.monotonic() + seconds

    def row(self, c: int) -> int:
        return next((r for r in range(5, -1, -1) if not self.b[r][c]), -1)

    def wins(self, r: int, c: int, who: str) -> bool:
        return any(all((a, b) == (r, c) or self.b[a][b] == who for a, b in line) for line in AROUND[r, c])

    def worth(self) -> int:
        total = sum((self.b[r][3] == self.me) - (self.b[r][3] == self.other) for r in range(6)) * 3
        for line in FOURS:
            here = [self.b[r][c] for r, c in line]
            mine, theirs = here.count(self.me), here.count(self.other)
            total += (0, 1, 5, 20, 0)[mine] if not theirs else -(0, 1, 5, 20, 0)[theirs] if not mine else 0
        return total

    def look(self, deep: int, low: int, high: int, who: str) -> int:
        """What the board is worth for the one whose turn it is."""
        if time.monotonic() > self.end:
            raise TimeoutError
        free = [(r, c) for c in MIDDLE_FIRST if (r := self.row(c)) >= 0]
        if not free:
            return 0
        if any(self.wins(r, c, who) for r, c in free):
            return 100 * WON + deep
        if not deep:
            return self.worth() * (1 if who == self.me else -1)
        for r, c in free:
            self.b[r][c] = who
            try:
                value = -self.look(deep - 1, -high, -low, self.other if who == self.me else self.me)
            finally:
                self.b[r][c] = ""
            low = max(low, value)
            if low >= high:
                break
        return low

    def best(self) -> tuple[int, int, int]:
        free = [(r, c) for c in MIDDLE_FIRST if (r := self.row(c)) >= 0]
        for r, c in free:
            if self.wins(r, c, self.me):
                return r, c, 101 * WON
        order, found = free, (*free[0], 0)
        try:
            for deep in range(1, 43):
                scored = []
                for r, c in order:
                    self.b[r][c] = self.me
                    try:
                        value = -self.look(deep - 1, -10 ** 9, 10 ** 9 if not scored else -max(v for v, *_ in scored) + 1, self.other)
                    finally:
                        self.b[r][c] = ""
                    scored.append((value, r, c))
                scored.sort(key=lambda s: -s[0])
                found, order = (scored[0][1], scored[0][2], scored[0][0]), [(r, c) for _, r, c in scored]
                if abs(scored[0][0]) >= 100 * WON:
                    break
        except TimeoutError:
            pass
        return found


def four(board: Board, me: str, seconds: float = THINK_SECONDS) -> tuple[list[Move], str]:
    me, other = _sides(board, me)
    for c in range(7):
        column = [board[r][c] not in EMPTY for r in range(6)]
        if column != sorted(column):
            raise ValueError(f"in column {c + 1} a piece hangs in the air. The first row is the top one. Read the board again")
    for line in FOURS:
        if len(who := {board[r][c] for r, c in line}) == 1 and not who <= set(EMPTY):
            return [], "you have won" if who == {me} else "the other one has won"
    counts = [sum(row.count(who) for row in board) for who in (me, other)]
    if counts[0] > counts[1]:
        return [], NOT_YOURS.format(*counts)
    game = _Four(board, me, other, seconds)
    if all(game.row(c) < 0 for c in range(7)):
        return [], "the board is full: a draw"
    r, c, value = game.best()
    return [(r, c, me)], "you win from here" if value >= 100 * WON else "the other one can still win" if value <= -100 * WON else "open"


# ---- minesweeper -----------------------------------------------------------------------
CLOSED, FLAG = "#", "F"


def mines(board: Board, total: int = 0) -> tuple[list[Move], str]:
    """Every square that is safe for sure. If there is none, the one with the smallest risk."""
    high, wide = len(board), len(board[0])
    near = {(r, c): [(a, b) for a in range(max(0, r - 1), min(high, r + 2)) for b in range(max(0, c - 1), min(wide, c + 2)) if (a, b) != (r, c)] for r in range(high) for c in range(wide)}
    closed = {p for p in near if board[p[0]][p[1]] in (CLOSED, FLAG)}
    if bad := {c for row in board for c in row} - set(f"012345678{EMPTY}{CLOSED}{FLAG}"):
        raise ValueError(f"write # for a closed square, F for a flag, . for an open one without a number, and the numbers. {', '.join(sorted(bad))} is none of them. If you see a mine, the game is over")
    if not closed:
        return [], "nothing is closed any more: you have won"
    rules = set()  # of these squares, exactly so many are mines. Flags may be wrong, so they count as closed
    for (r, c), around in near.items():
        if board[r][c].isdigit():
            here = frozenset(p for p in around if p in closed)
            if not int(board[r][c]) <= len(here):
                raise ValueError(f"the {board[r][c]} in row {r + 1}, column {c + 1} has only {len(here)} closed squares around it. Look closely and read the board again")
            if here:
                rules.add((here, int(board[r][c])))
    if len(closed) == high * wide:
        return [(high // 2, wide // 2, "")], "nothing is known yet, so any square will do"
    groups: list[tuple[set, list]] = []
    for here, count in rules:
        together = [g for g in groups if g[0] & here]
        groups = [g for g in groups if not g[0] & here] + [(set(here).union(*(g[0] for g in together)), [(here, count), *(rule for g in together for rule in g[1])])]
    chance: dict = {}
    share = min(0.9, max(0.02, total / len(closed))) if total else USUAL
    for squares, own in groups:
        chance |= _chances(squares, own, share / (1 - share))
    safe = sorted(p for p, risk in chance.items() if risk == 0)
    if safe:
        return [(r, c, "") for r, c in safe], f"{len(safe)} safe squares"
    rest = closed - set(chance)
    if rest:
        expected = sum(chance.values())
        everywhere = max(0.01, min(1.0, (total - expected) / len(rest))) if total else USUAL
        if total and all(risk == 1 for risk in chance.values()) and len(chance) == total:
            return [(r, c, "") for r, c in sorted(rest)], f"{len(rest)} safe squares"
        chance |= {p: everywhere for p in rest}
    if all(risk == 1 for risk in chance.values()):
        return [], "only mines are left: you have won"
    risk, (r, c) = min((risk, p) for p, risk in chance.items())
    return [(r, c, "")], f"nothing is safe for sure. This one has the smallest risk, about {risk:.0%}"


def _chances(squares: set, rules: list, odds: float) -> dict:
    """How likely each one is a mine, over all the ways that fit the numbers. Squares that touch the same numbers are alike, so they are counted together."""
    alike: dict[tuple, list] = {}
    for p in sorted(squares):
        alike.setdefault(tuple(n for n, (here, _) in enumerate(rules) if p in here), []).append(p)
    names, waiting = [], sorted(alike)
    while waiting:  # neighbours one after the other, so that few numbers are open at a time
        open_now = {n for name in names for n in name}
        waiting.sort(key=lambda name: (-len(open_now & set(name)), name))
        names.append(waiting.pop(0))
    room = [[sum(len(alike[name]) for name in names[at:] if n in name) for n in range(len(rules))] for at in range(len(names) + 1)]

    def steps(at: int, left: tuple):
        size = len(alike[names[at]])
        for mined in range(size + 1):
            after = tuple(count - mined * (n in names[at]) for n, count in enumerate(left))
            if all(0 <= count <= space for count, space in zip(after, room[at + 1])):
                yield mined, comb(size, mined) * odds ** mined, after

    @cache
    def ways(at: int, left: tuple) -> float:
        return 1.0 if at == len(names) else sum(weight * ways(at + 1, after) for _, weight, after in steps(at, left))

    start = tuple(count for _, count in rules)
    if not (every := ways(0, start)):
        raise ValueError("these numbers can't be right together. Look closely and read the board again")
    chance, reached = {}, {start: 1.0}
    for at, name in enumerate(names):
        following: dict[tuple, float] = {}
        expected, sure = 0.0, set()
        for left, weight in reached.items():
            for mined, more, after in steps(at, left):
                if full := ways(at + 1, after):
                    following[after] = following.get(after, 0.0) + weight * more
                    expected += weight * more * full * mined
                    sure.add(mined)
        size = len(alike[name])
        chance |= dict.fromkeys(alike[name], float(sure == {size}) if sure in ({0}, {size}) else expected / every / size)
        reached = following
    return chance


# ---- sudoku -----------------------------------------------------------------------------
def sudoku(board: Board) -> tuple[list[Move], str]:
    given = {(r, c): board[r][c] for r in range(9) for c in range(9) if board[r][c] not in EMPTY + "0"}
    if any(d not in "123456789" for d in given.values()):
        raise ValueError("write only the digits, and . for an empty square")
    if len(given) < 17:
        raise ValueError("a sudoku has at least 17 digits. Read the board again")

    def box(p: tuple) -> tuple:
        return p[0] // 3, p[1] // 3
    places = list(product(range(9), range(9)))
    seen = {p: {q for q in places if q != p and (q[0] == p[0] or q[1] == p[1] or box(q) == box(p))} for p in places}
    for p, digit in given.items():
        if twice := next((q for q in seen[p] if given.get(q) == digit), None):
            raise ValueError(f"there are two {digit}s that can't be: row {p[0] + 1}, column {p[1] + 1} and row {twice[0] + 1}, column {twice[1] + 1}. Look closely and read the board again")
    answers: list[dict] = []

    def go(done: dict) -> None:
        free = [(len(can := set("123456789") - {done[q] for q in seen[p] if q in done}), p, can) for p in places if p not in done]
        if not free:
            return answers.append(done)
        _, p, can = min(free, key=lambda f: f[:2])
        for digit in sorted(can):
            if len(answers) < 2:
                go(done | {p: digit})
    go(given)
    if not answers:
        raise ValueError("this sudoku has no solution, so a digit is read wrong. Look closely and read the board again")
    if len(answers) > 1:
        raise ValueError("this sudoku has more than one solution, so a digit is missing or read wrong. Look closely and read the board again")
    return [(r, c, answers[0][r, c]) for r, c in places if (r, c) not in given], "solved" if len(given) < 81 else "it is finished already"


def best(game: str, text: str, me: str = "", total: int = 0) -> tuple[list[Move], str, Board]:
    """What to do now, what is to be said about it, and the board as it was read."""
    if game not in GAMES:
        raise ValueError(f"the games are {', '.join(GAMES)}")
    board, me = read(game, text), me.strip().upper()[:1]
    moves, about = tic(board, me) if game == TIC else four(board, me) if game == FOUR else mines(board, total) if game == MINES else sudoku(board)
    return moves, about, board
