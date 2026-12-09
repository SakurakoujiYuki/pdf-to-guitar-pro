"""Read printed TAB notation: SMuFL glyph staves, outlined single-track symbols, and bends."""
from collections import Counter
from dataclasses import dataclass
import re

from .gpif import full_measure_rests, normalize_meter

TAB_CLEF = "\ue06d"
RESTS = {"\ue4e3": 4, "\ue4e4": 2, "\ue4e5": 1, "\ue4e6": .5, "\ue4e7": .25, "\ue4e8": .125}
SMUFL_FLAGS_UP = {"\ue240": 1, "\ue242": 2, "\ue244": 3}
SMUFL_FLAGS_DOWN = {"\ue241": 1, "\ue243": 2, "\ue245": 3}
_SMUFL_NOTEHEADS = {"\ue0a2": "whole", "\ue0a3": "half", "\ue0a4": "solid"}
_SMUFL_STD_RESTS = {
    "\ue4e3": "whole", "\ue4e4": "half", "\ue4e5": "quarter",
    "\ue4e6": "eighth", "\ue4e7": "16th", "\ue4e8": "32nd",
}
_TUPLET_RATIOS = {
    2: (2, 3), 3: (3, 2), 4: (4, 3), 5: (5, 4),
    6: (6, 4), 7: (7, 4), 8: (8, 6), 9: (9, 8),
}
UP, DOWN = "\ueb78", "\ueb7c"

SMUFL_TS_DIGITS = {chr(0xE080 + i): str(i) for i in range(10)}
SMUFL_COMMON_TIME = "\ue08a"
SMUFL_CUT_TIME = "\ue08b"
_VALID_DENOMINATORS = frozenset((1, 2, 4, 8, 16, 32))

# GP7 <Automation><Type>Tempo</Type><Value>{bpm} {ref_unit}</Value> 参考音符编码
_TEMPO_NOTE_UNITS = {
    "\ue1d3": 4, "\ue1d4": 4, "\U0001D15E": 4,  # 二分音符
    "\ue1d5": 2, "\ue1d6": 2, "♩": 2, "\U0001D15F": 2,  # 四分音符
    "\ue1d7": 1, "\ue1d8": 1, "♪": 1, "\U0001D160": 1,  # 八分音符
}
_TEMPO_WORD_RE = re.compile(
    r"^(?:larghissimo|grave|largo|lento|adagio|andante|andantino|moderato|moderate|"
    r"allegretto|allegro|vivace|presto|prestissimo|slow|medium|fast|quick|brisk|"
    r"swing|shuffle|ballad|rock|metal|groove|tempo|bpm|速度|q)$",
    re.IGNORECASE,
)

# 12x16 经典数字二值点阵模板（用于矢量轮廓拍号匹配）
_DIGIT_TEMPLATES_RAW = {
    0: (
        "...######...",
        "..########..",
        ".###....###.",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        ".###....###.",
        "..########..",
        "...######...",
    ),
    1: (
        ".....####...",
        "...######...",
        ".########...",
        ".####.###...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".....####...",
        ".##########.",
        ".##########.",
    ),
    2: (
        "..#######...",
        ".#########..",
        "####...####.",
        "###....####.",
        ".......####.",
        "......####..",
        ".....####...",
        "....####....",
        "...####.....",
        "..####......",
        ".####.......",
        "#####.......",
        "#########...",
        "##########..",
        "####..###...",
        "............",
    ),
    3: (
        "..########..",
        ".##########.",
        "###.....####",
        "........####",
        ".......####.",
        ".....#####..",
        "...#######..",
        "...#######..",
        ".....#####..",
        ".......####.",
        "........####",
        "........####",
        "###.....####",
        "####...####.",
        ".#########..",
        "..#######...",
    ),
    4: (
        "......####..",
        ".....#####..",
        "....######..",
        "...###.###..",
        "..###..###..",
        ".###...###..",
        "###....###..",
        "###....###..",
        "###....###..",
        "############",
        "############",
        ".......###..",
        ".......###..",
        ".......###..",
        ".......###..",
        ".....#######",
    ),
    5: (
        ".##########.",
        ".##########.",
        ".###........",
        ".###........",
        ".###........",
        ".########...",
        ".#########..",
        "........###.",
        "........####",
        "........####",
        "........####",
        "........####",
        "###.....###.",
        "####...####.",
        ".#########..",
        "..#######...",
    ),
    6: (
        "...#######..",
        "..########..",
        ".####..###..",
        "####........",
        "###.........",
        "###.........",
        "###..#####..",
        "##########..",
        "#####..####.",
        "####....####",
        "###.....####",
        "###.....####",
        "####....####",
        ".####..####.",
        "..########..",
        "...######...",
    ),
    7: (
        "############",
        "############",
        "##......####",
        ".......####.",
        "......####..",
        "......###...",
        ".....####...",
        ".....###....",
        "....####....",
        "....###.....",
        "...####.....",
        "...###......",
        "...###......",
        "...###......",
        "...###......",
        "...###......",
    ),
    8: (
        "..########..",
        ".###....###.",
        "###......###",
        "###......###",
        ".###....###.",
        "..########..",
        "..########..",
        ".###....###.",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        "###......###",
        ".###....###.",
        "..########..",
        "...######...",
    ),
    9: (
        "...######...",
        "..########..",
        ".####..####.",
        "####....####",
        "###......###",
        "####....####",
        ".#####.#####",
        "..##########",
        "...#####.###",
        "........####",
        "........####",
        ".......####.",
        ".###...####.",
        ".###..####..",
        "..#######...",
        "...#####....",
    ),
}


def _dilate4(grid):
    h, w = len(grid), len(grid[0])
    out = [[0] * w for _ in range(h)]
    for r in range(h):
        for c in range(w):
            for dr, dc in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
                rr, cc = r + dr, c + dc
                if 0 <= rr < h and 0 <= cc < w and grid[rr][cc]:
                    out[r][c] = 1
                    break
    return out


_DIGIT_TEMPLATES = {
    k: [[1 if ch == "#" else 0 for ch in row] for row in rows]
    for k, rows in _DIGIT_TEMPLATES_RAW.items()
}
_DIGIT_TEMPLATES_DIL = {k: _dilate4(g) for k, g in _DIGIT_TEMPLATES.items()}


@dataclass
class Mark:
    x: float
    right: float
    y: float
    width: float
    height: float
    points: int


# --------------------------------------------------------------------------
# shared staff primitives
# --------------------------------------------------------------------------
def link_pair(a, b):
    """Mark an arc between two adjacent notes on one string (tie vs. hammer-on/pull-off)."""
    if a["text"] == b["text"]:
        a["tie_origin"] = True
        b["tie_dest"] = True
    else:
        a["hopo_origin"] = True
        b["hopo_dest"] = True


def _poly_area(pts):
    """计算闭合/非闭合多边形的绝对面积（Shoelace 公式）。"""
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) * 0.5


def _staff_waves(marks):
    """过滤谱表上方颤音波浪线标记（放宽尺寸与顶点数窗口）。"""
    return [
        m for m in marks
        if 4.8 < m.y < 8.5 and 0.60 < m.width < 1.25 and 0.24 < m.height < 0.60 and m.points >= 6
    ]


def staff_marks(page, tab, low, space):
    marks = []
    for path, color in page["fills"]:
        if color == (255, 255, 255):
            continue
        xs, ys = zip(*path)
        y = (min(ys) - low) / space
        if -3 < y < 8 and min(xs) >= tab["x0"] and max(xs) <= tab["x1"] + 0.35 * space:
            marks.append(Mark(min(xs), max(xs), y, (max(xs) - min(xs)) / space,
                              (max(ys) - min(ys)) / space, len(path)))
    return marks


def staff_stems(page, low, space):
    stems = {}
    x_tol = max(0.05, 0.02 * space)
    for (x, y), (u, v), _, _ in page["segs"]:
        if abs(x - u) >= x_tol:
            continue
        bottom, top = sorted(((y - low) / space, (v - low) / space))
        if -3.2 < bottom < -1.9 and top - bottom > 0.75:
            stems[x] = top - bottom
    if not stems:
        for (x, y), (u, v), _, _ in page["segs"]:
            if abs(x - u) >= x_tol:
                continue
            bottom, top = sorted(((y - low) / space, (v - low) / space))
            if 4.8 <= bottom < 5.6 and top >= 6.4 and top - bottom > 0.75:
                stems[x] = top - bottom
    return stems


def staff_beams(marks, min_width):
    return [m for m in marks if m.points in (4, 5) and m.width > min_width
            and -2.65 < m.y < -1.3 and .22 < m.height < .42]


def stem_duration(x, stems, beams, has_flag, space=6.4):
    """Compute base duration (quarter = 1) from stem presence, beam levels, and flag."""
    if x not in stems:
        return 4
    tol = 0.12 * space
    levels = sum(m.x - tol <= x <= m.right + tol for m in beams)
    flag_levels = int(has_flag) if has_flag else 0
    if flag_levels:
        levels = max(levels, flag_levels)
    return .5 ** levels if levels else (2 if stems[x] < 1.25 else 1)


def link_ghost_ties(notes, previous, inherit_dead=False):
    """Propagate ties into bracketed continuations (and optionally inherit dead-note frets)."""
    for n in notes:
        prior = previous.get(n["string"])
        if inherit_dead and n.get("dead") and prior:
            # X hides the fret. Keep the finger position from the adjacent beat.
            n["text"] = prior["text"]
        if n.get("ghost") and prior and prior["text"] == n["text"]:
            prior["tie_origin"] = n["tie_dest"] = True
    previous.clear()
    previous.update((n["string"], n) for n in notes)


# --------------------------------------------------------------------------
# bends and releases (SMuFL and outlined arrowheads)
# --------------------------------------------------------------------------
def outlined_arrows(page, ys, space):
    """基于几何包围盒、实心占比与尖端收敛方向识别推弦箭头（兼容任意顶点数）。"""
    for path, color in page["fills"]:
        if color == (255, 255, 255):
            continue
        uniq = path[:-1] if len(path) >= 4 and path[0] == path[-1] else path
        if len(uniq) < 3:
            continue
        xs = [p[0] for p in uniq]
        heights = [p[1] for p in uniq]
        x0, x1 = min(xs), max(xs)
        low, high = min(heights), max(heights)
        w = (x1 - x0) / space
        h = (high - low) / space
        if not (0.24 < w < 0.68 and 0.28 < h < 0.80):
            continue
        if not (ys[0] - space < high and low < ys[-1] + 5 * space):
            continue
        solid = _poly_area(uniq) / max(1e-6, (x1 - x0) * (high - low))
        if not (0.28 <= solid <= 0.68):
            continue
        top_xs = [p[0] for p in uniq if p[1] >= high - 0.25 * (high - low)]
        bot_xs = [p[0] for p in uniq if p[1] <= low + 0.25 * (high - low)]
        if not top_xs or not bot_xs:
            continue
        top_span = max(top_xs) - min(top_xs)
        bot_span = max(bot_xs) - min(bot_xs)
        cx = (x0 + x1) / 2.0
        if top_span < 0.45 * bot_span and abs((min(top_xs) + max(top_xs)) / 2.0 - cx) < 0.16 * space:
            yield {"ch": UP, "x": cx, "y": low}
        elif bot_span < 0.45 * top_span and abs((min(bot_xs) + max(bot_xs)) / 2.0 - cx) < 0.16 * space:
            yield {"ch": DOWN, "x": cx, "y": low}


