"""From a picture to strokes of a pen: which colours, how wide, and from where to where. The pen only knows straight lines and one colour at a time.

The large areas come first, with a wide pen, and what lies on top of them later. So a stroke may run on under everything that is still to come, and a
picture that has a hundred thousand spots takes some thousand strokes.
"""

from __future__ import annotations

import functools
import math
import re
from bisect import bisect_left
from dataclasses import dataclass, field
from xml.etree import ElementTree

import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageFilter, ImageFont

Stroke = tuple[int, int, int, int]  # from x, y to x, y: the middle of the pen
Path = list[tuple[int, int]]  # from one place to the next without lifting the pen, always straight across or straight down
PENS = (17, 7, 3, 1)
COLOURS = 24
PLAIN = 60  # what is further off than this, of 765, is a thin line or a corner and no speck
NEAR = 8  # in how many of the next rows to look for the place where the pen can go on
MOST_PLACES, MOST_LENGTH = 40, 2000  # of one stroke
COLOUR_SECONDS, PEN_SECONDS, DOWN_SECONDS, MOVE_SECONDS = 0.8, 0.2, 0.0105, 0.0008  # measured in Paint: to choose a colour and a pen, to put it down, to go to a place
WAYS = ((40, (17, 7, 3, 1)), (24, (17, 7, 3, 1)), (24, (17, 7, 3)), (16, (17, 7, 3)))  # colours and pens, the finest first
WORTH = 0.8  # a wide pen is only taken for a spot that fills at least so much of its own square: the next one does the rest


@dataclass
class Layer:
    colour: tuple[int, int, int]
    pen: int  # 0: all of the canvas gets this colour
    paths: list[Path] = field(default_factory=list)


@dataclass
class Plan:
    layers: list[Layer]
    colours: np.ndarray  # one line for each
    wanted: np.ndarray  # for each spot the number of its colour
    picture: np.ndarray  # what it is about

    @property
    def places(self) -> int:
        """How many places the pen goes to. That, and how often it is put down, makes the time."""
        return sum(len(path) for layer in self.layers for path in layer.paths)

    @property
    def paths(self) -> int:
        return sum(len(layer.paths) for layer in self.layers)

    @property
    def seconds(self) -> float:
        """About how long it takes in Paint."""
        return len({layer.colour for layer in self.layers}) * COLOUR_SECONDS + len(self.layers) * PEN_SECONDS + self.paths * DOWN_SECONDS + self.places * MOVE_SECONDS

    @property
    def goal(self) -> np.ndarray:
        """How it looks if every spot gets its colour."""
        return self.colours[self.wanted].astype(np.uint8)


def _runs(row: np.ndarray) -> list[tuple[int, int]]:
    """Where a row of yes and no says yes: from here to there, both included."""
    turns = np.diff(np.concatenate(([0], row.view(np.int8), [0])))
    return list(zip(np.flatnonzero(turns == 1).tolist(), (np.flatnonzero(turns == -1) - 1).tolist()))


@functools.cache
def shape(pen: int) -> tuple[int, ...]:
    """Paint's pencil is round. For each line of its spot: how much is missing on the left, and as much on the right."""
    middle = (pen - 1) / 2
    return tuple(math.ceil(middle - math.sqrt(max(0.0, pen * pen / 4 - (line - middle) ** 2)) - 1e-9) for line in range(pen))


def _mark(canvas: np.ndarray, x0: int, y0: int, x1: int, y1: int, pen: int, colour) -> None:
    """What a line straight across or down, or a single spot, leaves on the canvas."""
    half, gaps, (x0, x1), (y0, y1) = pen // 2, shape(pen), sorted((x0, x1)), sorted((y0, y1))
    if not any(gaps):
        canvas[max(0, y0 - half):max(0, y1 - half + pen), max(0, x0 - half):max(0, x1 - half + pen)] = colour
        return
    for line, gap in enumerate(gaps):
        if y0 == y1:
            if y0 - half + line >= 0:
                canvas[y0 - half + line:y0 - half + line + 1, max(0, x0 - half + gap):max(0, x1 - half + pen - gap)] = colour
        elif x0 - half + line >= 0:
            canvas[max(0, y0 - half + gap):max(0, y1 - half + pen - gap), x0 - half + line:x0 - half + line + 1] = colour


