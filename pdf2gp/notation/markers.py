"""拍号、速度（BPM）、Swing（TripletFeel）与调号识别。"""
import re

from ..layout import tab_space
from .common import (
    SMUFL_COMMON_TIME,
    SMUFL_CUT_TIME,
    SMUFL_TS_DIGITS,
    _SMUFL_NOTEHEADS,
    _SMUFL_STD_RESTS,
    _TEMPO_NOTE_UNITS,
    _TEMPO_WORD_RE,
    _VALID_DENOMINATORS,
)
from .templates import _classify_outlined_digit, _group_outlined_polygons

_SWING_16_TEXT_RE = re.compile(r"\b(?:16th\s+(?:swing|shuffle)|triplet\s*16th)\b", re.IGNORECASE)
_SWING_8_TEXT_RE = re.compile(r"\b(?:8th\s+(?:swing|shuffle)|triplet\s*8th)\b", re.IGNORECASE)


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
        space = tab_space(tab)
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


def _above_staff_band(tab, space, std_staff, is_first_system):
    """计算顶轨谱表（或配对五线谱）上方速度与 Swing 记号的统一扫描区域。"""
    x_lo = tab["x0"] - 1.5 * space
    x_hi = tab["x1"] + 1.5 * space
    if std_staff is not None:
        ref_high = std_staff["ys"][-1]
        ref_sp = std_staff["space"]
        y_lo = ref_high + 0.4 * ref_sp
        y_hi = ref_high + 8.5 * ref_sp
        outline_y_hi = ref_high + (max(18.0 * ref_sp, 14.0 * space) if is_first_system else 8.5 * ref_sp)
    else:
        ref_high = tab["ys"][-1]
        y_lo = ref_high + 0.4 * space
        y_hi = ref_high + 6.5 * space
        outline_y_hi = ref_high + (14.0 * space if is_first_system else 6.5 * space)
    return x_lo, x_hi, y_lo, y_hi, outline_y_hi, ref_high


def _cluster_glyph_rows(page, x_lo, x_hi, y_lo, y_hi, space):
    """收集区间内文本字形并按基线 y 聚为水平行。"""
    above = sorted(
        (g for g in page.get("glyphs", ()) if x_lo <= g["x"] <= x_hi and y_lo < g["y"] < y_hi),
        key=lambda g: (-g["y"], g["x"]),
    )
    rows = []
    for g in above:
        if rows and abs(g["y"] - rows[-1][0]["y"]) <= 0.45 * space:
            rows[-1].append(g)
        else:
            rows.append([g])
    return rows


def _collect_nonwhite_boxes(fills, x_lo, x_hi, y_lo, y_hi, rects=()):
    """提取指定区域内的非白填充路径与矩形外接框列表 [(x0, x1, y0, y1), ...]。"""
    boxes = []
    for path, color in fills:
        if color == (255, 255, 255) or len(path) < 3:
            continue
        xs, ys_p = zip(*path)
        bx0, bx1, by0, by1 = min(xs), max(xs), min(ys_p), max(ys_p)
        if x_lo <= bx0 and bx1 <= x_hi and y_lo <= by0 and by1 <= y_hi:
            boxes.append((bx0, bx1, by0, by1))
    for rx, ry, rw, rh, color in rects:
        if color == (255, 255, 255):
            continue
        bx0, bx1, by0, by1 = rx, rx + rw, ry, ry + rh
        if x_lo <= bx0 and bx1 <= x_hi and y_lo <= by0 and by1 <= y_hi:
            boxes.append((bx0, bx1, by0, by1))
    return boxes


def _map_events_to_measures(events, edges, space, is_first_system):
    """将按 x 定位的 (anchor_x, value) 事件映射到所属小节索引字典。"""
    mapped = {}
    last_mi = len(edges) - 2
    for anchor_x, value in sorted(events, key=lambda item: item[0]):
        target_mi = None
        if anchor_x < edges[0] - 0.6 * space and (
            is_first_system or anchor_x >= edges[0] - 2.0 * space
        ):
            target_mi = 0
        else:
            for mi in range(len(edges) - 1):
                left, right = edges[mi], edges[mi + 1]
                r_limit = right + 0.6 * space if mi == last_mi else right - 0.2 * space
                if left - 0.6 * space <= anchor_x < r_limit:
                    target_mi = mi
                    break
        if target_mi is not None:
            mapped[target_mi] = value
    return mapped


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

        left_raw = text[:eq_idx].rstrip()
        left_word = left_raw.split()[-1] if left_raw.split() else ""
        has_word = bool(left_word and _TEMPO_WORD_RE.match(left_word))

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


