"""配对标准五线谱 + 六线谱同显时的节奏恢复与延音对齐。"""
from fractions import Fraction

from ..gpif import beat_quarters, full_measure_rests, meter_quarters, normalize_meter
from ..layout import tab_space
from .bends import apply_bends
from .common import (
    SMUFL_FLAGS_DOWN,
    SMUFL_FLAGS_UP,
    _SMUFL_NOTEHEADS,
    _SMUFL_STD_RESTS,
    _TUPLET_RATIOS,
    _arc_string,
    _point_in_poly,
    _poly_area,
    _printed_arcs,
    _staff_waves,
    link_ghost_ties,
    staff_marks,
)
from .glyph_tab import mark_slides, mark_slurs, printed_tuplets
from .markers import staff_time_signatures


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


def _find_arpeggio_ids(raw_fills, nested_ids, s_sp):
    """识别五线谱中的竖直扫弦波浪线及其上下端方向箭头，返回应排除的 id 集合。"""
    arpeggio_ids = set()
    wavy_cands = [
        f for f in raw_fills
        if id(f) not in nested_ids and not f["holes"]
        and 0.22 <= f["w"] <= 0.72 and 0.65 <= f["h"] <= 1.80
    ]
    wavy_cols = []
    for f in sorted(wavy_cands, key=lambda item: (item["cx"], item["y0"])):
        placed = False
        for col in wavy_cols:
            if abs(f["cx"] - col[0]["cx"]) <= 0.35 * s_sp:
                col.append(f)
                placed = True
                break
        if not placed:
            wavy_cols.append([f])

    arpeggio_spans = []
    for col in wavy_cols:
        col.sort(key=lambda item: item["y0"])
        used_in_col = set()
        for idx_a, a in enumerate(col):
            if id(a) in used_in_col:
                continue
            chain = [a]
            for b in col[idx_a + 1:]:
                if -0.45 * s_sp <= b["y0"] - chain[-1]["y1"] <= 0.45 * s_sp:
                    chain.append(b)
            if len(chain) >= 3:
                for item_c in chain:
                    arpeggio_ids.add(id(item_c))
                    used_in_col.add(id(item_c))
                arpeggio_spans.append((
                    sum(item_c["cx"] for item_c in chain) / len(chain),
                    min(item_c["y0"] for item_c in chain),
                    max(item_c["y1"] for item_c in chain),
                ))

    if arpeggio_spans:
        for f in raw_fills:
            if id(f) in nested_ids or id(f) in arpeggio_ids or f["holes"]:
                continue
            if f["w"] > 1.5 or f["h"] > 3.0:
                continue
            for wx, wy0, wy1 in arpeggio_spans:
                if abs(f["cx"] - wx) <= 0.65 * s_sp and (
                    (wy0 - 0.6 * s_sp <= f["y1"] <= wy0 + 1.0 * s_sp)
                    or (wy1 - 1.0 * s_sp <= f["y0"] <= wy1 + 0.6 * s_sp)
                ):
                    arpeggio_ids.add(id(f))
                    break
    return arpeggio_ids


