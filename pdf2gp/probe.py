"""从矢量六线谱 PDF 首页或前几页只读探测音轨数、BPM、调弦、曲名与作者名。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from statistics import median
from typing import Sequence

from .layout import group_systems, standard_staff_above, tab_space
from .notation import outlined_tempos_in_band, staff_time_signatures
from .pdfparse import Pdf
from .tuning import (
    ACCIDENTAL_CHARS,
    NOTE_RE,
    STRING_ASSIGN_RE,
    TUNING_HEADER_RE,
    note_names_to_midi,
    parse_tuning_from_text,
)

# BPM 正则（按优先级：SMuFL/Unicode 音符、Tempo/BPM 显式标注、速度记号等号、轮廓音符留白等号）
_NOTE_SYMBOL_CLASS = r"[\ue1d0-\ue1ff♩♪♫♬𝅝𝅗𝅥𝅘𝅥𝅘𝅥𝅮]"
_TEMPO_WORDS = (
    r"larghissimo|grave|largo|lento|adagio|andante|andantino|moderato|moderate|"
    r"allegretto|allegro|vivace|presto|prestissimo|slow|medium|fast|quick|brisk|"
    r"swing|shuffle|ballad|rock|metal|groove|tempo|速度|q"
)
_TEMPO_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(rf"{_NOTE_SYMBOL_CLASS}[\ue1e7.]?\s*=\s*(\d{{2,3}})(?!\.\d)\b"),
    re.compile(r"(?<![a-zA-Z])(?:tempo|bpm)\s*[:=]?\s*(\d{2,3})(?!\.\d)\b", re.IGNORECASE),
    re.compile(r"\b(\d{2,3})\s*bpm(?![a-zA-Z])", re.IGNORECASE),
    re.compile(rf"(?<![a-zA-Z])(?:{_TEMPO_WORDS})\s*=\s*(\d{{2,3}})(?!\.\d)\b", re.IGNORECASE),
    re.compile(r"^\s*=\s*(\d{2,3})(?!\.\d)(?:\s|$)"),
)

_LEFT_TUNING_SUFFIX_CHARS = set(ACCIDENTAL_CHARS + "012345678")

_SMUFL_RE = re.compile(r"[\ue000-\uf8ff]+")
_HAS_LETTER_RE = re.compile(r"[A-Za-z\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_PAGE_NUM_RE = re.compile(r"^(?:page\s*)?\d+(?:\s*/\s*\d+)?$", re.IGNORECASE)
_STRING_EQ_NOTE_RE = re.compile(r"^(?:[①-⑥\d]\s*)?=\s*[A-G][#b♯♭]?$", re.IGNORECASE)
_CREDIT_LINE_RE = re.compile(
    r"^(?:words\s*(?:&|and)\s*music|music\s*(?:&|and)\s*words|words|lyrics|music|"
    r"composed|arranged|tabbed|transcribed|transcription|scored|copyright|©|\(c\)|"
    r"作词|作曲|编曲|词曲|制谱|扒谱|记谱|作詞|編曲|詞曲|採譜)\b",
    re.IGNORECASE,
)
_ARTIST_CREDIT_PREFIX_RE = re.compile(
    r"^(?:(?:words\s*(?:&|and)\s*music|music\s*(?:&|and)\s*words|music|composed|artist)\s*(?:by)?|by)\s*[:：]?\s*(.+)$",
    re.IGNORECASE,
)
_SECTION_LABEL_RE = re.compile(
    r"^(?:intro|outro|verse|chorus|pre-?chorus|bridge|solo|interlude|coda|ending|"
    r"riff|fill|hook|part|theme|section)(?:[\s\-_]*[\dⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩiIvVxX]+)?$",
    re.IGNORECASE,
)
_CHORD_TOKEN_RE = re.compile(
    r"^[A-G][#b♯♭]?(?:m|maj|min|dim|aug|sus|add|M)?\d*(?:/[A-G][#b♯♭]?)?$"
)
_EXPLICIT_CHORD_RE = re.compile(
    r"^[A-G](?:[#b♯♭]|(?:m|maj|min|dim|aug|sus|add)\d*|(?:/[A-G][#b♯♭]?))+$"
)


@dataclass(frozen=True)
class ScoreInfo:
    """从 PDF 探测出的曲目元信息。"""

    tracks: int | None = None
    tempo: int | None = None
    tuning: tuple[int, ...] | None = None
    title: str | None = None
    artist: str | None = None
    time_signature: tuple[int, int] | None = None
    track_tunings: tuple[tuple[int, ...] | None, ...] | None = None
    track_string_counts: tuple[int, ...] | None = None


def parse_tempo_from_text(text: str) -> int | None:
    """从文本行中解析有效 BPM（20..400），排除 1=C 或非速度标记。"""
    if not text:
        return None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        for pattern in _TEMPO_PATTERNS:
            match = pattern.search(line)
            if match:
                bpm = int(match.group(1))
                if 20 <= bpm <= 400:
                    return bpm
    return None


def _glyph_line_items(glyphs: Sequence[dict], y_tol: float | None = None) -> list[dict]:
    """将 PDF 字形按 y 聚类并按 x 排序合并为保留位置与字号的文本行列表。"""
    if not glyphs:
        return []
    ordered = sorted(glyphs, key=lambda g: (-g["y"], g["x"]))
    clusters: list[tuple[float, float, list[dict]]] = []
    for glyph in ordered:
        gy = glyph["y"]
        gsize = max(4.0, float(glyph.get("size", 8.0) or 8.0))
        if clusters:
            anchor_y, anchor_size, items = clusters[-1]
            tol = y_tol if y_tol is not None else max(2.5, 0.35 * min(gsize, anchor_size))
            if abs(gy - anchor_y) <= tol:
                items.append(glyph)
                continue
        clusters.append((gy, gsize, [glyph]))

    line_items: list[dict] = []
    for anchor_y, anchor_size, items in clusters:
        items.sort(key=lambda g: g["x"])
        parts: list[str] = []
        visible: list[dict] = []
        prev_x: float | None = None
        prev_size = 8.0
        prev_ch = ""
        for item in items:
            ch = item["ch"]
            if not ch or ch == "\ufffd":
                continue
            if prev_x is not None and prev_ch != " " and ch != " ":
                gap = item["x"] - prev_x
                if gap > max(4.5, prev_size * 1.10):
                    parts.append(" ")
            parts.append(ch)
            if ch != " ":
                visible.append(item)
            prev_x = item["x"]
            prev_size = max(4.0, float(item.get("size", 8.0) or 8.0))
            prev_ch = ch
        joined = "".join(parts).strip()
        if joined and visible:
            line_y = float(median(float(it["y"]) for it in visible))
            sizes = [max(4.0, float(it.get("size", anchor_size) or anchor_size)) for it in visible]
            line_size = float(median(sizes))
            x0 = float(visible[0]["x"])
            last_size = max(4.0, float(visible[-1].get("size", anchor_size) or anchor_size))
            x1 = float(visible[-1]["x"]) + last_size * 0.55
            line_items.append(
                {
                    "text": joined,
                    "y": line_y if visible else float(anchor_y),
                    "size": line_size,
                    "x0": x0,
                    "x1": x1,
                }
            )
    return line_items


def _glyph_lines(glyphs: Sequence[dict], y_tol: float | None = None) -> list[str]:
    """将 PDF 字形按 y 聚类并按 x 排序合并为从上到下的文本行。"""
    return [item["text"] for item in _glyph_line_items(glyphs, y_tol=y_tol)]


def _clean_meta_text(text: str) -> str:
    """移除私用区 SMuFL 符号并规范化连续空白。"""
    return " ".join(_SMUFL_RE.sub(" ", text).split()).strip()


def _is_non_title_metadata(raw_text: str) -> bool:
    """判断页眉文本行是否属于非标题/作者的谱面元信息。"""
    normalized = (
        raw_text.replace("\ue260", "♭")
        .replace("\ue262", "♯")
        .replace("\ue261", "♮")
    )
    cleaned = _clean_meta_text(raw_text)
    if not cleaned or not _HAS_LETTER_RE.search(cleaned):
        return True
    if _PAGE_NUM_RE.fullmatch(cleaned) or _STRING_EQ_NOTE_RE.fullmatch(cleaned):
        return True
    tokens = [tok for tok in _SMUFL_RE.sub(" ", normalized).split() if tok]
    if tokens and (
        (len(tokens) >= 2 and all(_CHORD_TOKEN_RE.fullmatch(tok) for tok in tokens))
        or (len(tokens) == 1 and _EXPLICIT_CHORD_RE.fullmatch(tokens[0]))
    ):
        return True
    if parse_tempo_from_text(raw_text) is not None:
        return True
    if (
        parse_tuning_from_text(raw_text) is not None
        or TUNING_HEADER_RE.search(raw_text) is not None
        or len(STRING_ASSIGN_RE.findall(raw_text)) >= 3
    ):
        return True
    return False


def _extract_title_and_artist(
    glyphs: Sequence[dict], top_tab: dict | None, ref_top_y: float | None = None
) -> tuple[str | None, str | None]:
    """根据页眉字号层级、居中/右对齐版式与元信息过滤通用提取曲名与作者名。"""
    if top_tab is not None:
        ys = top_tab["ys"]
        space = tab_space(top_tab) if len(ys) >= 4 and ys[-1] > ys[0] else 6.5
        base_y = ref_top_y if ref_top_y is not None else ys[-1]
        header_glyphs = [g for g in glyphs if g["y"] > base_y + 1.0 * space]
        ref_cx: float | None = (top_tab["x0"] + top_tab["x1"]) / 2.0
        ref_w = max(1.0, top_tab["x1"] - top_tab["x0"])
    else:
        space = None
        header_glyphs = list(glyphs)
        ref_cx = None
        ref_w = 1.0

    header_lines = _glyph_line_items(header_glyphs)
    if not header_lines:
        return None, None

    items: list[dict] = []
    for line in header_lines:
        cleaned = _clean_meta_text(line["text"])
        is_meta = _is_non_title_metadata(line["text"])
        is_credit = bool(cleaned and _CREDIT_LINE_RE.match(cleaned))
        center_off = (
            ((line["x0"] + line["x1"]) / 2.0 - ref_cx) / ref_w
            if ref_cx is not None
            else None
        )
        items.append(
            {
                **line,
                "cleaned": cleaned,
                "is_meta": is_meta,
                "is_credit": is_credit,
                "center_off": center_off,
            }
        )

    title_cands = [
        it for it in items if not it["is_meta"] and not it["is_credit"] and it["cleaned"]
    ]
    if not title_cands:
        return None, None

    title_line: dict | None = None
    if ref_cx is not None and space is not None:
        centered = [it for it in title_cands if abs(it["center_off"]) <= 0.25]
        min_title_size = max(11.0, 1.8 * space)
        big_centered = [it for it in centered if it["size"] >= min_title_size]
        if big_centered:
            title_line = max(big_centered, key=lambda it: (round(it["size"], 1), it["y"]))
        elif centered:
            best = max(centered, key=lambda it: (round(it["size"], 1), it["y"]))
            max_other_size = max(
                (it["size"] for it in items if it is not best and not it["is_meta"]),
                default=0.0,
            )
            if best["size"] >= max(10.0, 1.45 * space) and (
                max_other_size <= 0.0 or best["size"] >= 1.2 * max_other_size
            ):
                title_line = best
    else:
        best = max(title_cands, key=lambda it: (round(it["size"], 1), it["y"]))
        other_sizes = sorted(
            (it["size"] for it in title_cands if it is not best),
            reverse=True,
        )
        second_size = other_sizes[0] if other_sizes else 0.0
        if best["size"] >= 18.0 or (
            len(title_cands) >= 2
            and best["size"] >= 14.0
            and best["size"] >= 1.3 * second_size
        ):
            title_line = best

    if title_line is None:
        return None, None

    below = [
        it for it in items if it["y"] < title_line["y"] - 0.25 * title_line["size"]
    ]
    meta_top_y = max((it["y"] for it in below if it["is_meta"]), default=None)

    artist: str | None = None
    artist_cands: list[dict] = []
    min_artist_size = max(7.0, 0.9 * space) if space is not None else 7.0
    for it in below:
        if it["is_meta"] or it["is_credit"] or not it["cleaned"]:
            continue
        if _SECTION_LABEL_RE.fullmatch(it["cleaned"]):
            continue
        if it["size"] > title_line["size"] * 1.05 or it["size"] < min_artist_size:
            continue
        if it["center_off"] is not None and it["center_off"] < -0.25:
            continue
        artist_cands.append(it)

    if artist_cands:
        if meta_top_y is not None:
            artist_cands = [
                it for it in artist_cands if it["y"] >= meta_top_y - 0.5 * it["size"]
            ]
        if artist_cands:
            chosen = max(artist_cands, key=lambda it: it["y"])
            artist = chosen["cleaned"]
    if artist is None:
        for it in sorted(below, key=lambda item: -item["y"]):
            if it["center_off"] is not None and it["center_off"] < -0.25:
                continue
            match = _ARTIST_CREDIT_PREFIX_RE.match(it["cleaned"])
            if match:
                extracted = match.group(1).strip()
                if extracted and _HAS_LETTER_RE.search(extracted):
                    artist = extracted
                    break

    return title_line["cleaned"], artist


def _extract_left_staff_tuning(
    glyphs: Sequence[dict], top_tab: dict
) -> tuple[int, ...] | None:
    """方式 A：从六线/多线谱表左侧提取所有弦的调弦音名并转为 MIDI（支持 4..8 弦）。"""
    ys = top_tab["ys"]
    if not 4 <= len(ys) <= 8:
        return None
    space = tab_space(top_tab)
    if space <= 0:
        return None

    x_limit = top_tab["x0"] + 0.35 * space
    left_glyphs = [
        g
        for g in glyphs
        if g["x"] < x_limit and ys[0] - space <= g["y"] <= ys[-1] + space
    ]
    if not left_glyphs:
        return None

    selected_names: list[str] = []
    selected_xs: list[float] = []

    for line_y in ys:
        y_lo = line_y - 0.85 * space
        y_hi = line_y + 0.55 * space
        row_glyphs = sorted(
            (g for g in left_glyphs if y_lo <= g["y"] <= y_hi),
            key=lambda g: g["x"],
        )
        if not row_glyphs:
            return None

        # 以大写音名 [A-G] 为起点向右聚合成独立音名 token，避免与更左侧的竖排轨名混并
        tokens: list[tuple[float, str]] = []
        idx = 0
        while idx < len(row_glyphs):
            head = row_glyphs[idx]
            ch = head["ch"]
            if len(ch) == 1 and "A" <= ch <= "G":
                buf = [ch]
                last_x = head["x"]
                last_size = max(4.0, float(head.get("size", 8.0) or 8.0))
                j = idx + 1
                while j < len(row_glyphs):
                    nxt = row_glyphs[j]
                    nch = nxt["ch"]
                    dx = nxt["x"] - last_x
                    if dx > max(space, last_size * 1.05):
                        break
                    if nch in _LEFT_TUNING_SUFFIX_CHARS and len(nch) == 1:
                        buf.append(nch)
                        last_x = nxt["x"]
                        j += 1
                    else:
                        break
                candidate = "".join(buf)
                if NOTE_RE.fullmatch(candidate):
                    tokens.append((head["x"], candidate))
                idx = j
            else:
                idx += 1

        if not tokens:
            return None
        # 选取最靠近 x0（最靠右）且合法的音名，自动避开更左侧的竖排轨名
        best_x, best_name = max(tokens, key=lambda item: item[0])
        selected_xs.append(best_x)
        selected_names.append(best_name)

    # N 弦调弦字母应处于相近的垂直列中，防止偶发散落字符误拼
    if max(selected_xs) - min(selected_xs) > 1.6 * space:
        return None

    try:
        return note_names_to_midi(selected_names)
    except ValueError:
        return None


def _detect_tracks(page_data: dict) -> tuple[int | None, list[dict], list[dict]]:
    """根据页面矢量谱表与系统聚类识别音轨数量及首系统由上到下的轨道列表。"""
    systems = group_systems(page_data)
    if not systems:
        return None, [], []
    ordered_tabs = [tab for sys_tabs in systems for tab in sys_tabs]
    return len(systems[0]), list(reversed(ordered_tabs)), list(systems[0])


def _probe_page_metadata(
    page_data: dict, top_tab: dict | None, sys_tabs: Sequence[dict] = ()
) -> tuple[
    int | None,
    tuple[int, ...] | None,
    str | None,
    str | None,
    tuple[int, int] | None,
    tuple[tuple[int, ...] | None, ...] | None,
    tuple[int, ...] | None,
]:
    """从单页数据中探测 BPM、调弦（含分轨调弦与弦数）、曲名、作者名与初始拍号。"""
    glyphs = page_data.get("glyphs", [])
    std_staff = standard_staff_above(page_data, top_tab) if top_tab is not None else None
    ref_top_y = std_staff["ys"][-1] if std_staff is not None else None
    if top_tab is not None:
        top_y = ref_top_y if ref_top_y is not None else top_tab["ys"][-1]
        above_lines = _glyph_lines([g for g in glyphs if g["y"] > top_y - 5.0])
    else:
        above_lines = _glyph_lines(glyphs)
    all_lines = _glyph_lines(glyphs)

    tempo = parse_tempo_from_text("\n".join(above_lines))
    if tempo is None:
        tempo = parse_tempo_from_text("\n".join(all_lines))
    if tempo is None and top_tab is not None:
        sp = tab_space(top_tab)
        if sp > 0:
            outlined = outlined_tempos_in_band(
                page_data, 0.0, top_tab["x1"] + 2.0 * sp, top_y, top_y + 28.0 * sp, sp
            )
            if outlined:
                tempo = outlined[0][1]

    first_strings = len(top_tab["ys"]) if top_tab is not None else None
    per_track_tunings = [
        _extract_left_staff_tuning(glyphs, tab) for tab in sys_tabs
    ]
    per_track_counts = [len(tab["ys"]) for tab in sys_tabs]
    track_string_counts: tuple[int, ...] | None = (
        tuple(per_track_counts) if per_track_counts and any(c != 6 for c in per_track_counts) else None
    )

    tuning: tuple[int, ...] | None = per_track_tunings[0] if per_track_tunings else None
    if tuning is None and top_tab is not None:
        tuning = _extract_left_staff_tuning(glyphs, top_tab)
    if tuning is None and above_lines:
        tuning = parse_tuning_from_text("\n".join(above_lines), string_count=first_strings)
    if tuning is None:
        explicit_lines = [
            line
            for line in all_lines
            if TUNING_HEADER_RE.search(line) or len(STRING_ASSIGN_RE.findall(line)) >= 4
        ]
        if explicit_lines:
            tuning = parse_tuning_from_text("\n".join(explicit_lines), string_count=first_strings)

    track_tunings: tuple[tuple[int, ...] | None, ...] | None = None
    if len(per_track_tunings) >= 2:
        non_none = [t for t in per_track_tunings if t is not None]
        if len(non_none) >= 2 and len(set(non_none)) >= 2:
            track_tunings = tuple(per_track_tunings)
        elif len(non_none) == 1 and track_string_counts is not None:
            track_tunings = tuple(per_track_tunings)

    title, artist = _extract_title_and_artist(glyphs, top_tab, ref_top_y=ref_top_y)
    time_signature: tuple[int, int] | None = None
    if top_tab is not None:
        sigs = staff_time_signatures(page_data, top_tab, std_staff=std_staff)
        if sigs:
            time_signature = sigs[0][1]
    return tempo, tuning, title, artist, time_signature, track_tunings, track_string_counts


def probe_pdf(path: str | Path) -> ScoreInfo:
    """只读探测 PDF 前几页（优先第 1 页，无谱表时最多查至第 3 页）的音轨数、BPM、调弦、曲名、作者名与拍号。"""
    pdf = Pdf(str(Path(path)))
    first_page = pdf.parse_page(0)
    tracks, gs, sys_tabs = _detect_tracks(first_page)
    tempo, tuning, title, artist, time_signature, track_tunings, track_string_counts = _probe_page_metadata(
        first_page, gs[-1] if gs else None, sys_tabs=sys_tabs
    )

    if not gs:
        for pi in range(1, min(3, len(pdf.pages))):
            page_data = pdf.parse_page(pi)
            tracks_i, gs_i, sys_tabs_i = _detect_tracks(page_data)
            if gs_i:
                tracks = tracks_i
                t_i, tu_i, ti_i, ar_i, ts_i, tt_i, tsc_i = _probe_page_metadata(
                    page_data, gs_i[-1], sys_tabs=sys_tabs_i
                )
                if tempo is None:
                    tempo = t_i
                if tuning is None:
                    tuning = tu_i
                if track_tunings is None:
                    track_tunings = tt_i
                if track_string_counts is None:
                    track_string_counts = tsc_i
                if time_signature is None:
                    time_signature = ts_i
                if title is None:
                    title = ti_i
                    if artist is None:
                        artist = ar_i
                elif artist is None:
                    artist = ar_i
                break

    return ScoreInfo(
        tracks=tracks,
        tempo=tempo,
        tuning=tuning,
        title=title,
        artist=artist,
        time_signature=time_signature,
        track_tunings=track_tunings,
        track_string_counts=track_string_counts,
    )