_UNICODE_BEND_FRACS = {"¼": 25, "½": 50, "¾": 75}


def parse_bend_amount(word):
    """解析推弦幅度文本（如 full、1/2、3/4、1½、1 1/2、1.5、2）为百分音整数。"""
    s = " ".join(word.strip().lower().split())
    if not s:
        return None
    if s == "full":
        return 100
    if s in _UNICODE_BEND_FRACS:
        return _UNICODE_BEND_FRACS[s]
    m_uni = re.fullmatch(r"(\d+)\s*([¼½¾])", s)
    if m_uni:
        whole = int(m_uni.group(1))
        val = whole * 100 + _UNICODE_BEND_FRACS[m_uni.group(2)]
        return val if 0 < val <= 350 else None
    m_mix = re.fullmatch(r"(\d+)\s+(\d+)\s*/\s*(\d+)", s)
    if m_mix:
        whole, num, den = int(m_mix.group(1)), int(m_mix.group(2)), int(m_mix.group(3))
        if den > 0:
            val = (whole + num / den) * 100
            if 0 < val <= 350:
                return round(val)
        return None
    m_frac = re.fullmatch(r"(\d+)\s*/\s*(\d+)", s)
    if m_frac:
        num, den = int(m_frac.group(1)), int(m_frac.group(2))
        if den > 0:
            val = (num / den) * 100
            if 0 < val <= 350:
                return round(val)
        return None
    m_num = re.fullmatch(r"\d+(?:\.\d+)?", s)
    if m_num:
        val = float(s) * 100
        if 0 < val <= 350:
            return round(val)
    return None


def bend_amount(glyphs, arrow, space):
    # Read the nearby label in text order, ignoring repeated labels on double stops.
    seen = {}
    for g in glyphs:
        if (.65 * space < g["y"] - arrow["y"] < 1.35 * space
                and -space < g["x"] - arrow["x"] < 1.45 * space):
            key = (round(g["x"], 2), g["ch"])
            if key not in seen:
                seen[key] = (g["x"], g["ch"], float(g.get("size") or space))
    labels = sorted(seen.values(), key=lambda item: item[0])
    if not labels:
        return None
    parts = []
    prev_x = None
    prev_ch = ""
    prev_size = space
    for gx, ch, gsize in labels:
        if (prev_x is not None and not ch.isspace()
                and not (prev_ch.isalpha() and ch.isalpha())
                and gx - prev_x > max(0.85 * space, 0.90 * prev_size)):
            parts.append(" ")
        parts.append(ch)
        prev_x = gx
        prev_ch = ch
        prev_size = gsize
    return parse_bend_amount("".join(parts))


def apply_bends(page, glyphs, chords, ys, space):
    arrows = [g for g in glyphs if g["ch"] in (UP, DOWN)]
    if not arrows:
        arrows = list(outlined_arrows(page, ys, space))
    if not arrows:
        return
    peaks = []
    used_arrows = set()
    for (x, y), (_, cy), _, (u, v) in sorted(page.get("beziers", ())):
        if u <= x or abs(cy - y) > .12 * space or abs(v - y) < .7 * space:
            continue
        rising = v > y
        target = UP if rising else DOWN
        arrow = next((g for g in arrows if g["ch"] == target and abs(g["x"] - u) < .35 * space
                      and abs(v - g["y"] - (0 if rising else .5 * space)) < .22 * space), None)
        if arrow is None:
            continue
        used_arrows.add((round(arrow["x"], 1), round(arrow["y"], 1)))
        if rising:
            amount = bend_amount(glyphs, arrow, space)
            if amount is None:
                continue
            strings = [s for s in range(1, 7) if abs(y - ys[6 - s] - .23 * space) < .18 * space]
            candidates = [(nx, n) for nx, ns in chords.items() if 0 <= x - nx < 1.6 * space
                          for n in ns if n["string"] in strings and not n.get("dead")]
            if candidates:
                _, note = max(candidates, key=lambda p: p[0])
                note["bend"] = (0, amount / 2, amount)
                peaks.append((u, v, amount, note))
        else:
            for px, py, amount, note in peaks:
                if abs(px - x) > .35 * space or abs(y - py - .5 * space) > .25 * space:
                    continue
                # A release may start on an unnumbered tied beat and end across a barline.
                held = next((n for nx, ns in chords.items() if abs(nx - x) < .35 * space
                             for n in ns if n["string"] == note["string"] and n.get("tie_dest")), None)
                if held is None or held is note:
                    note["bend"] = (0, amount, 0)
                else:
                    held["bend"] = (amount, amount / 2, 0)

    # 垂直直线预推弦（Pre-bend）：向上箭头下方直接连着垂直直线，无贝塞尔推弦弧线
    v_tol = max(0.3, 0.1 * space)
    for arrow in arrows:
        if arrow["ch"] != UP or (round(arrow["x"], 1), round(arrow["y"], 1)) in used_arrows:
            continue
        stem_seg = None
        for (x1, y1), (x2, y2), _, _ in page.get("segs", ()):
            if abs(x1 - x2) >= v_tol or abs(x1 - arrow["x"]) >= 0.25 * space:
                continue
            lo, hi = min(y1, y2), max(y1, y2)
            if hi - lo > 0.5 * space and abs(hi - arrow["y"]) < 0.25 * space:
                stem_seg = (x1, lo)
                break
        if stem_seg is None:
            continue
        amount = bend_amount(glyphs, arrow, space)
        if amount is None:
            continue
        sx, slo = stem_seg
        candidates = [
            (abs(nx - sx), abs(ys[6 - n["string"]] - slo), n)
            for nx, ns in chords.items() if abs(nx - sx) < 0.6 * space
            for n in ns if not n.get("dead") and "bend" not in n
        ]
        if candidates:
            _, _, note = min(candidates, key=lambda item: (round(item[0], 1), item[1]))
            note["bend"] = (amount, amount, amount)


# --------------------------------------------------------------------------
# outlined single-track notation (engraving)
# --------------------------------------------------------------------------
def _printed_arcs(page, tab, marks, low, space):
    """提取带弯曲方向的延音/连音弧线：(x_left, x_right, y_norm, height_norm)。"""
    high = tab["ys"][-1]
    y_tol = max(0.3, 0.05 * space)
    dedup = {}
    for (x, y), (_, cy), _, (u, v) in page.get("beziers", ()):
        if (u > x and abs(y - v) < y_tol
                and low - 1.2 * space < y < high + 1.5 * space
                and tab["x0"] - 0.5 * space <= x and u <= tab["x1"] + 0.5 * space
                and (u - x) / space > 0.5):
            key = (round(x, 1), round(u, 1), round(y, 1))
            y_norm = (y - low) / space
            h_norm = (cy - y) / space
            prev = dedup.get(key)
            if prev is None or abs(h_norm) > abs(prev[3]):
                dedup[key] = (x, u, y_norm, h_norm)
    if dedup:
        return list(dedup.values())
    return [(m.x, m.right, m.y, 0.0) for m in marks
            if m.points == 3 and m.height < .06 and m.width > .8]


def _arc_string(y_norm, height_norm):
    """根据弧线归一化纵坐标及弯曲方向映射归属弦号（1..6），未命中返回 None。"""
    if height_norm > 0.05:
        cands = [idx for idx in range(6) if -0.18 <= y_norm - idx <= 0.72]
        return 6 - max(cands) if cands else None
    if height_norm < -0.05:
        cands = [idx for idx in range(6) if -0.18 <= idx - y_norm <= 0.72]
        return 6 - min(cands) if cands else None
    idx = round(y_norm)
    if 0 <= idx <= 5 and abs(y_norm - idx) < 0.15:
        return 6 - idx
    return None


def group_chords(tab, stems, arcs, space):
    chords = {}
    stem_tol = 0.35 * space
    chord_tol = 0.2 * space
    for note in sorted(tab["notes"], key=lambda n: n["x"]):
        x = note["x"]
        nearest = min(stems, key=lambda s: abs(s - x), default=x)
        if abs(nearest - x) <= stem_tol:
            x = nearest
        key = next((k for k in reversed(chords) if abs(k - x) < chord_tol), x)
        chords.setdefault(key, []).append(note)

    # GP sometimes omits all fret numbers at a tie destination.
    # Only reconstruct strings whose printed arcs reach that empty stem.
    for x in sorted(stems.keys() - chords.keys()):
        for ax0, ax1, ay_norm, ah_norm in arcs:
            if not -0.25 * space <= x - ax1 <= 1.5 * space:
                continue
            string = _arc_string(ay_norm, ah_norm)
            if string is None:
                continue
            left = [k for k in chords
                    if k < x - 0.25 * space and -0.25 * space <= ax0 - k <= 1.5 * space]
            if left:
                existing = {n["string"] for n in chords.get(x, ())}
                for n in chords[max(left)]:
                    if n["string"] == string and string not in existing:
                        chords.setdefault(x, []).append(dict(n, x=x, ghost=True))
                        existing.add(string)
    return chords


def mark_slides(page, tab, notes, space):
    # Diagonal slide mark centered on a string between adjacent notes or extending from/to one.
    min_lw = max(0.45, 0.06 * space)
    y_tol = max(0.5, 0.15 * space)
    for (x, y), (u, v), width, _ in page["segs"]:
        if u < x:
            x, u, y, v = u, x, v, y
        dx = u - x
        dy = abs(v - y)
        if width < min_lw or not (dx > 0.25 * space and 0.35 * space < dy < 0.85 * space):
            continue
        mid_y = (y + v) / 2.0
        string = min(range(1, 7), key=lambda s: abs(tab["ys"][6 - s] - mid_y))
        if abs(tab["ys"][6 - string] - mid_y) >= y_tol:
            continue
        str_notes = [(nx, n) for nx, n in notes if n["string"] == string]
        left = max(((nx, n) for nx, n in str_notes if 0 < x - nx < 1.8 * space),
                   default=None, key=lambda pair: pair[0])
        right = min(((nx, n) for nx, n in str_notes if 0 < nx - u < 1.8 * space),
                    default=None, key=lambda pair: pair[0])
        if left and right:
            left[1]["slide"] = 1
        elif dx < 1.2 * space:
            if left:
                left[1]["slide"] = 4 if v < y else 8
            elif right:
                right[1]["slide"] = 16 if v > y else 32