def _extract_std_bar_shapes(page, tab, std_staff, space, marks, n_strings):
    """从配对五线谱区提取符杠、符头、符干、符尾、休止符、附点及有效颤音。"""
    low, high = tab["ys"][0], tab["ys"][-1]
    s_lo, s_hi = std_staff["ys"][0], std_staff["ys"][-1]
    s_sp = std_staff["space"]
    y_band_lo = high + 0.15 * space
    y_band_hi = s_hi + 8.5 * s_sp

    # 1) 提取五线谱区填充路径（符杠 + 原始几何图形）
    raw_fills = []
    beams = []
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

    # 2) 建立内孔嵌套并排除竖直扫弦波浪/箭头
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

    arpeggio_ids = _find_arpeggio_ids(raw_fills, nested_ids, s_sp)
    nested_ids.update(arpeggio_ids)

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

    # 过滤掉与五线谱符头或扫弦波浪/箭头重叠的假颤音
    wave_blockers = [
        (hx0 - 0.25 * s_sp, hx1 + 0.25 * s_sp, hcy - 0.75 * s_sp, hcy + 0.75 * s_sp)
        for _, hx0, hx1, hcy, _ in heads
    ]
    for f in raw_fills:
        if id(f) in arpeggio_ids:
            wave_blockers.append(
                (f["x0"] - 0.25 * s_sp, f["x1"] + 0.25 * s_sp, f["y0"] - 0.25 * s_sp, f["y1"] + 0.25 * s_sp)
            )
    waves = []
    for mw in _staff_waves(marks, n_strings=n_strings):
        my0 = low + mw.y * space
        my1 = my0 + mw.height * space
        if any(
            mw.right >= bx0 and mw.x <= bx1 and my1 >= by0 and my0 <= by1
            for bx0, bx1, by0, by1 in wave_blockers
        ):
            continue
        waves.append(mw)

    # 3) 兼容 SMuFL 字形绘制的五线谱符头/休止符/符尾/附点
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

    # 4) 前置提取贴近非全音符符头边缘的竖线符干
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

    # 5) 从剩余图形中识别符尾（含多旗内孔）、休止符、附点
    for f in raw_fills:
        if id(f) in nested_ids:
            continue
        w, h, solid, y_rel = f["w"], f["h"], f["solid"], f["y_rel"]
        hole_poly_area = sum(_poly_area(h_item["pts"]) for h_item in f["holes"])
        net_solid = max(0.0, _poly_area(f["pts"]) - hole_poly_area) / max(1e-6, f["area"])
        near_stem_right = any(
            abs(f["x0"] - sx) < 0.35 * s_sp
            and f["y0"] <= shi + 0.6 * s_sp and f["y1"] >= slo - 0.6 * s_sp
            for sx, slo, shi in stems
        )
        if near_stem_right and len(f["holes"]) <= 3 and 0.65 < w < 1.65 and 1.8 < h < 5.2:
            if not f["holes"] and solid < 0.38:
                flags.append(f)
                continue
            if f["holes"] and h >= 2.4 and net_solid < 0.52 and all(h_item["h"] < 1.5 for h_item in f["holes"]):
                n_holes = len(f["holes"])
                f["levels"] = 3 if n_holes >= 2 or h > 4.2 else 2
                flags.append(f)
                continue
        if f["holes"]:
            continue
        near_stem = near_stem_right or any(
            abs(f["x1"] - sx) < 0.35 * s_sp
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

    return beams, heads, flags, rests, dots, stems, waves


def _collect_tuplet_markers(page, high, space, s_hi, s_sp):
    """提取五线谱连音数字与水平翼线，排除两位数、跳房子与文本数字。"""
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
    return tri_glyphs, std_hsegs


def _build_std_slots(bar_heads, bar_stems, bar_rests, bar_dots, s_sp):
    """按符干聚合符头、补入全音符并归属附点，返回 (slots, assigned_dots)。"""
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

    return slots, assigned_dots


def _align_tab_to_slots(tab, slots, left, right, space):
    """聚合本小节六线谱品位簇并匹配至五线谱槽位，未配对音符并入最近槽位。"""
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
    if slots:
        for ti, (tx, tns) in enumerate(tab_clusters):
            if ti not in matched_tab:
                nearest_si = min(range(len(slots)), key=lambda idx: abs(slots[idx]["x"] - tx))
                slot_notes[nearest_si].extend(tns)
    return slot_notes


def _build_paired_bar_evs(slots, slot_notes, bar_beams, flags, bar_rests, assigned_dots, meter, s_sp):
    """由五线谱休止符与槽位构造按 x 排序的事件列表 [(x, beat_dict), ...]。"""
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

    for idx_s, sl in enumerate(slots):
        shds = sl["heads"]
        st = sl["stem"]
        levels = 0
        is_half_head = False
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
                is_half_head = any(h[4] == "half" for h in shds)
                dur = 2.0 if is_half_head else 1.0
        dc = _count_horizontal_dots(assigned_dots.get(("head", idx_s), []), s_sp)
        if dc == 1:
            dur *= 1.5
        elif dc >= 2:
            dur *= 1.75

        ns = slot_notes[idx_s]
        beat_item = {"dur": dur, "notes": ns, "_slot_x": sl["x"]}
        if (
            st is not None
            and levels == 0
            and not is_half_head
            and ns
            and all(n.get("dead") for n in ns)
        ):
            beat_item["_dead_half_cand"] = True
        evs.append((sl["x"], beat_item))

    evs.sort(key=lambda pair: pair[0])
    return evs


def _apply_paired_ties_and_vibrato(
    evs, arcs, waves, previous, space, n_strings, all_bound_chords, all_bound_notes
):
    """按时间顺序补齐隐藏品位延音，标注波浪颤音并收集绑定后的音符/和弦。"""
    wave_pad = 0.16 * space
    local_prev = dict(previous)
    for _, beat in evs:
        slot_x = beat.pop("_slot_x", None)
        if slot_x is None:
            local_prev.clear()
            continue
        if not beat["notes"] and local_prev:
            arc_strings = {
                _arc_string(ay_norm, ah_norm, n_strings=n_strings)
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


def _apply_paired_tuplets_and_dead_disambig(
    evs, tri_glyphs, std_hsegs, bar_beams, tab_tuplets, left, right, space, s_sp, meter
):
    """标注五线谱与 TAB 下方连音组，并消解无符杠制音 X 的四分/二分歧义。"""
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

    if evs:
        target_q = meter_quarters(meter)
        cur_q = sum((beat_quarters(b) for _, b in evs), Fraction(0))
        if cur_q < target_q:
            deficit = target_q - cur_q
            cands = []
            for idx_e, (ex, b) in enumerate(evs):
                if b.get("_dead_half_cand") and not b.get("tuplet") and (b["dur"] * 2) in (2.0, 3.0, 3.5):
                    next_x = evs[idx_e + 1][0] if idx_e + 1 < len(evs) else right
                    cands.append((next_x - ex, b, beat_quarters(b)))
            if cands:
                exact_singles = [item for item in cands if item[2] == deficit]
                if exact_singles:
                    _, best_b, _ = max(exact_singles, key=lambda item: item[0])
                    best_b["dur"] *= 2.0
                elif sum((item[2] for item in cands), Fraction(0)) == deficit:
                    for _, cand_b, _ in cands:
                        cand_b["dur"] *= 2.0
        for _, b in evs:
            b.pop("_dead_half_cand", None)


def read_paired_standard_system(page, tab, std_staff, edges, meter, previous):
    """从 TAB 谱表正上方配对的标准五线谱恢复节奏与延音，返回 [(meter, beats), ...]。"""
    meter = normalize_meter(meter)
    ys = tab["ys"]
    n_strings = len(ys)
    low, high = ys[0], ys[-1]
    space = tab_space(tab)
    s_hi = std_staff["ys"][-1]
    s_sp = std_staff["space"]

    marks = staff_marks(page, tab, low, space)
    arcs = _printed_arcs(page, tab, marks, low, space)
    signatures = staff_time_signatures(page, tab, space, std_staff=std_staff)
    tab_tuplets = printed_tuplets(page, low, space)

    beams, heads, flags, rests, dots, stems, waves = _extract_std_bar_shapes(
        page, tab, std_staff, space, marks, n_strings
    )
    tri_glyphs, std_hsegs = _collect_tuplet_markers(page, high, space, s_hi, s_sp)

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

        slots, assigned_dots = _build_std_slots(bar_heads, bar_stems, bar_rests, bar_dots, s_sp)
        slot_notes = _align_tab_to_slots(tab, slots, left, right, space)
        evs = _build_paired_bar_evs(
            slots, slot_notes, bar_beams, flags, bar_rests, assigned_dots, meter, s_sp
        )
        _apply_paired_ties_and_vibrato(
            evs, arcs, waves, previous, space, n_strings, all_bound_chords, all_bound_notes
        )
        _apply_paired_tuplets_and_dead_disambig(
            evs, tri_glyphs, std_hsegs, bar_beams, tab_tuplets, left, right, space, s_sp, meter
        )

        beats = [b for _, b in evs] if evs else full_measure_rests(meter)
        for beat in beats:
            link_ghost_ties(beat["notes"], previous, inherit_dead=True)
        result.append((meter, beats))

    mark_slides(page, tab, all_bound_notes, space)
    mark_slurs(arcs, all_bound_notes, space, n_strings=n_strings)
    glyphs = [g for g in page.get("glyphs", ()) if low - space < g["y"] < high + 5 * space]
    apply_bends(page, glyphs, all_bound_chords, ys, space)
    return result
