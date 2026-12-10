"""Recover tracks, beats and playing techniques from page geometry."""
from fractions import Fraction
import re

from .gpif import beat_quarters, full_measure_rests, meter_quarters
from .layout import (
    _cluster_hlines,
    barlines,
    group_systems,
    hlines,
    merge_barlines,
    staff_label,
    standard_staff_above,
    tab_space,
)
from .notation import (
    annotate_top_staff,
    link_pair,
    outlined_tab_line_glyphs,
    printed_system,
    read_glyph_system,
    read_paired_standard_system,
    staff_key_signatures,
    staff_stems,
    staff_tempos,
    staff_time_signatures,
    staff_triplet_feels,
)
from .pdfparse import Pdf


def track_key(index: int) -> str:
    """将 0-based 轨索引映射为内部轨键名（I/II/III/IV/T5...）。"""
    names = ("I", "II", "III", "IV")
    return names[index] if index < len(names) else f"T{index + 1}"


def _char_width(glyph, space):
    w = glyph.get("w")
    if w is not None and w > 0:
        return float(w)
    size = glyph.get("size")
    return size * 0.52 if size else 0.52 * space


def measure_numbers(d, y_lo, y_hi, space=6.4):
    """Measure-number row just above the top staff."""
    gs = [g for g in d["glyphs"]
          if 0.55 * space <= g["size"] <= 1.25 * space
          and g["ch"].isdigit() and y_lo < g["y"] < y_hi]
    if not gs:
        return []
    ordered = sorted(gs, key=lambda g: g["y"])
    rows = []
    for g in ordered:
        if rows and abs(g["y"] - rows[-1][0]["y"]) <= 0.25 * space:
            rows[-1].append(g)
        else:
            rows.append([g])
    best = []
    gap_tol = 0.55 * space
    for items in rows:
        items.sort(key=lambda g: g["x"])
        nums = []
        cur = ""
        start = None
        prev = None
        for it in items:
            if prev is not None and it["x"] - prev > gap_tol:
                nums.append((start, cur))
                cur = ""
                start = None
            if start is None:
                start = it["x"]
            cur += it["ch"]
            prev = it["x"]
        if cur:
            nums.append((start, cur))
        # 小节号应按从左到右严格递增，避免将上方孤立数字误认作小节号
        vals = [int(v) for _, v in nums]
        if vals and all(a < b for a, b in zip(vals, vals[1:])) and len(nums) > len(best):
            best = nums
    return best


def measure_edges(tab, bars, notes_x, nums=None, space=6.4):
    x0, x1 = tab["x0"], tab["x1"]
    bars = merge_barlines([b for b in bars if x0 - 0.35 * space <= b <= x1 + 0.35 * space],
                          tol=0.65 * space)
    right = bars[-1] if bars and bars[-1] - x1 > -space else x1
    min_gap = 1.3 * space
    if nums:
        edges = [x for x, _ in nums]
        if not edges:
            return []
        if any(x0 < x < edges[0] for x in notes_x):
            edges.insert(0, x0)
        if right > edges[-1] + min_gap:
            edges.append(right)
        return edges
    edges = [x0]
    for b in bars:
        if b - edges[-1] > min_gap:
            edges.append(b)
    if right - edges[-1] > min_gap:
        edges.append(right)
    if len(edges) > 2 and not any(edges[0] < x < edges[1] for x in notes_x):
        edges = edges[1:]
    return edges


def line_glyphs(d, y_line, tol_up=None, tol_dn=None, space=6.4):
    if tol_up is None:
        tol_up = 0.68 * space
    if tol_dn is None:
        tol_dn = 0.25 * space
    out = []
    for g in d["glyphs"]:
        if g["ch"].isdigit() and g.get("size", 0) >= 1.55 * space:
            continue
        if (g["ch"].isdigit() or g["ch"] in "()<>X") and y_line - tol_up < g["y"] < y_line + tol_dn:
            out.append(g)
    return sorted(out, key=lambda g: g["x"])


