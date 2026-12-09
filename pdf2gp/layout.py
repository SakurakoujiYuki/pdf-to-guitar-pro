"""Locate six-line TAB staves, paired systems, bar lines, and left-margin labels."""
import re


def hlines(d):
    out = []
    for (x1, y1), (x2, y2), lw, col in d["segs"]:
        if abs(y1 - y2) < 0.35 and abs(x1 - x2) > 1.0:
            out.append((min(x1, x2), max(x1, x2), (y1 + y2) / 2.0))
    return out


def _cluster_hlines(segs):
    """将近水平线段按 y 邻近聚簇合并为横向行：(y_mean, total_len, x0, x1, span, row_segs)。"""
    raw = sorted(segs, key=lambda item: item[2])
    clusters = []
    for x1, x2, y in raw:
        if clusters and abs(y - clusters[-1][-1][2]) <= 0.25:
            clusters[-1].append((x1, x2, y))
        else:
            clusters.append([(x1, x2, y)])

    rows = []
    for items in clusters:
        y_mean = sum(it[2] for it in items) / len(items)
        total = sum(it[1] - it[0] for it in items)
        x0 = min(it[0] for it in items)
        x1 = max(it[1] for it in items)
        span = x1 - x0
        if span > 20.0 and total >= span * 0.30:
            rows.append((y_mean, total, x0, x1, span, [(it[0], it[1]) for it in items]))
    return rows


def _is_chord_diagram_row(row_segs, space):
    """判断横向线簇是否为一排并列的和弦指位图横线（多段短线且存在大空隙）。"""
    if not row_segs:
        return False
    merged = []
    tol = 0.1 * space
    for a, b in sorted(row_segs):
        if merged and a <= merged[-1][1] + tol:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    if len(merged) < 3:
        return False
    if not all((b - a) <= 5.5 * space for a, b in merged):
        return False
    wide_gaps = sum(1 for (_, b1), (a2, _) in zip(merged, merged[1:]) if a2 - b1 > 2.5 * space)
    return wide_gaps >= 2


def _has_end_barline(d, x1, y0, y5, space):
    """检查短谱表右端是否存在高度约 5*space 的终结小节线。"""
    for rx, ry, rw, rh, _ in d.get("rects", ()):
        if (rw < 0.5 * space and abs(rx - x1) <= 1.2 * space
                and 4.5 * space <= rh <= 5.6 * space
                and ry <= y0 + 0.3 * space and ry + rh >= y5 - 0.3 * space):
            return True
    for (sx1, sy1), (sx2, sy2), _, _ in d.get("segs", ()):
        if abs(sx1 - sx2) < 0.35:
            lo, hi = min(sy1, sy2), max(sy1, sy2)
            rh = hi - lo
            if (abs(sx1 - x1) <= 1.2 * space and 4.5 * space <= rh <= 5.6 * space
                    and lo <= y0 + 0.3 * space and hi >= y5 - 0.3 * space):
                return True
    return False


def _aligned_neighbor(row, x0, x1, ref_y, space, tol):
    """判断相邻水平行是否与当前 6 线组等距且左右对齐（防 7+ 线网格误判）。"""
    ry, _, rx0, rx1, _, _ = row
    return (abs(abs(ry - ref_y) - space) <= tol
            and abs(rx0 - x0) <= 1.5 * space
            and abs(rx1 - x1) <= 1.5 * space)


