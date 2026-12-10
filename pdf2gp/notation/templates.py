"""矢量轮廓数字/TAB 符号的多原型 12×16 点阵模板与分类器。"""
from ..layout import tab_space
from .common import _point_in_poly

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

# 无衬线数字及 TAB 符号补充原型（12x16），与衬线原型共同组成多原型模板库
_EXTRA_TEMPLATES_RAW = {
    0: (
        (
            "...######...",
            "..########..",
            ".###....###.",
            "###......###",
            "###......###",
            "###......###",
            "###......###",
            "##........##",
            "##........##",
            "###......###",
            "###......###",
            "###......###",
            "###......###",
            ".###....###.",
            "..########..",
            "...######...",
        ),
    ),
    1: (
        (
            "........####",
            "......######",
            "....########",
            ".###########",
            "####....####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
            "........####",
        ),
    ),
    2: (
        (
            "..#######...",
            ".#########..",
            "###.....###.",
            "##.......###",
            ".........###",
            ".........###",
            "........###.",
            ".......###..",
            "......###...",
            ".....###....",
            "....###.....",
            "...###......",
            "..###.......",
            ".###........",
            "############",
            "############",
        ),
    ),
    3: (
        (
            "..#######...",
            ".#########..",
            "###.....###.",
            "##.......###",
            ".........###",
            "........###.",
            ".....#####..",
            ".....#####..",
            "........###.",
            ".........###",
            ".........###",
            "##.......###",
            "###.....###.",
            ".#########..",
            "..#######...",
            "............",
        ),
    ),
    4: (
        (
            "..###...###.",
            "..###...###.",
            "..###...###.",
            "..###...###.",
            ".###....###.",
            ".###....###.",
            "###.....###.",
            "###.....###.",
            "############",
            "############",
            "........###.",
            "........###.",
            "........###.",
            "........###.",
            "........###.",
            "........###.",
        ),
    ),
    5: (
        (
            ".##########.",
            ".##########.",
            ".###........",
            ".###........",
            ".###........",
            ".########...",
            ".#########..",
            "........###.",
            ".........###",
            ".........###",
            ".........###",
            ".........###",
            "###.....###.",
            "####...####.",
            ".#########..",
            "..#######...",
        ),
    ),
    6: (
        (
            "...#######..",
            "..########..",
            ".###....###.",
            "###.........",
            "###.........",
            "###..#####..",
            "###########.",
            "####....###.",
            "###......###",
            "###......###",
            "###......###",
            "###......###",
            "####....###.",
            ".#########..",
            "..#######...",
            "............",
        ),
    ),
    7: (
        (
            "############",
            "############",
            "........###.",
            ".......###..",
            ".......###..",
            "......###...",
            ".....####...",
            ".....###....",
            "....####....",
            "....###.....",
            "...####.....",
            "...###......",
            "..####......",
            "..###.......",
            "..###.......",
            "..###.......",
        ),
    ),
    9: (
        (
            "..#######...",
            ".#########..",
            "###....####.",
            "###.....###.",
            "###.....###.",
            "###....####.",
            ".##########.",
            "..#####.###.",
            "........###.",
            "........###.",
            ".......###..",
            "......###...",
            ".###..###...",
            ".#######....",
            "..#####.....",
            "............",
        ),
    ),
    "(": (
        (
            "........###.",
            ".......###..",
            ".....###....",
            "...####.....",
            "..####......",
            ".####.......",
            ".####.......",
            "#####.......",
            "#####.......",
            ".#####......",
            "..#####.....",
            "..######....",
            "...######...",
            ".....#####..",
            ".......####.",
            "........####",
        ),
    ),
    ")": (
        (
            ".###........",
            "..###.......",
            "....###.....",
            ".....####...",
            "......####..",
            ".......####.",
            ".......####.",
            ".......#####",
            ".......#####",
            "......#####.",
            ".....#####..",
            "....######..",
            "...######...",
            "..#####.....",
            ".####.......",
            "####........",
        ),
    ),
    "X": (
        (
            "###......###",
            "####....####",
            ".####..####.",
            "..########..",
            "...######...",
            "....####....",
            "....####....",
            "...######...",
            "...######...",
            "....####....",
            "....####....",
            "...######...",
            "..########..",
            ".####..####.",
            "####....####",
            "###......###",
        ),
    ),
    "<": (
        (
            "..........##",
            "........####",
            "......####..",
            "....####....",
            "..####......",
            "####........",
            "###.........",
            "##..........",
            "##..........",
            "###.........",
            "####........",
            "..####......",
            "....####....",
            "......####..",
            "........####",
            "..........##",
        ),
    ),
    ">": (
        (
            "##..........",
            "####........",
            "..####......",
            "....####....",
            "......####..",
            "........####",
            ".........###",
            "..........##",
            "..........##",
            ".........###",
            "........####",
            "......####..",
            "....####....",
            "..####......",
            "####........",
            "##..........",
        ),
    ),
}