def parse_string_notes(gs, space=6.4):
    out = []
    i = 0
    harm_tol = 1.3 * space
    digit_gap = max(1.2, 0.28 * space)
    while i < len(gs):
        g = gs[i]
        if g["ch"] == "<":
            j = i + 1
            while j < len(gs) and gs[j]["ch"].isdigit():
                j += 1
            if j > i + 1 and j < len(gs) and gs[j]["ch"] == ">":
                digits_str = "".join(it["ch"] for it in gs[i + 1:j])
                touch = int(digits_str)
                if out and out[-1]["text"].isdigit() and g["x"] - out[-1]["x"] < harm_tol:
                    if touch > int(out[-1]["text"]):
                        out[-1]["harmonic_fret"] = touch - int(out[-1]["text"])
                else:
                    end_x = gs[j]["x"] + _char_width(gs[j], space)
                    out.append({
                        "x": (g["x"] + end_x) / 2.0,
                        "text": digits_str,
                        "ghost": False,
                        "harmonic_type": "Natural",
                        "harmonic_fret": touch,
                    })
                i = j + 1
                continue
        if g["ch"] in "<>":
            i += 1
            continue
        if g["ch"] == "X":
            # dead / muted note: drawn as an X instead of a fret number
            out.append({"x": g["x"] + _char_width(g, space) / 2.0, "text": "0", "ghost": False, "dead": True})
            i += 1
            continue
        if g["ch"] == "(":
            j = i + 1
            buf = []
            while j < len(gs) and gs[j]["ch"] != ")":
                buf.append(gs[j]["ch"])
                j += 1
            if buf and j < len(gs):
                end_x = gs[j]["x"] + _char_width(gs[j], space)
                out.append({"x": (g["x"] + end_x) / 2.0, "text": "".join(buf), "ghost": True})
            i = j + 1
            continue
        if g["ch"] == ")":
            i += 1
            continue
        text = g["ch"]
        x1, x2 = g["x"], g["x"] + _char_width(g, space)
        j = i + 1
        while (
            len(text) == 1
            and text.isdigit()
            and j < len(gs)
            and gs[j]["ch"].isdigit()
            and ("bt" not in gs[j - 1] or "bt" not in gs[j] or gs[j - 1]["bt"] == gs[j]["bt"])
            and 10 <= int(text + gs[j]["ch"]) <= 27
            and gs[j]["x"] - (gs[j - 1]["x"] + _char_width(gs[j - 1], space)) < digit_gap
        ):
            text += gs[j]["ch"]
            x2 = gs[j]["x"] + _char_width(gs[j], space)
            j += 1
        out.append({"x": (x1 + x2) / 2.0, "text": text, "ghost": False})
        i = j
    return out


def stems(d, ytop, ybot, space=6.4, x0=0.0, y_ceiling=None):
    out = []
    min_x = max(0.0, x0 - 0.5 * space) if x0 > 0 else 3.0 * space
    x_tol = max(0.3, 0.05 * space)
    for (x1, y1), (x2, y2), lw, col in d["segs"]:
        if abs(x1 - x2) > x_tol or x1 < min_x:
            continue
        lo, hi = min(y1, y2), max(y1, y2)
        if not (0.75 * space < hi - lo < 4.2 * space):
            continue
        is_down = abs(hi - ytop) < space
        is_up = abs(lo - ybot) < space
        if is_up and not is_down and y_ceiling is not None:
            if lo >= ybot + 0.25 * space or hi >= y_ceiling - 0.25 * space:
                continue
        if is_down or is_up:
            out.append({"x": x1})
    return sorted(out, key=lambda s: s["x"])


def collect_tab(d, tab, key, std_staff=None):
    ys = tab["ys"]
    n_strings = len(ys)
    ytop, ybot = ys[0], ys[-1]
    space = tab_space(tab)
    notes = []
    # PDF page space has y pointing UP: the largest y is the top staff line,
    # which is string 1.  tab["ys"] is sorted ascending, so string = n_strings - index.
    for si, y in enumerate(ys):
        for n in parse_string_notes(line_glyphs(d, y, space=space), space=space):
            n["string"] = n_strings - si
            notes.append(n)
    has_tab_glyphs = any(
        tab["x0"] <= g["x"] <= tab["x1"] and ytop - space <= g["y"] <= ybot + space
        for g in d.get("glyphs", ())
    )
    if not notes and not has_tab_glyphs:
        for si, gs in enumerate(outlined_tab_line_glyphs(d, tab, space=space)):
            for n in parse_string_notes(gs, space=space):
                n["string"] = n_strings - si
                notes.append(n)
    y_ceiling = std_staff["ys"][0] if std_staff is not None else None
    return {
        "key": key, "ys": ys, "string_count": n_strings,
        "x0": tab["x0"], "x1": tab["x1"],
        "notes": notes, "stems": stems(d, ytop, ybot, space=space, x0=tab["x0"], y_ceiling=y_ceiling),
    }


