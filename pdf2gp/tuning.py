"""吉他/贝斯调弦常量、预设、音名转 MIDI 与文本调弦解析（单一事实源，支持 4..8 弦）。"""
from __future__ import annotations

import re
from typing import Sequence

# 音名基音到半音偏移（C=0 .. B=11）
_BASE_PITCH_CLASSES: dict[str, int] = {
    "C": 0,
    "D": 2,
    "E": 4,
    "F": 5,
    "G": 7,
    "A": 9,
    "B": 11,
}

# 标准调弦常量（最低音弦到最高音弦，全仓共用）
STANDARD_4_BASS_TUNING: tuple[int, int, int, int] = (28, 33, 38, 43)
STANDARD_5_BASS_TUNING: tuple[int, int, int, int, int] = (23, 28, 33, 38, 43)
STANDARD_E_TUNING: tuple[int, int, int, int, int, int] = (40, 45, 50, 55, 59, 64)
STANDARD_7_GUITAR_TUNING: tuple[int, int, int, int, int, int, int] = (35, 40, 45, 50, 55, 59, 64)
STANDARD_8_GUITAR_TUNING: tuple[int, int, int, int, int, int, int, int] = (30, 35, 40, 45, 50, 55, 59, 64)

DEFAULT_TUNING_BY_STRINGS: dict[int, tuple[int, ...]] = {
    4: STANDARD_4_BASS_TUNING,
    5: STANDARD_5_BASS_TUNING,
    6: STANDARD_E_TUNING,
    7: STANDARD_7_GUITAR_TUNING,
    8: STANDARD_8_GUITAR_TUNING,
}


def default_tuning_for_strings(string_count: int) -> tuple[int, ...]:
    """返回指定弦数（4..8 弦）的默认标准调弦 MIDI 元组（低音弦在前）。"""
    if string_count in DEFAULT_TUNING_BY_STRINGS:
        return DEFAULT_TUNING_BY_STRINGS[string_count]
    raise ValueError(f"不支持的弦数：{string_count}（支持 4..8 弦）。")

# 常见吉他调弦统一规格表：(名称匹配正则, 6 弦到 1 弦 MIDI 音高)
# 长词与带升降号模式排在前面，避免短词抢先误匹配。
_TUNING_SPECS: tuple[tuple[str, tuple[int, int, int, int, int, int]], ...] = (
    (
        r"(?<![a-zA-Z])drop(?:ped)?\s*(?:c\s*(?:#|♯|sharp)|d\s*(?:b|♭|flat))(?![a-zA-Z0-9#♯b♭])",
        (37, 44, 49, 54, 58, 63),  # Drop C# / Drop Db
    ),
    (
        r"(?<![a-zA-Z])drop(?:ped)?\s*c(?![a-zA-Z0-9#♯b♭])",
        (36, 43, 48, 53, 57, 62),  # Drop C
    ),
    (
        r"(?<![a-zA-Z])drop(?:ped)?\s*d(?![a-zA-Z0-9#♯b♭])",
        (38, 45, 50, 55, 59, 64),  # Drop D
    ),
    (
        r"(?<![a-zA-Z])drop(?:ped)?\s*b(?![a-zA-Z0-9#♯b♭])",
        (35, 42, 47, 52, 56, 61),  # Drop B
    ),
    (
        r"(?<![a-zA-Z])drop(?:ped)?\s*a(?![a-zA-Z0-9#♯b♭])",
        (33, 40, 45, 50, 54, 59),  # Drop A
    ),
    (
        r"(?<![a-zA-Z])(?:half[\s-]+step[\s-]+down|1/2[\s-]+step[\s-]+down"
        r"|(?:eb|e♭|d#|d♯)\s+(?:standard|tuning))(?![a-zA-Z0-9#♯b♭])|降半音",
        (39, 44, 49, 54, 58, 63),  # 降半音 Eb / D#
    ),
    (
        r"(?<![a-zA-Z])(?:full[\s-]+step[\s-]+down|whole[\s-]+step[\s-]+down"
        r"|d\s+(?:standard|tuning))(?![a-zA-Z0-9#♯b♭])|全音降|降全音",
        (38, 43, 48, 53, 57, 62),  # D Standard（全音降）
    ),
    (
        r"(?<![a-zA-Z])(?:c#|c♯|db|d♭)\s+(?:standard|tuning)(?![a-zA-Z0-9#♯b♭])",
        (37, 42, 47, 52, 56, 61),  # C# Standard
    ),
    (
        r"(?<![a-zA-Z])c\s+(?:standard|tuning)(?![a-zA-Z0-9#♯b♭])",
        (36, 41, 46, 51, 55, 60),  # C Standard
    ),
    (
        r"(?<![a-zA-Z])b\s+(?:standard|tuning)(?![a-zA-Z0-9#♯b♭])",
        (35, 40, 45, 50, 54, 59),  # B Standard
    ),
    (
        r"(?<![a-zA-Z])(?:standard\s+(?:e|tuning)|e\s+(?:standard|tuning))(?![a-zA-Z0-9])|标准调弦|标准定弦",
        STANDARD_E_TUNING,  # 标准 E
    ),
    (
        r"(?<![a-zA-Z])dadgad(?![a-zA-Z0-9])",
        (38, 45, 50, 55, 57, 62),  # DADGAD
    ),
    (
        r"(?<![a-zA-Z])open\s*g(?![a-zA-Z0-9#♯b♭])",
        (38, 43, 50, 55, 59, 62),  # Open G
    ),
    (
        r"(?<![a-zA-Z])open\s*d(?![a-zA-Z0-9#♯b♭])",
        (38, 45, 50, 54, 57, 62),  # Open D
    ),
    (
        r"(?<![a-zA-Z])open\s*e(?![a-zA-Z0-9#♯b♭])",
        (40, 47, 52, 56, 59, 64),  # Open E
    ),
    (
        r"(?<![a-zA-Z])open\s*c(?![a-zA-Z0-9#♯b♭])",
        (36, 43, 48, 55, 60, 64),  # Open C
    ),
)