def mark_slurs(arcs, notes, space):
    for ax0, ax1, ay_norm, ah_norm in arcs:
        string = _arc_string(ay_norm, ah_norm)
        if string is None:
            continue
        left = [(x, n) for x, n in notes
                if n["string"] == string and x < ax1 - 0.1 * space and -0.25 * space <= ax0 - x <= 1.5 * space]
        right = [(x, n) for x, n in notes
                 if n["string"] == string and x > ax0 + 0.1 * space and -0.25 * space <= x - ax1 <= 1.5 * space]
        if left and right:
            ax, a = max(left, key=lambda pair: pair[0])
            bx, b = min(right, key=lambda pair: pair[0])
            if a is not b:
                inner = [(x, n) for x, n in notes
                         if n["string"] == string and ax + 0.1 * space < x < bx - 0.1 * space]
                chain = [n for _, n in sorted([(ax, a), *inner, (bx, b)], key=lambda pair: pair[0])]
                for u, v in zip(chain, chain[1:]):
                    if u.get("slide") == 1:
                        u["slide"] = 2
                    else:
                        link_pair(u, v)


def printed_rests(marks, dots, space):
    rests = []
    for m in marks:
        dur = None
        is_whole = False
        if 1.75 < m.y < 2.30 and 0.55 < m.width < 0.95 and 1.75 < m.height < 2.35:
            dur = 1
        elif 1.65 < m.y < 2.30 and 0.60 < m.width < 1.05 and 1.40 < m.height <= 1.75:
            dur = .25
        elif 2.10 < m.y < 2.48 and 0.52 < m.width < 0.78 and 0.95 < m.height < 1.25:
            dur = .5
        elif 2.85 < m.y < 3.20 and 0.55 < m.width < 1.00 and 0.25 < m.height < 0.55:
            dur = 2
        elif 3.45 < m.y < 3.80 and 0.55 < m.width < 1.00 and 0.25 < m.height < 0.55:
            dur = 4
            is_whole = True
        if dur:
            dotted = any(
                0 < dot.x - m.right < 0.8 * space and m.y - 0.5 <= dot.y <= m.y + m.height + 0.5
                for dot in dots
            )
            if dotted:
                dur *= 1.5
            beat = {"dur": dur, "notes": []}
            if is_whole and not dotted:
                beat["_whole_rest"] = True
            rests.append((m.x, beat))
    return rests


def printed_tuplets(page, low, space):
    """检测谱表下方连音括弧区间：返回 [(x_left, x_right, num, den), ...]。"""
    segs = page.get("segs", ())
    y_min, y_max = low - 5.2 * space, low - 2.8 * space
    h_tol = max(0.3, 0.05 * space)
    v_tol = max(0.3, 0.05 * space)
    hook_x_tol = 0.18 * space

    horzs = []
    up_hooks = []
    for (x1, y1), (x2, y2), _, _ in segs:
        if abs(y1 - y2) < h_tol and y_min < (y1 + y2) / 2.0 < y_max and abs(x2 - x1) > 0.5 * space:
            horzs.append((min(x1, x2), max(x1, x2), (y1 + y2) / 2.0))
        elif abs(x1 - x2) < v_tol:
            lo, hi = min(y1, y2), max(y1, y2)
            if y_min < lo < y_max and 0.18 * space < hi - lo < 0.85 * space:
                up_hooks.append(((x1 + x2) / 2.0, lo))

    def has_hook(x_pos, y_pos):
        return any(abs(hx - x_pos) < hook_x_tol and abs(hy - y_pos) < 0.15 * space for hx, hy in up_hooks)

    digit_glyphs = [
        g for g in page.get("glyphs", ())
        if g.get("ch") in "23456789" and y_min - 0.8 * space < g["y"] < y_max + 0.8 * space
    ]

    def ratio_for(a, b, y):
        cands = [
            g for g in digit_glyphs
            if a - 0.2 * space <= g["x"] <= b + 0.2 * space and abs(g["y"] - y) < 1.2 * space
        ]
        if len(cands) == 1:
            return _TUPLET_RATIOS.get(int(cands[0]["ch"]), (3, 2))
        return (3, 2)

    tuplets = []
    lefts = []
    rights = []
    for a, b, y in sorted(horzs, key=lambda item: (item[2], item[0])):
        l_hook = has_hook(a, y)
        r_hook = has_hook(b, y)
        if l_hook and r_hook:
            num, den = ratio_for(a, b, y)
            tuplets.append((a, b, num, den))
        elif l_hook:
            lefts.append((a, b, y))
        elif r_hook:
            rights.append((a, b, y))

    for la, lb, ly in lefts:
        cands = [
            (ra, rb, ry) for ra, rb, ry in rights
            if abs(ry - ly) < 0.15 * space and 0.35 * space < ra - lb < 2.5 * space
        ]
        if cands:
            ra, rb, _ = min(cands, key=lambda item: item[0] - lb)
            if not any(abs(y - ly) < 0.15 * space and lb < x0 < ra for x0, _, y in lefts):
                num, den = ratio_for(la, rb, ly)
                tuplets.append((la, rb, num, den))
    return tuplets


def _point_in_poly(x, y, poly):
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            x_int = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_int:
                inside = not inside
    return inside


def _rasterize_polygon(outer_pts, holes, w=12, h=16):
    xs = [p[0] for p in outer_pts]
    ys = [p[1] for p in outer_pts]
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    dx, dy = max(1e-6, x1 - x0), max(1e-6, y1 - y0)
    grid = []
    for r in range(h):
        py = y1 - (r + 0.5) / h * dy
        row = []
        for c in range(w):
            px = x0 + (c + 0.5) / w * dx
            val = _point_in_poly(px, py, outer_pts) and not any(
                _point_in_poly(px, py, hole) for hole in holes
            )
            row.append(1 if val else 0)
        grid.append(row)
    return grid


def _template_scores(grid, candidates):
    gd = _dilate4(grid)
    cnt_g = sum(v for row in grid for v in row)
    scores = {}
    for digit in candidates:
        tmpl = _DIGIT_TEMPLATES[digit]
        tmpl_d = _DIGIT_TEMPLATES_DIL[digit]
        cnt_t = sum(v for row in tmpl for v in row)
        exact = sum(grid[r][c] == tmpl[r][c] for r in range(16) for c in range(12)) / 192.0
        hit_gt = sum(grid[r][c] and tmpl_d[r][c] for r in range(16) for c in range(12))
        hit_tg = sum(tmpl[r][c] and gd[r][c] for r in range(16) for c in range(12))
        soft_dice = (hit_gt + hit_tg) / max(1, cnt_g + cnt_t)
        scores[digit] = 0.5 * exact + 0.5 * soft_dice
    return scores


def _classify_outlined_digit(item, allowed_digits=None):
    """识别矢量轮廓数字（拓扑孔洞 + 12x16 栅格模板），返回 (digit, score) 或 (None, 0.0)。"""
    holes = item["holes"]
    w, h = item["w"], item["h"]
    y0 = item["y0"]
    ratio = w / max(1e-6, h)

    if len(holes) >= 2:
        if allowed_digits is None or 8 in allowed_digits:
            return 8, 1.0
        return None, 0.0

    if len(holes) == 1:
        hole = holes[0]
        hole_cy = (hole["y0"] + hole["y1"]) / 2.0
        cy_rel = (hole_cy - y0) / max(1e-6, h)
        h_rel = hole["h"] / max(1e-6, h)
        if h_rel > 0.58 and 0.38 <= cy_rel <= 0.62:
            digit = 0
        elif cy_rel > 0.55:
            digit = 9
        else:
            grid = _rasterize_polygon(item["outer"], [hole["poly"]])
            scores = _template_scores(grid, (4, 6))
            digit = 6 if scores[6] >= scores[4] else 4
        if allowed_digits is not None and digit not in allowed_digits:
            return None, 0.0
        return digit, 1.0

    if ratio < 0.56:
        if allowed_digits is None or 1 in allowed_digits:
            return 1, 0.95

    cands = tuple(d for d in (1, 2, 3, 4, 5, 7) if allowed_digits is None or d in allowed_digits)
    if not cands:
        return None, 0.0
    grid = _rasterize_polygon(item["outer"], [])
    scores = _template_scores(grid, cands)
    best_digit, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score < 0.52:
        return None, best_score
    return best_digit, best_score


def _cluster_stacked_digits(digits, x_tol):
    """将横向靠近的上下两行数字字形聚类并拼为 (x, (num, den)) 列表。"""
    if not digits:
        return []
    ordered = sorted(digits, key=lambda item: item[0])
    groups = []
    for item in ordered:
        if groups and item[0] - groups[-1][-1][0] <= x_tol:
            groups[-1].append(item)
        else:
            groups.append([item])
    out = []
    for grp in groups:
        ys = [item[1] for item in grp]
        if max(ys) - min(ys) <= 0:
            continue
        mid_y = (min(ys) + max(ys)) / 2.0
        top = sorted((item for item in grp if item[1] >= mid_y), key=lambda item: item[0])
        bot = sorted((item for item in grp if item[1] < mid_y), key=lambda item: item[0])
        if not top or not bot:
            continue
        num = int("".join(item[2] for item in top))
        den = int("".join(item[2] for item in bot))
        if 1 <= num <= 32 and den in _VALID_DENOMINATORS:
            out.append((min(item[0] for item in grp), (num, den)))
    return out