def _room(free: np.ndarray, pen: int) -> np.ndarray:
    """The spots on which the middle of a pen may stand without touching anything that isn't free."""
    high, wide = free.shape
    fits, half = np.zeros_like(free), pen // 2
    if high < pen or wide < pen:
        return fits
    sums = np.zeros((high, wide + 1), np.int32)
    np.cumsum(free, 1, out=sums[:, 1:])
    inside = np.ones((high - pen + 1, wide - pen + 1), bool)
    for line, gap in enumerate(shape(pen)):
        long = pen - 2 * gap
        inside &= sums[line:line + inside.shape[0], gap + long:gap + long + inside.shape[1]] - sums[line:line + inside.shape[0], gap:gap + inside.shape[1]] == long
    fits[half:half + inside.shape[0], half:half + inside.shape[1]] = inside
    return fits


def cover(need: np.ndarray, free: np.ndarray, pens: tuple[int, ...] = PENS) -> list[tuple[int, list[Path]]]:
    """Paths that fill what is needed and only touch what is free, those of the wide pens first."""
    need, out = need.copy(), []
    for pen in pens:
        half, room, strokes = pen // 2, _room(free, pen), []
        for y in range(half, need.shape[0] - (pen - 1 - half), max(1, pen)):
            band = need[y - half:y - half + pen]
            asked = band.any(0)
            if not asked.any():
                continue
            for a, b in _runs(room[y]):
                hit = np.flatnonzero(asked[a:b + 1])
                if not len(hit):
                    continue
                x0, x1 = a + int(hit[0]), a + int(hit[-1])
                if pen != pens[-1] and band[:, x0:x1 + 1].sum() < pen * pen * WORTH:
                    continue
                strokes.append((x0, y, x1, y))
                _mark(need, *strokes[-1], pen, False)
        if strokes:
            out.append((pen, joined(strokes, room)))
    return out


def joined(strokes: list[Stroke], room: np.ndarray) -> list[Path]:
    """The same strokes with the pen lifted as seldom as possible, because putting it down is what takes time. On its way from one to the next it only goes where there is room."""
    across, down = np.zeros((room.shape[0], room.shape[1] + 1), np.int32), np.zeros((room.shape[0] + 1, room.shape[1]), np.int32)
    np.cumsum(~room, 1, out=across[:, 1:])
    np.cumsum(~room, 0, out=down[1:])

    def level(y: int, a: int, b: int) -> bool:
        return across[y, max(a, b) + 1] == across[y, min(a, b)]

    def upright(x: int, a: int, b: int) -> bool:
        return down[max(a, b) + 1, x] == down[min(a, b), x]

    rows: dict[int, list[Stroke]] = {}
    for stroke in strokes:
        rows.setdefault(stroke[1], []).append(stroke)
    for row in rows.values():
        row.sort()
    ys, paths = sorted(rows), []

    def onward(x: int, y: int) -> tuple[Path, Stroke] | None:
        """The nearest stroke that the pen can reach from here, and how."""
        best, found, at = 1 << 30, None, bisect_left(ys, y)
        for y1 in sorted(ys[max(0, at - NEAR):at + NEAR + 1], key=lambda other: abs(other - y)):
            if abs(y1 - y) >= best:
                break
            row = rows[y1]
            place = bisect_left(row, (x, y1, x, y1))
            for stroke in row[max(0, place - 2):place + 2]:
                to = min(max(x, stroke[0]), stroke[2])
                far = abs(to - x) + abs(y1 - y)
                if far >= best:
                    continue
                if level(y, x, to) and upright(to, y, y1):
                    best, found = far, ([(to, y), (to, y1)], stroke)
                elif upright(x, y, y1) and level(y1, x, to):
                    best, found = far, ([(x, y1), (to, y1)], stroke)
        return found

    while ys:
        stroke = rows[ys[0]][0]
        path, way = [], [(stroke[0], stroke[1])]
        while stroke:
            x, (left, y, right, _) = way[-1][0], stroke
            rows[y].remove(stroke)
            if not rows[y]:
                del rows[y]
                ys.remove(y)
            for place in (*way, *(((left, y), (right, y)) if x - left <= right - x else ((right, y), (left, y)))):
                if path[-1:] != [place]:
                    path.append(place)
            way, stroke = onward(*path[-1]) or (None, None)
        paths += parts(path)
    return paths


