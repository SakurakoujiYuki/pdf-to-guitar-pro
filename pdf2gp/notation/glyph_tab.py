"""SMuFL 字形 TAB 谱表与纯轮廓 TAB 谱表节奏及奏法识别。"""
from collections import Counter

from ..gpif import full_measure_rests, normalize_meter
from ..layout import is_smufl_pua, tab_space
from .bends import apply_bends
from .common import (
    RESTS,
    SMUFL_FLAGS_DOWN,
    SMUFL_FLAGS_UP,
    TAB_CLEF,
    _TUPLET_RATIOS,
    _arc_string,
    _printed_arcs,
    _staff_waves,
    link_ghost_ties,
    link_pair,
    staff_beams,
    staff_marks,
    staff_stems,
    stem_duration,
)
from .markers import staff_time_signatures


def group_chords(tab, stems, arcs, space):
    n_strings = len(tab["ys"])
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
            string = _arc_string(ay_norm, ah_norm, n_strings=n_strings)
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
    n_strings = len(tab["ys"])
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
        string = min(range(1, n_strings + 1), key=lambda s: abs(tab["ys"][n_strings - s] - mid_y))
        if abs(tab["ys"][n_strings - string] - mid_y) >= y_tol:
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


def mark_slurs(arcs, notes, space, n_strings=6):
    for ax0, ax1, ay_norm, ah_norm in arcs:
        string = _arc_string(ay_norm, ah_norm, n_strings=n_strings)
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


def printed_system(page, tab, edges, meter, previous):
    """Read one outlined staff in PDF coordinates and return ordered (meter, beats) pairs."""
    meter = normalize_meter(meter)
    n_strings = len(tab["ys"])
    low = tab["ys"][0]
    space = tab_space(tab)
    marks = staff_marks(page, tab, low, space)
    stems = staff_stems(page, low, space)
    arcs = _printed_arcs(page, tab, marks, low, space)
    chords = group_chords(tab, stems, arcs, space)
    notes = [(x, n) for x, ns in chords.items() for n in ns]
    mark_slides(page, tab, notes, space)
    mark_slurs(arcs, notes, space, n_strings=n_strings)
    beams = staff_beams(marks, min_width=0.55)
    flags = [m for m in marks if -2.8 < m.y < -2.45 and 1.9 < m.height < 2.4 and m.width < 1]
    dots = [m for m in marks if .19 < m.width < .32 and .19 < m.height < .32]
    waves = _staff_waves(marks, n_strings=n_strings)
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


def staff_arcs(page, low, high, space):
    # The filled tie outline has a forward and a return curve. Read it once.
    y_tol = max(0.1, 0.02 * space)
    return [(x, u, y, cy - y) for (x, y), (_, cy), _, (u, v) in page["beziers"]
            if u > x and abs(y - v) < y_tol and low - space < y < high + space]


def hidden_strings(arcs, start, end, previous, ys, space):
    tol = 0.2 * space
    n_strings = len(ys)
    for string, prior in previous.items():
        if not 1 <= string <= n_strings:
            continue
        line = ys[n_strings - string]
        for left, right, y, height in arcs:
            # An arc can touch the stem or stop at the edge of a fret label.
            gap = (y - line) * (1 if height > 0 else -1)
            if (-.14 * space < gap < .65 * space and
                    -tol <= left - start <= 1.35 * space and -tol <= end - right <= 1.35 * space):
                yield {"string": string, "text": prior["text"], "ghost": True, "x": end}
                break


def apply_slurs(arcs, chords, ys, space):
    tol = 0.2 * space
    n_strings = len(ys)
    for left, right, y, height in arcs:
        if abs(height) < space:
            continue
        for string in range(1, n_strings + 1):
            if abs(y - ys[n_strings - string]) > .6 * space:
                continue
            chain = [(x, n) for x, notes in sorted(chords.items()) if left - tol < x < right + tol
                     for n in notes if n["string"] == string]
            if not chain or abs(chain[0][0] - left) > tol or abs(chain[-1][0] - right) > tol:
                continue
            for (_, a), (_, b) in zip(chain, chain[1:]):
                if a["text"] != b["text"]:
                    a["hopo_origin"] = b["hopo_dest"] = True


def apply_slides(page, chords, ys, space):
    n_strings = len(ys)
    for (x, y), (u, v), width, _ in page["segs"]:
        if u < x:
            x, u, y, v = u, x, v, y
        rise = abs(v - y) / space
        if not (.55 < width < .9 and .2 * space < u - x and .42 < rise < .76):
            continue
        string = min(range(1, n_strings + 1), key=lambda s: abs(ys[n_strings - s] - (y + v) / 2))
        if abs(ys[n_strings - string] - (y + v) / 2) > .15 * space:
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
    n_strings = len(ys)
    low, high = ys[0], ys[-1]
    space = tab_space(tab)
    glyphs = [g for g in page["glyphs"] if low - 3 * space < g["y"] < high + 5 * space]
    has_smufl_clef = any(g["ch"] == TAB_CLEF and low < g["y"] < high for g in glyphs)
    marks = staff_marks(page, tab, low, space)
    if not has_smufl_clef:
        if not _has_text_tab_clef(glyphs, tab, low, high, space):
            previous.clear()
            return None
        has_smufl_symbol = any(is_smufl_pua(g["ch"]) for g in glyphs)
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
                                       and abs(g["y"] - ys[n_strings - source["string"]]) < grace_y_tol for g in small):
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