def _outlined_signatures_in_band(page, x_lo, x_hi, y_base, unit_sp, h_range, w_range, top_range, bot_range):
    """通用矢量轮廓上下堆叠拍号提取器，返回 [(x, (num, den)), ...]。"""
    fills = page.get("fills", ())
    if not fills or unit_sp <= 0:
        return []
    raw_items = []
    for path, color in fills:
        if color == (255, 255, 255) or len(path) < 3:
            continue
        xs, ys = zip(*path)
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        w_norm = (x1 - x0) / unit_sp
        h_norm = (y1 - y0) / unit_sp
        y_norm = (y0 - y_base) / unit_sp
        if x0 < x_lo or x1 > x_hi:
            continue
        if not (-0.6 <= y_norm <= 4.3 and 0.12 <= w_norm <= w_range[1] + 0.1 and 0.18 <= h_norm <= h_range[1] + 0.1):
            continue
        raw_items.append({
            "outer": path,
            "pts": len(path),
            "x0": x0, "x1": x1, "y0": y0, "y1": y1,
            "w": x1 - x0, "h": y1 - y0,
            "w_norm": w_norm, "h_norm": h_norm, "y_norm": y_norm,
            "area": (x1 - x0) * (y1 - y0),
            "holes": [],
        })

    outers = [
        it for it in raw_items
        if h_range[0] <= it["h_norm"] <= h_range[1] and w_range[0] <= it["w_norm"] <= w_range[1]
    ]
    nested_ids = set()
    pad = 0.08 * unit_sp
    for outer in outers:
        for cand in raw_items:
            if cand["outer"] is outer["outer"]:
                continue
            if (cand["x0"] >= outer["x0"] - pad and cand["x1"] <= outer["x1"] + pad
                    and cand["y0"] >= outer["y0"] - pad and cand["y1"] <= outer["y1"] + pad
                    and cand["area"] < 0.65 * outer["area"]):
                outer["holes"].append({
                    "poly": cand["outer"], "y0": cand["y0"], "y1": cand["y1"], "h": cand["h"],
                })
                nested_ids.add(id(cand))

    outers = [it for it in outers if id(it) not in nested_ids]
    tops = [it for it in outers if top_range[0] <= it["y_norm"] <= top_range[1]]
    bots = [it for it in outers if bot_range[0] <= it["y_norm"] <= bot_range[1]]
    if not tops or not bots:
        return []

    def cluster_row(items):
        groups = []
        for it in sorted(items, key=lambda item: item["x0"]):
            if groups and it["x0"] - groups[-1][-1]["x1"] < 0.65 * unit_sp:
                groups[-1].append(it)
            else:
                groups.append([it])
        return groups

    top_groups = cluster_row(tops)
    bot_groups = cluster_row(bots)
    signatures = []
    for tg in top_groups:
        tcx = (tg[0]["x0"] + tg[-1]["x1"]) / 2.0
        matched_bots = [
            bg for bg in bot_groups
            if abs((bg[0]["x0"] + bg[-1]["x1"]) / 2.0 - tcx) < 1.1 * unit_sp
        ]
        if not matched_bots:
            continue
        bg = min(matched_bots, key=lambda b: abs((b[0]["x0"] + b[-1]["x1"]) / 2.0 - tcx))
        if len(tg) > 2 or len(bg) > 2:
            continue

        num_digits = []
        ok = True
        for it in tg:
            d, _ = _classify_outlined_digit(it)
            if d is None:
                ok = False
                break
            num_digits.append(str(d))
        if not ok:
            continue

        den_digits = []
        allowed_den = frozenset((1, 2, 4, 8)) if len(bg) == 1 else None
        for idx_b, it in enumerate(bg):
            if len(bg) == 2:
                allowed_den = frozenset((1, 3)) if idx_b == 0 else frozenset((2, 6))
            d, _ = _classify_outlined_digit(it, allowed_digits=allowed_den)
            if d is None:
                ok = False
                break
            den_digits.append(str(d))
        if not ok:
            continue

        num = int("".join(num_digits))
        den = int("".join(den_digits))
        if 1 <= num <= 32 and den in _VALID_DENOMINATORS:
            signatures.append((min(tg[0]["x0"], bg[0]["x0"]), (num, den)))

    return sorted(signatures, key=lambda item: item[0])


def _outlined_signatures(page, tab, low, space):
    """识别六线谱矢量填充路径构成的上下堆叠拍号，返回 [(x, (num, den)), ...]。"""
    return _outlined_signatures_in_band(
        page,
        tab["x0"] - 0.2 * space,
        tab["x1"] + 0.35 * space,
        low,
        space,
        h_range=(0.95, 1.75),
        w_range=(0.28, 1.55),
        top_range=(2.15, 2.95),
        bot_range=(0.85, 1.65),
    )


def _staff_signatures_in_band(page, x_lo, x_hi, y_lo, y_hi, y_base, unit_sp, is_std=False):
    """在指定谱表横纵区间内执行三源合一拍号识别。"""
    # 来源 A：SMuFL 拍号字形（数字 + Common/Cut Time）
    smufl_sigs = []
    smufl_digits = []
    for g in page.get("glyphs", ()):
        if not (x_lo <= g["x"] <= x_hi and y_lo <= g["y"] <= y_hi):
            continue
        ch = g["ch"]
        if ch == SMUFL_COMMON_TIME:
            smufl_sigs.append((g["x"], (4, 4)))
        elif ch == SMUFL_CUT_TIME:
            smufl_sigs.append((g["x"], (2, 2)))
        elif ch in SMUFL_TS_DIGITS:
            smufl_digits.append((g["x"], g["y"], SMUFL_TS_DIGITS[ch]))
    smufl_sigs.extend(_cluster_stacked_digits(smufl_digits, x_tol=1.8 * unit_sp))
    if smufl_sigs:
        return sorted(smufl_sigs, key=lambda item: item[0])

    # 来源 B：普通字体大字号上下堆叠数字（严格高于品位数字大小）
    text_digits = [
        (g["x"], g["y"], g["ch"])
        for g in page.get("glyphs", ())
        if x_lo <= g["x"] <= x_hi and y_lo <= g["y"] <= y_hi
        and g["ch"].isdigit() and g.get("size", 0) >= 1.55 * unit_sp
    ]
    if text_digits:
        text_sigs = []
        ordered = sorted(text_digits, key=lambda item: item[0])
        groups = []
        for item in ordered:
            if groups and item[0] - groups[-1][-1][0] <= 1.6 * unit_sp:
                groups[-1].append(item)
            else:
                groups.append([item])
        for grp in groups:
            mid_y = (min(it[1] for it in grp) + max(it[1] for it in grp)) / 2.0
            top = [it for it in grp if it[1] >= mid_y]
            bot = [it for it in grp if it[1] < mid_y]
            if top and bot and min(it[1] for it in top) - max(it[1] for it in bot) >= 0.7 * unit_sp:
                text_sigs.extend(_cluster_stacked_digits(grp, x_tol=1.6 * unit_sp))
        if text_sigs:
            return sorted(text_sigs, key=lambda item: item[0])

    # 来源 C：矢量轮廓路径拍号
    if is_std:
        return _outlined_signatures_in_band(
            page,
            x_lo,
            x_hi,
            y_base,
            unit_sp,
            h_range=(1.60, 2.45),
            w_range=(0.40, 2.25),
            top_range=(1.60, 2.50),
            bot_range=(-0.40, 0.50),
        )
    return _outlined_signatures_in_band(
        page,
        x_lo,
        x_hi,
        y_base,
        unit_sp,
        h_range=(0.95, 1.75),
        w_range=(0.28, 1.55),
        top_range=(2.15, 2.95),
        bot_range=(0.85, 1.65),
    )


def staff_time_signatures(page, tab, space=None, std_staff=None):
    """三源合一拍号识别（SMuFL 字形 -> 大字号文本 -> 矢量轮廓），必要时回退至配对五线谱。"""
    ys = tab["ys"]
    low, high = ys[0], ys[-1]
    if space is None:
        space = (high - low) / 5.0
    if space <= 0:
        return []

    sigs = _staff_signatures_in_band(
        page,
        tab["x0"] - 0.5 * space,
        tab["x1"] + 0.5 * space,
        low - 0.6 * space,
        high + 0.6 * space,
        low,
        space,
        is_std=False,
    )
    if sigs or std_staff is None:
        return sigs

    s_ys = std_staff["ys"]
    s_lo, s_hi = s_ys[0], s_ys[-1]
    s_sp = std_staff["space"]
    return _staff_signatures_in_band(
        page,
        std_staff["x0"] - 0.5 * s_sp,
        std_staff["x1"] + 0.5 * s_sp,
        s_lo - 0.6 * s_sp,
        s_hi + 0.6 * s_sp,
        s_lo,
        s_sp,
        is_std=True,
    )