def _find_equals_signs(page, x_lo, x_hi, y_lo, y_hi, space, min_w_ratio=0.45):
    """在区间内查找由两条水平短横组成的等号，返回 [(x0, x1, y0, y1, cy), ...]。"""
    fills = page.get("fills", ())
    rects = page.get("rects", ())
    segs = page.get("segs", ())
    if space <= 0 or (not fills and not rects and not segs):
        return []

    bars = []

    def add_bar(bx0, bx1, by0, by1):
        bw, bh = bx1 - bx0, by1 - by0
        bcx, bcy = (bx0 + bx1) / 2.0, (by0 + by1) / 2.0
        if not (x_lo <= bcx <= x_hi and y_lo <= bcy <= y_hi):
            return
        if not (min_w_ratio * space <= bw <= 1.8 * space and bh <= 0.25 * space):
            return
        if bw / max(1e-6, bh) < 3.0:
            return
        for eb in bars:
            if abs(eb["x0"] - bx0) < 0.08 * space and abs(eb["cy"] - bcy) < 0.06 * space:
                return
        bars.append({"x0": bx0, "x1": bx1, "y0": by0, "y1": by1, "cx": bcx, "cy": bcy})

    for path, color in fills:
        if color == (255, 255, 255) or len(path) < 3:
            continue
        xs, ys_p = zip(*path)
        add_bar(min(xs), max(xs), min(ys_p), max(ys_p))
    for rx, ry, rw, rh, color in rects:
        if color == (255, 255, 255):
            continue
        add_bar(rx, rx + rw, ry, ry + rh)
    for (sx1, sy1), (sx2, sy2), lw, color in segs:
        if color == (255, 255, 255):
            continue
        if abs(sy1 - sy2) <= 0.1 * space:
            half_lw = max(0.2, float(lw) / 2.0)
            add_bar(min(sx1, sx2), max(sx1, sx2), min(sy1, sy2) - half_lw, max(sy1, sy2) + half_lw)

    if len(bars) < 2:
        return []

    bars.sort(key=lambda b: (b["y0"], b["x0"]))
    used = set()
    equals_signs = []
    for idx_a, a in enumerate(bars):
        if idx_a in used:
            continue
        best_idx = None
        best_dy = 1e9
        for idx_b in range(idx_a + 1, len(bars)):
            if idx_b in used:
                continue
            b = bars[idx_b]
            dy = b["cy"] - a["cy"]
            if dy > 0.65 * space:
                break
            if (0.12 * space <= dy <= 0.65 * space
                    and abs(a["x0"] - b["x0"]) <= 0.25 * space
                    and abs(a["x1"] - b["x1"]) <= 0.25 * space):
                if dy < best_dy:
                    best_dy = dy
                    best_idx = idx_b
        if best_idx is not None:
            b = bars[best_idx]
            used.add(idx_a)
            used.add(best_idx)
            equals_signs.append((
                min(a["x0"], b["x0"]),
                max(a["x1"], b["x1"]),
                min(a["y0"], b["y0"]),
                max(a["y1"], b["y1"]),
                (a["cy"] + b["cy"]) / 2.0,
            ))
    return equals_signs