VALID_DURS = (0.125, 0.25, 0.375, 0.4375, 0.5, 0.75, 0.875, 1.0, 1.5, 1.75, 2.0, 3.0, 3.5, 4.0)
_VALID_FRACS = frozenset(Fraction(d).limit_denominator(16) for d in VALID_DURS)


def page_tie_curves(d):
    """Unique bezier arcs on a page: (x_left, x_right, y).

    Every tie is stroked with two beziers (one in each direction), so the
    (min x, max x, y) key collapses them."""
    seen = {}
    for p0, c1, c2, p3 in d.get("beziers", []):
        key = (round(min(p0[0], p3[0]), 1), round(max(p0[0], p3[0]), 1), round(p0[1], 1))
        seen[key] = True
    return sorted(seen)


def assign_ties(d, tabs, pending):
    """Attach tie / hammer-on flags to notes.

    The sheet draws both ties and hammer-on runs as a single bezier arc that
    spans the whole group (e.g. 5-6-5), so the arc is expanded into its
    neighbouring note pairs and each pair is classified by fret.
    Arcs that leave the system are matched against the next system."""
    curves = page_tie_curves(d)
    for t in tabs:
        ys = t["ys"]
        n_strings = len(ys)
        space = tab_space(t)
        pad_y = 0.55 * space
        near_x = 1.45 * space
        inner_pad = 0.18 * space
        ymin, ymax = ys[0] - pad_y, ys[-1] + pad_y
        for (x0, x1, y) in curves:
            if not (ymin <= y <= ymax):
                continue
            si = min(range(len(ys)), key=lambda i: abs(ys[i] - y))
            string = n_strings - si
            lefts = [n for n in t["notes"]
                     if n["string"] == string and x0 - near_x <= n["x"] <= x0 + inner_pad]
            rights = [n for n in t["notes"]
                      if n["string"] == string and x1 - inner_pad <= n["x"] <= x1 + near_x]
            if lefts and rights:
                l, r = lefts[-1], rights[0]
                inner = [n for n in t["notes"]
                         if n["string"] == string and l["x"] + inner_pad < n["x"] < r["x"] - inner_pad]
                chain = sorted([l] + inner + [r], key=lambda n: n["x"])
                for a, b in zip(chain, chain[1:]):
                    link_pair(a, b)
            elif lefts:
                l = lefts[-1]
                l["tie_origin"] = True
                pending.append((t["key"], string, l["text"], l, t["sys_id"]))
            elif rights:
                r = rights[0]
                for i, (k, s, txt, ln, sid) in enumerate(pending):
                    if k == t["key"] and s == string and txt == r["text"] and sid == t["sys_id"] - 1:
                        ln["tie_origin"] = True
                        r["tie_dest"] = True
                        pending.pop(i)
                        break


def _continuation_line_end(
    d, x_anchor, y_anchor, space, *, y_offset, y_tol, x_gap_range
):
    """查找跟随在奏法标记右侧的延续水平虚线右端点，未找到返回 None。"""
    end = None
    target_y = y_anchor + y_offset
    min_gap, max_gap = x_gap_range
    h_tol = max(0.4, 0.06 * space)
    for (x1, y1), (x2, y2), _, _ in d["segs"]:
        if abs(y1 - y2) > h_tol or abs(y1 - target_y) > y_tol:
            continue
        a, b = min(x1, x2), max(x1, x2)
        if not (min_gap <= a - x_anchor <= max_gap):
            continue
        end = b if end is None else max(end, b)
    return end


