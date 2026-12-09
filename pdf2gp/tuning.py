"""吉他调弦常量、预设、音名转 MIDI 与文本调弦解析（单一事实源）。"""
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

# 标准 E 六弦 MIDI 音高（6 弦到 1 弦，全仓共用）
STANDARD_E_TUNING: tuple[int, int, int, int, int, int] = (40, 45, 50, 55, 59, 64)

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

_COMMON_TUNING_BY_PC: dict[
    tuple[int, int, int, int, int, int], tuple[int, int, int, int, int, int]
] = {tuple(m % 12 for m in midi): midi for _, midi in _TUNING_SPECS}  # type: ignore[misc]

# GUI 下拉常用调弦预设（按 6 弦到 1 弦 MIDI 顺序）
GUI_TUNING_PRESETS: dict[str, tuple[int, int, int, int, int, int]] = {
    "标准 E": STANDARD_E_TUNING,
    "降半音 Eb": _COMMON_TUNING_BY_PC[(3, 8, 1, 6, 10, 3)],
    "Drop D": _COMMON_TUNING_BY_PC[(2, 9, 2, 7, 11, 4)],
    "Drop C": _COMMON_TUNING_BY_PC[(0, 7, 0, 5, 9, 2)],
}

SHARP_CHARS = "#♯\ue262"
FLAT_CHARS = "b♭\ue260"
NATURAL_CHARS = "♮\ue261"
ACCIDENTAL_CHARS = SHARP_CHARS + FLAT_CHARS + NATURAL_CHARS

_ACCIDENTAL_BODY = rf"[{SHARP_CHARS}]{{1,2}}|[{FLAT_CHARS}]{{1,2}}|[{NATURAL_CHARS}]"
_NOTE_TOKEN_BODY = rf"[A-Ga-g](?:{_ACCIDENTAL_BODY})?[0-8]?"
NOTE_RE = re.compile(rf"^([A-Ga-g])({_ACCIDENTAL_BODY})?([0-8])?$")
STRING_ASSIGN_RE = re.compile(
    rf"(?<![0-9A-Za-z])([1-6])\s*[:=]\s*({_NOTE_TOKEN_BODY})(?![A-Za-z0-9{ACCIDENTAL_CHARS}])"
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
) -> tuple[int, int, int, int, int, int]:
    """根据已解析的 (pc, octave) 序列推算 6 弦到 1 弦的 MIDI 音高。"""
    if all(octave is not None for _, octave in parsed):
        pitches = tuple((octave + 1) * 12 + pc for pc, octave in parsed)  # type: ignore[operator]
        if not all(0 <= p <= 127 for p in pitches):
            raise ValueError(f"MIDI 音高超出 0..127 范围：{pitches}")
        return pitches  # type: ignore[return-value]

    pcs = tuple(pc for pc, _ in parsed)
    if all(octave is None for _, octave in parsed) and pcs in _COMMON_TUNING_BY_PC:
        return _COMMON_TUNING_BY_PC[pcs]  # type: ignore[index]

    # 通用推导：6 弦选最接近 38（区间 32..43）的同音级 MIDI
    pc0, oct0 = parsed[0]
    if oct0 is not None:
        midi0 = (oct0 + 1) * 12 + pc0
    else:
        cands0 = [m for m in range(32, 44) if m % 12 == pc0]
        midi0 = min(cands0, key=lambda m: abs(m - 38))

    shift = 40 - midi0
    result = [midi0]
    for idx in range(1, 6):
        pc, octave = parsed[idx]
        if octave is not None:
            cand = (octave + 1) * 12 + pc
        else:
            prev = result[-1]
            target = STANDARD_E_TUNING[idx] - shift
            cands = [
                m
                for m in range(max(0, prev + 1), min(127, prev + 12) + 1)
                if m % 12 == pc
            ]
            if not cands:
                raise ValueError(f"无法为第 {6 - idx} 弦推导合法递增 MIDI 音高。")
            cand = min(cands, key=lambda m: abs(m - target))
        if not 0 <= cand <= 127:
            raise ValueError(f"MIDI 音高超出 0..127 范围：{cand}")
        result.append(cand)
    return tuple(result)  # type: ignore[return-value]


def note_names_to_midi(names: Sequence[str]) -> tuple[int, int, int, int, int, int]:
    """将 6 弦到 1 弦的音名列表转换为 6 个 MIDI 音高元组。"""
    if len(names) != 6:
        raise ValueError(f"需要 6 个音名（6 弦到 1 弦），实际收到 {len(names)} 个。")
    parsed = [_parse_single_note(item) for item in names]
    return _derive_midi_sequence(parsed)


def _choose_oriented_tuning(
    names: Sequence[str],
) -> tuple[int, int, int, int, int, int] | None:
    """将 6 个音名转换为 MIDI 音高，并自动识别“从高到低（1 弦到 6 弦）”倒序写法。"""
    if len(names) != 6:
        return None
    try:
        parsed_fwd = [_parse_single_note(item) for item in names]
    except ValueError:
        return None

    if all(octave is not None for _, octave in parsed_fwd):
        midi_fwd = _derive_midi_sequence(parsed_fwd)
        if midi_fwd[0] > midi_fwd[-1]:
            return midi_fwd[::-1]  # type: ignore[return-value]
        return midi_fwd

    pcs_fwd = tuple(pc for pc, _ in parsed_fwd)
    pcs_rev = pcs_fwd[::-1]
    in_common_fwd = pcs_fwd in _COMMON_TUNING_BY_PC
    in_common_rev = pcs_rev in _COMMON_TUNING_BY_PC
    if in_common_rev and not in_common_fwd:
        return _COMMON_TUNING_BY_PC[pcs_rev]  # type: ignore[index]
    if in_common_fwd:
        return _COMMON_TUNING_BY_PC[pcs_fwd]  # type: ignore[index]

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

    span_fwd = midi_fwd[-1] - midi_fwd[0]
    span_rev = midi_rev[-1] - midi_rev[0]
    score_fwd = abs(span_fwd - 24)
    score_rev = abs(span_rev - 24)
    if span_rev + 3 <= span_fwd or (score_rev + 3 <= score_fwd):
        return midi_rev
    return midi_fwd


def parse_tuning_from_text(text: str) -> tuple[int, int, int, int, int, int] | None:
    """从页眉或调弦说明文本中解析 6 弦到 1 弦 MIDI 音高。"""
    if not text:
        return None
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        # 1. 带弦号的写法，如 "1=E 2=B 3=G 4=D 5=A 6=E"
        assignments = STRING_ASSIGN_RE.findall(line)
        if len(assignments) == 6:
            by_string = {int(s): note for s, note in assignments}
            if len(by_string) == 6:
                ordered = [by_string[s] for s in range(6, 0, -1)]
                try:
                    return note_names_to_midi(ordered)
                except ValueError:
                    pass

        # 2. 含 "Tuning" / "调弦" 的 6 音名列表
        header_match = TUNING_HEADER_RE.search(line)
        if header_match:
            tokens = _NOTE_LIST_ITEM_RE.findall(header_match.group(1))
            if len(tokens) == 6:
                oriented = _choose_oriented_tuning(tokens)
                if oriented is not None:
                    return oriented

        # 3. 调弦预设名关键词（如 "Standard tuning", "Drop C", "Half step down"）
        for pattern, tuning in _TUNING_NAME_PATTERNS:
            if pattern.search(line):
                return tuning
    return None