def tab_groups(d):
    rows = _cluster_hlines(hlines(d))
    candidates = []
    i = 0
    while i + 5 < len(rows):
        run = rows[i:i + 6]
        ys = [r[0] for r in run]
        space = (ys[-1] - ys[0]) / 5.0
        if not 3.0 <= space <= 30.0:
            i += 1
            continue
        ds = [ys[k + 1] - ys[k] for k in range(5)]
        tol = max(0.35, 0.08 * space)
        if max(ds) - min(ds) > tol:
            i += 1
            continue
        x0s = [r[2] for r in run]
        x1s = [r[3] for r in run]
        if max(x0s) - min(x0s) > 1.5 * space or max(x1s) - min(x1s) > 1.5 * space:
            i += 1
            continue
        x0, x1 = min(x0s), max(x1s)
        span = x1 - x0
        if span < 6.0 * space or any(r[1] < span * 0.35 for r in run):
            i += 1
            continue
        if sum(1 for r in run if _is_chord_diagram_row(r[5], space)) > 3:
            i += 1
            continue
        if i > 0 and _aligned_neighbor(rows[i - 1], x0, x1, ys[0], space, tol):
            i += 1
            continue
        if i + 6 < len(rows) and _aligned_neighbor(rows[i + 6], x0, x1, ys[-1], space, tol):
            i += 1
            continue
        candidates.append({"ys": ys, "x0": x0, "x1": x1, "space": space})
        i += 6

    if not candidates:
        return []

    max_span = max(c["x1"] - c["x0"] for c in candidates)
    main_x0s = [c["x0"] for c in candidates if (c["x1"] - c["x0"]) >= 0.65 * max_span]

    groups = []
    for c in candidates:
        span = c["x1"] - c["x0"]
        sp = c["space"]
        if any(
            other is not c
            and other["ys"][-1] < c["ys"][0] < other["ys"][-1] + 12.0 * other["space"]
            and abs(c["x0"] - other["x0"]) <= 1.5 * other["space"]
            and abs(c["x1"] - other["x1"]) <= 1.5 * other["space"]
            and 0.55 * other["space"] <= sp <= 0.80 * other["space"]
            for other in candidates
        ):
            continue
        if span < 0.65 * max_span or max_span < 25.0 * sp:
            aligned_main = any(abs(c["x0"] - mx0) <= 1.5 * sp for mx0 in main_x0s)
            if not (aligned_main or _has_end_barline(d, c["x1"], c["ys"][0], c["ys"][-1], sp)):
                continue
        groups.append({"ys": c["ys"], "x0": c["x0"], "x1": c["x1"]})
    return groups


def standard_staff_above(d, tab, rows=None):
    """查找紧贴在六线谱 tab 正上方、左右对齐的 5 线标准五线谱。"""
    low, high = tab["ys"][0], tab["ys"][-1]
    sp = (high - low) / 5.0
    if sp <= 0:
        return None
    span = tab["x1"] - tab["x0"]
    if rows is None:
        rows = _cluster_hlines(hlines(d))
    cands = [
        r for r in rows
        if high + 0.5 * sp < r[0] < high + 14.0 * sp
        and abs(r[2] - tab["x0"]) <= 1.5 * sp
        and abs(r[3] - tab["x1"]) <= 1.5 * sp
        and r[4] >= 0.85 * span
    ]
    cands.sort(key=lambda r: r[0])
    for i in range(len(cands) - 4):
        run = cands[i:i + 5]
        ys5 = [r[0] for r in run]
        s_sp = (ys5[-1] - ys5[0]) / 4.0
        ds = [ys5[k + 1] - ys5[k] for k in range(4)]
        tol = max(0.5, 0.08 * s_sp)
        if max(ds) - min(ds) <= tol and 0.55 * sp <= s_sp <= 0.80 * sp:
            return {
                "ys": ys5,
                "x0": min(r[2] for r in run),
                "x1": max(r[3] for r in run),
                "space": s_sp,
            }
    return None


