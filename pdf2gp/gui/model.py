"""pdf-to-guitar-pro 图形界面纯逻辑与队列数据模型（不依赖 tkinter，可用于无头单测）。"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Sequence

from ..probe import ScoreInfo
from ..tuning import (
    GUI_TUNING_PRESETS,
    default_tuning_for_strings,
    parse_midi_tuning,
    validate_midi_tuning,
)

# 调弦预设：按 6 弦到 1 弦顺序排列的 MIDI 音高（复用 tuning.py 单一事实源）
TUNING_PRESETS: dict[str, tuple[int, int, int, int, int, int]] = GUI_TUNING_PRESETS
CUSTOM_TUNING_LABEL = "自定义"
DEFAULT_TUNING_NAME = "标准 E"


def _normalize_path_key(path: str | Path) -> str:
    """生成用于去重与碰撞检查的规范化绝对路径键。"""
    return os.path.normcase(os.path.abspath(str(path)))


def plan_batch_output_path(
    output_dir: Path, filename: str, reserved: set[str] | None = None
) -> Path:
    """生成同时避让磁盘文件与同批次已占路径的安全 .gp 输出路径。"""
    target = Path(output_dir) / filename
    base_stem = re.sub(r" \(\d+\)$", "", target.stem)
    suffix = target.suffix

    def _is_taken(candidate: Path) -> bool:
        if candidate.exists():
            return True
        if reserved is not None and _normalize_path_key(candidate) in reserved:
            return True
        return False

    candidate = target
    if _is_taken(candidate):
        index = 1
        while True:
            candidate = target.with_name(f"{base_stem} ({index}){suffix}")
            if not _is_taken(candidate):
                break
            index += 1

    if reserved is not None:
        reserved.add(_normalize_path_key(candidate))
    return candidate


def next_free_output(path: str | Path) -> Path:
    """若目标路径不存在则原样返回；若已存在则剥离末尾 ' (n)' 后依次避让为 (1)、(2)..."""
    target = Path(path)
    return plan_batch_output_path(target.parent, target.name, reserved=None)


def parse_tuning(text: str, expected_strings: int | None = 6) -> list[int]:
    """解析调弦字符串，校验各弦为 0..127 的整数（默认 6 弦；expected_strings=None 时支持 4..8 弦）。"""
    return parse_midi_tuning(text, expected_strings=expected_strings)


def match_tuning_preset(pitches: Sequence[int]) -> str:
    """将 6 弦 MIDI 音高匹配到调弦预设名；未命中则返回“自定义”。"""
    target = tuple(pitches)
    if len(target) == 6:
        for name, preset in TUNING_PRESETS.items():
            if preset == target:
                return name
    return CUSTOM_TUNING_LABEL


@dataclass
class BatchItem:
    """批量队列中的单首 PDF 曲目参数与运行状态。"""

    item_id: int
    source: Path
    output_dir: Path
    output_filename: str
    output_dir_custom: bool = False
    tracks: int = 2
    tempo: int = 120
    tuning_preset: str = DEFAULT_TUNING_NAME
    tuning: tuple[int, ...] = TUNING_PRESETS[DEFAULT_TUNING_NAME]
    track_tunings: tuple[tuple[int, ...] | None, ...] | None = None
    track_string_counts: tuple[int, ...] | None = None
    pickup: bool = False
    title: str = ""
    artist: str = ""
    time_signature: tuple[int, int] | None = None
    probe_state: str = "pending"
    probed_info: ScoreInfo | None = None
    user_edited_fields: set[str] = field(default_factory=set)
    convert_state: str = "idle"
    result_path: Path | None = None
    result_tracks: int = 0
    result_measures: int = 0
    result_notes: int = 0
    error_summary: str = ""
    error_detail: str = ""


def pick_dropped_pdfs(paths: Sequence[str | Path]) -> list[Path]:
    """从拖入路径列表中提取所有 .pdf 文件（支持展开文件夹直接子级），去重并保留顺序。"""
    result: list[Path] = []
    seen: set[str] = set()

    def _add_candidate(candidate: Path) -> None:
        key = _normalize_path_key(candidate)
        if key not in seen:
            seen.add(key)
            result.append(candidate)

    for item in paths:
        raw = str(item).strip()
        if not raw:
            continue
        path = Path(raw)
        if path.is_dir():
            try:
                children = sorted(
                    (
                        child
                        for child in path.iterdir()
                        if child.is_file() and child.suffix.lower() == ".pdf"
                    ),
                    key=lambda p: p.name.casefold(),
                )
            except OSError:
                continue
            for child in children:
                _add_candidate(child)
        elif path.suffix.lower() == ".pdf":
            _add_candidate(path)
    return result


def merge_batch_paths(
    existing_sources: Sequence[Path], incoming_paths: Sequence[str | Path]
) -> tuple[list[Path], int]:
    """合并新导入 PDF 路径到已有队列并去重，返回 (新增路径列表, 忽略重复数)。"""
    seen = {_normalize_path_key(p) for p in existing_sources}
    added: list[Path] = []
    skipped = 0
    for raw in incoming_paths:
        path = Path(raw)
        key = _normalize_path_key(path)
        if key in seen:
            skipped += 1
            continue
        seen.add(key)
        added.append(path)
    return added, skipped


def create_batch_item(
    item_id: int, source: str | Path, global_output_dir: Path | None = None
) -> BatchItem:
    """根据源 PDF 与当前全局输出目录创建默认 BatchItem。"""
    src = Path(source)
    out_dir = Path(global_output_dir) if global_output_dir is not None else src.parent
    return BatchItem(
        item_id=item_id,
        source=src,
        output_dir=out_dir,
        output_filename=f"{src.stem}.gp",
        title=src.stem,
    )


def apply_probe_to_item(
    item: BatchItem, info: ScoreInfo | None, *, force: bool = False
) -> BatchItem:
    """将自动探测结果写入 BatchItem；保留用户已手改字段（除非 force=True）。"""
    if force:
        item.user_edited_fields.clear()

    item.probed_info = info
    item.probe_state = "done"
    item.time_signature = info.time_signature if info is not None else None
    item.track_string_counts = info.track_string_counts if info is not None else None

    edited = item.user_edited_fields
    if "tracks" not in edited:
        item.tracks = (
            info.tracks if (info and info.tracks is not None and info.tracks >= 1) else 2
        )
    if "tempo" not in edited:
        item.tempo = info.tempo if (info and info.tempo is not None) else 120
    if "tuning" not in edited:
        item.track_tunings = info.track_tunings if info is not None else None
        if info and info.tuning is not None:
            item.tuning = tuple(info.tuning)
            item.tuning_preset = match_tuning_preset(info.tuning)
        elif info and info.track_string_counts:
            n_first = info.track_string_counts[0]
            item.tuning = default_tuning_for_strings(n_first)
            item.tuning_preset = match_tuning_preset(item.tuning)
        else:
            item.tuning_preset = DEFAULT_TUNING_NAME
            item.tuning = TUNING_PRESETS[DEFAULT_TUNING_NAME]
    if "title" not in edited:
        probed_title = info.title.strip() if (info and info.title) else ""
        item.title = probed_title or item.source.stem
    if "artist" not in edited:
        item.artist = info.artist.strip() if (info and info.artist) else ""
    if force and "pickup" not in edited:
        item.pickup = False
    return item


def resolve_item_output_dir(
    item: BatchItem, global_output_dir: Path | None
) -> Path:
    """计算单首条目生效的输出目录。"""
    if item.output_dir_custom:
        return item.output_dir
    if global_output_dir is not None:
        return Path(global_output_dir)
    return item.source.parent


def validate_item_for_convert(
    item: BatchItem, global_output_dir: Path | None
) -> tuple[Path, Path, str, int, bool, list[int], int, str, str]:
    """校验单首条目转换参数并返回标准化转换参数元组。"""
    source = Path(item.source)
    if not source.is_file():
        raise FileNotFoundError(f"PDF not found: {source}")

    filename = item.output_filename.strip()
    if not filename or Path(filename).suffix.lower() != ".gp":
        raise ValueError("Use a .gp output filename.")

    out_dir = resolve_item_output_dir(item, global_output_dir)
    if not isinstance(item.tracks, int) or item.tracks < 1:
        raise ValueError("轨数必须为正整数（至少 1 轨）。")
    if not isinstance(item.tempo, int) or item.tempo <= 0:
        raise ValueError("速度（BPM）必须为正整数。")
    tuning = validate_midi_tuning(item.tuning, expected_strings=None)

    title = item.title.strip() or source.stem
    artist = item.artist.strip()
    return (
        source,
        out_dir,
        filename,
        item.tracks,
        bool(item.pickup),
        tuning,
        item.tempo,
        title,
        artist,
    )


def format_item_summary(item: BatchItem) -> str:
    """格式化单首曲目关键参数摘要（轨数 · 拍号 · BPM · 调弦）。"""
    tracks_text = {1: "单轨", 2: "双轨"}.get(item.tracks, f"{item.tracks} 轨")
    sig_text = (
        f"{item.time_signature[0]}/{item.time_signature[1]}"
        if item.time_signature is not None
        else "4/4"
    )
    parts = [tracks_text, sig_text, f"{item.tempo} BPM", item.tuning_preset]
    if item.pickup:
        parts.append("弱起")
    return " · ".join(parts)


def format_batch_status(items: Sequence[BatchItem]) -> str:
    """格式化批量队列整体自动识别状态摘要。"""
    total = len(items)
    if total == 0:
        return "尚未导入 PDF 文件"
    probing = sum(1 for it in items if it.probe_state in ("pending", "probing"))
    done = total - probing
    if probing > 0:
        return f"正在自动识别参数（已完成 {done}/{total} 首）…"
    return f"已自动识别全部 {done}/{total} 首曲目参数"


def format_time_signature_display(sig: tuple[int, int] | None) -> tuple[str, str]:
    """返回 GUI 高级选项中拍号的（展示值, 提示文案）。"""
    if sig is not None:
        num, den = sig
        return f"{num}/{den}", "已自动识别，转换时同步追踪中途变拍"
    return "4/4（默认）", "按原谱自动识别，支持 3/4、6/8、12/8 及中途变拍"


def format_probe_status(info: ScoreInfo | None) -> tuple[str, bool]:
    """格式化自动识别提示文案，并返回是否至少识别出一项参数。"""
    if info is None or (
        info.tracks is None
        and info.tempo is None
        and info.tuning is None
        and info.time_signature is None
        and not info.title
        and not info.artist
    ):
        return "未检测到曲目参数，已使用默认设置", False

    detected: list[str] = []
    missed: list[str] = []

    if info.title and info.artist:
        detected.append(f"{info.title} - {info.artist}")
    elif info.title or info.artist:
        detected.append(info.title or info.artist or "")

    if info.tracks is not None and info.tracks >= 1:
        tracks_label = {1: "单轨", 2: "双轨"}.get(info.tracks, f"{info.tracks} 轨")
        detected.append(tracks_label)
    else:
        missed.append("轨数")

    if info.time_signature is not None:
        detected.append(f"{info.time_signature[0]}/{info.time_signature[1]}")

    if info.tempo is not None:
        detected.append(f"{info.tempo} BPM")
    else:
        missed.append("BPM")

    if info.tuning is not None:
        preset = match_tuning_preset(info.tuning)
        if preset == CUSTOM_TUNING_LABEL:
            detected.append(f"自定义 ({' '.join(map(str, info.tuning))})")
        else:
            detected.append(preset)
    else:
        missed.append("调弦")

    text = f"已自动识别：{' · '.join(detected)}"
    if missed:
        text += f"（{'、'.join(missed)}使用默认值）"
    return text, True


def shorten_path(path: str | Path, max_chars: int = 56) -> str:
    """当路径长度超过 max_chars 时做中间省略，保留首尾关键信息。"""
    text = str(path)
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    if max_chars <= 3:
        return "." * max_chars
    head = (max_chars - 3) // 2
    tail = max_chars - 3 - head
    return f"{text[:head]}...{text[-tail:]}"


def friendly_error(exc: Exception) -> tuple[str, str]:
    """将后端或系统异常映射为（中文简述, 原始详情）。"""
    message = str(exc).strip()
    raw_detail = f"{type(exc).__name__}: {message}" if message else type(exc).__name__

    if isinstance(exc, FileExistsError):
        return "目标 .gp 文件已存在，请更改输出文件名或删除旧文件后重试。", raw_detail
    if isinstance(exc, FileNotFoundError):
        return "找不到指定的 PDF 文件，请确认文件路径是否正确。", raw_detail
    if isinstance(exc, PermissionError):
        return "没有权限读写文件，请检查文件是否被其他程序占用。", raw_detail
    if isinstance(exc, OSError):
        return "文件读写失败，请检查输出路径是否有效且磁盘可写。", raw_detail

    if isinstance(exc, ValueError):
        if message == "Use a .gp output filename.":
            return "输出文件名必须以 .gp 结尾。", raw_detail
        if message.startswith("Unresolved rhythm:"):
            match = re.search(r"p(\d+)\s+sys[\d.]+\s+(\w+)\s+m(\d+)", message)
            if match:
                page, track, bar = match.groups()
                return (
                    f"第 {page} 页第 {track} 轨第 {bar} 小节节奏未能解析，可尝试调整轨数设置或检查原谱。",
                    raw_detail,
                )
            return "存在未能解析的小节节奏，可尝试调整轨数设置或检查原谱。", raw_detail
        if message.startswith("No fret numbers recognized"):
            return "未识别到品位数字，请确认 PDF 为矢量六线谱且字体编码受支持。", raw_detail
        match_layout = re.match(
            r"Page (\d+): cannot locate the requested (?:six-string )?TAB layout\.", message
        )
        if match_layout:
            page = match_layout.group(1)
            return f"第 {page} 页找不到六线谱版式，请试试调整轨数设置。", raw_detail
        match_beats = re.match(
            r"Track (\d+), measure (\d+): expected ([\d.]+) beats\.", message
        )
        if match_beats:
            track, bar, meter = match_beats.groups()
            return (
                f"第 {track} 轨第 {bar} 小节拍数不完整（应为 {meter} 拍），可尝试开启弱起或检查原谱。",
                raw_detail,
            )
        if message == "No aligned measures found.":
            return "未能对齐各轨小节，请尝试在高级选项中调整轨数设置。", raw_detail
        if (
            "PDF" in message
            or "content stream" in message
            or "delimiter" in message
        ):
            return "PDF 结构不受支持或文件已损坏，仅支持矢量六线谱 PDF。", raw_detail
        if "duration" in message or "sixteenth-note grid" in message:
            return "部分音符时值无法对齐到标准拍型，请检查原谱排版。", raw_detail
        if any("\u4e00" <= ch <= "\u9fff" for ch in message):
            return message, raw_detail
        return "转换参数或乐谱内容无效，请检查设置后重试。", raw_detail

    if isinstance(exc, (KeyError, IndexError)):
        return "解析乐谱结构时遇到异常，该 PDF 的排版可能暂不受支持。", raw_detail

    return "转换过程中发生意外错误，可展开下方原始信息查看详情。", raw_detail