# 派生：调弦名称正则表与 6 弦音级查表（避免 16 组 MIDI 元组重复维护）
_TUNING_NAME_PATTERNS: tuple[
    tuple[re.Pattern[str], tuple[int, int, int, int, int, int]], ...
] = tuple((re.compile(pat, re.IGNORECASE), midi) for pat, midi in _TUNING_SPECS)

_COMMON_TUNING_BY_PC: dict[tuple[int, ...], tuple[int, ...]] = {
    tuple(m % 12 for m in midi): midi
    for _, midi in _TUNING_SPECS
}
# 补充常见 4/5/7/8 弦贝斯与吉他调弦（低音弦到高音弦）
_EXTRA_MULTI_STRING_TUNINGS: tuple[tuple[int, ...], ...] = (
    STANDARD_4_BASS_TUNING,                       # 4 弦标准 E (E1 A1 D2 G2)
    (26, 33, 38, 43),                             # 4 弦 Drop D
    (27, 32, 37, 42),                             # 4 弦降半音 Eb
    (26, 31, 36, 41),                             # 4 弦 D Standard
    (24, 31, 36, 41),                             # 4 弦 Drop C
    STANDARD_5_BASS_TUNING,                       # 5 弦标准 B (B0 E1 A1 D2 G2)
    (22, 27, 32, 37, 42),                         # 5 弦降半音 Bb
    (21, 28, 33, 38, 43),                         # 5 弦 Drop A
    STANDARD_7_GUITAR_TUNING,                     # 7 弦标准 B
    (33, 40, 45, 50, 55, 59, 64),                 # 7 弦 Drop A
    (34, 39, 44, 49, 54, 58, 63),                 # 7 弦降半音 Bb
    STANDARD_8_GUITAR_TUNING,                     # 8 弦标准 F#
    (28, 35, 40, 45, 50, 55, 59, 64),             # 8 弦 Drop E
)
for _extra in _EXTRA_MULTI_STRING_TUNINGS:
    _COMMON_TUNING_BY_PC.setdefault(tuple(m % 12 for m in _extra), _extra)