def parts(path: Path) -> list[Path]:
    """Paint draws a stroke anew with every move, and takes longer the longer it is. So a long one is put down in several parts."""
    done, now, far = [], path[:1], 0
    for (x0, y0), (x1, y1) in zip(path, path[1:]):
        now.append((x1, y1))
        far += abs(x1 - x0) + abs(y1 - y0)
        if len(now) >= MOST_PLACES or far >= MOST_LENGTH:
            done.append(now)
            now, far = [(x1, y1)], 0
    return done + [now] if len(now) > 1 or not done else done


def plan(picture: Image.Image, colours: int = COLOURS, pens: tuple[int, ...] = PENS, calm: bool = True) -> Plan:
    """calm: single spots take the colour of what is around them, if it is much the same. That saves many small strokes."""
    picture = picture.convert("RGB")
    own = picture.getcolors(colours)
    if own:  # drawn by a program: these colours and no others
        table = np.array([c for _, c in own], np.int32)
        wanted = np.argmin(np.abs(np.asarray(picture, np.int32)[:, :, None] - table[None, None]).sum(3), axis=2)
    else:
        few = picture.quantize(colours, method=Image.Quantize.MEDIANCUT, kmeans=3, dither=Image.Dither.NONE)
        table = np.array(few.getpalette()[:colours * 3], np.int32).reshape(-1, 3)
        wanted = np.asarray(few).astype(np.int64)
        if calm:
            around, seen = np.asarray(few.filter(ImageFilter.ModeFilter(3))).astype(np.int64), np.asarray(picture)
            wanted = np.where(_off(table[around], seen) - _off(table[wanted], seen) < PLAIN, around, wanted)
    many = np.bincount(wanted.ravel(), minlength=len(table))
    order = [int(k) for k in np.argsort(-many) if many[k]]
    rank = np.zeros(len(table), np.int64)
    rank[order] = np.arange(len(order))
    later, layers = rank[wanted], []
    for i, k in enumerate(order):
        colour = tuple(int(v) for v in table[k])
        layers += [Layer(colour, pen, paths) for pen, paths in cover(later == i, later >= i, pens)] if i else [Layer(colour, 0)]
    return Plan(layers, table, wanted, np.asarray(picture))


def within(picture: Image.Image, seconds: float) -> Plan:
    """The finest way to draw it that takes no longer than this, or the quickest there is."""
    for colours, pens in WAYS:
        made = plan(picture, colours, pens)
        if made.seconds <= seconds:
            break
    return made


def _off(one: np.ndarray, other: np.ndarray) -> np.ndarray:
    return np.abs(one.astype(np.int32) - other.astype(np.int32)).sum(2)


def repair(plan: Plan, seen: np.ndarray, most: int, least: int = 24) -> list[Layer]:
    """What still looks wrong, with the finest pen: where it helps most first, and no more than so many strokes. It goes by what is really there."""
    better = _off(seen, plan.picture) - _off(plan.goal, plan.picture)
    better[_off(seen, plan.goal) < least] = 0
    wrong, found = better > 0, []
    for y in np.flatnonzero(wrong.any(1)).tolist():
        row, gain = plan.wanted[y], np.concatenate(([0], np.cumsum(better[y])))
        for a, b in _runs(wrong[y]):
            cuts = [a, *(a + 1 + np.flatnonzero(np.diff(row[a:b + 1]))).tolist(), b + 1]
            found += [(int(gain[end] - gain[start]), int(row[start]), (start, y, end - 1, y)) for start, end in zip(cuts, cuts[1:])]
    by_colour: dict[int, list[Stroke]] = {}
    for _, colour, stroke in sorted(sorted(found, reverse=True)[:most], key=lambda f: f[2][1]):
        by_colour.setdefault(colour, []).append(stroke)
    return [Layer(tuple(int(v) for v in plan.colours[k]), 1, joined(strokes, plan.wanted == k)) for k, strokes in by_colour.items()]