def group_systems(d, track_count=None):
    """按从上到下顺序将页面六线谱聚类为多轨系统列表 list[list[tab]]。"""
    gs = tab_groups(d)
    if not gs:
        return []
    ordered = list(reversed(gs))
    if track_count == 1:
        return [[tab] for tab in ordered]

    rows = _cluster_hlines(hlines(d))
    eff_top = []
    for i, tab in enumerate(ordered):
        std = standard_staff_above(d, tab, rows)
        if std is not None and (i == 0 or ordered[i - 1]["ys"][0] > std["ys"][-1]):
            eff_top.append(std["ys"][-1])
        else:
            eff_top.append(tab["ys"][-1])

    avg_sp = sum((t["ys"][-1] - t["ys"][0]) / 5.0 for t in ordered) / len(ordered)
    vlines_list = []
    for x, y, w, h, _ in d.get("rects", ()):
        if w < 0.5 * avg_sp and h > 4.5 * avg_sp:
            vlines_list.append((x, y, y + h))
    for (x1, y1), (x2, y2), _, _ in d.get("segs", ()):
        if abs(x1 - x2) < 0.35:
            lo, hi = min(y1, y2), max(y1, y2)
            if hi - lo > 4.5 * avg_sp:
                vlines_list.append((x1, lo, hi))

    edge_info = []
    for i in range(len(ordered) - 1):
        upper, lower = ordered[i], ordered[i + 1]
        if min(upper["x1"], lower["x1"]) <= max(upper["x0"], lower["x0"]):
            edge_info.append((False, float("inf"), 1.0))
            continue
        sp = ((upper["ys"][-1] - upper["ys"][0]) + (lower["ys"][-1] - lower["ys"][0])) / 10.0
        gap = upper["ys"][0] - eff_top[i + 1]
        x_lo = min(upper["x0"], lower["x0"]) - 1.5 * sp
        x_hi = max(upper["x1"], lower["x1"]) + 1.5 * sp
        joined_by_vline = any(
            x_lo <= vx <= x_hi
            and vlo <= lower["ys"][0] + 0.5 * sp
            and vhi >= upper["ys"][-1] - 0.5 * sp
            for vx, vlo, vhi in vlines_list
        )
        edge_info.append((joined_by_vline, gap, sp))

    has_any_vline = any(jv for jv, _, _ in edge_info)
    connected = [
        jv if has_any_vline else (gap < 6.0 * sp)
        for jv, gap, sp in edge_info
    ]

    systems = [[ordered[0]]]
    for i, is_conn in enumerate(connected):
        if is_conn:
            systems[-1].append(ordered[i + 1])
        else:
            systems.append([ordered[i + 1]])

    if track_count is not None and track_count >= 2:
        if all(len(sys_tabs) == track_count for sys_tabs in systems):
            return systems
        if len(ordered) % track_count == 0:
            chunked = [
                ordered[k:k + track_count] for k in range(0, len(ordered), track_count)
            ]
            intra_gaps = [
                ordered[k]["ys"][0] - eff_top[k + 1]
                for k in range(len(ordered) - 1)
                if (k + 1) % track_count != 0
            ]
            inter_gaps = [
                ordered[k]["ys"][0] - eff_top[k + 1]
                for k in range(track_count - 1, len(ordered) - 1, track_count)
            ]
            if not inter_gaps or (intra_gaps and max(intra_gaps) < min(inter_gaps)):
                return chunked
        return systems

    if len({len(sys_tabs) for sys_tabs in systems}) == 1 and len(systems[0]) >= 2:
        return systems
    return [[tab] for tab in ordered]


def pair_systems(d):
    gs = tab_groups(d)
    pairs = []
    i = 0
    while i < len(gs):
        space = (gs[i]["ys"][-1] - gs[i]["ys"][0]) / 5.0
        if i + 1 < len(gs) and gs[i + 1]["ys"][0] - gs[i]["ys"][-1] < 6.0 * space:
            pairs.append({"ii": gs[i], "i": gs[i + 1]})
            i += 2
        else:
            pairs.append({"ii": gs[i], "i": None})
            i += 1
    return pairs


def barlines(d, space=None):
    out = []
    seen = set()
    max_w = 0.35 * space if space is not None else 1.6
    min_h = 4.5 * space if space is not None else 40.0

    for x, y, w, h, _ in d.get("rects", ()):
        if w < max_w and h > min_h:
            key = (round(x, 1), round(y, 1))
            if key not in seen:
                seen.add(key)
                out.append((x, y, h))

    for (x1, y1), (x2, y2), _, _ in d.get("segs", ()):
        if abs(x1 - x2) < 0.35:
            lo, hi = min(y1, y2), max(y1, y2)
            h = hi - lo
            if h > min_h:
                key = (round(x1, 1), round(lo, 1))
                if key not in seen:
                    seen.add(key)
                    out.append((x1, lo, h))
    return out