def _apply_span_mark(
    d,
    notes,
    marks,
    space,
    flag_key,
    *,
    anchor_offset,
    max_anchor_dist,
    line_y_offset,
    line_y_tol,
    line_gap_range,
    min_span_extra,
    note_tol,
    min_note_offset=None,
):
    """为一组 (sx, ex, ly) 奏法标记匹配起始拍并沿延续线批量标记 note[flag_key]。"""
    for sx, ex, ly in sorted(marks):
        cands = (
            [n for n in notes if n["x"] >= sx - min_note_offset]
            if min_note_offset is not None
            else notes
        )
        if not cands:
            continue
        anchor_x = sx + anchor_offset
        near = min(cands, key=lambda n: abs(n["x"] - anchor_x))
        if abs(near["x"] - anchor_x) > max_anchor_dist:
            continue
        end = _continuation_line_end(
            d,
            ex,
            ly,
            space,
            y_offset=line_y_offset,
            y_tol=line_y_tol,
            x_gap_range=line_gap_range,
        )
        if end is not None and end > near["x"] + min_span_extra:
            for n in notes:
                if near["x"] - note_tol <= n["x"] <= end + note_tol:
                    n[flag_key] = True
        else:
            for n in notes:
                if abs(n["x"] - near["x"]) < note_tol:
                    n[flag_key] = True


def pm_notes(d, t, y_ceiling=None):
    """Mark notes that carry the P.M. mark.

    The sheet prints 'P.M.' a little left of the note it applies to.  When a
    dotted continuation line follows, every note under that line is palm muted;
    without it, only the note directly under the mark is."""
    if not t["notes"]:
        return
    top = t["ys"][-1]
    space = tab_space(t)
    y_hi = (
        min(top + 4.8 * space, y_ceiling - 0.15 * space)
        if y_ceiling is not None
        else top + 4.0 * space
    )
    marks = [
        (g["x"], g["x"], g["y"])
        for g in d["glyphs"]
        if (
            g["ch"] == "P"
            and any(
                other["ch"] == "M"
                and abs(other["y"] - g["y"]) < max(0.3, 0.06 * space)
                and 0.35 * space < other["x"] - g["x"] < 2.0 * space
                for other in d["glyphs"]
            )
            and top + 0.25 * space < g["y"] < y_hi
            and t["x0"] - 0.8 * space <= g["x"] <= t["x1"] + 0.8 * space
        )
    ]
    _apply_span_mark(
        d,
        t["notes"],
        marks,
        space,
        "pm",
        anchor_offset=space,
        max_anchor_dist=1.6 * space,
        line_y_offset=0.36 * space,
        line_y_tol=0.30 * space,
        line_gap_range=(2.0 * space, 3.3 * space),
        min_span_extra=0.5 * space,
        note_tol=0.25 * space,
    )


def let_ring_notes(d, t):
    """识别谱表上方的 'let ring' 标记及其延续线范围内的延音音符。"""
    if not t["notes"]:
        return
    top = t["ys"][-1]
    space = tab_space(t)
    above = sorted(
        (
            g for g in d["glyphs"]
            if top + 0.25 * space < g["y"] < top + 4.5 * space
            and t["x0"] - 1.5 * space <= g["x"] <= t["x1"] + 1.5 * space
        ),
        key=lambda g: g["y"],
    )
    rows = []
    for g in above:
        if rows and abs(g["y"] - rows[-1][0]["y"]) < 0.3 * space:
            rows[-1].append(g)
        else:
            rows.append([g])

    marks = []
    for row in rows:
        row.sort(key=lambda g: g["x"])
        line_text = "".join(g["ch"] for g in row)
        for m in re.finditer(r"let\s*ring", line_text, re.IGNORECASE):
            sx = row[m.start()]["x"]
            ex = row[m.end() - 1]["x"]
            ly = row[m.start()]["y"]
            marks.append((sx, ex, ly))

    _apply_span_mark(
        d,
        t["notes"],
        marks,
        space,
        "let_ring",
        anchor_offset=1.5 * space,
        max_anchor_dist=2.5 * space,
        line_y_offset=0.35 * space,
        line_y_tol=0.4 * space,
        line_gap_range=(0.2 * space, 2.5 * space),
        min_span_extra=0.3 * space,
        note_tol=0.35 * space,
        min_note_offset=0.3 * space,
    )


def round_quarters(v):
    """Snap a duration in beats (quarter=1) to a value the GPIF can express."""
    return min(VALID_DURS, key=lambda c: abs(c - v))


def rest_run(total):
    """Split a rest length into legal GP durations (2.5 -> [2.0, 0.5])."""
    rem = Fraction(total).limit_denominator(16)
    out = []
    for step in (
        Fraction(4), Fraction(3), Fraction(2), Fraction(3, 2),
        Fraction(1), Fraction(3, 4), Fraction(1, 2), Fraction(3, 8),
        Fraction(1, 4), Fraction(1, 8),
    ):
        while rem >= step:
            out.append(float(step))
            rem -= step
    return out