# GUI 下拉常用调弦预设（按 6 弦到 1 弦 MIDI 顺序）
GUI_TUNING_PRESETS: dict[str, tuple[int, int, int, int, int, int]] = {
    "标准 E": STANDARD_E_TUNING,
    "降半音 Eb": _COMMON_TUNING_BY_PC[(3, 8, 1, 6, 10, 3)],  # type: ignore[dict-item]
    "Drop D": _COMMON_TUNING_BY_PC[(2, 9, 2, 7, 11, 4)],  # type: ignore[dict-item]
    "Drop C": _COMMON_TUNING_BY_PC[(0, 7, 0, 5, 9, 2)],  # type: ignore[dict-item]
}

SHARP_CHARS = "#♯\ue262"
FLAT_CHARS = "b♭\ue260"
NATURAL_CHARS = "♮\ue261"
ACCIDENTAL_CHARS = SHARP_CHARS + FLAT_CHARS + NATURAL_CHARS

_ACCIDENTAL_BODY = rf"[{SHARP_CHARS}]{{1,2}}|[{FLAT_CHARS}]{{1,2}}|[{NATURAL_CHARS}]"
_NOTE_TOKEN_BODY = rf"[A-Ga-g](?:{_ACCIDENTAL_BODY})?[0-8]?"
NOTE_RE = re.compile(rf"^([A-Ga-g])({_ACCIDENTAL_BODY})?([0-8])?$")
STRING_ASSIGN_RE = re.compile(
    rf"(?<![0-9A-Za-z])([1-8])\s*[:=]\s*({_NOTE_TOKEN_BODY})(?![A-Za-z0-9{ACCIDENTAL_CHARS}])"
)
TUNING_HEADER_RE = re.compile(r"(?:tuning|调弦|定弦)\s*[:=：]?\s*(.+)$", re.IGNORECASE)
_NOTE_LIST_ITEM_RE = re.compile(
    rf"(?<![A-Za-z0-9{ACCIDENTAL_CHARS}])({_NOTE_TOKEN_BODY})(?![A-Za-z0-9{ACCIDENTAL_CHARS}])"
)


def _parse_single_note(token: str) -> tuple[int, int | None]:
    """解析单个音名 token，返回 (pitch_class 0..11, 可选八度)。"""
    match = NOTE_RE.fullmatch(token.strip())
    if not match:
        raise ValueError(f"无效的音名：{token!r}")
    letter, accidental, octave_str = match.groups()
    semitone = _BASE_PITCH_CLASSES[letter.upper()]
    offset = 0
    if accidental:
        if accidental[0] in SHARP_CHARS:
            offset = len(accidental)
        elif accidental[0] in FLAT_CHARS:
            offset = -len(accidental)
    pc = (semitone + offset) % 12
    octave = int(octave_str) if octave_str is not None else None
    return pc, octave


def _derive_midi_sequence(
    parsed: list[tuple[int, int | None]],
) -> tuple[int, ...]:
    """根据已解析的 (pc, octave) 序列推算最低音弦到最高音弦的 MIDI 音高（支持 4..8 弦）。"""
    n_strings = len(parsed)
    ref_tuning = default_tuning_for_strings(n_strings)

    if all(octave is not None for _, octave in parsed):
        pitches = tuple((octave + 1) * 12 + pc for pc, octave in parsed)  # type: ignore[operator]
        if not all(0 <= p <= 127 for p in pitches):
            raise ValueError(f"MIDI 音高超出 0..127 范围：{pitches}")
        return pitches

    pcs = tuple(pc for pc, _ in parsed)
    if all(octave is None for _, octave in parsed) and pcs in _COMMON_TUNING_BY_PC:
        return _COMMON_TUNING_BY_PC[pcs]

    # 通用推导：最低音弦取最接近对应默认最低弦音高的同音级 MIDI
    pc0, oct0 = parsed[0]
    ref0 = ref_tuning[0]
    if oct0 is not None:
        midi0 = (oct0 + 1) * 12 + pc0
    else:
        lo_bound = max(12, ref0 - 8)
        hi_bound = min(60, ref0 + 5)
        cands0 = [m for m in range(lo_bound, hi_bound + 1) if m % 12 == pc0]
        midi0 = min(cands0, key=lambda m: abs(m - (ref0 - 2)))

    shift = ref0 - midi0
    result = [midi0]
    for idx in range(1, n_strings):
        pc, octave = parsed[idx]
        if octave is not None:
            cand = (octave + 1) * 12 + pc
        else:
            prev = result[-1]
            target = ref_tuning[idx] - shift
            cands = [
                m
                for m in range(max(0, prev + 1), min(127, prev + 12) + 1)
                if m % 12 == pc
            ]
            if not cands:
                raise ValueError(f"无法为第 {n_strings - idx} 弦推导合法递增 MIDI 音高。")
            cand = min(cands, key=lambda m: abs(m - target))
        if not 0 <= cand <= 127:
            raise ValueError(f"MIDI 音高超出 0..127 范围：{cand}")
        result.append(cand)
    return tuple(result)