def _extract_tempo_from_row(row, page_fills, high, space):
    """从单行文本字形与左侧轮廓音符中提取所有 (anchor_x, bpm, ref_unit) 事件。"""
    row = sorted(row, key=lambda g: g["x"])
    chars = []
    char_glyphs = []
    prev_x = None
    prev_size = space
    for g in row:
        ch = g["ch"]
        if not ch or ch == "\ufffd":
            continue
        if prev_x is not None and chars and chars[-1] != " " and ch != " ":
            if g["x"] - prev_x > max(0.8 * space, prev_size * 1.10):
                chars.append(" ")
                char_glyphs.append(None)
        chars.append(ch)
        char_glyphs.append(g)
        prev_x = g["x"]
        prev_size = max(4.0, float(g.get("size", space) or space))

    text = "".join(chars)
    events = []
    seen_eq_x = []

    def first_glyph_x(start_idx, end_idx):
        for idx in range(start_idx, end_idx):
            if char_glyphs[idx] is not None:
                return char_glyphs[idx]["x"]
        return None

    # 1) SMuFL/Unicode 音符 [+ 附点] = BPM
    note_class = "".join(re.escape(k) for k in _TEMPO_NOTE_UNITS)
    p_note = re.compile(rf"([{note_class}])([\ue1e7.])?\s*=\s*(\d{{2,3}})(?!\.\d)\b")
    for m in p_note.finditer(text):
        bpm = int(m.group(3))
        if not 20 <= bpm <= 400:
            continue
        ref_unit = _TEMPO_NOTE_UNITS[m.group(1)]
        if m.group(2) and ref_unit in (2, 4):
            ref_unit += 1
        anchor_x = first_glyph_x(m.start(), m.end())
        if anchor_x is not None:
            # 若左侧紧邻速度词（如 Moderate ♩ = 180），把锚点向左扩展到速度词首字符
            prefix_tokens = text[:m.start()].rstrip().split()
            if prefix_tokens and _TEMPO_WORD_RE.match(prefix_tokens[-1]):
                word_start = text[:m.start()].rfind(prefix_tokens[-1])
                wx = first_glyph_x(word_start, m.start())
                if wx is not None and anchor_x - wx < 10.0 * space:
                    anchor_x = wx
            events.append((anchor_x, bpm, ref_unit))
            eq_pos = text.find("=", m.start(), m.end())
            if eq_pos >= 0 and char_glyphs[eq_pos] is not None:
                seen_eq_x.append(char_glyphs[eq_pos]["x"])

    # 2) 速度词 / 轮廓音符 + = BPM 或 BPM 文本
    p_eq = re.compile(r"(?<![a-zA-Z0-9])=\s*(\d{2,3})(?!\.\d)\b")
    for m in p_eq.finditer(text):
        bpm = int(m.group(1))
        if not 20 <= bpm <= 400:
            continue
        eq_idx = m.start()
        eq_glyph = char_glyphs[eq_idx]
        if eq_glyph is None:
            continue
        eq_x, eq_y = eq_glyph["x"], eq_glyph["y"]
        if any(abs(eq_x - sx) < 0.3 * space for sx in seen_eq_x):
            continue

        # 检查 '=' 左侧是否存在紧邻的速度关键词
        left_raw = text[:eq_idx].rstrip()
        left_word = left_raw.split()[-1] if left_raw.split() else ""
        has_word = bool(left_word and _TEMPO_WORD_RE.match(left_word))

        # 检查 '=' 左侧是否存在轮廓音符（及附点）
        note_fill = None
        for fx0, fx1, fy0, fy1 in page_fills:
            fw, fh = fx1 - fx0, fy1 - fy0
            if (0.35 * space <= eq_x - fx1 <= 3.0 * space
                    and abs(fy0 - eq_y) < 1.2 * space
                    and 0.85 * space <= fh <= 2.6 * space
                    and 0.25 * space <= fw <= 1.6 * space):
                if note_fill is None or fx0 < note_fill[0]:
                    note_fill = (fx0, fx1, fy0, fy1)

        if not has_word and note_fill is None:
            continue

        ref_unit = 2
        if note_fill is not None:
            nx0, nx1, ny0, ny1 = note_fill
            has_dot = any(
                nx1 <= fx0 <= eq_x and abs(fy0 - ny0) < 0.6 * space
                and 0.12 * space <= fx1 - fx0 <= 0.4 * space
                and 0.12 * space <= fy1 - fy0 <= 0.4 * space
                for fx0, fx1, fy0, fy1 in page_fills
            )
            if has_dot:
                ref_unit = 3

        anchor_x = note_fill[0] if note_fill is not None else eq_x
        if has_word:
            word_start = left_raw.rfind(left_word)
            wx = first_glyph_x(word_start, eq_idx)
            if wx is not None and eq_x - wx < 12.0 * space:
                anchor_x = min(anchor_x, wx) if note_fill is not None else wx

        events.append((anchor_x, bpm, ref_unit))
        seen_eq_x.append(eq_x)

    p_bpm = re.compile(r"(?:\b(?:tempo|bpm)\s*[:=]\s*(\d{2,3})\b|\b(\d{2,3})\s*bpm(?![a-zA-Z]))", re.IGNORECASE)
    for m in p_bpm.finditer(text):
        bpm = int(m.group(1) or m.group(2))
        if not 20 <= bpm <= 400:
            continue
        anchor_x = first_glyph_x(m.start(), m.end())
        if anchor_x is not None and not any(abs(anchor_x - ax) < 3.0 * space for ax, _, _ in events):
            events.append((anchor_x, bpm, 2))

    return events


def staff_tempos(page, tab, edges, space=None, std_staff=None):
    """识别顶轨谱表（或配对五线谱）上方的速度变化标记，返回 {measure_index: (bpm, ref_unit)}。"""
    ys = tab["ys"]
    low, high = ys[0], ys[-1]
    if space is None:
        space = (high - low) / 5.0
    if space <= 0 or len(edges) < 2:
        return {}

    x_lo = tab["x0"] - 1.5 * space
    x_hi = tab["x1"] + 1.5 * space
    if std_staff is not None:
        ref_high = std_staff["ys"][-1]
        ref_sp = std_staff["space"]
        y_lo = ref_high + 0.4 * ref_sp
        y_hi = ref_high + 8.5 * ref_sp
    else:
        ref_high = high
        y_lo = high + 0.4 * space
        y_hi = high + 6.5 * space

    above = sorted(
        (
            g for g in page.get("glyphs", ())
            if x_lo <= g["x"] <= x_hi and y_lo < g["y"] < y_hi
        ),
        key=lambda g: (-g["y"], g["x"]),
    )
    if not above:
        return {}

    rows = []
    for g in above:
        if rows and abs(g["y"] - rows[-1][0]["y"]) <= 0.45 * space:
            rows[-1].append(g)
        else:
            rows.append([g])

    page_fills = []
    for path, color in page.get("fills", ()):
        if color == (255, 255, 255) or not path:
            continue
        xs, ys_p = zip(*path)
        fx0, fx1, fy0, fy1 = min(xs), max(xs), min(ys_p), max(ys_p)
        if x_lo - 3.0 * space <= fx0 and fx1 <= x_hi and ref_high < fy0 < y_hi + 2.0 * space:
            page_fills.append((fx0, fx1, fy0, fy1))

    events = []
    for row in rows:
        events.extend(_extract_tempo_from_row(row, page_fills, ref_high, space))

    tempos = {}
    last_mi = len(edges) - 2
    for anchor_x, bpm, ref_unit in sorted(events, key=lambda item: item[0]):
        target_mi = None
        if anchor_x < edges[0] - 0.6 * space and anchor_x >= edges[0] - 2.0 * space:
            target_mi = 0
        else:
            for mi in range(len(edges) - 1):
                left, right = edges[mi], edges[mi + 1]
                r_limit = right + 0.6 * space if mi == last_mi else right - 0.2 * space
                if left - 0.6 * space <= anchor_x < r_limit:
                    target_mi = mi
                    break
        if target_mi is not None:
            tempos[target_mi] = (bpm, ref_unit)
    return tempos


def printed_system(page, tab, edges, meter, previous):
    """Read one outlined staff in PDF coordinates and return ordered (meter, beats) pairs."""
    meter = normalize_meter(meter)
    low = tab["ys"][0]
    space = (tab["ys"][-1] - low) / 5
    marks = staff_marks(page, tab, low, space)
    stems = staff_stems(page, low, space)
    arcs = _printed_arcs(page, tab, marks, low, space)
    chords = group_chords(tab, stems, arcs, space)
    notes = [(x, n) for x, ns in chords.items() for n in ns]
    mark_slides(page, tab, notes, space)
    mark_slurs(arcs, notes, space)
    beams = staff_beams(marks, min_width=0.55)
    flags = [m for m in marks if -2.8 < m.y < -2.45 and 1.9 < m.height < 2.4 and m.width < 1]
    dots = [m for m in marks if .19 < m.width < .32 and .19 < m.height < .32]
    waves = _staff_waves(marks)
    rests = printed_rests(marks, dots, space)
    tuplets = printed_tuplets(page, low, space)
    signatures = staff_time_signatures(page, tab, space)
    rests = [
        (rx, rb) for rx, rb in rests
        if not any(-0.4 * space <= rx - sx <= 1.6 * space for sx, _ in signatures)
    ]
    flag_tol = 0.2 * space
    wave_pad = 0.16 * space
    result = []
    for left, right in zip(edges, edges[1:]):
        for x, value in signatures:
            if left - 0.2 * space <= x < right:
                meter = value
        events = []
        for x, b in rests:
            if left <= x < right:
                if b.get("_whole_rest"):
                    for rb in full_measure_rests(meter):
                        events.append((x, rb))
                else:
                    events.append((x, b))
        for x, ns in chords.items():
            if not left <= x < right:
                continue
            dur = stem_duration(x, stems, beams, any(abs(m.x - x) < flag_tol for m in flags), space)
            if x in stems and any(0 < m.x - x < space and m.y < -1.5 for m in dots):
                dur *= 1.5
            for n in ns:
                if any(w.x - wave_pad <= x < w.right - wave_pad for w in waves):
                    n["vibrato"] = True
            events.append((x, {"dur": dur, "notes": ns}))
        events.sort(key=lambda pair: pair[0])
        for tx0, tx1, tnum, tden in tuplets:
            if tx0 >= left - 0.5 * space and tx1 <= right + 0.5 * space:
                group = [b for bx, b in events if tx0 - 0.35 * space <= bx <= tx1 + 0.35 * space]
                if len(group) >= 2:
                    for b in group:
                        b["tuplet"] = (tnum, tden)
        beats = [b for _, b in events]
        if not beats:
            beats = full_measure_rests(meter)
        # A bracketed continuation may cross a system or page break.
        for beat in beats:
            link_ghost_ties(beat["notes"], previous, inherit_dead=True)
        result.append((meter, beats))
    glyphs = [g for g in page.get("glyphs", ()) if low - space < g["y"] < tab["ys"][-1] + 5 * space]
    apply_bends(page, glyphs, chords, tab["ys"], space)
    return result


# --------------------------------------------------------------------------
# paired standard staff + TAB rhythm recovery
# --------------------------------------------------------------------------
def _is_std_beam(pts, s_sp):
    """识别五线谱 4 顶点水平/倾斜平行四边形符杠，返回 (x0, x1, y0, y1) 或 None。"""
    if len(pts) not in (4, 5):
        return None
    uniq = pts[:-1] if len(pts) == 5 and pts[0] == pts[-1] else pts
    if len(uniq) != 4:
        return None
    by_x = sorted(uniq, key=lambda p: p[0])
    lx0, lx1 = by_x[0][0], by_x[1][0]
    rx0, rx1 = by_x[2][0], by_x[3][0]
    if abs(lx1 - lx0) > 0.18 * s_sp or abs(rx1 - rx0) > 0.18 * s_sp:
        return None
    w = (rx0 + rx1) / 2.0 - (lx0 + lx1) / 2.0
    if w < 0.55 * s_sp:
        return None
    lt = abs(by_x[1][1] - by_x[0][1])
    rt = abs(by_x[3][1] - by_x[2][1])
    if not (0.32 * s_sp <= lt <= 0.68 * s_sp and 0.32 * s_sp <= rt <= 0.68 * s_sp):
        return None
    return (min(lx0, lx1), max(rx0, rx1), min(p[1] for p in uniq), max(p[1] for p in uniq))


def _count_horizontal_dots(dots_list, s_sp):
    """按同行最大横向点数统计单附点(1)与复附点(2)，区分和弦竖排单附点。"""
    if not dots_list:
        return 0
    rows = []
    for dt in sorted(dots_list, key=lambda item: item["cy"]):
        if rows and abs(dt["cy"] - rows[-1][0]["cy"]) < 0.45 * s_sp:
            rows[-1].append(dt)
        else:
            rows.append([dt])
    return max(len(r) for r in rows)


