"""共享音乐符号常量、基础几何原语与通用谱表辅助函数。"""
from dataclasses import dataclass
import re

from ..layout import tab_space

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


@dataclass
class Mark:
    x: float
    right: float
    y: float
    width: float
    height: float
    points: int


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


def _staff_waves(marks, n_strings=6):
    """过滤谱表上方颤音波浪线标记（放宽尺寸与顶点数窗口，并随弦数自适应纵坐标）。"""
    top_norm = max(1, n_strings - 1)
    return [
        m for m in marks
        if (top_norm - 0.2) < m.y < (top_norm + 3.5)
        and 0.60 < m.width < 1.25 and 0.24 < m.height < 0.60 and m.points >= 6
    ]


def staff_marks(page, tab, low, space):
    marks = []
    top_norm = max(1, len(tab.get("ys", ())) - 1) if tab.get("ys") else 5
    for path, color in page["fills"]:
        if color == (255, 255, 255):
            continue
        xs, ys = zip(*path)
        y = (min(ys) - low) / space
        if -3 < y < top_norm + 3 and min(xs) >= tab["x0"] and max(xs) <= tab["x1"] + 0.35 * space:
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


def _arc_string(y_norm, height_norm, n_strings=6):
    """根据弧线归一化纵坐标及弯曲方向映射归属弦号（1..n_strings），未命中返回 None。"""
    max_idx = max(1, n_strings - 1)
    if height_norm > 0.05:
        cands = [idx for idx in range(n_strings) if -0.18 <= y_norm - idx <= 0.72]
        return n_strings - max(cands) if cands else None
    if height_norm < -0.05:
        cands = [idx for idx in range(n_strings) if -0.18 <= idx - y_norm <= 0.72]
        return n_strings - min(cands) if cands else None
    idx = round(y_norm)
    if 0 <= idx <= max_idx and abs(y_norm - idx) < 0.15:
        return n_strings - idx
    return None


def annotate_top_staff(page, tab, measures, std_staff=None):
    """Attach printed chord names and boxed rehearsal letters to the score."""
    space = tab_space(tab)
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