def note_names_to_midi(names: Sequence[str]) -> tuple[int, ...]:
    """将最低音弦到最高音弦的音名列表转换为 MIDI 音高元组（支持 4..8 弦）。"""
    if not 4 <= len(names) <= 8:
        raise ValueError(f"需要 4 到 8 个音名（低音弦到高音弦），实际收到 {len(names)} 个。")
    parsed = [_parse_single_note(item) for item in names]
    return _derive_midi_sequence(parsed)


def _choose_oriented_tuning(
    names: Sequence[str],
) -> tuple[int, ...] | None:
    """将 4..8 个音名转换为 MIDI 音高，并自动识别“从高到低（1 弦到 N 弦）”倒序写法。"""
    n_strings = len(names)
    if not 4 <= n_strings <= 8:
        return None
    try:
        parsed_fwd = [_parse_single_note(item) for item in names]
    except ValueError:
        return None

    if all(octave is not None for _, octave in parsed_fwd):
        midi_fwd = _derive_midi_sequence(parsed_fwd)
        if midi_fwd[0] > midi_fwd[-1]:
            return midi_fwd[::-1]
        return midi_fwd

    pcs_fwd = tuple(pc for pc, _ in parsed_fwd)
    pcs_rev = pcs_fwd[::-1]
    in_common_fwd = pcs_fwd in _COMMON_TUNING_BY_PC
    in_common_rev = pcs_rev in _COMMON_TUNING_BY_PC
    if in_common_rev and not in_common_fwd:
        return _COMMON_TUNING_BY_PC[pcs_rev]
    if in_common_fwd:
        return _COMMON_TUNING_BY_PC[pcs_fwd]

    try:
        midi_fwd = _derive_midi_sequence(parsed_fwd)
    except ValueError:
        midi_fwd = None
    try:
        midi_rev = _derive_midi_sequence(parsed_fwd[::-1])
    except ValueError:
        midi_rev = None

    if midi_fwd is None:
        return midi_rev
    if midi_rev is None:
        return midi_fwd

    ref_tuning = default_tuning_for_strings(n_strings)
    ref_span = ref_tuning[-1] - ref_tuning[0]
    span_fwd = midi_fwd[-1] - midi_fwd[0]
    span_rev = midi_rev[-1] - midi_rev[0]
    score_fwd = abs(span_fwd - ref_span)
    score_rev = abs(span_rev - ref_span)
    if span_rev + 3 <= span_fwd or (score_rev + 3 <= score_fwd):
        return midi_rev
    return midi_fwd


def _shift_tuning_for_strings(
    six_string_tuning: tuple[int, int, int, int, int, int], string_count: int | None
) -> tuple[int, ...]:
    """当按预设词命中 6 弦调弦但目标轨为 4/5/7/8 弦时，按半音偏移对齐目标弦数标准调弦。"""
    if string_count is None or string_count == 6:
        return six_string_tuning
    ref = default_tuning_for_strings(string_count)
    # 针对 4/5 弦贝斯与 7/8 弦吉他，比较第 6 弦（或同音区基准弦）相对标准 E 的整体/最低弦偏移
    deltas = [six_string_tuning[i] - STANDARD_E_TUNING[i] for i in range(6)]
    if string_count in (4, 5):
        # 4 弦对应吉他 6..3 弦（低音降 12 半音）；5 弦 Drop/整降同步映射到最低两弦
        base = list(ref)
        offset_start = string_count - 4
        for idx in range(4):
            base[offset_start + idx] = ref[offset_start + idx] + deltas[idx]
        if offset_start == 1:
            base[0] = ref[0] + deltas[0]
        return tuple(base)
    if string_count in (7, 8):
        pad = string_count - 6
        return tuple(ref[i] + deltas[0] for i in range(pad)) + tuple(six_string_tuning)
    return six_string_tuning