def read_paired_standard_system(page, tab, std_staff, edges, meter, previous):
    """从六线谱正上方配对的标准五线谱恢复节奏与延音，返回 [(meter, beats), ...]。"""
    meter = normalize_meter(meter)
    ys = tab["ys"]
    low, high = ys[0], ys[-1]
    space = (high - low) / 5.0
    s_ys = std_staff["ys"]
    s_lo, s_hi = s_ys[0], s_ys[-1]
    s_sp = std_staff["space"]

    marks = staff_marks(page, tab, low, space)
    arcs = _printed_arcs(page, tab, marks, low, space)
    signatures = staff_time_signatures(page, tab, space, std_staff=std_staff)
    tab_tuplets = printed_tuplets(page, low, space)
    waves = _staff_waves(marks)

    # 1) 提取五线谱区填充路径（符杠、符头、符尾、休止、附点）并计算几何特征
    raw_fills = []
    beams = []
    y_band_lo = high + 0.15 * space
    y_band_hi = s_hi + 8.5 * s_sp
    for pts, col in page.get("fills", ()):
        if col == (255, 255, 255) or len(pts) < 3:
            continue
        xs, ys_p = zip(*pts)
        mx0, mx1, my0, my1 = min(xs), max(xs), min(ys_p), max(ys_p)
        if not (my0 > y_band_lo and my1 < y_band_hi):
            continue
        b = _is_std_beam(pts, s_sp)
        if b is not None:
            beams.append(b)
            continue
        area = (mx1 - mx0) * (my1 - my0)
        raw_fills.append({
            "pts": pts,
            "x0": mx0, "x1": mx1, "y0": my0, "y1": my1,
            "cx": (mx0 + mx1) / 2.0, "cy": (my0 + my1) / 2.0,
            "w": (mx1 - mx0) / s_sp, "h": (my1 - my0) / s_sp,
            "y_rel": (my0 - s_lo) / s_sp,
            "area": area,
            "solid": _poly_area(pts) / max(1e-6, area),
            "holes": [],
        })

    # 2) 基于嵌套内孔与面积实心占比识别全/二分/实心符头（零顶点数硬编码）
    pad = 0.08 * s_sp
    nested_ids = set()
    for f in raw_fills:
        for c in raw_fills:
            if c is f:
                continue
            if (c["w"] > 0.15 and c["h"] > 0.15
                    and c["x0"] >= f["x0"] - pad and c["x1"] <= f["x1"] + pad
                    and c["y0"] >= f["y0"] - pad and c["y1"] <= f["y1"] + pad
                    and c["area"] < 0.75 * f["area"]):
                f["holes"].append(c)
                nested_ids.add(id(c))

    heads = []
    for f in raw_fills:
        if id(f) in nested_ids:
            continue
        has_head_hole = any(c["w"] > 0.5 and c["h"] > 0.4 for c in f["holes"])
        is_hollow = has_head_hole or (
            f["solid"] < 0.36 and not _point_in_poly(f["cx"], f["cy"], f["pts"])
        )
        if 1.45 < f["w"] < 2.1 and 0.8 < f["h"] < 1.2 and is_hollow:
            heads.append((f["cx"], f["x0"], f["x1"], f["cy"], "whole"))
            nested_ids.add(id(f))
        elif 0.95 < f["w"] < 1.48 and 0.78 < f["h"] < 1.22:
            kind = "half" if is_hollow else "solid"
            heads.append((f["cx"], f["x0"], f["x1"], f["cy"], kind))
            nested_ids.add(id(f))

    # 2.5) 兼容 SMuFL 字形绘制的五线谱符头/休止符/符尾/附点
    flags, rests, dots = [], [], []
    for g in page.get("glyphs", ()):
        if not (y_band_lo < g["y"] < y_band_hi and tab["x0"] - 0.5 * space <= g["x"] <= tab["x1"] + 0.5 * space):
            continue
        ch = g["ch"]
        if ch in _SMUFL_NOTEHEADS:
            kind = _SMUFL_NOTEHEADS[ch]
            w_est = (1.6 if kind == "whole" else 1.18) * s_sp
            heads.append((g["x"] + 0.5 * w_est, g["x"], g["x"] + w_est, g["y"], kind))
        elif ch in _SMUFL_STD_RESTS:
            rests.append(({"x0": g["x"], "x1": g["x"] + s_sp, "cy": g["y"]}, _SMUFL_STD_RESTS[ch]))
        elif ch in SMUFL_FLAGS_UP or ch in SMUFL_FLAGS_DOWN:
            lvl = SMUFL_FLAGS_UP.get(ch) or SMUFL_FLAGS_DOWN[ch]
            flags.append({"x0": g["x"], "x1": g["x"] + s_sp, "y0": g["y"] - 2 * s_sp, "y1": g["y"] + 2 * s_sp, "h": 3.0, "levels": lvl})
        elif ch == "\ue1e7":
            dots.append({"x0": g["x"], "cy": g["y"]})

    # 3) 前置提取贴近非全音符符头边缘的竖线符干
    stems = []
    for (x1, y1), (x2, y2), _, _ in page.get("segs", ()):
        if abs(x1 - x2) >= 0.35:
            continue
        lo, hi = min(y1, y2), max(y1, y2)
        if not (lo > y_band_lo and hi < y_band_hi and hi - lo > 1.5 * s_sp):
            continue
        if any(
            (abs(x1 - hx0) < 0.35 * s_sp or abs(x1 - hx1) < 0.35 * s_sp)
            and lo - 0.8 * s_sp <= hcy <= hi + 0.8 * s_sp
            for _, hx0, hx1, hcy, hk in heads if hk != "whole"
        ):
            stems.append((x1, lo, hi))

    # 4) 从剩余无内孔图形中按拓扑与几何特征识别符尾、休止符、附点（自然排除含内孔的升降还原号）
    for f in raw_fills:
        if id(f) in nested_ids or f["holes"]:
            continue
        w, h, solid, y_rel = f["w"], f["h"], f["solid"], f["y_rel"]
        near_stem = any(
            (abs(f["x0"] - sx) < 0.35 * s_sp or abs(f["x1"] - sx) < 0.35 * s_sp)
            and f["y0"] <= shi + 0.6 * s_sp and f["y1"] >= slo - 0.6 * s_sp
            for sx, slo, shi in stems
        )
        if near_stem and 0.65 < w < 1.65 and 1.8 < h < 5.2 and solid < 0.38:
            flags.append(f)
        elif not near_stem and 0.85 < w < 1.55 and 3.55 <= h < 4.50 and -0.8 < y_rel < 1.6:
            rests.append((f, "32nd"))
        elif not near_stem and 0.75 < w < 1.35 and 2.85 < h < 3.55 and -0.4 < y_rel < 2.2:
            rests.append((f, "quarter"))
        elif not near_stem and 0.80 < w < 1.45 and 2.20 < h <= 2.85 and -0.4 < y_rel < 2.2:
            rests.append((f, "16th"))
        elif not near_stem and 0.72 < w < 1.25 and 1.40 < h < 2.05 and 0.2 < y_rel < 2.6:
            rests.append((f, "eighth"))
        elif not near_stem and 0.85 < w < 1.40 and 0.38 < h < 0.78 and 1.75 < y_rel < 2.85:
            rests.append((f, "half" if y_rel < 2.25 else "whole"))
        elif 0.18 < w < 0.52 and 0.18 < h < 0.52 and 0.75 <= w / h <= 1.35 and solid >= 0.38:
            dots.append(f)

    # 连音数字（支持 2..9 连音，排除两位数、跳房子 "1."/"2." 或 "Chorus 2" 等相邻文本字符）
    all_band_glyphs = [
        g for g in page.get("glyphs", ())
        if high + 0.3 * space < g["y"] < s_hi + 7.0 * s_sp
    ]
    tri_glyphs = [
        g for g in all_band_glyphs
        if g.get("size", 0) > 1.05 * space
        and g["ch"] in "23456789"
        and not any(
            o is not g and abs(o["y"] - g["y"]) < 0.45 * s_sp
            and (
                (abs(o["x"] - g["x"]) < 1.1 * s_sp and (o["ch"].isdigit() or o["ch"] == "."))
                or (abs(o["x"] - g["x"]) < 2.5 * s_sp and o["ch"].isalpha())
            )
            for o in all_band_glyphs
        )
    ]
    std_hsegs = [
        (min(x1, x2), max(x1, x2), (y1 + y2) / 2.0)
        for (x1, y1), (x2, y2), _, _ in page.get("segs", ())
        if abs(y1 - y2) <= max(0.35, 0.06 * s_sp)
        and high + 0.3 * space < (y1 + y2) / 2.0 < s_hi + 7.0 * s_sp
        and 0.4 * s_sp <= abs(x2 - x1) < 12.0 * s_sp
    ]

    all_bound_chords = {}
    all_bound_notes = []
    result = []
    for left, right in zip(edges, edges[1:]):
        for sx, sm in signatures:
            if left - 0.2 * space <= sx < right:
                meter = sm

        bar_heads = [hd for hd in heads if left <= hd[0] < right]
        bar_stems = sorted([st for st in stems if left <= st[0] < right], key=lambda s: s[0])
        bar_beams = [bm for bm in beams if bm[0] >= left - 0.3 * s_sp and bm[1] <= right + 0.3 * s_sp]
        bar_rests = [(rf, rk) for rf, rk in rests if left <= rf["x0"] < right]
        bar_dots = [dt for dt in dots if left <= dt["x0"] < right]

        # 按共享符干聚合符头（自动合并二度音程错位符头）
        stem_groups = []
        for st in bar_stems:
            if stem_groups and abs(st[0] - stem_groups[-1][0]) < 0.3 * s_sp:
                sx, slo, shi = stem_groups[-1]
                stem_groups[-1] = (sx, min(slo, st[1]), max(shi, st[2]))
            else:
                stem_groups.append(st)

        slots = []
        used_head_idx = set()
        for st in stem_groups:
            sx, slo, shi = st
            attached = []
            for hi_idx, hd in enumerate(bar_heads):
                if hi_idx in used_head_idx or hd[4] == "whole":
                    continue
                if ((abs(sx - hd[1]) < 0.35 * s_sp or abs(sx - hd[2]) < 0.35 * s_sp)
                        and slo - 0.8 * s_sp <= hd[3] <= shi + 0.8 * s_sp):
                    attached.append(hd)
                    used_head_idx.add(hi_idx)
            if attached:
                slots.append({
                    "x": sum(h[0] for h in attached) / len(attached),
                    "heads": attached,
                    "stem": st,
                })

        # 剩余无符干仅保留全音符（忽略高空延长记号或装饰孤立圆圈）
        rem_whole = [
            hd for idx_h, hd in enumerate(bar_heads)
            if idx_h not in used_head_idx and hd[4] == "whole"
        ]
        whole_groups = []
        for hd in sorted(rem_whole, key=lambda it: it[0]):
            if whole_groups and abs(hd[0] - whole_groups[-1][-1][0]) < 1.65 * s_sp:
                whole_groups[-1].append(hd)
            else:
                whole_groups.append([hd])
        for wg in whole_groups:
            slots.append({
                "x": sum(h[0] for h in wg) / len(wg),
                "heads": wg,
                "stem": None,
            })
        slots.sort(key=lambda s: s["x"])

        # 附点归属（左侧最近合法槽位或休止符）
        dot_targets = []
        for idx_s, sl in enumerate(slots):
            dot_targets.append(("head", idx_s, max(h[2] for h in sl["heads"]), [h[3] for h in sl["heads"]]))
        for idx_r, (rf, _rk) in enumerate(bar_rests):
            dot_targets.append(("rest", idx_r, rf["x1"], [rf["cy"]]))
        assigned_dots = {}
        for dt in sorted(bar_dots, key=lambda item: item["x0"]):
            cands_t = []
            for kind_t, idx_t, tx1, tcys in dot_targets:
                dx = dt["x0"] - tx1
                if 0 < dx < 2.2 * s_sp and any(abs(dt["cy"] - cy) < 1.2 * s_sp for cy in tcys):
                    cands_t.append((dx, kind_t, idx_t))
            if cands_t:
                _, kt, it = min(cands_t, key=lambda item: item[0])
                assigned_dots.setdefault((kt, it), []).append(dt)

        # 聚合本小节六线谱品位簇并匹配至五线谱槽位
        bar_tab_notes = [n for n in tab["notes"] if left - 0.16 * space <= n["x"] < right]
        tab_clusters = []
        for note in sorted(bar_tab_notes, key=lambda item: item["x"]):
            if tab_clusters and abs(note["x"] - tab_clusters[-1][0]) < 0.35 * space:
                tab_clusters[-1][1].append(note)
            else:
                tab_clusters.append([note["x"], [note]])

        slot_notes = [[] for _ in slots]
        matched_tab = set()
        matched_slot = set()
        pairs = sorted(
            (
                (abs(tx - sl["x"]), ti, si)
                for ti, (tx, _) in enumerate(tab_clusters)
                for si, sl in enumerate(slots)
                if abs(tx - sl["x"]) <= 1.35 * space
            ),
            key=lambda item: item[0],
        )
        for _, ti, si in pairs:
            if ti in matched_tab or si in matched_slot:
                continue
            matched_tab.add(ti)
            matched_slot.add(si)
            slot_notes[si].extend(tab_clusters[ti][1])
        # 防丢音：未配对的 TAB 音符并入距离最近的槽位
        if slots:
            for ti, (tx, tns) in enumerate(tab_clusters):
                if ti not in matched_tab:
                    nearest_si = min(range(len(slots)), key=lambda idx: abs(slots[idx]["x"] - tx))
                    slot_notes[nearest_si].extend(tns)

        evs = []
        for idx_r, (rf, rk) in enumerate(bar_rests):
            if rk == "whole":
                for rb in full_measure_rests(meter):
                    evs.append((rf["x0"], rb))
                continue
            rdur = {"quarter": 1.0, "eighth": 0.5, "16th": 0.25, "32nd": 0.125, "half": 2.0}[rk]
            dc = _count_horizontal_dots(assigned_dots.get(("rest", idx_r), []), s_sp)
            if dc == 1:
                rdur *= 1.5
            elif dc >= 2:
                rdur *= 1.75
            evs.append((rf["x0"], {"dur": rdur, "notes": []}))

        wave_pad = 0.16 * space
        for idx_s, sl in enumerate(slots):
            shds = sl["heads"]
            st = sl["stem"]
            if st is None or any(h[4] == "whole" for h in shds):
                dur = 4.0
            else:
                sx, slo, shi = st
                levels = sum(
                    1 for bx0, bx1, by0, by1 in bar_beams
                    if bx0 - 0.3 * s_sp <= sx <= bx1 + 0.3 * s_sp
                    and by0 <= shi + 0.5 * s_sp and by1 >= slo - 0.5 * s_sp
                )
                if levels == 0:
                    near_fl = [
                        fl for fl in flags
                        if abs(fl["x0"] - sx) < 0.4 * s_sp
                        and fl["y0"] <= shi + 0.5 * s_sp and fl["y1"] >= slo - 0.5 * s_sp
                    ]
                    if near_fl:
                        levels = max(
                            fl["levels"] if "levels" in fl else (3 if fl["h"] > 4.6 else (2 if fl["h"] > 3.7 else 1))
                            for fl in near_fl
                        )
                if levels > 0:
                    dur = 0.5 ** levels
                else:
                    dur = 2.0 if any(h[4] == "half" for h in shds) else 1.0
            dc = _count_horizontal_dots(assigned_dots.get(("head", idx_s), []), s_sp)
            if dc == 1:
                dur *= 1.5
            elif dc >= 2:
                dur *= 1.75

            ns = slot_notes[idx_s]
            evs.append((sl["x"], {"dur": dur, "notes": ns, "_slot_x": sl["x"]}))

        evs.sort(key=lambda pair: pair[0])

        # 按时间顺序补齐隐藏品位延音（五线谱有音符头但下方 TAB 留白且有前拍延音）
        local_prev = dict(previous)
        for ex, beat in evs:
            slot_x = beat.pop("_slot_x", None)
            if slot_x is None:
                local_prev.clear()
                continue
            if not beat["notes"] and local_prev:
                arc_strings = {
                    _arc_string(ay_norm, ah_norm)
                    for ax0, ax1, ay_norm, ah_norm in arcs
                    if ax0 < slot_x and -0.25 * space <= slot_x - ax1 <= 1.5 * space
                }
                arc_strings.discard(None)
                target_strings = arc_strings if arc_strings else set(local_prev.keys())
                for s_num in sorted(target_strings):
                    prior = local_prev.get(s_num)
                    if prior is not None:
                        beat["notes"].append(dict(prior, x=slot_x, ghost=True))
            for n in beat["notes"]:
                if any(w.x - wave_pad <= n["x"] < w.right - wave_pad for w in waves):
                    n["vibrato"] = True
            if beat["notes"]:
                local_prev = {n["string"]: n for n in beat["notes"]}
                all_bound_chords[slot_x] = beat["notes"]
                for n in beat["notes"]:
                    all_bound_notes.append((n["x"], n))

        # 连音组标记（五线谱 2..9 连音数字与 TAB 下方括弧）
        for tg in tri_glyphs:
            if not (left <= tg["x"] < right):
                continue
            grp = None
            left_wings = [
                (lx0, lx1, ly) for lx0, lx1, ly in std_hsegs
                if tg["y"] - 0.5 * s_sp <= ly <= tg["y"] + 1.5 * s_sp
                and 0 <= tg["x"] - lx1 <= 1.8 * s_sp and lx0 >= left - 0.5 * s_sp
            ]
            right_wings = [
                (rx0, rx1, ry) for rx0, rx1, ry in std_hsegs
                if tg["y"] - 0.5 * s_sp <= ry <= tg["y"] + 1.5 * s_sp
                and 0 <= rx0 - tg["x"] <= 2.4 * s_sp and rx1 <= right + 0.5 * s_sp
            ]
            wing_pairs = [
                ((tg["x"] - lx1) + (rx0 - tg["x"]), lx0, rx1)
                for lx0, lx1, ly in left_wings
                for rx0, rx1, ry in right_wings
                if abs(ly - ry) <= 0.35 * s_sp
            ]
            if wing_pairs:
                _, bx0, bx1 = min(wing_pairs, key=lambda item: item[0])
                grp = [b for ex, b in evs if bx0 - 0.8 * space <= ex <= bx1 + 0.8 * space]
            else:
                cover = [
                    bm for bm in bar_beams
                    if bm[0] - 0.5 * s_sp <= tg["x"] <= bm[1] + 0.5 * s_sp
                    and min(abs(tg["y"] - bm[2]), abs(tg["y"] - bm[3])) <= 7.0 * s_sp
                ]
                if cover:
                    bx0 = min(bm[0] for bm in cover)
                    bx1 = max(bm[1] for bm in cover)
                    grp = [b for ex, b in evs if bx0 - 0.8 * space <= ex <= bx1 + 0.8 * space]
            if grp and len(grp) >= 2:
                t_ratio = _TUPLET_RATIOS.get(int(tg["ch"]), (3, 2))
                for b in grp:
                    b["tuplet"] = t_ratio
        for tx0, tx1, tnum, tden in tab_tuplets:
            if tx0 >= left - 0.5 * space and tx1 <= right + 0.5 * space:
                grp = [b for bx, b in evs if tx0 - 0.35 * space <= bx <= tx1 + 0.35 * space]
                if len(grp) >= 2:
                    for b in grp:
                        b["tuplet"] = (tnum, tden)

        beats = [b for _, b in evs] if evs else full_measure_rests(meter)
        for beat in beats:
            link_ghost_ties(beat["notes"], previous, inherit_dead=True)
        result.append((meter, beats))

    mark_slides(page, tab, all_bound_notes, space)
    mark_slurs(arcs, all_bound_notes, space)
    glyphs = [g for g in page.get("glyphs", ()) if low - space < g["y"] < high + 5 * space]
    apply_bends(page, glyphs, all_bound_chords, ys, space)
    return result