def outlined_tempos_in_band(page, x_lo, x_hi, y_lo, y_hi, space):
    """识别矢量轮廓速度标记（音符 [+ 附点] = 2~3位BPM），返回 [(anchor_x, bpm, ref_unit), ...]。"""
    fills = page.get("fills", ())
    equals_signs = _find_equals_signs(page, x_lo, x_hi, y_lo, y_hi, space, min_w_ratio=0.45)
    if not equals_signs or not fills:
        return []

    non_white_boxes = _collect_nonwhite_boxes(
        fills, x_lo - 3.0 * space, x_hi + 6.0 * space, y_lo - 1.5 * space, y_hi + 2.5 * space
    )

    events = []
    for eq_x0, eq_x1, eq_y0, eq_y1, eq_cy in equals_signs:
        note_fill = None
        for fx0, fx1, fy0, fy1 in non_white_boxes:
            fw, fh = fx1 - fx0, fy1 - fy0
            if (0.20 * space <= eq_x0 - fx1 <= 3.0 * space
                    and fy0 <= eq_cy + 0.8 * space
                    and fy1 >= eq_cy - 0.5 * space
                    and 0.85 * space <= fh <= 2.8 * space
                    and 0.25 * space <= fw <= 1.8 * space):
                if note_fill is None or fx0 < note_fill[0]:
                    note_fill = (fx0, fx1, fy0, fy1)
        if note_fill is None:
            continue

        nx0, nx1, ny0, ny1 = note_fill
        ref_unit = 2
        has_dot = any(
            nx1 <= fx0 <= eq_x0 and abs(fy0 - ny0) < 0.6 * space
            and 0.10 * space <= fx1 - fx0 <= 0.42 * space
            and 0.10 * space <= fy1 - fy0 <= 0.42 * space
            for fx0, fx1, fy0, fy1 in non_white_boxes
        )
        if has_dot:
            ref_unit = 3

        digit_items = _group_outlined_polygons(
            fills,
            x_lo=eq_x1,
            x_hi=eq_x1 + 5.5 * space,
            y_lo=eq_cy - 1.2 * space,
            y_hi=eq_cy + 1.2 * space,
            min_w=0.14 * space,
            max_w=1.5 * space,
            min_h=0.55 * space,
            max_h=1.8 * space,
            pad=0.08 * space,
        )
        row_items = sorted(
            (it for it in digit_items if abs(it["cy"] - eq_cy) <= 0.65 * space and it["x0"] >= eq_x1 - 0.1 * space),
            key=lambda it: it["x0"],
        )
        if not row_items or row_items[0]["x0"] - eq_x1 > 1.6 * space:
            continue

        group = [row_items[0]]
        for it in row_items[1:]:
            if it["x0"] - group[-1]["x1"] <= 0.75 * space:
                group.append(it)
            else:
                break
        if not (2 <= len(group) <= 3):
            continue

        digits_str = []
        ok = True
        for it in group:
            d, _ = _classify_outlined_digit(it, min_score=0.58)
            if d is None:
                ok = False
                break
            digits_str.append(str(d))
        if not ok:
            continue
        bpm = int("".join(digits_str))
        if 20 <= bpm <= 400:
            events.append((nx0, bpm, ref_unit))

    return sorted(events, key=lambda item: item[0])


def staff_tempos(page, tab, edges, space=None, std_staff=None, is_first_system=False):
    """识别顶轨谱表（或配对五线谱）上方的速度变化标记，返回 {measure_index: (bpm, ref_unit)}。"""
    if space is None:
        space = tab_space(tab)
    if space <= 0 or len(edges) < 2:
        return {}

    x_lo, x_hi, y_lo, y_hi, outline_y_hi, ref_high = _above_staff_band(
        tab, space, std_staff, is_first_system
    )
    rows = _cluster_glyph_rows(page, x_lo, x_hi, y_lo, y_hi, space)

    events = []
    if rows:
        page_fills = _collect_nonwhite_boxes(
            page.get("fills", ()), x_lo - 3.0 * space, x_hi, ref_high, y_hi + 2.0 * space
        )
        for row in rows:
            events.extend(_extract_tempo_from_row(row, page_fills, ref_high, space))

    if not events:
        events = outlined_tempos_in_band(page, x_lo, x_hi, y_lo, outline_y_hi, space)

    return _map_events_to_measures(
        [(ax, (bpm, unit)) for ax, bpm, unit in events], edges, space, is_first_system
    )