_CHAR_TEMPLATES = {k: [g] for k, g in _DIGIT_TEMPLATES.items()}
for _k, _variants in _EXTRA_TEMPLATES_RAW.items():
    _CHAR_TEMPLATES.setdefault(_k, []).extend(
        [[1 if ch == "#" else 0 for ch in row] for row in rows]
        for rows in _variants
    )
_CHAR_TEMPLATES_DIL = {
    k: [_dilate4(g) for g in grids]
    for k, grids in _CHAR_TEMPLATES.items()
}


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
    for cand in candidates:
        variants = _CHAR_TEMPLATES.get(cand)
        if not variants:
            tmpls = [(_DIGIT_TEMPLATES[cand], _DIGIT_TEMPLATES_DIL[cand])]
        else:
            tmpls = list(zip(variants, _CHAR_TEMPLATES_DIL[cand]))
        best = 0.0
        for tmpl, tmpl_d in tmpls:
            cnt_t = sum(v for row in tmpl for v in row)
            exact = sum(grid[r][c] == tmpl[r][c] for r in range(16) for c in range(12)) / 192.0
            hit_gt = sum(grid[r][c] and tmpl_d[r][c] for r in range(16) for c in range(12))
            hit_tg = sum(tmpl[r][c] and gd[r][c] for r in range(16) for c in range(12))
            soft_dice = (hit_gt + hit_tg) / max(1, cnt_g + cnt_t)
            sc = 0.5 * exact + 0.5 * soft_dice
            if sc > best:
                best = sc
        scores[cand] = best
    return scores


def _group_outlined_polygons(
    fills,
    x_lo,
    x_hi,
    y_lo,
    y_hi,
    min_w=0.0,
    max_w=1e9,
    min_h=0.0,
    max_h=1e9,
    pad=0.5,
    hole_area_ratio=0.75,
):
    """收集区间内非白轮廓路径并归并内孔，返回外轮廓字典列表。"""
    raw_items = []
    for path, color in fills:
        if color == (255, 255, 255) or len(path) < 3:
            continue
        xs, ys = zip(*path)
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        w, h = x1 - x0, y1 - y0
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        if not (x_lo <= cx <= x_hi and y_lo <= cy <= y_hi):
            continue
        if w > max_w or h > max_h:
            continue
        raw_items.append({
            "outer": path,
            "pts": len(path),
            "x0": x0, "x1": x1, "y0": y0, "y1": y1,
            "cx": cx, "cy": cy,
            "w": w, "h": h,
            "area": w * h,
            "holes": [],
        })

    outers = [it for it in raw_items if it["w"] >= min_w and it["h"] >= min_h]
    nested_ids = set()
    for outer in outers:
        for cand in raw_items:
            if cand["outer"] is outer["outer"]:
                continue
            if (cand["x0"] >= outer["x0"] - pad and cand["x1"] <= outer["x1"] + pad
                    and cand["y0"] >= outer["y0"] - pad and cand["y1"] <= outer["y1"] + pad
                    and cand["area"] < hole_area_ratio * outer["area"]):
                outer["holes"].append({
                    "poly": cand["outer"], "y0": cand["y0"], "y1": cand["y1"], "h": cand["h"],
                })
                nested_ids.add(id(cand))

    return [it for it in outers if id(it) not in nested_ids]