# --------------------------------------------------------------------------
# SMuFL glyph staves and top-staff annotations
# --------------------------------------------------------------------------
def annotate_top_staff(page, tab, measures, std_staff=None):
    """Attach printed chord names and boxed rehearsal letters to the score."""
    space = (tab["ys"][-1] - tab["ys"][0]) / 5
    high = std_staff["ys"][-1] if std_staff is not None else tab["ys"][-1]
    glyphs = [g for g in page["glyphs"] if high + space < g["y"] < high + 8 * space
              and tab["x0"] <= g["x"] <= tab["x1"]]
    pad_x = 0.2 * space
    bar_pad = 0.35 * space
    for x, y, w, h, _ in page["rects"]:
        if not (high + space < y < high + 7 * space and space < h < 2 * space and w < 5 * space):
            continue
        label = "".join(g["ch"] for g in glyphs if x - pad_x <= g["x"] < x + w and y < g["y"] < y + h).strip()
        if re.fullmatch(r"[A-Z][A-Z0-9'′]?", label):
            for m in measures:
                if m["x0"] - bar_pad <= x < m["x1"] - bar_pad:
                    m["section"] = label
                    break
    # Chord names in this layout are ~1.25*space text with separate music-font accidentals.
    groups = []
    for g in sorted((g for g in glyphs if 1.05 * space <= g["size"] <= 1.45 * space), key=lambda g: g["x"]):
        if not groups or g["x"] - groups[-1][-1]["x"] > 1.1 * space:
            groups.append([])
        groups[-1].append(g)
    beats = [(b.get("x", b["notes"][0]["x"] if b["notes"] else None), b)
             for m in measures for b in m["beats"] if not b.get("grace")]
    for group in groups:
        text = "".join(g["ch"] for g in group)
        text = re.sub("\ue260+", "♭", text)
        text = re.sub("\ue262+", "♯", text)
        if not re.fullmatch(r"[A-G][♭♯]?(?:m|maj|dim|aug|sus|add|[0-9])*(?:/[A-G][♭♯]?)?", text):
            continue
        center = (group[0]["x"] + group[-1]["x"]) / 2 + 0.35 * space
        choices = [(abs(x - center), b) for x, b in beats if x is not None]
        if choices:
            gap, beat = min(choices, key=lambda p: p[0])
            if gap < 1.3 * space:
                beat["chord_text"] = text