def paint(layers: list[Layer], canvas: np.ndarray) -> np.ndarray:
    """What these strokes make of a canvas."""
    for layer in layers:
        if not layer.pen:
            canvas[:] = layer.colour
        for path in layer.paths:
            for start, end in zip(path, path[1:] or path):
                _mark(canvas, *start, *end, layer.pen, layer.colour)
    return canvas


def likeness(seen: np.ndarray, picture: np.ndarray) -> float:
    """How near the colours are, from 0 to 1. Two pictures that have nothing in common come to about 0.7."""
    return 1 - float(np.abs(seen.astype(np.int32) - picture.astype(np.int32)).mean()) / 255


# ---- a drawing that is told in words: SVG ----------------------------------------------
NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
STEPS = 24  # points of a curve
Point = tuple[float, float]


def _numbers(text: str | None) -> list[float]:
    return [float(n) for n in NUMBER.findall(text or "")]


def _curve(points: list[Point]) -> list[Point]:
    """Bézier, with three or four points."""
    out = []
    for i in range(1, STEPS + 1):
        level, t = points, i / STEPS
        while len(level) > 1:
            level = [(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t) for a, b in zip(level, level[1:])]
        out.append(level[0])
    return out


def _arc(start: Point, rx: float, ry: float, turn: float, large: bool, sweep: bool, end: Point) -> list[Point]:
    if start == end or not rx or not ry:
        return [end]
    rx, ry, phi = abs(rx), abs(ry), math.radians(turn)
    cos, sin = math.cos(phi), math.sin(phi)
    dx, dy = (start[0] - end[0]) / 2, (start[1] - end[1]) / 2
    x, y = cos * dx + sin * dy, -sin * dx + cos * dy
    grow = max(1.0, (x / rx) ** 2 + (y / ry) ** 2) ** 0.5
    rx, ry = rx * grow, ry * grow
    rest = max(0.0, (rx * ry) ** 2 - (rx * y) ** 2 - (ry * x) ** 2) / ((rx * y) ** 2 + (ry * x) ** 2)
    k = math.sqrt(rest) * (-1 if large == sweep else 1)
    cx, cy = k * rx * y / ry, -k * ry * x / rx
    mx, my = cos * cx - sin * cy + (start[0] + end[0]) / 2, sin * cx + cos * cy + (start[1] + end[1]) / 2
    a = math.atan2((y - cy) / ry, (x - cx) / rx)
    way = (math.atan2((-y - cy) / ry, (-x - cx) / rx) - a) % math.tau
    way -= math.tau * (not sweep and way > 0)
    return [(mx + cos * rx * math.cos(b) - sin * ry * math.sin(b), my + sin * rx * math.cos(b) + cos * ry * math.sin(b))
            for b in (a + way * i / STEPS for i in range(1, STEPS + 1))]


def _path(text: str) -> list[list[Point]]:
    """The lines of a path, each as a row of points."""
    lines: list[list[Point]] = []
    at, before, last = (0.0, 0.0), None, ""
    for letter, rest in re.findall(r"([MmLlHhVvCcSsQqTtAaZz])([^MmLlHhVvCcSsQqTtAaZz]*)", text):
        kind, near = letter.upper(), letter.islower()
        if kind == "A":  # the two flags may stand without a gap
            rest = re.sub(rf"((?:{NUMBER.pattern}[\s,]*){{3}})([01])[\s,]*([01])", r"\1 \2 \3 ", rest)
        values, many = _numbers(rest), {"M": 2, "L": 2, "T": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "A": 7, "Z": 0}[kind]
        if kind == "Z":
            if lines:
                at = lines[-1][0]
                lines[-1].append(at)
            last = ""
            continue
        for i in range(0, len(values) - many + 1, many):
            v, (x, y) = values[i:i + many], at
            if kind in "HV":
                end = (v[0] + x * near, y) if kind == "H" else (x, v[0] + y * near)
            elif kind == "A":
                end = (v[5] + x * near, v[6] + y * near)
            else:
                pairs = [(v[j] + x * near, v[j + 1] + y * near) for j in range(0, many, 2)]
                end = pairs[-1]
            if kind == "M" and not i:
                lines.append([end])
            else:
                if not lines:
                    lines.append([at])
                elif len(lines[-1]) > 1 and lines[-1][-1] == lines[-1][0] != at:
                    lines.append([at])
                if kind in "ST":
                    pairs.insert(0, (2 * x - before[0], 2 * y - before[1]) if before and last in ("CS" if kind == "S" else "QT") else at)
                if kind in "CSQT":
                    lines[-1] += _curve([at, *pairs])
                    before = pairs[-2]
                else:
                    lines[-1] += _arc(at, v[0], v[1], v[2], bool(v[3]), bool(v[4]), end) if kind == "A" else [end]
            at, last = end, kind
    return lines