def parse_tuning_from_text(
    text: str, string_count: int | None = None
) -> tuple[int, ...] | None:
    """从页眉或调弦说明文本中解析调弦 MIDI 音高（支持 4..8 弦）。"""
    if not text:
        return None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # 1. 带弦号的写法，如 "1=E 2=B 3=G 4=D 5=A 6=E" 或 4 弦 "1=G 2=D 3=A 4=E"
        assignments = STRING_ASSIGN_RE.findall(line)
        target_len = string_count if (string_count is not None and 4 <= string_count <= 8) else None
        if len(assignments) >= 4:
            by_string = {int(s): note for s, note in assignments}
            n_asg = len(by_string)
            if (
                4 <= n_asg <= 8
                and (target_len is None or n_asg == target_len)
                and set(by_string) == set(range(1, n_asg + 1))
            ):
                ordered = [by_string[s] for s in range(n_asg, 0, -1)]
                try:
                    return note_names_to_midi(ordered)
                except ValueError:
                    pass

        # 2. 含 "Tuning" / "调弦" 的 4..8 音名列表
        header_match = TUNING_HEADER_RE.search(line)
        if header_match:
            tokens = _NOTE_LIST_ITEM_RE.findall(header_match.group(1))
            if 4 <= len(tokens) <= 8 and (target_len is None or len(tokens) == target_len):
                oriented = _choose_oriented_tuning(tokens)
                if oriented is not None:
                    return oriented

        # 3. 调弦预设名关键词（如 "Standard tuning", "Drop C", "Half step down"）
        for pattern, tuning in _TUNING_NAME_PATTERNS:
            if pattern.search(line):
                return _shift_tuning_for_strings(tuning, target_len)
    return None


def validate_midi_tuning(
    pitches: Sequence[int], expected_strings: int | None = None
) -> list[int]:
    """校验 MIDI 调弦序列长度（4..8 或指定弦数）及音高范围（0..127），返回整数列表。"""
    result = list(pitches)
    if expected_strings is None:
        if not 4 <= len(result) <= 8:
            raise ValueError("调弦必须包含 4 到 8 个 MIDI 音高（从低音弦到高音弦）。")
    elif len(result) != expected_strings:
        raise ValueError(
            f"调弦必须包含 {expected_strings} 个 MIDI 音高（从{expected_strings}弦到一弦）。"
        )
    for value in result:
        if not isinstance(value, int) or isinstance(value, bool) or not 0 <= value <= 127:
            raise ValueError(f"调弦音高 {value} 超出范围，必须在 0 到 127 之间。")
    return result


def parse_midi_tuning(
    text: str, expected_strings: int | None = None
) -> list[int]:
    """解析空白或中英文逗号分隔的 MIDI 调弦文本，并校验弦数与音高范围。"""
    if not isinstance(text, str):
        raise ValueError("调弦参数必须为文本格式。")
    tokens = [part for part in re.split(r"[\s,，]+", text.strip()) if part]
    if expected_strings is None:
        if not 4 <= len(tokens) <= 8:
            raise ValueError("调弦必须包含 4 到 8 个 MIDI 音高（从低音弦到高音弦）。")
    elif len(tokens) != expected_strings:
        raise ValueError(
            f"调弦必须包含 {expected_strings} 个 MIDI 音高（从{expected_strings}弦到一弦）。"
        )
    pitches: list[int] = []
    for token in tokens:
        if not re.fullmatch(r"[+-]?\d+", token):
            raise ValueError(f"调弦音高“{token}”不是有效整数。")
        pitches.append(int(token))
    return validate_midi_tuning(pitches, expected_strings=expected_strings)