def staff_arcs(page, low, high, space):
    # The filled tie outline has a forward and a return curve. Read it once.
    y_tol = max(0.1, 0.02 * space)
    return [(x, u, y, cy - y) for (x, y), (_, cy), _, (u, v) in page["beziers"]
            if u > x and abs(y - v) < y_tol and low - space < y < high + space]


def hidden_strings(arcs, start, end, previous, ys, space):
    tol = 0.2 * space
    for string, prior in previous.items():
        line = ys[6 - string]
        for left, right, y, height in arcs:
            # An arc can touch the stem or stop at the edge of a fret label.
            gap = (y - line) * (1 if height > 0 else -1)
            if (-.14 * space < gap < .65 * space and
                    -tol <= left - start <= 1.35 * space and -tol <= end - right <= 1.35 * space):
                yield {"string": string, "text": prior["text"], "ghost": True, "x": end}
                break


def apply_slurs(arcs, chords, ys, space):
    tol = 0.2 * space
    for left, right, y, height in arcs:
        if abs(height) < space:
            continue
        for string in range(1, 7):
            if abs(y - ys[6 - string]) > .6 * space:
                continue
            chain = [(x, n) for x, notes in sorted(chords.items()) if left - tol < x < right + tol
                     for n in notes if n["string"] == string]
            if not chain or abs(chain[0][0] - left) > tol or abs(chain[-1][0] - right) > tol:
                continue
            for (_, a), (_, b) in zip(chain, chain[1:]):
                if a["text"] != b["text"]:
                    a["hopo_origin"] = b["hopo_dest"] = True


def apply_slides(page, chords, ys, space):
    for (x, y), (u, v), width, _ in page["segs"]:
        if u < x:
            x, u, y, v = u, x, v, y
        rise = abs(v - y) / space
        if not (.55 < width < .9 and .2 * space < u - x and .42 < rise < .76):
            continue
        string = min(range(1, 7), key=lambda s: abs(ys[6 - s] - (y + v) / 2))
        if abs(ys[6 - string] - (y + v) / 2) > .15 * space:
            continue
        ns = [(nx, n) for nx, notes in chords.items() for n in notes if n["string"] == string]
        left = max(((nx, n) for nx, n in ns if 0 < x - nx < 1.8 * space), default=None, key=lambda p: p[0])
        right = min(((nx, n) for nx, n in ns if 0 < nx - u < 1.8 * space), default=None, key=lambda p: p[0])
        if rise < .56 and left and right:
            left[1]["slide"] = 1  # Slide between two printed frets.
        elif rise >= .56:
            if right and (not left or right[0] - u < x - left[0]):
                right[1]["slide"] = right[1].get("slide", 0) | (16 if v > y else 32)
            elif left:
                left[1]["slide"] = left[1].get("slide", 0) | (8 if v > y else 4)


def _has_text_tab_clef(glyphs, tab, low, high, space):
    """检查谱表左端是否存在竖排 T / A / B 文字谱号。"""
    cands = [
        g for g in glyphs
        if g.get("ch") in ("T", "A", "B")
        and tab["x0"] - 0.5 * space <= g["x"] <= tab["x0"] + 5.0 * space
        and low - 0.3 * space <= g["y"] <= high + 0.3 * space
    ]
    ts = [g for g in cands if g["ch"] == "T"]
    as_ = [g for g in cands if g["ch"] == "A"]
    bs = [g for g in cands if g["ch"] == "B"]
    for t in ts:
        for a in as_:
            if abs(a["x"] - t["x"]) > 0.6 * space or not (t["y"] > a["y"]):
                continue
            for b in bs:
                if abs(b["x"] - t["x"]) <= 0.6 * space and a["y"] > b["y"]:
                    return True
    return False


def read_glyph_system(page, tab, edges, previous, meters=None):
    ys = tab["ys"]
    low, high = ys[0], ys[-1]
    space = (high - low) / 5
    glyphs = [g for g in page["glyphs"] if low - 3 * space < g["y"] < high + 5 * space]
    has_smufl_clef = any(g["ch"] == TAB_CLEF and low < g["y"] < high for g in glyphs)
    marks = staff_marks(page, tab, low, space)
    if not has_smufl_clef:
        if not _has_text_tab_clef(glyphs, tab, low, high, space):
            previous.clear()
            return None
        has_smufl_symbol = any(
            len(g["ch"]) == 1 and 0xE000 <= ord(g["ch"]) <= 0xF8FF for g in glyphs
        )
        outline_dots = [m for m in marks if .19 < m.width < .32 and .19 < m.height < .32]
        outline_flags = [m for m in marks if -2.8 < m.y < -2.45 and 1.9 < m.height < 2.4 and m.width < 1]
        if not has_smufl_symbol and (printed_rests(marks, outline_dots, space) or outline_flags):
            previous.clear()
            return None
    stems = {x: length for x, length in staff_stems(page, low, space).items()
             if tab["x0"] <= x <= tab["x1"]}
    beams = staff_beams(marks, min_width=.6)
    flags = [
        (g["x"], SMUFL_FLAGS_DOWN[g["ch"]]) for g in glyphs
        if g["ch"] in SMUFL_FLAGS_DOWN and g["y"] < low
    ] + [
        (g["x"], SMUFL_FLAGS_UP[g["ch"]]) for g in glyphs
        if g["ch"] in SMUFL_FLAGS_UP and low - 3 * space < g["y"] < high + 3 * space
    ]
    dots = sorted(g["x"] for g in glyphs if g["ch"] == "\ue1e7" and g["y"] < low)
    digits = [g for g in glyphs if g["ch"].isdigit() and low - 0.5 * space < g["y"] < high + 0.2 * space]
    sizes = Counter(g["size"] for g in digits)
    main_size = sizes.most_common(1)[0][0] if sizes else 0
    small = [g for g in digits if g["size"] < main_size * .92]
    stem_tol = 0.35 * space
    grace_y_tol = 0.5 * space
    flag_tol = 0.2 * space
    chords, graces = {}, set()
    originals = []
    for source in tab["notes"]:
        x = source["x"]
        stem = min(stems, key=lambda k: abs(k - x), default=x)
        anchor = stem if abs(stem - x) <= stem_tol else x
        if anchor not in stems and any(abs(g["x"] - x) <= .65 * space
                                       and abs(g["y"] - ys[6 - source["string"]]) < grace_y_tol for g in small):
            graces.add(anchor)
        note = source.copy()
        chords.setdefault(anchor, []).append(note)
        originals.append((source, note))
    rests = {}
    rest_chars = {}
    for g in glyphs:
        if g["ch"] in RESTS and low <= g["y"] <= high:
            stem = min(stems, key=lambda k: abs(k - g["x"]), default=g["x"])
            x = stem if abs(stem - g["x"]) < .65 * space else g["x"]
            rests[x] = RESTS[g["ch"]]
            rest_chars[x] = g["ch"]
    arcs = staff_arcs(page, low, high, space)
    slots = sorted(stems.keys() | chords.keys() | rests.keys())
    bars = []
    prior_x = None
    for mi, (left, right) in enumerate(zip(edges, edges[1:])):
        cur_meter = normalize_meter(meters[mi]) if meters and mi < len(meters) else (4, 4)
        beats = []
        bar_slots = [x for x in slots if left <= x < right]
        for idx_x, x in enumerate(bar_slots):
            next_x = bar_slots[idx_x + 1] if idx_x + 1 < len(bar_slots) else right
            if x not in rests and x not in chords and prior_x is not None:
                hidden = list(hidden_strings(arcs, prior_x, x, previous, ys, space))
                if hidden:
                    chords[x] = hidden
            notes = chords.get(x, [])
            if x in rests:
                if rest_chars.get(x) == "\ue4e3" and not any(0 < d - x < min(space, next_x - x) for d in dots):
                    link_ghost_ties(notes, previous)
                    prior_x = x
                    for rb in full_measure_rests(cur_meter):
                        beats.append({"x": x, **rb})
                    continue
                duration = rests[x]
            elif not notes:
                # An unknown symbol on a stem needs the existing fallback.
                duration = 0
            elif x in graces:
                beats.append({"grace": True, "dur": .125, "notes": notes})
                continue
            else:
                flag_level = max((lvl for fx, lvl in flags if abs(fx - x) < flag_tol), default=0)
                duration = stem_duration(x, stems, beams, flag_level, space)
            dot1 = next((d for d in dots if 0 < d - x < min(space, next_x - x)), None)
            if dot1 is not None:
                has_dot2 = any(0 < d - dot1 < 0.7 * space and d < next_x for d in dots)
                duration *= 1.75 if has_dot2 else 1.5
            link_ghost_ties(notes, previous)
            prior_x = x
            beats.append({"x": x, "dur": duration, "notes": notes})
        if not beats:
            previous.clear()
            prior_x = None
        bars.append(beats)
    apply_slurs(arcs, chords, ys, space)
    apply_slides(page, chords, ys, space)
    apply_bends(page, glyphs, chords, ys, space)
    for g in glyphs:
        if g["ch"] == "\ue4a2" and high < g["y"] < high + 2 * space:
            for x, notes in chords.items():
                if abs(x - g["x"]) < space / 2:
                    for n in notes:
                        n["staccato"] = True
        if g["ch"] == "\uead8" and high < g["y"] < high + 2 * space:
            for x, notes in chords.items():
                if -space / 4 < g["x"] - x < space:
                    for n in notes:
                        n["vibrato"] = True
    # A bar can need spacing-based rhythm while its printed techniques are clear.
    for original, note in originals:
        for effect in (
            "bend",
            "slide",
            "vibrato",
            "staccato",
            "tie_origin",
            "tie_dest",
            "hopo_origin",
            "hopo_dest",
        ):
            if effect in note:
                original[effect] = note[effect]
    return bars