def outlined_triplet_feels_in_band(page, x_lo, x_hi, y_lo, y_hi, space):
    """识别矢量轮廓 Swing/Shuffle 记号（如 ♬ = ♪³♬ 或 ♫ = ♪³♪），返回 [(anchor_x, feel_str), ...]。"""
    equals_signs = _find_equals_signs(page, x_lo, x_hi, y_lo, y_hi, space, min_w_ratio=0.35)
    if not equals_signs:
        return []

    fills = page.get("fills", ())
    raw_boxes = _collect_nonwhite_boxes(
        fills,
        x_lo - 4.5 * space,
        x_hi + 4.5 * space,
        y_lo - 2.0 * space,
        y_hi + 3.5 * space,
        rects=page.get("rects", ()),
    )

    def dedup_beams(cands):
        out = []
        for bx0, bx1, by0, by1 in sorted(cands, key=lambda item: (item[2], item[0])):
            if not any(abs(ex0 - bx0) < 0.1 * space and abs(ey0 - by0) < 0.08 * space for ex0, _, ey0, _ in out):
                out.append((bx0, bx1, by0, by1))
        return out

    events = []
    for eq_x0, eq_x1, eq_y0, eq_y1, eq_cy in equals_signs:
        local = [
            b for b in raw_boxes
            if eq_x0 - 4.5 * space <= b[0] and b[1] <= eq_x1 + 4.5 * space
            and eq_cy - 2.0 * space <= b[2] and b[3] <= eq_cy + 3.5 * space
        ]
        left_beams = dedup_beams([
            (bx0, bx1, by0, by1) for bx0, bx1, by0, by1 in local
            if eq_x0 - 2.4 * space <= bx1 <= eq_x0
            and eq_cy + 0.1 * space <= by0 <= eq_cy + 2.5 * space
            and 0.85 * space <= bx1 - bx0 <= 3.2 * space
            and 0.10 * space <= by1 - by0 <= 0.45 * space
            and (bx1 - bx0) / max(1e-6, by1 - by0) >= 2.5
        ])
        if len(left_beams) not in (1, 2):
            continue
        lb_x0 = min(b[0] for b in left_beams)
        lb_x1 = max(b[1] for b in left_beams)
        lb_w = lb_x1 - lb_x0

        left_notes = [
            (bx0, bx1, by0, by1) for bx0, bx1, by0, by1 in local
            if lb_x0 - 1.2 * space <= (bx0 + bx1) / 2.0 <= lb_x1 + 0.4 * space
            and by1 - by0 >= 1.1 * space
            and bx1 - bx0 <= 1.2 * space
            and by0 <= eq_cy + 0.2 * space
        ]
        if len(left_notes) < 2:
            continue

        right_notes = [
            (bx0, bx1, by0, by1) for bx0, bx1, by0, by1 in local
            if eq_x1 <= bx0 <= eq_x1 + 4.2 * space
            and by1 - by0 >= 1.1 * space
            and bx1 - bx0 <= 1.2 * space
            and by0 <= eq_cy + 0.2 * space
        ]
        if len(right_notes) < 2:
            continue

        right_beams = dedup_beams([
            (bx0, bx1, by0, by1) for bx0, bx1, by0, by1 in local
            if eq_x1 <= bx0 <= eq_x1 + 3.5 * space
            and eq_cy + 0.1 * space <= by0 <= eq_cy + 2.5 * space
            and 0.35 * space <= bx1 - bx0 <= 3.2 * space
            and 0.10 * space <= by1 - by0 <= 0.45 * space
            and (bx1 - bx0) / max(1e-6, by1 - by0) >= 2.0
        ])

        has_tuplet_3 = False
        if fills:
            digit_items = _group_outlined_polygons(
                fills,
                x_lo=eq_x1,
                x_hi=eq_x1 + 4.5 * space,
                y_lo=eq_cy + 0.8 * space,
                y_hi=eq_cy + 3.5 * space,
                min_w=0.14 * space,
                max_w=1.2 * space,
                min_h=0.42 * space,
                max_h=1.4 * space,
                pad=0.08 * space,
            )
            for it in digit_items:
                d, _ = _classify_outlined_digit(it, allowed_digits=(3,), min_score=0.58)
                if d == 3:
                    has_tuplet_3 = True
                    break

        feel = None
        if len(left_beams) == 2:
            main_r = [b for b in right_beams if 0.65 * lb_w <= b[1] - b[0] <= 1.35 * lb_w]
            half_r = [b for b in right_beams if 0.28 * lb_w <= b[1] - b[0] <= 0.68 * lb_w]
            if (main_r and half_r) or (has_tuplet_3 and right_beams):
                feel = "Triplet16th"
        elif len(left_beams) == 1:
            if has_tuplet_3 or right_beams:
                feel = "Triplet8th"

        if feel is not None:
            anchor_x = min(b[0] for b in left_notes)
            events.append((anchor_x, feel))

    return sorted(events, key=lambda item: item[0])