def _split_fraction(d):
    """将单个合法分数时值一分为二（均分或拆为两个合法 GP 时值）。"""
    half = d / 2
    if half in _VALID_FRACS:
        return half, half
    for a in (Fraction(2), Fraction(1), Fraction(1, 2), Fraction(1, 4)):
        b = d - a
        if b > 0 and b in _VALID_FRACS:
            return a, b
    return None


def fill_durations(n, total=4.0):
    """Return a legal duration list of length n summing to total quarter beats."""
    target = Fraction(total).limit_denominator(16)
    if n < 1:
        raise ValueError(f"Cannot fit {n} beat positions on a sixteenth-note grid.")
    durations = [Fraction(d).limit_denominator(16) for d in rest_run(target)]
    while len(durations) > n:
        merged = False
        for i in range(len(durations) - 1):
            s = durations[i] + durations[i + 1]
            if s in _VALID_FRACS:
                durations[i:i + 2] = [s]
                merged = True
                break
        if not merged:
            raise ValueError(f"Cannot fit {n} beat positions on a sixteenth-note grid.")
    while len(durations) < n:
        splittable = [
            (d, i) for i, d in enumerate(durations) if _split_fraction(d) is not None
        ]
        if not splittable:
            raise ValueError(f"Cannot fit {n} beat positions on a sixteenth-note grid.")
        _, idx = max(splittable, key=lambda item: (item[0], item[1]))
        a, b = _split_fraction(durations[idx])
        durations[idx:idx + 1] = [a, b]
    return [float(d) for d in durations]


def _single_chord_measure(notes, target):
    if target in VALID_DURS:
        return [{"dur": target, "notes": list(notes)}]
    ds = rest_run(target)
    if not ds:
        return []
    out = [{"dur": ds[0], "notes": list(notes)}]
    for d in ds[1:]:
        out.append({"dur": d, "notes": []})
    return out


def beats_for_measure(notes, st, x0, x1, space=6.4, meter=(4, 4)):
    """Return list of beats in quarter-note durations."""
    target = float(meter_quarters(meter))
    grid_tol = 0.25 * space
    stem_tol = 0.8 * space
    if len(st) < 2:
        if not notes:
            return []
        pitch_xs = sorted({round(n["x"], 1) for n in notes})
        if len(pitch_xs) <= 1:
            return _single_chord_measure(notes, target)
        # Some systems have no detectable stems (the tab is drawn with plain
        # note heads).  Place the notes on a 16th grid from their x position
        # instead of dumping them all into one whole note.
        q = (x1 - x0) / target
        if q <= 1:
            return _single_chord_measure(notes, target)
        max_pos = max(0.0, target - 0.5)
        pos = [max(0.0, min(max_pos, round((x - x0) / q * 4.0) / 4.0)) for x in pitch_xs]
        out = []
        prev = 0.0
        for i, p in enumerate(pos):
            grp = [n for n in notes if abs(n["x"] - pitch_xs[i]) < grid_tol]
            if p > prev + 0.01:
                for rd in rest_run(p - prev):
                    out.append({"dur": rd, "notes": []})
                prev = p
            out.append({"dur": 0.25, "notes": grp})
            prev += 0.25
        total = sum(b["dur"] for b in out)
        if out and abs(total - target) > 0.01:
            last = round_quarters(target - (total - out[-1]["dur"]))
            if last in VALID_DURS:
                out[-1]["dur"] = last
        return out
    xs = [s["x"] for s in st]
    pitch_xs = sorted({round(n["x"], 1) for n in notes})
    span = x1 - x0
    if pitch_xs and span > 0 and len(pitch_xs) <= 3 and target > 0.5 * len(pitch_xs):
        fracs = [(x - x0) / span for x in pitch_xs]
        if min(fracs) > 0.55:
            # 尾部弱起风格小节：按可用尾部空间推算合法拍长，而非写死 0.5 拍
            tail_budget = max(0.25 * len(pitch_xs), (1.0 - min(fracs)) * target)
            step = min(1.0, max(0.25, round_quarters(tail_budget / len(pitch_xs))))
            while step * len(pitch_xs) >= target and step > 0.25:
                step = round_quarters(step / 2.0)
            if step * len(pitch_xs) < target:
                out = [{"dur": d, "notes": []} for d in rest_run(target - step * len(pitch_xs))]
                for x in pitch_xs:
                    out.append({"dur": step,
                                "notes": [n for n in notes if round(n["x"], 1) == x]})
                return out
    if len(pitch_xs) <= 1:
        return _single_chord_measure(notes, target)
    ds = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    unit = min((d for d in ds if d > 0), default=1)
    ratios = [max(1, int(round(d / unit))) for d in ds]
    durs = None
    for base in (0.25, 0.5, 0.125):
        cand = [round_quarters(r * base) for r in ratios]
        cand.append(0.5)
        if abs(sum(cand) - target) < 0.02:
            durs = cand
            break
    if durs is None:
        # fall back: one beat per stem, using eighths (or 16ths when crowded)
        n = len(st)
        step = 0.5 if n * 0.5 <= target else 0.25
        durs = [step] * (n - 1)
        rest = target - sum(durs)
        durs.append(rest if rest in VALID_DURS else round_quarters(rest))
    out = []
    for i, s in enumerate(st):
        mine = [n for n in notes if abs(n["x"] - s["x"]) < stem_tol]
        out.append({"dur": durs[i], "notes": mine})
    # never drop a note: anything that matched no stem joins the nearest beat
    for n in notes:
        if not any(abs(n["x"] - s["x"]) < stem_tol for s in st):
            j = min(range(len(st)), key=lambda i: abs(st[i]["x"] - n["x"]))
            out[j]["notes"].append(n)
    return out


