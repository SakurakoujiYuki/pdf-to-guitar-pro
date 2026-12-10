"""推弦箭头、推弦幅度解析与推弦/预推弦/回落识别。"""
import re

from .common import DOWN, UP, _poly_area

_UNICODE_BEND_FRACS = {"¼": 25, "½": 50, "¾": 75}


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
            n_strings = len(ys)
            strings = [s for s in range(1, n_strings + 1) if abs(y - ys[n_strings - s] - .23 * space) < .18 * space]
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
        n_strings = len(ys)
        candidates = [
            (abs(nx - sx), abs(ys[n_strings - n["string"]] - slo), n)
            for nx, ns in chords.items() if abs(nx - sx) < 0.6 * space
            for n in ns if not n.get("dead") and "bend" not in n
        ]
        if candidates:
            _, _, note = min(candidates, key=lambda item: (round(item[0], 1), item[1]))
            note["bend"] = (amount, amount, amount)