def _turned(text: str | None) -> np.ndarray:
    made = np.eye(3)
    for name, rest in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v, step = _numbers(rest), np.eye(3)
        if name == "translate" and v:
            step[:2, 2] = v[0], v[1] if len(v) > 1 else 0
        elif name == "scale" and v:
            step[0, 0], step[1, 1] = v[0], v[1] if len(v) > 1 else v[0]
        elif name == "rotate" and v:
            a = math.radians(v[0])
            step[:2, :2] = [[math.cos(a), -math.sin(a)], [math.sin(a), math.cos(a)]]
            if len(v) > 2:
                there, back = np.eye(3), np.eye(3)
                there[:2, 2], back[:2, 2] = v[1:3], (-v[1], -v[2])
                step = there @ step @ back
        elif name == "matrix" and len(v) == 6:
            step[:2] = [[v[0], v[2], v[4]], [v[1], v[3], v[5]]]
        made = made @ step
    return made


def _oval(cx: float, cy: float, rx: float, ry: float) -> list[Point]:
    return [(cx + rx * math.cos(i * math.tau / 72), cy + ry * math.sin(i * math.tau / 72)) for i in range(73)]


def drawn(svg: str, size: tuple[int, int]) -> Image.Image:
    """A picture of this SVG, with clear edges. It knows shapes, paths, groups, turns and words; anything else is left out."""
    try:
        root = ElementTree.fromstring(re.sub(r"<!DOCTYPE[^>\[]*(?:\[.*?\])?\s*>|<!ENTITY[^>]*>", "", svg.strip(), flags=re.S))
    except ElementTree.ParseError as error:
        raise ValueError(f"this isn't right as SVG: {error}") from None
    box = _numbers(root.get("viewBox"))
    if len(box) != 4 or box[2] <= 0 or box[3] <= 0:
        box = [0, 0, *((_numbers(root.get("width")) or [100])[:1]), *((_numbers(root.get("height")) or [100])[:1])]
    zoom = min(size[0] / box[2], size[1] / box[3])
    whole = np.array([[zoom, 0, (size[0] - box[2] * zoom) / 2 - box[0] * zoom], [0, zoom, (size[1] - box[3] * zoom) / 2 - box[1] * zoom], [0, 0, 1]])
    picture = Image.new("RGB", size, "white")
    pen, blends = ImageDraw.Draw(picture), {}
    for node in root.iter():
        if node.tag.rsplit("}", 1)[-1] in ("linearGradient", "radialGradient"):
            blends[node.get("id")] = Blend.of(node)

    def walk(node: ElementTree.Element, look: dict, turn: np.ndarray) -> None:
        kind = node.tag.rsplit("}", 1)[-1] if isinstance(node.tag, str) else ""
        if kind in ("defs", "clipPath", "mask", "title", "desc", "style", "symbol", "linearGradient", "radialGradient", ""):
            return
        own = {**node.attrib, **_style(node)}
        look = {**look, **{k: v for k, v in own.items() if k in ("fill", "stroke", "stroke-width", "font-size", "text-anchor", "fill-opacity", "stroke-opacity")}}
        look["opacity"] = look.get("opacity", 1.0) * _part(own.get("opacity"))
        turn = turn @ _turned(node.get("transform"))
        n = lambda name, other=0.0: (_numbers(node.get(name)) or [other])[0]
        lines: list[list[Point]] = []
        if kind == "rect" and n("width") > 0 and n("height") > 0:
            x, y, w, h = n("x"), n("y"), n("width"), n("height")
            r = min(n("rx", n("ry")), w / 2, h / 2)
            lines = _path(f"M{x + r} {y}H{x + w - r}A{r} {r} 0 0 1 {x + w} {y + r}V{y + h - r}A{r} {r} 0 0 1 {x + w - r} {y + h}H{x + r}A{r} {r} 0 0 1 {x} {y + h - r}V{y + r}A{r} {r} 0 0 1 {x + r} {y}Z") if r > 0 else [
                [(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)]]
        elif kind == "circle":
            lines = [_oval(n("cx"), n("cy"), n("r"), n("r"))]
        elif kind == "ellipse":
            lines = [_oval(n("cx"), n("cy"), n("rx"), n("ry"))]
        elif kind == "line":
            lines, look = [[(n("x1"), n("y1")), (n("x2"), n("y2"))]], {**look, "fill": "none"}
        elif kind in ("polyline", "polygon"):
            v = _numbers(node.get("points"))
            points = list(zip(v[::2], v[1::2]))
            lines = [points + points[:1] * (kind == "polygon")] if points else []
        elif kind == "path":
            lines = _path(node.get("d") or "")
        fill, stroke = _colour(look.get("fill", "black"), blends), _colour(look.get("stroke"), blends)
        turn_all = lambda points: [tuple(p) for p in (np.c_[np.array(points), np.ones(len(points))] @ turn.T)[:, :2]]
        scale = math.sqrt(abs(np.linalg.det(turn[:2, :2])))
        lines = [turn_all(line) for line in lines]
        if fill and any(len(line) > 2 for line in lines):
            _fill(picture, lines, fill, look["opacity"] * _part(look.get("fill-opacity")), turn)
        if stroke and (part := look["opacity"] * _part(look.get("stroke-opacity"))) > 0.02:
            if isinstance(stroke, Blend):
                stroke = stroke.middle
            if part < 0.98 and lines and lines[0]:  # over what is there: about the colour that comes of it in the middle of the line
                x, y = lines[0][len(lines[0]) // 2]
                under = picture.getpixel((min(max(int(x), 0), size[0] - 1), min(max(int(y), 0), size[1] - 1)))
                stroke = tuple(round(part * a + (1 - part) * b) for a, b in zip(stroke, under))
            wide = max(1, round((_numbers(look.get("stroke-width")) or [1])[0] * scale))
            for line in lines:
                pen.line(line, stroke, wide, "curve")
                if wide > 2:
                    for x, y in line[:1] + line[-1:]:
                        pen.ellipse((x - wide / 2, y - wide / 2, x + wide / 2, y + wide / 2), stroke)
        if kind == "text" and fill and (words := " ".join("".join(node.itertext()).split())):
            high = max(6, (_numbers(look.get("font-size")) or [16])[0] * scale)
            [at] = turn_all([(n("x"), n("y"))])
            pen.fontmode = "1"  # without grey edges
            pen.text(at, words, fill.middle if isinstance(fill, Blend) else fill, ImageFont.load_default(high), {"middle": "ms", "end": "rs"}.get(look.get("text-anchor"), "ls"))
            return
        for child in node:
            walk(child, look, turn)

    walk(root, {}, whole)
    return picture


def _style(node: ElementTree.Element) -> dict[str, str]:
    return {k.strip(): v.strip() for k, _, v in (part.partition(":") for part in (node.get("style") or "").split(";")) if v}


def _part(text: str | None, other: float = 1.0) -> float:
    """0.3 or 30%."""
    found = _numbers(text)
    return found[0] / (100 if "%" in text else 1) if found else other


@dataclass
class Blend:
    """A fill that goes from one colour to the next."""
    round: bool
    ends: tuple[float, ...]  # from x, y to x, y, or the middle and how far it goes
    at: list[float]
    colours: list[tuple[int, int, int]]
    own: bool  # the ends are places in the drawing, and not parts of the shape

    @classmethod
    def of(cls, node: ElementTree.Element) -> Blend:
        looks = [{**stop.attrib, **_style(stop)} for stop in node]
        stops = sorted((min(max(_part(look.get("offset"), 0.0), 0.0), 1.0), colour) for look in looks if (colour := _colour(look.get("stop-color"), {})))
        middle = node.tag.endswith("radialGradient")
        names = (("cx", 0.5), ("cy", 0.5), ("r", 0.5)) if middle else (("x1", 0.0), ("y1", 0.0), ("x2", 1.0), ("y2", 0.0))
        return cls(middle, tuple(_part(node.get(name), other) for name, other in names), [at for at, _ in stops] or [0.0], [colour for _, colour in stops] or [(128, 128, 128)],
                   node.get("gradientUnits") == "userSpaceOnUse")

    @property
    def middle(self) -> tuple[int, int, int]:
        return tuple(round(sum(c[i] for c in self.colours) / len(self.colours)) for i in range(3))

    def over(self, box: tuple[int, int, int, int], turn: np.ndarray) -> np.ndarray:
        """The colours of this part of the picture."""
        x0, y0, x1, y1 = box
        ys, xs = np.mgrid[y0:y1, x0:x1].astype(np.float32)
        if self.own:
            back = np.linalg.inv(turn)
            xs, ys = back[0, 0] * xs + back[0, 1] * ys + back[0, 2], back[1, 0] * xs + back[1, 1] * ys + back[1, 2]
        else:
            xs, ys = (xs - x0) / max(1, x1 - x0), (ys - y0) / max(1, y1 - y0)
        if self.round:
            cx, cy, far = self.ends
            how = np.hypot(xs - cx, ys - cy) / max(far, 1e-6)
        else:
            ax, ay, bx, by = self.ends
            how = ((xs - ax) * (bx - ax) + (ys - ay) * (by - ay)) / max((bx - ax) ** 2 + (by - ay) ** 2, 1e-9)
        return np.stack([np.interp(how, self.at, [c[i] for c in self.colours]) for i in range(3)], 2)


def _colour(name: str | None, blends: dict) -> tuple[int, int, int] | Blend | None:
    if not name or name.strip().lower() in ("none", "transparent"):
        return None
    if found := re.match(r"url\(\s*['\"]?#([^)'\"]+)", name):
        return blends.get(found[1], (128, 128, 128))
    try:
        return ImageColor.getrgb(name.strip())[:3]
    except ValueError:
        return (0, 0, 0)


def _fill(picture: Image.Image, lines: list[list[Point]], colour: tuple[int, int, int] | Blend, part: float, turn: np.ndarray) -> None:
    """Several lines in one shape: where they lie on top of each other, there is a hole. part: how much of it covers what is there."""
    inside = Image.new("1", picture.size)
    for line in lines:
        if len(line) > 2:
            one = Image.new("1", picture.size)
            ImageDraw.Draw(one).polygon(line, fill=1)
            inside = Image.fromarray(np.asarray(inside) ^ np.asarray(one)) if len(lines) > 1 else one
    if part > 0.98 and not isinstance(colour, Blend):
        return picture.paste(colour, mask=inside)
    if part < 0.02 or not (seen := inside.getbbox()):
        return
    shape = [p for line in lines for p in line]
    box = tuple(math.floor(min(p[i] for p in shape)) for i in (0, 1)) + tuple(math.ceil(max(p[i] for p in shape)) + 2 for i in (0, 1))
    if isinstance(colour, Blend):
        full = colour.over(box, turn) if (box[2] - box[0]) * (box[3] - box[1]) < 9e6 else np.full((1, 1, 3), colour.middle)
        full = full[seen[1] - box[1]:seen[3] - box[1], seen[0] - box[0]:seen[2] - box[0]] if full.shape[0] > 1 else full
    else:
        full = np.array(colour, np.float32).reshape(1, 1, 3)
    under = np.asarray(picture.crop(seen)).astype(np.float32)
    picture.paste(Image.fromarray(np.clip(part * full + (1 - part) * under + 0.5, 0, 255).astype(np.uint8)), seen[:2], inside.crop(seen))