def _single_staff_bars(d, low, high, space):
    """提取匹配单轨谱表高度的小节线 x 坐标（兼容矩形与描边线段）。"""
    target_h = high - low
    y_tol = 0.25 * space
    h_tol = 0.25 * space
    max_w = 0.45 * space
    xs = [
        x for x, y, w, h, _ in d.get("rects", ())
        if w < max_w and abs(y - low) < y_tol and abs(h - target_h) < h_tol
    ]
    for (x1, y1), (x2, y2), _, _ in d.get("segs", ()):
        if abs(x1 - x2) < 0.35:
            lo, hi = min(y1, y2), max(y1, y2)
            if abs(lo - low) < y_tol and abs((hi - lo) - target_h) < h_tol:
                xs.append(x1)
    return xs


def _resolve_measure_beats(
    t, mi, x0, x1, space, cur_meter, is_score_first_bar, pickup
):
    """按四层回退解析单个小节的拍列表与拍号，并在必要时处理首小节弱起与总拍数填充。"""
    target_q = meter_quarters(cur_meter)
    target_f = float(target_q)
    ns = [n for n in t["notes"] if x0 - 0.16 * space <= n["x"] < x1]
    st = [s for s in t["stems"] if x0 - 0.16 * space <= s["x"] < x1]
    printed = t["glyph_bars"][mi] if t["glyph_bars"] is not None else []
    engraved = t["engraved"]
    printed_q = (
        sum((beat_quarters(b) for b in printed), Fraction(0))
        if printed and all(b["dur"] > 0 for b in printed)
        else None
    )

    if printed_q == target_q:
        beats = printed
    elif (
        is_score_first_bar
        and printed_q is not None
        and 0 < printed_q < target_q
        and any(b["notes"] for b in printed)
    ):
        beats = [{"dur": rd, "notes": []} for rd in rest_run(float(target_q - printed_q))] + printed
    elif engraved is not None:
        cur_meter, beats = engraved[mi]
        target_q = meter_quarters(cur_meter)
        target_f = float(target_q)
        eng_q = sum((beat_quarters(b) for b in beats), Fraction(0))
        if eng_q != target_q:
            if is_score_first_bar and 0 < eng_q < target_q and any(b["notes"] for b in beats):
                beats = [{"dur": rd, "notes": []} for rd in rest_run(float(target_q - eng_q))] + beats
            else:
                beats = beats_for_measure(ns, st, x0, x1, space=space, meter=cur_meter)
    else:
        beats = beats_for_measure(ns, st, x0, x1, space=space, meter=cur_meter)

    if not beats:
        beats = full_measure_rests(cur_meter)

    # only the very first measure of the whole score is a pickup bar
    if pickup and is_score_first_bar and target_f > 0.5:
        alln = [n for b in beats for n in b["notes"]]
        if alln:
            beats = [{"dur": rd, "notes": []} for rd in rest_run(target_f - 0.5)]
            beats.append({"dur": 0.5, "notes": alln})

    total = float(sum((beat_quarters(b) for b in beats), Fraction(0)))
    if abs(total - target_f) > 0.02:
        for bb, dd in zip(beats, fill_durations(len(beats), total=target_f)):
            bb["dur"] = dd
        total = float(sum((beat_quarters(bb) for bb in beats), Fraction(0)))
    return cur_meter, beats, total, target_f