def staff_triplet_feels(page, tab, edges, space=None, std_staff=None, is_first_system=False):
    """识别顶轨谱表上方的 Swing / Shuffle 记号，返回 {measure_index: 'Triplet8th'|'Triplet16th'}。"""
    if space is None:
        space = tab_space(tab)
    if space <= 0 or len(edges) < 2:
        return {}

    x_lo, x_hi, y_lo, y_hi, outline_y_hi, _ = _above_staff_band(
        tab, space, std_staff, is_first_system
    )

    events = outlined_triplet_feels_in_band(page, x_lo, x_hi, y_lo, outline_y_hi, space)
    if not events:
        for row in _cluster_glyph_rows(page, x_lo, x_hi, y_lo, outline_y_hi, space):
            row.sort(key=lambda g: g["x"])
            text = "".join(g["ch"] for g in row)
            if _SWING_16_TEXT_RE.search(text):
                events.append((row[0]["x"], "Triplet16th"))
            elif _SWING_8_TEXT_RE.search(text):
                events.append((row[0]["x"], "Triplet8th"))

    return _map_events_to_measures(events, edges, space, is_first_system)


def staff_key_signatures(page, std_staff, edges, space, sig_events=None, prev_key_sig=None):
    """从配对五线谱中提取每小节的调号升降号数量（-7..+7），支持 SMuFL 与矢量轮廓。"""
    if std_staff is None or len(edges) < 2:
        return {}
    s_ys = std_staff["ys"]
    s_lo, s_hi = s_ys[0], s_ys[-1]
    s_sp = std_staff["space"]
    if s_sp <= 0:
        return {}

    y_band_lo = s_lo - 2.2 * s_sp
    y_band_hi = s_hi + 2.5 * s_sp

    raw_fills = []
    for pts, col in page.get("fills", ()):
        if col == (255, 255, 255) or len(pts) < 3:
            continue
        xs, ys_p = zip(*pts)
        mx0, mx1, my0, my1 = min(xs), max(xs), min(ys_p), max(ys_p)
        if my0 >= y_band_lo and my1 <= y_band_hi and mx1 >= std_staff["x0"] - 0.5 * s_sp:
            raw_fills.append({
                "x0": mx0, "x1": mx1, "y0": my0, "y1": my1,
                "cx": (mx0 + mx1) / 2.0, "cy": (my0 + my1) / 2.0,
                "w": (mx1 - mx0) / s_sp, "h": (my1 - my0) / s_sp,
                "area": (mx1 - mx0) * (my1 - my0),
                "holes": [],
            })

    pad = 0.08 * s_sp
    nested_ids = set()
    for f in raw_fills:
        for c in raw_fills:
            if c is f:
                continue
            if (c["w"] > 0.12 and c["h"] > 0.12
                    and c["x0"] >= f["x0"] - pad and c["x1"] <= f["x1"] + pad
                    and c["y0"] >= f["y0"] - pad and c["y1"] <= f["y1"] + pad
                    and c["area"] < 0.65 * f["area"]):
                f["holes"].append(c)
                nested_ids.add(id(c))

    accidentals = []  # (x0, x1, kind_val: 1=sharp, -1=flat, 0=natural)
    clefs = []
    anchors_x = []
    for g in page.get("glyphs", ()):
        gx, gy = g["x"], g["y"]
        if not (y_band_lo <= gy <= y_band_hi):
            continue
        ch = g["ch"]
        if ch == "\ue262":
            accidentals.append((gx, gx + 0.9 * s_sp, 1))
        elif ch == "\ue260":
            accidentals.append((gx, gx + 0.9 * s_sp, -1))
        elif ch == "\ue261":
            accidentals.append((gx, gx + 0.65 * s_sp, 0))
        elif ch in ("\ue050", "\ue062"):
            clefs.append((gx, gx + 2.5 * s_sp))
        elif ch in _SMUFL_NOTEHEADS or ch in _SMUFL_STD_RESTS:
            anchors_x.append(gx)

    for f in raw_fills:
        if id(f) in nested_ids:
            continue
        w, h = f["w"], f["h"]
        if 1.8 <= w <= 4.0 and 4.5 <= h <= 8.5 and f["x0"] <= std_staff["x0"] + 4.5 * s_sp:
            clefs.append((f["x0"], f["x1"]))
            continue
        if 0.55 <= w <= 1.45 and 1.95 <= h <= 3.30 and len(f["holes"]) == 1:
            hole = f["holes"][0]
            if 0.20 <= hole["w"] <= 0.78 and 0.35 <= hole["h"] <= 1.30:
                hole_rel = (hole["cy"] - f["y0"]) / max(1e-6, f["y1"] - f["y0"])
                if w < 0.78 and 0.40 <= hole_rel <= 0.62:
                    accidentals.append((f["x0"], f["x1"], 0))
                elif 0.40 <= hole_rel <= 0.62:
                    accidentals.append((f["x0"], f["x1"], 1))
                elif 0.15 <= hole_rel < 0.40:
                    accidentals.append((f["x0"], f["x1"], -1))
            continue
        if not f["holes"] and (
            (0.95 < w < 2.1 and 0.75 < h < 1.25)
            or (0.72 < w < 1.55 and 1.40 < h < 4.50 and (f["y0"] - s_lo) / s_sp < 2.6)
        ):
            anchors_x.append(f["x0"])

    for f in raw_fills:
        if id(f) in nested_ids or not f["holes"]:
            continue
        if 0.95 < f["w"] < 2.1 and 0.75 < f["h"] < 1.25:
            anchors_x.append(f["x0"])
    for (x1, y1), (x2, y2), _, _ in page.get("segs", ()):
        if abs(x1 - x2) < 0.35:
            lo, hi = min(y1, y2), max(y1, y2)
            if lo > s_lo - 2.0 * s_sp and hi < s_hi + 2.5 * s_sp and 1.5 * s_sp < hi - lo < 4.8 * s_sp:
                if x1 > std_staff["x0"] + 0.5 * s_sp:
                    anchors_x.append(x1)

    accidentals.sort(key=lambda item: item[0])
    sig_xs = [sx for sx, _ in (sig_events or ())]

    def _contiguous_group(cands):
        """从左到右收取紧邻的同类升降号/还原号序列（数量 1..7，间距约 0.55..1.65*s_sp）。"""
        if not cands:
            return None
        idx0 = 0
        while idx0 < len(cands) and cands[idx0][2] == 0:
            idx0 += 1
        if idx0 == len(cands):
            grp = [cands[0]]
            for nxt in cands[1:]:
                dx = nxt[0] - grp[-1][0]
                if 0.55 * s_sp <= dx <= 1.65 * s_sp and len(grp) < 7:
                    grp.append(nxt)
                else:
                    return None
            return grp

        grp = [cands[idx0]]
        kind0 = cands[idx0][2]
        for nxt in cands[idx0 + 1:]:
            if nxt[2] != kind0:
                break
            dx = nxt[0] - grp[-1][0]
            if 0.55 * s_sp <= dx <= 1.65 * s_sp and len(grp) < 7:
                grp.append(nxt)
            else:
                break
        if idx0 + len(grp) != len(cands):
            return None if any(c[0] < grp[-1][1] + 0.3 * s_sp for c in cands[idx0 + len(grp):]) else grp
        return grp

    result = {}
    cur_sig = prev_key_sig
    clef_right = max((cx1 for _, cx1 in clefs), default=std_staff["x0"] + 0.5 * s_sp)

    for mi, (left, right) in enumerate(zip(edges, edges[1:])):
        if mi == 0:
            zone_left = max(left - 0.2 * space, clef_right - 0.15 * s_sp)
            r_bounds = [right]
            r_bounds.extend(sx - 0.1 * s_sp for sx in sig_xs if sx > zone_left)
            r_bounds.extend(ax - 0.15 * s_sp for ax in anchors_x if zone_left + 0.2 * s_sp < ax < right)
            zone_right = min(r_bounds)
            cands = [a for a in accidentals if zone_left <= a[0] < zone_right]
            grp = _contiguous_group(cands)
            if grp:
                cur_sig = sum(a[2] for a in grp)
            elif cur_sig is None and clefs:
                cur_sig = 0
        else:
            r_bounds = [right]
            r_bounds.extend(sx - 0.1 * s_sp for sx in sig_xs if sx >= left)
            r_bounds.extend(ax - 0.15 * s_sp for ax in anchors_x if left + 0.2 * s_sp < ax < right)
            zone_right = min(r_bounds)
            cands = [a for a in accidentals if left - 0.1 * s_sp <= a[0] < zone_right]
            if cands and cands[0][0] - left <= 2.2 * s_sp:
                grp = _contiguous_group(cands)
                if grp:
                    last_x1 = grp[-1][1]
                    next_anchors = [ax for ax in anchors_x if last_x1 - 0.1 * s_sp < ax < right]
                    gap_to_note = (min(next_anchors) - last_x1) if next_anchors else float("inf")
                    if len(grp) >= 2 or gap_to_note >= 1.15 * s_sp:
                        cur_sig = sum(a[2] for a in grp)
        if cur_sig is not None:
            result[mi] = cur_sig
    return result