def merge_barlines(xs, tol=4.0):
    out = []
    for x in sorted(xs):
        if out and x - out[-1] < tol:
            continue
        out.append(x)
    return out


_NOTE_OR_ACC_RE = re.compile(r"^[A-Ga-g#b♯♭]$")
_SINGLE_NOTE_TOKEN_RE = re.compile(r"^[A-Ga-g][#b♯♭]?\d?$")


def _is_smufl_pua(ch):
    return len(ch) == 1 and 0xE000 <= ord(ch) <= 0xF8FF


def staff_label(page, tab, std_staff=None):
    """读取左侧页边轨名：优先识别由下向上的竖排轨名，未命中时回退至左侧横向轨名。"""
    ys = tab["ys"]
    space = (ys[-1] - ys[0]) / 5.0
    if space <= 0:
        return ""
    y_top = std_staff["ys"][-1] if std_staff is not None else ys[-1]
    y_lo = ys[0] - 0.8 * space
    y_hi = y_top + 0.8 * space
    glyphs = page.get("glyphs", ())

    # 先在左侧页边统一识别并排除 6 弦调弦音名列（避免从下往上排布时被误认为竖排轨名）
    margin_cands = [
        g for g in glyphs
        if g.get("ch") and not g["ch"].isspace() and not _is_smufl_pua(g["ch"])
        and tab["x0"] - 14.0 * space <= g["x"] < tab["x0"] - 0.2 * space
        and y_lo <= g["y"] <= y_hi
    ]
    if not margin_cands:
        return ""

    x_cols = []
    for g in sorted(margin_cands, key=lambda item: item["x"]):
        if x_cols and abs(g["x"] - x_cols[-1][-1]["x"]) <= 0.25 * space:
            x_cols[-1].append(g)
        else:
            x_cols.append([g])
    tuning_ids = set()
    for col in x_cols:
        near_strings = sum(
            1 for g in col
            if _NOTE_OR_ACC_RE.match(g["ch"]) and min(abs(g["y"] - y) for y in ys) <= 0.45 * space
        )
        if near_strings >= 4:
            tuning_ids.update(id(g) for g in col)

    rem = [g for g in margin_cands if id(g) not in tuning_ids]
    if not rem:
        return ""

    # 1) 优先匹配紧邻谱表左侧的竖排文本（如 dist.guit. / od.guit. / GtⅠ）
    vert_cands = sorted(
        (g for g in rem if g["x"] > tab["x0"] - 3.5 * space),
        key=lambda g: g["x"],
    )
    columns = []
    for g in vert_cands:
        if columns and abs(g["x"] - columns[-1][-1]["x"]) <= 0.15 * space:
            columns[-1].append(g)
        else:
            columns.append([g])
    for column in columns:
        # 按页面原有出现顺序检查是否为由下向上排列的竖排文本
        in_order = [g for g in glyphs if g in column]
        if len(in_order) > 1 and all(a["y"] < b["y"] for a, b in zip(in_order, in_order[1:])):
            return "".join(g["ch"] for g in in_order).strip()

    # 2) 横向轨名回退：按水平行聚合
    rows = []
    for g in sorted(rem, key=lambda item: item["y"]):
        if rows and abs(g["y"] - rows[-1][0]["y"]) <= 0.28 * space:
            rows[-1].append(g)
        else:
            rows.append([g])

    center_y = (ys[0] + y_top) / 2.0
    best = None
    for row in rows:
        row.sort(key=lambda item: item["x"])
        parts = []
        prev = None
        for g in row:
            if prev is not None and g["x"] - prev["x"] > max(0.9 * space, (prev.get("size") or space) * 0.85):
                parts.append(" ")
            parts.append(g["ch"])
            prev = g
        text = " ".join("".join(parts).strip().split())
        if len(text) < 2 or not any(ch.isalpha() for ch in text) or _SINGLE_NOTE_TOKEN_RE.fullmatch(text):
            continue
        dist = abs(row[0]["y"] - center_y)
        if best is None or dist < best[0]:
            best = (dist, text)
    return best[1] if best else ""