def _collect_system_markers(d, tabs, edges, space, sys_start_meter, key_sig, triplet_feel, is_score_first_sys):
    """提取系统内的拍号、速度、Swing 记号与调号事件。"""
    raw_sigs = []
    for t in tabs:
        raw_sigs.extend(staff_time_signatures(d, t, space, std_staff=t["std_staff"]))
    raw_sigs.sort(key=lambda item: item[0])
    sig_events = []
    for sx, sm in raw_sigs:
        if sig_events and abs(sx - sig_events[-1][0]) < 0.5 * space and sm == sig_events[-1][1]:
            continue
        sig_events.append((sx, sm))

    bar_meters = []
    cur_m = sys_start_meter
    for left, right in zip(edges, edges[1:]):
        for sx, sm in sig_events:
            if left - 0.2 * space <= sx < right:
                cur_m = sm
        bar_meters.append(cur_m)

    top_ref = tabs[0]
    bar_tempos = staff_tempos(
        d, top_ref, edges, space, std_staff=top_ref["std_staff"], is_first_system=is_score_first_sys
    )
    bar_feels = staff_triplet_feels(
        d, top_ref, edges, space, std_staff=top_ref["std_staff"], is_first_system=is_score_first_sys
    )
    meas_feels = []
    for mi in range(len(edges) - 1):
        if mi in bar_feels:
            triplet_feel = bar_feels[mi]
        meas_feels.append(triplet_feel)

    bar_keys = {}
    if top_ref["std_staff"] is not None:
        bar_keys = staff_key_signatures(
            d, top_ref["std_staff"], edges, space, sig_events=sig_events, prev_key_sig=key_sig
        )
        if bar_keys:
            key_sig = bar_keys[max(bar_keys)]
    return bar_meters, bar_tempos, meas_feels, bar_keys, key_sig, triplet_feel