def _classify_outlined_digit(item, allowed_digits=None, min_score=0.52):
    """识别矢量轮廓数字（拓扑孔洞 + 多原型 12x16 栅格模板），返回 (digit, score) 或 (None, 0.0)。"""
    holes = item["holes"]
    w, h = item["w"], item["h"]
    y0 = item["y0"]
    ratio = w / max(1e-6, h)
    hole_polys = [hole["poly"] for hole in holes]

    if len(holes) >= 2:
        if allowed_digits is not None and 8 not in allowed_digits:
            return None, 0.0
        if not (0.35 <= ratio <= 0.98):
            return None, 0.0
        grid = _rasterize_polygon(item["outer"], hole_polys)
        sc = _template_scores(grid, (8,))[8]
        if sc < min_score:
            return None, sc
        return 8, max(sc, 0.9)

    if len(holes) == 1:
        hole = holes[0]
        hole_cy = (hole["y0"] + hole["y1"]) / 2.0
        cy_rel = (hole_cy - y0) / max(1e-6, h)
        h_rel = hole["h"] / max(1e-6, h)
        grid = _rasterize_polygon(item["outer"], [hole["poly"]])
        if h_rel > 0.58 and 0.38 <= cy_rel <= 0.62:
            digit = 0
            sc = _template_scores(grid, (0,))[0]
        elif cy_rel > 0.55:
            digit = 9
            sc = _template_scores(grid, (9,))[9]
        else:
            scores = _template_scores(grid, (4, 6))
            digit = 6 if scores[6] >= scores[4] else 4
            sc = scores[digit]
        if allowed_digits is not None and digit not in allowed_digits:
            return None, 0.0
        if sc < min_score:
            return None, sc
        return digit, sc

    if ratio < 0.45:
        if allowed_digits is not None and 1 not in allowed_digits:
            return None, 0.0
        grid = _rasterize_polygon(item["outer"], [])
        sc = _template_scores(grid, (1,))[1]
        if sc < max(min_score, 0.60):
            return None, sc
        return 1, sc

    cands = tuple(d for d in (1, 2, 3, 4, 5, 7) if allowed_digits is None or d in allowed_digits)
    if not cands:
        return None, 0.0
    grid = _rasterize_polygon(item["outer"], [])
    scores = _template_scores(grid, cands)
    best_digit, best_score = max(scores.items(), key=lambda kv: kv[1])
    if best_score < min_score:
        return None, best_score
    return best_digit, best_score


def _classify_outlined_tab_char(item, space):
    """识别 TAB 弦线上的矢量轮廓字符（0-9 / ( / ) / X / < / >），返回 (ch, score) 或 (None, 0.0)。"""
    w, h = item["w"], item["h"]
    if space <= 0 or h <= 0 or w <= 0:
        return None, 0.0
    w_sp = w / space
    h_sp = h / space
    ratio = w / h
    holes = item["holes"]

    # 1) 有孔路径：只允许 0/4/6/8/9 数字
    if holes:
        if not (0.45 <= h_sp <= 1.05 and 0.15 <= w_sp <= 0.95):
            return None, 0.0
        digit, sc = _classify_outlined_digit(item, min_score=0.58)
        return (str(digit), sc) if digit is not None else (None, sc)

    # 2) 窄高孤立无孔路径：优先判断是否括号 '(' / ')'，或窄数字 '1' / 尖括号 '<' '>'
    if 0.76 <= h_sp <= 1.32 and 0.12 <= w_sp <= 0.48 and ratio <= 0.46:
        grid = _rasterize_polygon(item["outer"], [])
        cands = ("(", ")", 1) if h_sp <= 0.95 else ("(", ")")
        scores = _template_scores(grid, cands)
        best_ch, best_sc = max(scores.items(), key=lambda kv: kv[1])
        if best_ch in ("(", ")"):
            other_paren = ")" if best_ch == "(" else "("
            margin = best_sc - scores[other_paren]
            if best_sc >= 0.64 and margin >= 0.08:
                return best_ch, best_sc
        elif best_ch == 1 and best_sc >= 0.74:
            return "1", best_sc
        return None, best_sc

    # 3) 常规品位数字及 X / < / >
    if not (0.45 <= h_sp <= 1.05 and 0.14 <= w_sp <= 0.95):
        return None, 0.0

    grid = _rasterize_polygon(item["outer"], [])
    if ratio < 0.45:
        cands = (1, "<", ">")
        scores = _template_scores(grid, cands)
        best_ch, best_sc = max(scores.items(), key=lambda kv: kv[1])
        thresh = 0.68 if best_ch in ("<", ">") else 0.74
        if best_sc >= thresh:
            return str(best_ch), best_sc
        return None, best_sc

    cands = (1, 2, 3, 4, 5, 7, "X", "<", ">")
    scores = _template_scores(grid, cands)
    best_ch, best_sc = max(scores.items(), key=lambda kv: kv[1])
    thresh = 0.68 if best_ch in ("X", "<", ">") else 0.60
    if best_sc < thresh:
        return None, best_sc
    return str(best_ch), best_sc