def build(path, track_count, pickup):
    if track_count < 1:
        raise ValueError(f"Unsupported track count: {track_count}")
    pdf = Pdf(path)
    keys = [track_key(i) for i in range(track_count)]
    tracks = {k: [] for k in keys}
    report = []
    pending_ties = []
    sys_global = 0
    meter = (4, 4)
    key_sig = None
    triplet_feel = None
    previous_std = {k: {} for k in keys}
    previous_glyph_notes = {k: {} for k in keys}
    for pi in range(len(pdf.pages)):
        d = pdf.parse_page(pi)
        systems = group_systems(d, track_count=track_count)
        if not systems or any(len(sys_tabs) != track_count for sys_tabs in systems):
            raise ValueError(f"Page {pi + 1}: cannot locate the requested TAB layout.")
        first_tab = systems[0][0]
        page_space = tab_space(first_tab)
        min_strings = min(len(tab["ys"]) for sys_tabs in systems for tab in sys_tabs)
        all_bars = barlines(d, space=page_space, min_strings=min_strings)
        h_rows = _cluster_hlines(hlines(d))
        for sys_tabs in systems:
            top_y = sys_tabs[-1]["ys"][0]
            ref_tab = sys_tabs[0]
            space = tab_space(ref_tab)
            bars = sorted(x for x, y, h in all_bars if abs(y - top_y) < 0.8 * space)
            tabs = []
            for idx_t, raw_tab in enumerate(sys_tabs):
                std_staff = standard_staff_above(d, raw_tab, h_rows)
                t = collect_tab(d, raw_tab, keys[idx_t], std_staff=std_staff)
                t["std_staff"] = std_staff
                tabs.append(t)
            all_x = [n["x"] for t in tabs for n in t["notes"]]
            ref = tabs[0]
            top_line = ref_tab["ys"][-1]
            nums = measure_numbers(d, top_line + 0.08 * space, top_line + 1.3 * space, space=space)
            edges = measure_edges(ref, bars, all_x, nums, space=space)

            low, high = ref_tab["ys"][0], ref_tab["ys"][-1]
            single_bars = _single_staff_bars(d, low, high, space)
            if (track_count == 1 or not bars) and single_bars:
                left, right = ref_tab["x0"], ref_tab["x1"]
                inner_bars = [x for x in single_bars if left + 0.8 * space < x < right - 0.9 * space]
                edges = [left, *merge_barlines(inner_bars, tol=0.65 * space), right]

            for idx_t, t in enumerate(tabs):
                t["sys_id"] = sys_global
                if t["std_staff"] is not None:
                    pm_ceiling = t["std_staff"]["ys"][0]
                elif idx_t > 0:
                    pm_ceiling = tabs[idx_t - 1]["ys"][0]
                else:
                    pm_ceiling = None
                pm_notes(d, t, y_ceiling=pm_ceiling)
                let_ring_notes(d, t)
            is_first_system = (sys_global == 0)
            sys_global += 1
            sys_start_meter = meter

            bar_meters, bar_tempos, meas_feels, bar_keys, key_sig, triplet_feel = (
                _collect_system_markers(
                    d,
                    tabs,
                    edges,
                    space,
                    sys_start_meter,
                    key_sig,
                    triplet_feel,
                    pi == 0 and is_first_system,
                )
            )

            for t in tabs:
                t["glyph_bars"] = read_glyph_system(
                    d, t, edges, previous_glyph_notes[t["key"]], meters=bar_meters
                )
                t["engraved"] = None
                if t["glyph_bars"] is None:
                    t_low, t_high = t["ys"][0], t["ys"][-1]
                    t_space = tab_space(t)
                    track_bars = _single_staff_bars(d, t_low, t_high, t_space)
                    if t["std_staff"] is not None and not t["stems"]:
                        t["engraved"] = read_paired_standard_system(
                            d, t, t["std_staff"], edges, sys_start_meter, previous_std[t["key"]]
                        )
                    elif track_bars or (bars and staff_stems(d, t_low, t_space)):
                        t["engraved"] = printed_system(
                            d, t, edges, sys_start_meter, previous_std[t["key"]]
                        )
                    if t["engraved"]:
                        bar_meters = [m for m, _ in t["engraved"]]

            if bar_meters:
                meter = bar_meters[-1]

            plain_tabs = [t for t in tabs if t["glyph_bars"] is None and t["engraved"] is None]
            if plain_tabs:
                assign_ties(d, plain_tabs, pending_ties)
            # Some tabs are drawn without detectable stems (plain note heads).
            # Multiple tracks of a system share the beat grid, so borrow
            # another track's stems before falling back to x-position guessing.
            for t in tabs:
                if not t["stems"]:
                    for other in tabs:
                        if other is not t and other["stems"]:
                            t["stems"] = other["stems"]
                            break

            for t in tabs:
                label = staff_label(d, t, std_staff=t["std_staff"]) if is_first_system else ""
                row_start = len(tracks[t["key"]])
                for mi in range(len(edges) - 1):
                    x0, x1 = edges[mi], edges[mi + 1]
                    cur_meter, beats, total, target_f = _resolve_measure_beats(
                        t, mi, x0, x1, space, bar_meters[mi], pi == 0 and is_first_system and mi == 0, pickup
                    )
                    if abs(total - target_f) > 0.05:
                        report.append("p%d sys%.0f %s m%d total=%.2f beats=%d" % (
                            pi + 1, top_y, t["key"], mi + 1, total, len(beats)))
                    meas = {
                        "page": pi + 1, "sys": top_y, "m": mi + 1,
                        "label": label,
                        "string_count": len(t["ys"]),
                        "x0": x0, "x1": x1, "beats": beats, "meter": cur_meter,
                        "key_sig": bar_keys.get(mi, key_sig if key_sig is not None else 0),
                    }
                    if mi in bar_tempos:
                        meas["tempo"] = bar_tempos[mi]
                    if meas_feels[mi]:
                        meas["triplet_feel"] = meas_feels[mi]
                    tracks[t["key"]].append(meas)
                if t["key"] == "I":
                    annotate_top_staff(d, t, tracks["I"][row_start:], std_staff=t["std_staff"])
    return tracks, report