def outlined_tab_line_glyphs(page, tab, space=None):
    """提取六线谱各弦上的矢量轮廓字形（按 tab['ys'] 升序返回每弦字形列表）。"""
    fills = page.get("fills", ())
    ys = tab["ys"]
    if not fills or not ys:
        return [[] for _ in ys]
    if space is None:
        space = tab_space(tab)
    if space <= 0:
        return [[] for _ in ys]

    items = _group_outlined_polygons(
        fills,
        x_lo=tab["x0"] + 0.2 * space,
        x_hi=tab["x1"] + 0.35 * space,
        y_lo=ys[0] - 0.55 * space,
        y_hi=ys[-1] + 0.55 * space,
        min_w=0.12 * space,
        max_w=1.05 * space,
        min_h=0.45 * space,
        max_h=1.35 * space,
        pad=0.08 * space,
        hole_area_ratio=0.75,
    )
    if not items:
        return [[] for _ in ys]

    # 识别左端竖排 T/A/B 文字谱号列（高度通常 > 1.05*space 且同一 x 竖排多字）
    left_clef_items = [
        it for it in items
        if it["x0"] < tab["x0"] + 2.6 * space and it["h"] > 1.02 * space and it["w"] > 0.55 * space
    ]
    clef_xs = [it["cx"] for it in left_clef_items]

    # 排除同 x 处纵向紧邻首尾相接的竖直波浪线（如琶音符号段堆叠）
    stacked_wavy_ids = set()
    narrow_items = sorted(
        (it for it in items if not it["holes"] and it["w"] <= 0.42 * space),
        key=lambda it: (round(it["cx"] / (0.25 * space)), it["y0"]),
    )
    for idx_a in range(len(narrow_items)):
        a = narrow_items[idx_a]
        chain = [a]
        for idx_b in range(idx_a + 1, len(narrow_items)):
            b = narrow_items[idx_b]
            if abs(b["cx"] - a["cx"]) <= 0.25 * space and -0.15 * space <= b["y0"] - chain[-1]["y1"] <= 0.55 * space:
                chain.append(b)
        if len(chain) >= 3 and any(min(abs(c["cy"] - sy) for sy in ys) > 0.16 * space for c in chain):
            for item_c in chain:
                stacked_wavy_ids.add(id(item_c))

    line_out = [[] for _ in ys]
    for it in items:
        if id(it) in stacked_wavy_ids:
            continue
        if clef_xs and any(abs(it["cx"] - cx) < 0.75 * space for cx in clef_xs) and it["x0"] < tab["x0"] + 2.8 * space:
            continue
        if it["x0"] < tab["x0"] + 2.4 * space and it["h"] > 1.05 * space and it["w"] > 0.55 * space:
            continue
        cy = it["cy"]
        si = min(range(len(ys)), key=lambda idx: abs(ys[idx] - cy))
        if abs(cy - ys[si]) > 0.30 * space:
            continue
        ch, _ = _classify_outlined_tab_char(it, space)
        if ch is None:
            continue
        line_out[si].append({
            "ch": ch,
            "x": it["x0"],
            "y": ys[si],
            "size": it["h"],
            "w": it["w"],
        })

    for row in line_out:
        row.sort(key=lambda g: g["x"])
    return line_out
