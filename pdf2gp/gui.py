"""pdf-to-guitar-pro 图形界面入口与可单测辅助函数。"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
import queue
import re
import subprocess
import sys
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Callable, Sequence

from .__main__ import convert
from .probe import ScoreInfo, probe_pdf
from .tuning import GUI_TUNING_PRESETS

# 调弦预设：按 6 弦到 1 弦顺序排列的 MIDI 音高（复用 tuning.py 单一事实源）
TUNING_PRESETS: dict[str, tuple[int, int, int, int, int, int]] = GUI_TUNING_PRESETS
CUSTOM_TUNING_LABEL = "自定义"
DEFAULT_TUNING_NAME = "标准 E"

# 视觉设计规范色板（暖色纸面 + 木吉他点缀）
PALETTE = {
    "bg_paper": "#F6F3EE",
    "bg_card": "#FFFFFF",
    "bg_subtle": "#FAF8F4",
    "border": "#E4DED4",
    "border_strong": "#D2C9BA",
    "staff_line": "#DFD7C9",
    "text_primary": "#22201C",
    "text_secondary": "#7A7168",
    "accent": "#C8642A",
    "accent_hover": "#B0541F",
    "accent_active": "#96461A",
    "accent_disabled": "#EADFD5",
    "accent_text_disabled": "#A89688",
    "success_fg": "#2F7D4F",
    "success_bg": "#EEF7F1",
    "success_border": "#B8DEC6",
    "error_fg": "#B3392F",
    "error_bg": "#FDF0EF",
    "error_border": "#E8BBB7",
}

FONT_ZH = "Microsoft YaHei UI"
FONT_MONO = "Consolas"


def next_free_output(path: str | Path) -> Path:
    """若目标路径不存在则原样返回；若已存在则剥离末尾 ' (n)' 后依次避让为 (1)、(2)..."""
    target = Path(path)
    if not target.exists():
        return target
    base_stem = re.sub(r" \(\d+\)$", "", target.stem)
    suffix = target.suffix
    index = 1
    while True:
        candidate = target.with_name(f"{base_stem} ({index}){suffix}")
        if not candidate.exists():
            return candidate
        index += 1


def default_output(pdf_path: str | Path) -> Path:
    """根据源 PDF 生成同目录 .gp 输出路径；若文件已存在则依次避让为 (1)、(2)..."""
    return next_free_output(Path(pdf_path).with_suffix(".gp"))


def parse_tuning(text: str) -> list[int]:
    """解析 6 弦调弦字符串，校验必须为 6 个 0..127 的整数（六弦到一弦）。"""
    if not isinstance(text, str):
        raise ValueError("调弦参数必须为文本格式。")
    tokens = [part for part in re.split(r"[\s,，]+", text.strip()) if part]
    if len(tokens) != 6:
        raise ValueError("调弦必须包含 6 个 MIDI 音高（从六弦到一弦）。")
    pitches: list[int] = []
    for token in tokens:
        if not re.fullmatch(r"[+-]?\d+", token):
            raise ValueError(f"调弦音高“{token}”不是有效整数。")
        value = int(token)
        if not 0 <= value <= 127:
            raise ValueError(f"调弦音高 {value} 超出范围，必须在 0 到 127 之间。")
        pitches.append(value)
    return pitches


def match_tuning_preset(pitches: Sequence[int]) -> str:
    """将 6 弦 MIDI 音高匹配到调弦预设名；未命中则返回“自定义”。"""
    target = tuple(pitches)
    if len(target) == 6:
        for name, preset in TUNING_PRESETS.items():
            if preset == target:
                return name
    return CUSTOM_TUNING_LABEL


def _normalize_path_key(path: str | Path) -> str:
    """生成用于去重与碰撞检查的规范化绝对路径键。"""
    return os.path.normcase(os.path.abspath(str(path)))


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
    tuning: tuple[int, int, int, int, int, int] = TUNING_PRESETS[DEFAULT_TUNING_NAME]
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


def pick_dropped_pdf(paths: Sequence[str | Path]) -> Path | None:
    """从拖入路径列表中筛选第一个 .pdf 文件（不区分大小写，忽略目录）。"""
    for item in paths:
        raw = str(item).strip()
        if not raw:
            continue
        path = Path(raw)
        if path.is_dir():
            continue
        if path.suffix.lower() == ".pdf":
            return path
    return None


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

    edited = item.user_edited_fields
    if "tracks" not in edited:
        item.tracks = (
            info.tracks if (info and info.tracks is not None and info.tracks >= 1) else 2
        )
    if "tempo" not in edited:
        item.tempo = info.tempo if (info and info.tempo is not None) else 120
    if "tuning" not in edited:
        if info and info.tuning is not None:
            item.tuning = tuple(info.tuning)  # type: ignore[assignment]
            item.tuning_preset = match_tuning_preset(info.tuning)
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
    if len(item.tuning) != 6 or not all(0 <= p <= 127 for p in item.tuning):
        raise ValueError("调弦音高必须包含 6 个 0 到 127 之间的整数。")

    title = item.title.strip() or source.stem
    artist = item.artist.strip()
    return (
        source,
        out_dir,
        filename,
        item.tracks,
        bool(item.pickup),
        list(item.tuning),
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


def resolve_probed_meta(
    current_title: str,
    current_artist: str,
    last_auto_title: str,
    last_auto_artist: str,
    fallback_title: str,
    info: ScoreInfo | None,
) -> tuple[str, str, str, str]:
    """根据探测结果与用户当前输入计算应填入的（标题, 艺人, 新自动标题, 新自动艺人）。"""
    probed_title = info.title.strip() if (info and info.title) else ""
    target_title = probed_title or fallback_title
    if not current_title.strip() or current_title.strip() == last_auto_title:
        new_title = target_title
    else:
        new_title = current_title

    probed_artist = info.artist.strip() if (info and info.artist) else ""
    if not current_artist.strip() or current_artist.strip() == last_auto_artist:
        new_artist = probed_artist
    else:
        new_artist = current_artist

    return new_title, new_artist, target_title, probed_artist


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
            r"Page (\d+): cannot locate the requested six-string TAB layout\.", message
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


def _enable_windows_dpi_awareness() -> None:
    """在 Windows 上开启高 DPI 感知，避免缩放模糊。"""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _open_with_default_app(path: Path) -> None:
    """使用系统默认程序打开目标文件。"""
    resolved = str(path.resolve())
    if sys.platform == "win32":
        os.startfile(resolved)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", resolved])
    else:
        subprocess.Popen(["xdg-open", resolved])


def _reveal_in_folder(path: Path) -> None:
    """在系统文件管理器中定位并选中目标文件。"""
    resolved = path.resolve()
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", os.path.normpath(str(resolved))])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(resolved)])
    else:
        subprocess.Popen(["xdg-open", str(resolved.parent)])


def _cancel_after(widget: tk.Misc, after_id: str | None) -> None:
    """安全取消 Tk 定时器，忽略已销毁窗口产生的 TclError。"""
    if after_id is None:
        return
    try:
        widget.after_cancel(after_id)
    except tk.TclError:
        pass


class _HoverTooltip:
    """轻量悬停提示气泡，用于显示被省略的完整路径。"""

    def __init__(self, widget: tk.Widget, text_getter, delay_ms: int = 350) -> None:
        self._widget = widget
        self._text_getter = text_getter
        self._delay_ms = delay_ms
        self._after_id: str | None = None
        self._popup: tk.Toplevel | None = None
        widget.bind("<Enter>", self._on_enter, add="+")
        widget.bind("<Leave>", self._on_leave, add="+")
        widget.bind("<ButtonPress>", self._on_leave, add="+")

    def _on_enter(self, _event=None) -> None:
        self._cancel()
        self._after_id = self._widget.after(self._delay_ms, self._show)

    def _on_leave(self, _event=None) -> None:
        self._cancel()
        self._hide()

    def _cancel(self) -> None:
        _cancel_after(self._widget, self._after_id)
        self._after_id = None

    def _show(self) -> None:
        text = self._text_getter()
        if not text:
            return
        self._hide()
        popup = tk.Toplevel(self._widget)
        popup.wm_overrideredirect(True)
        x = self._widget.winfo_rootx() + 12
        y = self._widget.winfo_rooty() + self._widget.winfo_height() + 6
        popup.wm_geometry(f"+{x}+{y}")
        label = tk.Label(
            popup,
            text=text,
            font=(FONT_MONO, 9),
            bg=PALETTE["text_primary"],
            fg=PALETTE["bg_card"],
            padx=8,
            pady=4,
            relief="flat",
        )
        label.pack()
        self._popup = popup

    def _hide(self) -> None:
        if self._popup is not None:
            try:
                self._popup.destroy()
            except tk.TclError:
                pass
            self._popup = None


class _WindowsFileDrop:
    """Windows 下基于 ctypes Win32 WM_DROPFILES 的文件拖放钩子（失败时静默降级）。"""

    _GWLP_WNDPROC = -4
    _WM_DESTROY = 0x0002
    _WM_COPYGLOBALDATA = 0x0049
    _WM_DROPFILES = 0x0233
    _MSGFLT_ALLOW = 1
    _POLL_INTERVAL_MS = 50

    def __init__(self, root: tk.Tk, on_drop: Callable[[list[str]], None]) -> None:
        self._root = root
        self._on_drop = on_drop
        self._installed = False
        self._hwnd = None
        self._old_wndproc = None
        self._wndproc_cb = None
        self._user32 = None
        self._shell32 = None
        self._set_window_long_ptr = None
        self._drop_queue: queue.Queue[list[str]] = queue.Queue()
        self._poll_after_id: str | None = None
        self._install()

    @property
    def installed(self) -> bool:
        return self._installed

    def _enqueue_drop(self, paths: list[str]) -> None:
        """在 Win32 WNDPROC 回调内安全入队，严禁直接调用任何 Tcl/Tk API。"""
        self._drop_queue.put(paths)

    def _schedule_poll(self) -> None:
        if not self._installed or self._poll_after_id is not None:
            return
        try:
            self._poll_after_id = self._root.after(
                self._POLL_INTERVAL_MS, self._poll_drops
            )
        except tk.TclError:
            self._poll_after_id = None

    def _poll_drops(self) -> None:
        self._poll_after_id = None
        if not self._installed:
            return
        try:
            while True:
                try:
                    paths = self._drop_queue.get_nowait()
                except queue.Empty:
                    break
                self._on_drop(paths)
        finally:
            if self._installed:
                self._schedule_poll()

    def _install(self) -> None:
        if sys.platform != "win32":
            return
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            shell32 = ctypes.WinDLL("shell32", use_last_error=True)

            lresult_type = ctypes.c_ssize_t
            wndproc_type = ctypes.WINFUNCTYPE(
                lresult_type,
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            )

            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND

            set_window_long_ptr = getattr(user32, "SetWindowLongPtrW", None)
            if set_window_long_ptr is None:
                set_window_long_ptr = user32.SetWindowLongW
            set_window_long_ptr.argtypes = [
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_void_p,
            ]
            set_window_long_ptr.restype = ctypes.c_void_p

            user32.CallWindowProcW.argtypes = [
                ctypes.c_void_p,
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            user32.CallWindowProcW.restype = lresult_type

            shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
            shell32.DragAcceptFiles.restype = None

            shell32.DragQueryFileW.argtypes = [
                wintypes.HANDLE,
                wintypes.UINT,
                wintypes.LPWSTR,
                wintypes.UINT,
            ]
            shell32.DragQueryFileW.restype = wintypes.UINT

            shell32.DragFinish.argtypes = [wintypes.HANDLE]
            shell32.DragFinish.restype = None

            self._root.update_idletasks()
            widget_hwnd = self._root.winfo_id()
            hwnd = user32.GetParent(widget_hwnd) or widget_hwnd
            if not hwnd:
                return

            # 尝试通过 UIPI 放行拖放消息（从低权限进程拖入高权限窗口时所需）
            try:
                class _CHANGEFILTERSTRUCT(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("ExtStatus", wintypes.DWORD),
                    ]

                change_filter = user32.ChangeWindowMessageFilterEx
                change_filter.argtypes = [
                    wintypes.HWND,
                    wintypes.UINT,
                    wintypes.DWORD,
                    ctypes.POINTER(_CHANGEFILTERSTRUCT),
                ]
                change_filter.restype = wintypes.BOOL
                for msg_id in (self._WM_DROPFILES, self._WM_COPYGLOBALDATA):
                    cfs = _CHANGEFILTERSTRUCT(
                        cbSize=ctypes.sizeof(_CHANGEFILTERSTRUCT), ExtStatus=0
                    )
                    change_filter(hwnd, msg_id, self._MSGFLT_ALLOW, ctypes.byref(cfs))
            except Exception:
                pass

            def _wnd_proc(cb_hwnd, msg, wparam, lparam):
                try:
                    if msg == self._WM_DROPFILES:
                        hdrop = wintypes.HANDLE(wparam)
                        paths: list[str] = []
                        try:
                            count = shell32.DragQueryFileW(hdrop, 0xFFFFFFFF, None, 0)
                            for idx in range(count):
                                length = shell32.DragQueryFileW(hdrop, idx, None, 0)
                                if length <= 0:
                                    continue
                                buf = ctypes.create_unicode_buffer(length + 1)
                                copied = shell32.DragQueryFileW(
                                    hdrop, idx, buf, length + 1
                                )
                                if copied > 0:
                                    paths.append(buf.value)
                        finally:
                            shell32.DragFinish(hdrop)
                        # 注意：WNDPROC 运行在 Tcl_DoOneEvent 内部，严禁直接调用 root.after 等 Tk API，
                        # 否则会触发 _tkinter 重入导致的 PyEval_RestoreThread 致命崩溃。
                        self._enqueue_drop(paths)
                        return 0

                    if msg == self._WM_DESTROY:
                        old_proc = self._old_wndproc
                        self._uninstall_win32()
                        if old_proc:
                            return user32.CallWindowProcW(
                                old_proc, cb_hwnd, msg, wparam, lparam
                            )
                        return 0
                except Exception:
                    pass

                if self._old_wndproc:
                    return user32.CallWindowProcW(
                        self._old_wndproc, cb_hwnd, msg, wparam, lparam
                    )
                return 0

            # 保持 WNDPROC 回调强引用在实例上，防止被 GC 回收导致崩溃
            wndproc_cb = wndproc_type(_wnd_proc)
            old_wndproc = set_window_long_ptr(
                hwnd,
                self._GWLP_WNDPROC,
                ctypes.cast(wndproc_cb, ctypes.c_void_p),
            )
            if not old_wndproc:
                return

            self._user32 = user32
            self._shell32 = shell32
            self._set_window_long_ptr = set_window_long_ptr
            self._hwnd = hwnd
            self._wndproc_cb = wndproc_cb
            self._old_wndproc = old_wndproc
            shell32.DragAcceptFiles(hwnd, True)
            self._installed = True
            self._schedule_poll()
        except Exception:
            self._installed = False

    def _uninstall_win32(self) -> None:
        """纯 Win32 卸载（不触碰任何 Tk API，供 WM_DESTROY 与 uninstall 复用）。"""
        if not self._installed:
            return
        self._installed = False
        hwnd = self._hwnd
        old_proc = self._old_wndproc
        self._old_wndproc = None
        try:
            if hwnd and self._shell32 is not None:
                self._shell32.DragAcceptFiles(hwnd, False)
            if hwnd and old_proc and self._set_window_long_ptr is not None:
                self._set_window_long_ptr(hwnd, self._GWLP_WNDPROC, old_proc)
        except Exception:
            pass

    def uninstall(self) -> None:
        """卸载 Win32 拖放钩子并取消主循环轮询（在 Tk 侧调用，可幂等重复调用）。"""
        _cancel_after(self._root, self._poll_after_id)
        self._poll_after_id = None
        self._uninstall_win32()


class App:
    """pdf-to-guitar-pro tkinter 主窗口（支持单/多文件统一队列与简洁/详细模式切换）。"""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("pdf-to-guitar-pro — 六线谱 PDF 转 Guitar Pro")
        self.root.configure(bg=PALETTE["bg_paper"])

        # 根据实际 DPI 缩放基准（96 DPI 下 tk scaling 为 4/3）换算逻辑像素
        try:
            scaling = float(self.root.tk.call("tk", "scaling"))
        except tk.TclError:
            scaling = 96.0 / 72.0
        self._scale = max(1.0, scaling / (96.0 / 72.0))

        # 统一曲目队列与视图状态
        self._items: list[BatchItem] = []
        self._next_item_id = 1
        self._expanded_ids: set[int] = set()
        self._view_mode = "simple"  # "simple" | "detail"
        self._global_output_dir: Path | None = None
        self._global_dir_display_var = tk.StringVar(value="与各 PDF 同目录（默认）")
        self._import_notice = ""

        # 后台探测队列（单线程按序探测，受 _probe_epoch 保护）
        self._probe_lock = threading.Lock()
        self._probe_jobs: queue.Queue[tuple[int, int, Path]] = queue.Queue()
        self._probe_result_queue: queue.Queue = queue.Queue()
        self._probe_running = False
        self._probe_epoch = 0
        self._probe_poll_after_id: str | None = None

        # 批量转换队列与进度状态
        self._convert_queue: queue.Queue = queue.Queue()
        self._convert_poll_after_id: str | None = None
        self._converting = False
        self._batch_id = 0
        self._batch_total = 0
        self._batch_done = 0
        self._batch_current_name = ""
        self._last_batch_item_ids: list[int] = []

        self._destroyed = False
        self._file_drop: _WindowsFileDrop | None = None
        self._raw_error_open = False
        self._progress_after_id: str | None = None
        self._progress_pos = 0.0
        self._progress_dir = 1

        # 视图共享控件注册表（用于统一刷新按钮状态与目录显示）
        self._global_dir_entries: list[ttk.Entry] = []
        self._global_change_btns: list[ttk.Button] = []
        self._global_reset_btns: list[ttk.Button] = []
        self._add_pdf_btns: list[ttk.Button] = []
        self._clear_btns: list[ttk.Button] = []
        self._card_widgets: dict[int, dict] = {}
        self._detail_cards_dirty = True

        self._setup_styles()
        self._setup_window_geometry()
        self._build_ui()
        self._bind_events()
        self._refresh_all()
        self._setup_drag_and_drop()

    def _dp(self, px: int) -> int:
        return max(1, round(px * self._scale))

    def _setup_window_geometry(self) -> None:
        width = self._dp(740)
        height = self._dp(640)
        min_w = self._dp(640)
        min_h = self._dp(540)
        self.root.minsize(min_w, min_h)
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        pos_x = max(0, (screen_w - width) // 2)
        pos_y = max(0, (screen_h - height) // 2)
        self.root.geometry(f"{width}x{height}+{pos_x}+{pos_y}")

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")

        # 统一 Combobox 弹出列表的字体与配色
        self.root.option_add("*TCombobox*Listbox.font", (FONT_ZH, 10))
        self.root.option_add("*TCombobox*Listbox.background", PALETTE["bg_card"])
        self.root.option_add("*TCombobox*Listbox.foreground", PALETTE["text_primary"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", PALETTE["accent"])
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

        style.configure("Paper.TFrame", background=PALETTE["bg_paper"])
        style.configure("Card.TFrame", background=PALETTE["bg_card"])

        style.configure(
            "FieldLabel.TLabel",
            background=PALETTE["bg_card"],
            foreground=PALETTE["text_primary"],
            font=(FONT_ZH, 10),
        )
        style.configure(
            "Muted.TLabel",
            background=PALETTE["bg_card"],
            foreground=PALETTE["text_secondary"],
            font=(FONT_ZH, 9),
        )
        style.configure(
            "MonoMuted.TLabel",
            background=PALETTE["bg_card"],
            foreground=PALETTE["text_secondary"],
            font=(FONT_MONO, 9),
        )

        # 主操作按钮：琴木橙底白字，禁用态保持清晰可读对比度
        style.configure(
            "Primary.TButton",
            font=(FONT_ZH, 11, "bold"),
            foreground="#FFFFFF",
            background=PALETTE["accent"],
            bordercolor=PALETTE["accent"],
            lightcolor=PALETTE["accent"],
            darkcolor=PALETTE["accent"],
            focuscolor=PALETTE["accent_hover"],
            borderwidth=0,
            padding=(self._dp(16), self._dp(8)),
        )
        style.map(
            "Primary.TButton",
            background=[
                ("disabled", PALETTE["accent_disabled"]),
                ("pressed", PALETTE["accent_active"]),
                ("active", PALETTE["accent_hover"]),
            ],
            foreground=[
                ("disabled", PALETTE["accent_text_disabled"]),
                ("!disabled", "#FFFFFF"),
            ],
            bordercolor=[
                ("disabled", PALETTE["accent_disabled"]),
                ("pressed", PALETTE["accent_active"]),
                ("active", PALETTE["accent_hover"]),
            ],
        )

        # 次级按钮：白底浅描边
        style.configure(
            "Secondary.TButton",
            font=(FONT_ZH, 9),
            foreground=PALETTE["text_primary"],
            background=PALETTE["bg_subtle"],
            bordercolor=PALETTE["border_strong"],
            lightcolor=PALETTE["bg_subtle"],
            darkcolor=PALETTE["bg_subtle"],
            focuscolor=PALETTE["border_strong"],
            borderwidth=1,
            padding=(self._dp(12), self._dp(5)),
        )
        style.map(
            "Secondary.TButton",
            background=[
                ("disabled", PALETTE["bg_paper"]),
                ("pressed", PALETTE["border"]),
                ("active", PALETTE["bg_paper"]),
            ],
            foreground=[("disabled", PALETTE["text_secondary"])],
        )

        # 紧凑次级按钮（用于曲目列表与逐首结果行）
        style.configure(
            "SmallSecondary.TButton",
            font=(FONT_ZH, 9),
            foreground=PALETTE["text_primary"],
            background=PALETTE["bg_subtle"],
            bordercolor=PALETTE["border_strong"],
            lightcolor=PALETTE["bg_subtle"],
            darkcolor=PALETTE["bg_subtle"],
            focuscolor=PALETTE["border_strong"],
            borderwidth=1,
            padding=(self._dp(9), self._dp(3)),
        )
        style.map(
            "SmallSecondary.TButton",
            background=[
                ("disabled", PALETTE["bg_paper"]),
                ("pressed", PALETTE["border"]),
                ("active", PALETTE["bg_paper"]),
            ],
            foreground=[("disabled", PALETTE["text_secondary"])],
        )

        # 绿卡内确认打开按钮
        style.configure(
            "SuccessAction.TButton",
            font=(FONT_ZH, 9, "bold"),
            foreground="#FFFFFF",
            background=PALETTE["success_fg"],
            bordercolor=PALETTE["success_fg"],
            lightcolor=PALETTE["success_fg"],
            darkcolor=PALETTE["success_fg"],
            borderwidth=0,
            padding=(self._dp(12), self._dp(5)),
        )
        style.map(
            "SuccessAction.TButton",
            background=[("pressed", "#225D3A"), ("active", "#276942")],
        )

        style.configure(
            "SmallSuccess.TButton",
            font=(FONT_ZH, 9, "bold"),
            foreground="#FFFFFF",
            background=PALETTE["success_fg"],
            bordercolor=PALETTE["success_fg"],
            lightcolor=PALETTE["success_fg"],
            darkcolor=PALETTE["success_fg"],
            borderwidth=0,
            padding=(self._dp(9), self._dp(3)),
        )
        style.map(
            "SmallSuccess.TButton",
            background=[("pressed", "#225D3A"), ("active", "#276942")],
        )

        style.configure(
            "App.TEntry",
            fieldbackground=PALETTE["bg_card"],
            foreground=PALETTE["text_primary"],
            bordercolor=PALETTE["border_strong"],
            lightcolor=PALETTE["border_strong"],
            darkcolor=PALETTE["border_strong"],
            insertcolor=PALETTE["text_primary"],
            padding=(self._dp(8), self._dp(5)),
        )
        style.map(
            "App.TEntry",
            fieldbackground=[
                ("readonly", PALETTE["bg_subtle"]),
                ("disabled", PALETTE["bg_paper"]),
            ],
            foreground=[("disabled", PALETTE["text_secondary"])],
        )
        style.configure(
            "App.TSpinbox",
            fieldbackground=PALETTE["bg_card"],
            foreground=PALETTE["text_primary"],
            bordercolor=PALETTE["border_strong"],
            arrowsize=self._dp(12),
            padding=(self._dp(6), self._dp(4)),
        )
        style.configure(
            "App.TCombobox",
            fieldbackground=PALETTE["bg_card"],
            background=PALETTE["bg_subtle"],
            foreground=PALETTE["text_primary"],
            bordercolor=PALETTE["border_strong"],
            arrowsize=self._dp(12),
            padding=(self._dp(6), self._dp(4)),
        )
        style.map(
            "App.TCombobox",
            fieldbackground=[
                ("readonly", PALETTE["bg_card"]),
                ("disabled", PALETTE["bg_paper"]),
            ],
            selectbackground=[("readonly", PALETTE["bg_card"])],
            selectforeground=[("readonly", PALETTE["text_primary"])],
            background=[
                ("readonly", PALETTE["bg_subtle"]),
                ("active", PALETTE["bg_paper"]),
            ],
        )
        style.configure(
            "App.TCheckbutton",
            background=PALETTE["bg_card"],
            foreground=PALETTE["text_primary"],
            font=(FONT_ZH, 10),
            focuscolor=PALETTE["accent"],
        )
        style.map("App.TCheckbutton", background=[("active", PALETTE["bg_card"])])

        # 细款无箭头滚动条
        style.layout(
            "Thin.Vertical.TScrollbar",
            [
                (
                    "Vertical.Scrollbar.trough",
                    {
                        "sticky": "ns",
                        "children": [
                            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nswe"})
                        ],
                    },
                )
            ],
        )
        style.configure(
            "Thin.Vertical.TScrollbar",
            troughcolor=PALETTE["bg_paper"],
            background="#D2C9BA",
            bordercolor=PALETTE["bg_paper"],
            lightcolor="#D2C9BA",
            darkcolor="#D2C9BA",
            troughborderwidth=0,
            borderwidth=0,
            gripcount=0,
            gripsize=0,
            width=self._dp(8),
        )
        style.map(
            "Thin.Vertical.TScrollbar",
            background=[("pressed", "#A79B88"), ("active", "#B9AE9C")],
            lightcolor=[("pressed", "#A79B88"), ("active", "#B9AE9C")],
            darkcolor=[("pressed", "#A79B88"), ("active", "#B9AE9C")],
        )

    def _build_ui(self) -> None:
        # 底部固定操作栏先 pack，保证缩放窗口时始终固定在底部
        self._build_action_bar(self.root)

        # 上方为可滚动内容区（页眉、简洁/详细模式工作区、结果卡）
        self._outer = tk.Frame(self.root, bg=PALETTE["bg_paper"])
        self._outer.pack(side="top", fill="both", expand=True)

        self._scroll_canvas = tk.Canvas(
            self._outer,
            bg=PALETTE["bg_paper"],
            highlightthickness=0,
            bd=0,
        )
        self._scrollbar = ttk.Scrollbar(
            self._outer,
            orient="vertical",
            command=self._scroll_canvas.yview,
            style="Thin.Vertical.TScrollbar",
        )
        self._scroll_canvas.configure(yscrollcommand=self._scrollbar.set)
        self._scroll_canvas.pack(side="left", fill="both", expand=True)

        pad_outer = self._dp(24)
        self._container = tk.Frame(self._scroll_canvas, bg=PALETTE["bg_paper"])
        self._container_window = self._scroll_canvas.create_window(
            (0, 0), window=self._container, anchor="nw"
        )
        self._content = tk.Frame(self._container, bg=PALETTE["bg_paper"])
        self._content.pack(
            fill="both",
            expand=True,
            padx=pad_outer,
            pady=(pad_outer, self._dp(16)),
        )

        self._build_header(self._content)

        self._mode_slot = tk.Frame(self._content, bg=PALETTE["bg_paper"])
        self._mode_slot.pack(fill="x")
        self._build_simple_view(self._mode_slot)
        self._build_detail_view(self._mode_slot)
        self._simple_frame.pack(fill="x")

        self._build_result_area(self._content)

    def _build_header(self, parent: tk.Widget) -> None:
        header_h = self._dp(68)
        self._header_canvas = tk.Canvas(
            parent,
            height=header_h,
            bg=PALETTE["bg_paper"],
            highlightthickness=0,
            bd=0,
        )
        self._header_canvas.pack(fill="x", pady=(0, self._dp(16)))
        self._header_canvas.bind("<Configure>", self._draw_staff_header)

        # 标题叠放于左侧，右侧延展六条呼应六线谱的细横线
        title_box = tk.Frame(self._header_canvas, bg=PALETTE["bg_paper"])
        self._header_canvas.create_window(
            0, header_h // 2, window=title_box, anchor="w"
        )
        tk.Label(
            title_box,
            text="pdf-to-guitar-pro",
            font=(FONT_ZH, 17, "bold"),
            bg=PALETTE["bg_paper"],
            fg=PALETTE["text_primary"],
            padx=0,
            pady=0,
        ).pack(anchor="w", padx=(0, self._dp(16)))
        tk.Label(
            title_box,
            text="把矢量六线谱 PDF 转成 Guitar Pro 谱",
            font=(FONT_ZH, 10),
            bg=PALETTE["bg_paper"],
            fg=PALETTE["text_secondary"],
            padx=0,
            pady=0,
        ).pack(anchor="w", padx=(0, self._dp(16)), pady=(self._dp(2), 0))
        self._title_box = title_box

        # 右侧简洁/详细模式分段切换开关（外衬暖纸面边距以隔开六线谱背景线）
        switch_wrap = tk.Frame(self._header_canvas, bg=PALETTE["bg_paper"])
        switch_box = tk.Frame(
            switch_wrap,
            bg=PALETTE["bg_subtle"],
            highlightbackground=PALETTE["border_strong"],
            highlightthickness=1,
            bd=0,
        )
        switch_box.pack(padx=(self._dp(12), 0), pady=self._dp(4))

        self._mode_simple_btn = tk.Label(
            switch_box,
            text="简洁模式",
            font=(FONT_ZH, 9, "bold"),
            padx=self._dp(12),
            pady=self._dp(5),
            cursor="hand2",
            takefocus=1,
        )
        self._mode_simple_btn.pack(side="left")

        self._mode_detail_btn = tk.Label(
            switch_box,
            text="详细模式",
            font=(FONT_ZH, 9),
            padx=self._dp(12),
            pady=self._dp(5),
            cursor="hand2",
            takefocus=1,
        )
        self._mode_detail_btn.pack(side="left")

        self._mode_simple_btn.bind(
            "<Button-1>", lambda _e: self._set_view_mode("simple")
        )
        self._mode_simple_btn.bind(
            "<Return>", lambda _e: self._set_view_mode("simple")
        )
        self._mode_simple_btn.bind(
            "<space>", lambda _e: self._set_view_mode("simple")
        )
        self._mode_detail_btn.bind(
            "<Button-1>", lambda _e: self._set_view_mode("detail")
        )
        self._mode_detail_btn.bind(
            "<Return>", lambda _e: self._set_view_mode("detail")
        )
        self._mode_detail_btn.bind(
            "<space>", lambda _e: self._set_view_mode("detail")
        )

        self._mode_switch_wrap = switch_wrap
        self._mode_switch_win = self._header_canvas.create_window(
            0, header_h // 2, window=switch_wrap, anchor="e"
        )
        self._refresh_mode_switch()

    def _draw_staff_header(self, event=None) -> None:
        canvas = self._header_canvas
        canvas.delete("staff_line")
        width = event.width if event else canvas.winfo_width()
        height = event.height if event else canvas.winfo_height()
        if width <= 1 or height <= 1:
            return
        # 六线谱六条细横线垂直居中排列
        gap = self._dp(7)
        top_y = (height - gap * 5) / 2
        for idx in range(6):
            y = top_y + idx * gap
            canvas.create_line(
                0,
                y,
                width,
                y,
                fill=PALETTE["staff_line"],
                width=1,
                tags="staff_line",
            )
        canvas.coords(self._mode_switch_win, width, height / 2)
        self._title_box.lift()
        self._mode_switch_wrap.lift()

    def _refresh_mode_switch(self) -> None:
        if self._view_mode == "simple":
            self._mode_simple_btn.configure(
                bg=PALETTE["accent"],
                fg="#FFFFFF",
                font=(FONT_ZH, 9, "bold"),
            )
            self._mode_detail_btn.configure(
                bg=PALETTE["bg_subtle"],
                fg=PALETTE["text_secondary"],
                font=(FONT_ZH, 9),
            )
        else:
            self._mode_simple_btn.configure(
                bg=PALETTE["bg_subtle"],
                fg=PALETTE["text_secondary"],
                font=(FONT_ZH, 9),
            )
            self._mode_detail_btn.configure(
                bg=PALETTE["accent"],
                fg="#FFFFFF",
                font=(FONT_ZH, 9, "bold"),
            )

    def _set_view_mode(self, mode: str) -> None:
        if mode not in ("simple", "detail") or mode == self._view_mode:
            return
        self._view_mode = mode
        if mode == "detail" and len(self._items) == 1 and not self._expanded_ids:
            self._expanded_ids.add(self._items[0].item_id)
            self._detail_cards_dirty = True
        self._refresh_mode_switch()
        if mode == "simple":
            self._detail_frame.pack_forget()
            self._simple_frame.pack(fill="x")
        else:
            self._simple_frame.pack_forget()
            self._detail_frame.pack(fill="x")
        self._refresh_all()
        self.root.after_idle(self._on_content_configure)

    def _make_card_box(
        self,
        parent: tk.Widget,
        bg: str | None = None,
        border: str | None = None,
        pady_bottom: int = 16,
    ) -> tk.Frame:
        card_bg = bg or PALETTE["bg_card"]
        card_border = border or PALETTE["border"]
        outer = tk.Frame(
            parent,
            bg=card_bg,
            highlightbackground=card_border,
            highlightcolor=card_border,
            highlightthickness=1,
            bd=0,
        )
        outer.pack(fill="x", pady=(0, self._dp(pady_bottom)) if pady_bottom else 0)
        return outer

    def _make_card(self, parent: tk.Widget, pady_bottom: int = 16) -> tuple[tk.Frame, tk.Frame]:
        outer = self._make_card_box(parent, pady_bottom=pady_bottom)
        inner = tk.Frame(outer, bg=PALETTE["bg_card"])
        pad = self._dp(20)
        inner.pack(fill="both", expand=True, padx=pad, pady=pad)
        return outer, inner

    def _create_drop_zone_widget(
        self, parent: tk.Widget, pady_bottom: int = 14
    ) -> dict[str, tk.Widget]:
        """创建统一的暖米白大号 PDF 导入/拖拽选区。"""
        drop_zone = tk.Frame(
            parent,
            bg=PALETTE["bg_subtle"],
            highlightbackground=PALETTE["border_strong"],
            highlightcolor=PALETTE["accent"],
            highlightthickness=1,
            cursor="hand2",
            takefocus=1,
        )
        drop_zone.pack(fill="x", pady=(0, self._dp(pady_bottom)) if pady_bottom else 0)

        zone_inner = tk.Frame(drop_zone, bg=PALETTE["bg_subtle"], cursor="hand2")
        zone_inner.pack(fill="x", padx=self._dp(16), pady=self._dp(14))

        top_row = tk.Frame(zone_inner, bg=PALETTE["bg_subtle"], cursor="hand2")
        top_row.pack(fill="x")

        initial_prompt = (
            "点击或拖入 PDF 乐谱文件（支持多选）"
            if sys.platform == "win32"
            else "点击选择 PDF 乐谱文件（支持多选）"
        )
        title_label = tk.Label(
            top_row,
            text=initial_prompt,
            font=(FONT_ZH, 11, "bold"),
            bg=PALETTE["bg_subtle"],
            fg=PALETTE["text_primary"],
            anchor="w",
            cursor="hand2",
        )
        title_label.pack(side="left", fill="x", expand=True)

        badge = tk.Label(
            top_row,
            text="选择 PDF",
            font=(FONT_ZH, 9, "bold"),
            bg=PALETTE["bg_card"],
            fg=PALETTE["accent"],
            highlightbackground=PALETTE["accent"],
            highlightthickness=1,
            padx=self._dp(10),
            pady=self._dp(3),
            cursor="hand2",
        )
        badge.pack(side="right")

        sub_text = (
            "支持一次拖入多个矢量六线谱 *.pdf 或文件夹"
            if sys.platform == "win32"
            else "支持一次选择多个矢量六线谱 *.pdf 文件"
        )
        sub_label = tk.Label(
            zone_inner,
            text=sub_text,
            font=(FONT_ZH, 9),
            bg=PALETTE["bg_subtle"],
            fg=PALETTE["text_secondary"],
            anchor="w",
            cursor="hand2",
        )
        sub_label.pack(fill="x", pady=(self._dp(4), 0))

        def _set_bg(color: str) -> None:
            if self._converting:
                return
            for w in (drop_zone, zone_inner, top_row, title_label, sub_label):
                w.configure(bg=color)

        for widget in (drop_zone, zone_inner, top_row, title_label, badge, sub_label):
            widget.bind("<Button-1>", lambda _e: self._choose_pdfs())
        drop_zone.bind("<Return>", lambda _e: self._choose_pdfs())
        drop_zone.bind("<space>", lambda _e: self._choose_pdfs())
        drop_zone.bind("<Enter>", lambda _e: _set_bg("#F4EFE7"))
        drop_zone.bind("<Leave>", lambda _e: _set_bg(PALETTE["bg_subtle"]))
        _HoverTooltip(drop_zone, self._queue_tooltip_text)
        return {
            "zone": drop_zone,
            "title": title_label,
            "badge": badge,
            "sub": sub_label,
        }

    def _build_global_dir_row(self, parent: tk.Widget, label_text: str) -> None:
        """构建统一的全局输出目录行（简洁模式与详细模式共用）。"""
        row = tk.Frame(parent, bg=PALETTE["bg_card"])
        row.pack(fill="x")
        row.columnconfigure(1, weight=1)

        ttk.Label(row, text=label_text, style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._dp(10))
        )
        dir_entry = ttk.Entry(
            row,
            textvariable=self._global_dir_display_var,
            style="App.TEntry",
            font=(FONT_MONO, 9),
            state="readonly",
        )
        dir_entry.grid(row=0, column=1, sticky="ew")
        _HoverTooltip(
            dir_entry,
            lambda: str(self._global_output_dir)
            if self._global_output_dir is not None
            else "各曲目默认输出到其源 PDF 所在目录",
        )

        change_btn = ttk.Button(
            row,
            text="更改…",
            style="Secondary.TButton",
            command=self._choose_global_output_dir,
        )
        change_btn.grid(row=0, column=2, sticky="e", padx=(self._dp(8), 0))

        reset_btn = ttk.Button(
            row,
            text="同原目录",
            style="Secondary.TButton",
            command=self._reset_global_output_dir,
        )
        reset_btn.grid(row=0, column=3, sticky="e", padx=(self._dp(6), 0))

        self._global_dir_entries.append(dir_entry)
        self._global_change_btns.append(change_btn)
        self._global_reset_btns.append(reset_btn)

    def _build_simple_view(self, parent: tk.Widget) -> None:
        self._simple_frame = tk.Frame(parent, bg=PALETTE["bg_paper"])
        _, card = self._make_card(self._simple_frame, pady_bottom=16)

        self._simple_drop = self._create_drop_zone_widget(card, pady_bottom=12)

        # 已导入队列状态操作行（空队列时隐藏）
        self._simple_queue_bar = tk.Frame(card, bg=PALETTE["bg_card"])
        left_info = tk.Frame(self._simple_queue_bar, bg=PALETTE["bg_card"])
        left_info.pack(side="left", fill="x", expand=True)

        self._simple_queue_status = tk.Label(
            left_info,
            text="",
            font=(FONT_ZH, 9),
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_secondary"],
            anchor="w",
        )
        self._simple_queue_status.pack(side="left")

        self._simple_to_detail_link = tk.Label(
            left_info,
            text="在详细模式逐首编辑 ▸",
            font=(FONT_ZH, 9, "bold"),
            bg=PALETTE["bg_card"],
            fg=PALETTE["accent"],
            cursor="hand2",
        )
        self._simple_to_detail_link.pack(side="left", padx=(self._dp(10), 0))
        self._simple_to_detail_link.bind(
            "<Button-1>", lambda _e: self._set_view_mode("detail")
        )

        right_btns = tk.Frame(self._simple_queue_bar, bg=PALETTE["bg_card"])
        right_btns.pack(side="right")

        add_btn = ttk.Button(
            right_btns,
            text="+ 添加 PDF",
            style="SmallSecondary.TButton",
            command=self._choose_pdfs,
        )
        add_btn.pack(side="left")
        clear_btn = ttk.Button(
            right_btns,
            text="清空",
            style="SmallSecondary.TButton",
            command=self._clear_items,
        )
        clear_btn.pack(side="left", padx=(self._dp(6), 0))
        self._add_pdf_btns.append(add_btn)
        self._clear_btns.append(clear_btn)

        tk.Frame(card, bg=PALETTE["border"], height=1).pack(
            fill="x", pady=(self._dp(2), self._dp(12))
        )

        self._build_global_dir_row(card, "输出目录")

        self._simple_hint_label = tk.Label(
            card,
            text="每首歌按自动识别的轨数、BPM、拍号与调弦转换，重名文件自动避让 (1)/(2)",
            font=(FONT_ZH, 9),
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_secondary"],
            anchor="w",
            justify="left",
            wraplength=self._dp(620),
        )
        self._simple_hint_label.pack(fill="x", pady=(self._dp(10), 0))

    def _build_detail_view(self, parent: tk.Widget) -> None:
        self._detail_frame = tk.Frame(parent, bg=PALETTE["bg_paper"])

        # 顶部控制栏卡片
        _, top_card = self._make_card(self._detail_frame, pady_bottom=12)

        # 空队列引导选区
        self._detail_empty_wrap = tk.Frame(top_card, bg=PALETTE["bg_card"])
        self._detail_drop = self._create_drop_zone_widget(
            self._detail_empty_wrap, pady_bottom=0
        )

        # 有文件时的工具栏与全局目录行
        self._detail_toolbar_wrap = tk.Frame(top_card, bg=PALETTE["bg_card"])

        bar_row = tk.Frame(self._detail_toolbar_wrap, bg=PALETTE["bg_card"])
        bar_row.pack(fill="x", pady=(0, self._dp(12)))

        self._detail_count_label = tk.Label(
            bar_row,
            text="",
            font=(FONT_ZH, 10, "bold"),
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_primary"],
            anchor="w",
        )
        self._detail_count_label.pack(side="left", fill="x", expand=True)

        clear_btn = ttk.Button(
            bar_row,
            text="清空",
            style="SmallSecondary.TButton",
            command=self._clear_items,
        )
        clear_btn.pack(side="right", padx=(self._dp(6), 0))

        self._detail_toggle_all_btn = ttk.Button(
            bar_row,
            text="全部展开",
            style="SmallSecondary.TButton",
            command=self._toggle_all_expanded,
        )
        self._detail_toggle_all_btn.pack(side="right", padx=(self._dp(6), 0))

        add_btn = ttk.Button(
            bar_row,
            text="+ 添加 PDF",
            style="SmallSecondary.TButton",
            command=self._choose_pdfs,
        )
        add_btn.pack(side="right")

        self._add_pdf_btns.append(add_btn)
        self._clear_btns.append(clear_btn)

        self._build_global_dir_row(self._detail_toolbar_wrap, "统一输出目录")

        self._detail_notice_label = tk.Label(
            self._detail_toolbar_wrap,
            text="",
            font=(FONT_ZH, 9),
            bg=PALETTE["bg_card"],
            fg="#7A4E2D",
            anchor="w",
        )

        # 逐首折叠卡片列表容器
        self._detail_cards_container = tk.Frame(
            self._detail_frame, bg=PALETTE["bg_paper"]
        )
        self._detail_cards_container.pack(fill="x")

    def _build_action_bar(self, parent: tk.Widget) -> None:
        bar = tk.Frame(parent, bg=PALETTE["bg_paper"])
        bar.pack(side="bottom", fill="x")

        # 上方 1px 分隔线
        tk.Frame(bar, bg=PALETTE["border"], height=1).pack(fill="x")

        action_wrap = tk.Frame(bar, bg=PALETTE["bg_paper"])
        action_wrap.pack(
            fill="x", padx=self._dp(24), pady=self._dp(16)
        )

        # 用固定高度容器包裹主按钮，严格保证 44px 高度与全宽
        btn_holder = tk.Frame(
            action_wrap, bg=PALETTE["bg_paper"], height=self._dp(44)
        )
        btn_holder.pack(fill="x")
        btn_holder.pack_propagate(False)

        self._convert_btn = ttk.Button(
            btn_holder,
            text="转换为 .gp",
            style="Primary.TButton",
            command=self._start_convert,
            state="disabled",
        )
        self._convert_btn.pack(fill="both", expand=True)

        # Canvas 自绘细进度条（默认隐藏）
        self._progress_canvas = tk.Canvas(
            action_wrap,
            height=self._dp(4),
            bg=PALETTE["border"],
            highlightthickness=0,
            bd=0,
        )
        self._progress_bar_item = self._progress_canvas.create_rectangle(
            0, 0, 0, self._dp(4), fill=PALETTE["accent"], width=0
        )

    def _build_result_area(self, parent: tk.Widget) -> None:
        self._result_slot = tk.Frame(parent, bg=PALETTE["bg_paper"])
        self._result_slot.pack(fill="x")

    def _bind_events(self) -> None:
        self._container.bind("<Configure>", self._on_content_configure)
        self._scroll_canvas.bind("<Configure>", self._on_canvas_configure)
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind("<Return>", self._on_return_key)
        self.root.bind("<Destroy>", self._on_root_destroy, add="+")

    def _on_content_configure(self, _event=None) -> None:
        self._scroll_canvas.configure(scrollregion=self._scroll_canvas.bbox("all"))
        self._sync_scrollbar_visibility()

    def _on_canvas_configure(self, event) -> None:
        self._scroll_canvas.itemconfigure(self._container_window, width=event.width)
        self._sync_scrollbar_visibility()

    def _sync_scrollbar_visibility(self) -> None:
        canvas_h = self._scroll_canvas.winfo_height()
        req_h = self._container.winfo_reqheight()
        if canvas_h > 1 and req_h > canvas_h:
            if not self._scrollbar.winfo_ismapped():
                self._scrollbar.pack(side="right", fill="y")
        else:
            if self._scrollbar.winfo_ismapped():
                self._scrollbar.pack_forget()
                self._scroll_canvas.yview_moveto(0.0)

    def _on_mousewheel(self, event) -> None:
        if self._scrollbar.winfo_ismapped() and event.delta:
            self._scroll_canvas.yview_scroll(int(-event.delta / 120), "units")

    def _on_return_key(self, _event=None) -> str | None:
        widget = self.root.focus_get()
        if widget in (
            self._simple_drop["zone"],
            self._detail_drop["zone"],
            self._mode_simple_btn,
            self._mode_detail_btn,
        ):
            return None
        if isinstance(widget, (ttk.Button, tk.Button, ttk.Combobox, ttk.Checkbutton)):
            return None
        if getattr(widget, "_is_card_header", False):
            return None
        if not self._converting and self._items:
            self._start_convert()
            return "break"
        return None

    def _scroll_to_result(self) -> None:
        self._on_content_configure()
        canvas_h = self._scroll_canvas.winfo_height()
        req_h = self._container.winfo_reqheight()
        if canvas_h > 1 and req_h > canvas_h:
            self._scroll_canvas.yview_moveto(1.0)

    def _queue_tooltip_text(self) -> str:
        if not self._items:
            return ""
        preview = [str(it.source) for it in self._items[:6]]
        if len(self._items) > 6:
            preview.append(f"… 共 {len(self._items)} 个 PDF 文件")
        return "\n".join(preview)

    def _find_item(self, item_id: int) -> BatchItem | None:
        for it in self._items:
            if it.item_id == item_id:
                return it
        return None

    def _choose_global_output_dir(self) -> None:
        if self._converting:
            return
        init_dir = None
        if self._global_output_dir is not None and self._global_output_dir.exists():
            init_dir = str(self._global_output_dir)
        elif self._items and self._items[0].source.parent.exists():
            init_dir = str(self._items[0].source.parent)

        selected = filedialog.askdirectory(
            parent=self.root,
            title="选择统一输出文件夹",
            initialdir=init_dir,
        )
        if not selected:
            return
        self._global_output_dir = Path(selected)
        for item in self._items:
            if not item.output_dir_custom:
                item.output_dir = self._global_output_dir
        self._refresh_global_dir_ui()
        self._sync_all_cards()

    def _reset_global_output_dir(self) -> None:
        if self._converting:
            return
        self._global_output_dir = None
        for item in self._items:
            if not item.output_dir_custom:
                item.output_dir = item.source.parent
        self._refresh_global_dir_ui()
        self._sync_all_cards()

    def _refresh_global_dir_ui(self) -> None:
        if self._global_output_dir is None:
            self._global_dir_display_var.set("与各 PDF 同目录（默认）")
        else:
            self._global_dir_display_var.set(str(self._global_output_dir))
        reset_state = (
            "disabled"
            if (self._converting or self._global_output_dir is None)
            else "normal"
        )
        for btn in self._global_reset_btns:
            btn.configure(state=reset_state)

    def _setup_drag_and_drop(self) -> None:
        if sys.platform != "win32":
            return
        try:
            self._file_drop = _WindowsFileDrop(self.root, self._on_files_dropped)
        except Exception:
            self._file_drop = None

    def _on_root_destroy(self, event) -> None:
        if event.widget is not self.root:
            return
        self._destroyed = True
        _cancel_after(self.root, self._probe_poll_after_id)
        _cancel_after(self.root, self._convert_poll_after_id)
        _cancel_after(self.root, self._progress_after_id)
        self._probe_poll_after_id = None
        self._convert_poll_after_id = None
        self._progress_after_id = None
        if self._file_drop is not None:
            self._file_drop.uninstall()

    def _choose_pdfs(self) -> None:
        if self._converting:
            return
        initial_dir = None
        if self._items:
            parent = self._items[-1].source.parent
            if parent.exists():
                initial_dir = str(parent)
        selected = filedialog.askopenfilenames(
            parent=self.root,
            title="选择六线谱 PDF 文件（可多选）",
            initialdir=initial_dir,
            filetypes=[("PDF 文件", "*.pdf"), ("所有文件", "*.*")],
        )
        if not selected:
            return
        self._add_pdfs([Path(p) for p in selected])

    def _on_files_dropped(self, paths: Sequence[str | Path]) -> None:
        if self._converting or self._destroyed:
            return
        pdf_paths = pick_dropped_pdfs(paths)
        if not pdf_paths:
            self._show_single_error(
                ValueError("请拖入 .pdf 格式的吉他六线谱文件或包含 .pdf 的文件夹。")
            )
            return
        valid_paths = [p for p in pdf_paths if p.is_file()]
        if not valid_paths:
            self._show_single_error(ValueError("拖入的 PDF 文件不存在或无法访问。"))
            return
        self._add_pdfs(valid_paths)

    def _add_pdfs(self, paths: Sequence[Path]) -> None:
        if self._converting or self._destroyed:
            return
        added, skipped = merge_batch_paths([it.source for it in self._items], paths)
        if not added:
            if skipped:
                self._import_notice = f"所选 {skipped} 个 PDF 已在队列中，未重复添加"
                self._refresh_all()
            return

        new_items: list[BatchItem] = []
        for src in added:
            item = create_batch_item(
                self._next_item_id, src, global_output_dir=self._global_output_dir
            )
            self._next_item_id += 1
            self._items.append(item)
            new_items.append(item)

        if len(self._items) == 1 and self._view_mode == "detail":
            self._expanded_ids.add(self._items[0].item_id)

        self._import_notice = (
            f"已添加 {len(new_items)} 首，忽略 {skipped} 个重复文件"
            if skipped
            else ""
        )
        self._detail_cards_dirty = True
        self._clear_result()
        self._refresh_all()
        self._enqueue_probe(new_items)

    def _remove_item(self, item_id: int) -> None:
        if self._converting:
            return
        self._items = [it for it in self._items if it.item_id != item_id]
        self._expanded_ids.discard(item_id)
        self._import_notice = ""
        self._detail_cards_dirty = True
        self._clear_result()
        self._refresh_all()

    def _clear_items(self) -> None:
        if self._converting:
            return
        self._probe_epoch += 1
        while True:
            try:
                self._probe_jobs.get_nowait()
            except queue.Empty:
                break
        self._items.clear()
        self._expanded_ids.clear()
        self._import_notice = ""
        self._detail_cards_dirty = True
        self._clear_result()
        self._refresh_all()

    def _enqueue_probe(self, items: Sequence[BatchItem]) -> None:
        if not items or self._destroyed:
            return
        with self._probe_lock:
            epoch = self._probe_epoch
            for item in items:
                self._probe_jobs.put((epoch, item.item_id, item.source))
            if not self._probe_running:
                self._probe_running = True
                worker = threading.Thread(target=self._probe_worker_loop, daemon=True)
                worker.start()
        if self._probe_poll_after_id is None:
            self._probe_poll_after_id = self.root.after(40, self._poll_probe_queue)

    def _probe_worker_loop(self) -> None:
        while True:
            with self._probe_lock:
                if self._destroyed or self._probe_jobs.empty():
                    self._probe_running = False
                    break
                epoch, item_id, source = self._probe_jobs.get_nowait()

            if epoch != self._probe_epoch:
                continue
            self._probe_result_queue.put(("probing", epoch, item_id, None))
            try:
                info = probe_pdf(source)
                self._probe_result_queue.put(("ok", epoch, item_id, info))
            except Exception as exc:
                self._probe_result_queue.put(("err", epoch, item_id, exc))

    def _drain_probe_queue(self) -> bool:
        if self._converting:
            return False
        changed = False
        while True:
            try:
                kind, epoch, item_id, payload = self._probe_result_queue.get_nowait()
            except queue.Empty:
                break
            if epoch != self._probe_epoch or self._destroyed:
                continue
            item = self._find_item(item_id)
            if item is None:
                continue
            if kind == "probing":
                if item.probe_state == "pending":
                    item.probe_state = "probing"
                    changed = True
            elif kind == "ok":
                apply_probe_to_item(item, payload)  # type: ignore[arg-type]
                changed = True
            else:
                apply_probe_to_item(item, None)
                changed = True
        return changed

    def _poll_probe_queue(self) -> None:
        self._probe_poll_after_id = None
        if self._destroyed:
            return
        if self._drain_probe_queue():
            self._refresh_simple_view()
            self._refresh_detail_header()
            self._sync_all_cards()
        has_pending = any(it.probe_state in ("pending", "probing") for it in self._items)
        with self._probe_lock:
            still_running = self._probe_running
        if (has_pending or still_running) and not self._destroyed:
            self._probe_poll_after_id = self.root.after(40, self._poll_probe_queue)

    def _refresh_all(self) -> None:
        self._refresh_global_dir_ui()
        self._refresh_simple_view()
        self._refresh_detail_view()
        self._refresh_convert_state()

    def _refresh_simple_view(self) -> None:
        count = len(self._items)
        if count == 0:
            title_prompt = (
                "点击或拖入 PDF 乐谱文件（支持多选）"
                if sys.platform == "win32"
                else "点击选择 PDF 乐谱文件（支持多选）"
            )
            sub_prompt = (
                "支持一次拖入多个矢量六线谱 *.pdf 或文件夹"
                if sys.platform == "win32"
                else "支持一次选择多个矢量六线谱 *.pdf 文件"
            )
            self._simple_drop["title"].configure(text=title_prompt)
            self._simple_drop["badge"].configure(text="选择 PDF")
            self._simple_drop["sub"].configure(text=sub_prompt, font=(FONT_ZH, 9))
            if self._simple_queue_bar.winfo_ismapped():
                self._simple_queue_bar.pack_forget()
        elif count == 1:
            only = self._items[0]
            self._simple_drop["title"].configure(text=f"已导入 1 首 PDF：{only.source.name}")
            self._simple_drop["badge"].configure(text="+ 添加 PDF")
            if only.probe_state in ("pending", "probing"):
                sub_text = "正在自动识别曲目参数…"
            else:
                sub_text, _ = format_probe_status(only.probed_info)
            self._simple_drop["sub"].configure(text=sub_text, font=(FONT_ZH, 9))
            if not self._simple_queue_bar.winfo_ismapped():
                self._simple_queue_bar.pack(fill="x", pady=(0, self._dp(10)))
            status_text = self._import_notice or format_item_summary(only)
            self._simple_queue_status.configure(text=status_text)
        else:
            self._simple_drop["title"].configure(text=f"已导入 {count} 首 PDF")
            self._simple_drop["badge"].configure(text="+ 添加 PDF")
            self._simple_drop["sub"].configure(
                text=format_batch_status(self._items), font=(FONT_ZH, 9)
            )
            if not self._simple_queue_bar.winfo_ismapped():
                self._simple_queue_bar.pack(fill="x", pady=(0, self._dp(10)))
            status_text = self._import_notice or f"待转换队列：{count} 首"
            self._simple_queue_status.configure(text=status_text)

    def _refresh_detail_header(self) -> None:
        count = len(self._items)
        if count == 0:
            self._detail_toolbar_wrap.pack_forget()
            if not self._detail_empty_wrap.winfo_ismapped():
                self._detail_empty_wrap.pack(fill="x")
            return

        self._detail_empty_wrap.pack_forget()
        if not self._detail_toolbar_wrap.winfo_ismapped():
            self._detail_toolbar_wrap.pack(fill="x")

        done_probe = sum(1 for it in self._items if it.probe_state == "done")
        if done_probe < count:
            self._detail_count_label.configure(
                text=f"已导入 {count} 首 PDF · 正在识别 ({done_probe}/{count})"
            )
        else:
            self._detail_count_label.configure(
                text=f"已导入 {count} 首 PDF · 已自动识别 {done_probe}/{count}"
            )

        all_expanded = all(it.item_id in self._expanded_ids for it in self._items)
        self._detail_toggle_all_btn.configure(
            text="全部收起" if all_expanded else "全部展开",
            state="disabled" if self._converting else "normal",
        )

        if self._import_notice:
            self._detail_notice_label.configure(text=self._import_notice)
            if not self._detail_notice_label.winfo_ismapped():
                self._detail_notice_label.pack(fill="x", pady=(self._dp(8), 0))
        else:
            if self._detail_notice_label.winfo_ismapped():
                self._detail_notice_label.pack_forget()

    def _refresh_detail_view(self) -> None:
        self._refresh_detail_header()
        if self._view_mode != "detail":
            return
        if self._detail_cards_dirty:
            self._rebuild_detail_cards()
        else:
            self._sync_all_cards()

    def _rebuild_detail_cards(self) -> None:
        self._detail_cards_dirty = False
        self._card_widgets.clear()
        for child in self._detail_cards_container.winfo_children():
            child.destroy()

        for idx, item in enumerate(self._items):
            self._create_detail_card(idx, item)
        self.root.after_idle(self._on_content_configure)

    def _item_badge_style(self, item: BatchItem) -> tuple[str, str, str]:
        if item.convert_state == "converting":
            return "转换中…", "#FFF4EB", PALETTE["accent"]
        if item.convert_state == "ok":
            return "已完成", PALETTE["success_bg"], PALETTE["success_fg"]
        if item.convert_state == "err":
            return "失败", PALETTE["error_bg"], PALETTE["error_fg"]
        if item.probe_state in ("pending", "probing"):
            return "识别中…", PALETTE["bg_subtle"], PALETTE["text_secondary"]
        return "已识别", "#F5EFE6", "#7A4E2D"

    def _create_detail_card(self, idx: int, item: BatchItem) -> None:
        outer = self._make_card_box(self._detail_cards_container, pady_bottom=10)
        header = tk.Frame(outer, bg=PALETTE["bg_card"], cursor="hand2", takefocus=1)
        header.pack(fill="x", padx=self._dp(16), pady=self._dp(11))
        setattr(header, "_is_card_header", True)

        top_row = tk.Frame(header, bg=PALETTE["bg_card"], cursor="hand2")
        top_row.pack(fill="x")

        is_open = item.item_id in self._expanded_ids
        arrow_label = tk.Label(
            top_row,
            text="▾" if is_open else "▸",
            font=(FONT_ZH, 10, "bold"),
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_primary"],
            cursor="hand2",
        )
        arrow_label.pack(side="left", padx=(0, self._dp(6)))

        display_name = item.title.strip() or item.source.stem
        title_label = tk.Label(
            top_row,
            text=f"{idx + 1}. {display_name}",
            font=(FONT_ZH, 10, "bold"),
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_primary"],
            anchor="w",
            cursor="hand2",
        )
        title_label.pack(side="left", fill="x", expand=True)

        badge_text, badge_bg, badge_fg = self._item_badge_style(item)
        status_badge = tk.Label(
            top_row,
            text=badge_text,
            font=(FONT_ZH, 8, "bold"),
            bg=badge_bg,
            fg=badge_fg,
            padx=self._dp(7),
            pady=self._dp(2),
            cursor="hand2",
        )
        status_badge.pack(side="right", padx=(self._dp(8), self._dp(8)))

        remove_btn = ttk.Button(
            top_row,
            text="移除",
            style="SmallSecondary.TButton",
            command=lambda iid=item.item_id: self._remove_item(iid),
            state="disabled" if self._converting else "normal",
        )
        remove_btn.pack(side="right")

        summary_label = tk.Label(
            header,
            text=self._detail_card_subtitle(item),
            font=(FONT_ZH, 9),
            bg=PALETTE["bg_card"],
            fg=PALETTE["text_secondary"],
            anchor="w",
            cursor="hand2",
        )
        summary_label.pack(fill="x", padx=(self._dp(16), 0), pady=(self._dp(3), 0))

        for w in (header, top_row, arrow_label, title_label, status_badge, summary_label):
            w.bind("<Button-1>", lambda _e, iid=item.item_id: self._toggle_card_expanded(iid))
        header.bind("<Return>", lambda _e, iid=item.item_id: self._toggle_card_expanded(iid))
        header.bind("<space>", lambda _e, iid=item.item_id: self._toggle_card_expanded(iid))

        body_wrap = tk.Frame(outer, bg=PALETTE["bg_card"])

        card = {
            "item_id": item.item_id,
            "index": idx,
            "outer": outer,
            "header": header,
            "arrow_label": arrow_label,
            "title_label": title_label,
            "status_badge": status_badge,
            "remove_btn": remove_btn,
            "summary_label": summary_label,
            "body_wrap": body_wrap,
            "body_built": False,
            "syncing": False,
        }
        self._card_widgets[item.item_id] = card

        if is_open:
            self._build_card_body(card, item)
            body_wrap.pack(fill="x", padx=self._dp(16), pady=(0, self._dp(14)))

    def _detail_card_subtitle(self, item: BatchItem) -> str:
        eff_dir = resolve_item_output_dir(item, self._global_output_dir)
        if not item.output_dir_custom and self._global_output_dir is None:
            dir_text = "同原目录"
        else:
            dir_text = shorten_path(eff_dir, max_chars=28)
        return f"{format_item_summary(item)} · 输出：{dir_text}"

    def _build_card_body(self, card: dict, item: BatchItem) -> None:
        if card["body_built"]:
            return
        card["body_built"] = True
        body_wrap = card["body_wrap"]
        tk.Frame(body_wrap, bg=PALETTE["border"], height=1).pack(
            fill="x", pady=(0, self._dp(12))
        )

        grid = tk.Frame(body_wrap, bg=PALETTE["bg_card"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)

        title_var = tk.StringVar(value=item.title)
        artist_var = tk.StringVar(value=item.artist)
        tracks_var = tk.StringVar(value=str(item.tracks))
        tempo_var = tk.StringVar(value=str(item.tempo))
        ts_text, _ = format_time_signature_display(item.time_signature)
        time_sig_var = tk.StringVar(value=ts_text)
        tuning_preset_var = tk.StringVar(value=item.tuning_preset)
        custom_tuning_vars = [tk.StringVar(value=str(p)) for p in item.tuning]
        pickup_var = tk.BooleanVar(value=item.pickup)
        eff_dir = resolve_item_output_dir(item, self._global_output_dir)
        dir_var = tk.StringVar(value=str(eff_dir))
        filename_var = tk.StringVar(value=item.output_filename)

        # 行 0：标题 + 艺人
        ttk.Label(grid, text="标题", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row0 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row0.grid(row=0, column=1, sticky="ew", pady=(0, self._dp(8)))
        row0.columnconfigure(0, weight=3)
        row0.columnconfigure(2, weight=2)

        title_entry = ttk.Entry(
            row0, textvariable=title_var, style="App.TEntry", font=(FONT_ZH, 10)
        )
        title_entry.grid(row=0, column=0, sticky="ew")
        ttk.Label(row0, text="艺人", style="FieldLabel.TLabel").grid(
            row=0, column=1, sticky="w", padx=(self._dp(12), self._dp(6))
        )
        artist_entry = ttk.Entry(
            row0, textvariable=artist_var, style="App.TEntry", font=(FONT_ZH, 10)
        )
        artist_entry.grid(row=0, column=2, sticky="ew")

        # 行 1：轨数 + BPM + 只读拍号
        ttk.Label(grid, text="轨数", style="FieldLabel.TLabel").grid(
            row=1, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row1 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row1.grid(row=1, column=1, sticky="ew", pady=(0, self._dp(8)))

        tracks_spin = ttk.Spinbox(
            row1,
            from_=1,
            to=16,
            width=4,
            textvariable=tracks_var,
            style="App.TSpinbox",
            font=(FONT_MONO, 10),
        )
        tracks_spin.pack(side="left")
        ttk.Label(row1, text="轨", style="Muted.TLabel").pack(
            side="left", padx=(self._dp(4), 0)
        )

        ttk.Label(row1, text="速度 (BPM)", style="FieldLabel.TLabel").pack(
            side="left", padx=(self._dp(14), self._dp(6))
        )
        tempo_spin = ttk.Spinbox(
            row1,
            from_=20,
            to=400,
            width=6,
            textvariable=tempo_var,
            style="App.TSpinbox",
            font=(FONT_MONO, 10),
        )
        tempo_spin.pack(side="left")

        ttk.Label(row1, text="拍号", style="FieldLabel.TLabel").pack(
            side="left", padx=(self._dp(16), self._dp(6))
        )
        time_sig_badge = tk.Label(
            row1,
            textvariable=time_sig_var,
            font=(FONT_ZH, 9),
            bg=PALETTE["bg_subtle"],
            fg=PALETTE["text_primary"],
            highlightbackground=PALETTE["border_strong"],
            highlightthickness=1,
            padx=self._dp(8),
            pady=self._dp(2),
        )
        time_sig_badge.pack(side="left")
        ttk.Label(row1, text="自动识别", style="Muted.TLabel").pack(
            side="left", padx=(self._dp(6), 0)
        )

        # 行 2：调弦 + 弱起
        ttk.Label(grid, text="调弦", style="FieldLabel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row2 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row2.grid(row=2, column=1, sticky="ew", pady=(0, self._dp(8)))

        preset_values = [*TUNING_PRESETS.keys(), CUSTOM_TUNING_LABEL]
        tuning_combo = ttk.Combobox(
            row2,
            textvariable=tuning_preset_var,
            values=preset_values,
            state="readonly",
            width=13,
            style="App.TCombobox",
            font=(FONT_ZH, 10),
        )
        tuning_combo.pack(side="left")
        tuning_preview = ttk.Label(row2, text="", style="MonoMuted.TLabel")
        tuning_preview.pack(side="left", padx=(self._dp(10), 0))

        pickup_check = ttk.Checkbutton(
            row2,
            text="弱起八分音符",
            variable=pickup_var,
            style="App.TCheckbutton",
        )
        pickup_check.pack(side="right")

        # 行 3：自定义 6 弦输入（按需显示）
        custom_tuning_frame = tk.Frame(grid, bg=PALETTE["bg_card"])
        custom_tuning_entries: list[ttk.Entry] = []
        for s_idx, s_name in enumerate(("6弦", "5弦", "4弦", "3弦", "2弦", "1弦")):
            cell = tk.Frame(custom_tuning_frame, bg=PALETTE["bg_card"])
            cell.pack(side="left", padx=(0, self._dp(8)))
            tk.Label(
                cell,
                text=s_name,
                font=(FONT_ZH, 8),
                bg=PALETTE["bg_card"],
                fg=PALETTE["text_secondary"],
            ).pack(anchor="w")
            ent = ttk.Entry(
                cell,
                textvariable=custom_tuning_vars[s_idx],
                width=4,
                style="App.TEntry",
                font=(FONT_MONO, 10),
                justify="center",
            )
            ent.pack()
            custom_tuning_entries.append(ent)

        # 行 4：输出目录（支持逐首独立调整或跟随全局）
        ttk.Label(grid, text="输出目录", style="FieldLabel.TLabel").grid(
            row=4, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row4 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row4.grid(row=4, column=1, sticky="ew", pady=(0, self._dp(8)))
        row4.columnconfigure(0, weight=1)

        dir_entry = ttk.Entry(
            row4,
            textvariable=dir_var,
            style="App.TEntry",
            font=(FONT_MONO, 9),
            state="readonly",
        )
        dir_entry.grid(row=0, column=0, sticky="ew")
        _HoverTooltip(dir_entry, lambda v=dir_var: v.get())

        dir_change_btn = ttk.Button(
            row4,
            text="更改…",
            style="SmallSecondary.TButton",
            command=lambda iid=item.item_id: self._choose_item_output_dir(iid),
        )
        dir_change_btn.grid(row=0, column=1, padx=(self._dp(6), 0))

        dir_reset_btn = ttk.Button(
            row4,
            text="跟随全局",
            style="SmallSecondary.TButton",
            command=lambda iid=item.item_id: self._reset_item_output_dir(iid),
        )
        dir_reset_btn.grid(row=0, column=2, padx=(self._dp(6), 0))

        # 行 5：输出文件名 + 恢复自动识别
        ttk.Label(grid, text="输出文件", style="FieldLabel.TLabel").grid(
            row=5, column=0, sticky="w", padx=(0, self._dp(10))
        )
        row5 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row5.grid(row=5, column=1, sticky="ew")
        row5.columnconfigure(0, weight=1)

        filename_entry = ttk.Entry(
            row5,
            textvariable=filename_var,
            style="App.TEntry",
            font=(FONT_MONO, 9),
        )
        filename_entry.grid(row=0, column=0, sticky="ew")

        reset_probe_btn = ttk.Button(
            row5,
            text="恢复自动识别",
            style="SmallSecondary.TButton",
            command=lambda iid=item.item_id: self._reset_item_to_probed(iid),
        )
        reset_probe_btn.grid(row=0, column=1, padx=(self._dp(8), 0))

        card.update(
            {
                "title_var": title_var,
                "artist_var": artist_var,
                "tracks_var": tracks_var,
                "tempo_var": tempo_var,
                "time_sig_var": time_sig_var,
                "tuning_preset_var": tuning_preset_var,
                "custom_tuning_vars": custom_tuning_vars,
                "pickup_var": pickup_var,
                "dir_var": dir_var,
                "filename_var": filename_var,
                "title_entry": title_entry,
                "artist_entry": artist_entry,
                "tracks_spin": tracks_spin,
                "tempo_spin": tempo_spin,
                "tuning_combo": tuning_combo,
                "tuning_preview": tuning_preview,
                "pickup_check": pickup_check,
                "custom_tuning_frame": custom_tuning_frame,
                "custom_tuning_entries": custom_tuning_entries,
                "dir_entry": dir_entry,
                "dir_change_btn": dir_change_btn,
                "dir_reset_btn": dir_reset_btn,
                "filename_entry": filename_entry,
                "reset_probe_btn": reset_probe_btn,
            }
        )

        # 绑定用户编辑监听
        iid = item.item_id
        title_var.trace_add("write", lambda *_: self._on_card_field_edited(iid, "title"))
        artist_var.trace_add("write", lambda *_: self._on_card_field_edited(iid, "artist"))
        tracks_var.trace_add("write", lambda *_: self._on_card_field_edited(iid, "tracks"))
        tempo_var.trace_add("write", lambda *_: self._on_card_field_edited(iid, "tempo"))
        pickup_var.trace_add("write", lambda *_: self._on_card_field_edited(iid, "pickup"))
        filename_var.trace_add(
            "write", lambda *_: self._on_card_field_edited(iid, "output_filename")
        )
        tuning_combo.bind(
            "<<ComboboxSelected>>",
            lambda _e: self._on_card_tuning_preset_changed(iid),
        )
        for v in custom_tuning_vars:
            v.trace_add("write", lambda *_: self._on_card_field_edited(iid, "tuning"))

        self._sync_card_from_item(iid)

    def _on_card_field_edited(self, item_id: int, field_name: str) -> None:
        card = self._card_widgets.get(item_id)
        item = self._find_item(item_id)
        if card is None or item is None or card["syncing"]:
            return
        item.user_edited_fields.add(field_name)
        if field_name == "title":
            item.title = card["title_var"].get()
            name = item.title.strip() or item.source.stem
            card["title_label"].configure(text=f"{card['index'] + 1}. {name}")
        elif field_name == "artist":
            item.artist = card["artist_var"].get()
        elif field_name == "tracks":
            raw = card["tracks_var"].get().strip()
            if re.fullmatch(r"\d+", raw) and int(raw) >= 1:
                item.tracks = int(raw)
        elif field_name == "tempo":
            raw = card["tempo_var"].get().strip()
            if re.fullmatch(r"\d+", raw) and int(raw) > 0:
                item.tempo = int(raw)
        elif field_name == "pickup":
            item.pickup = bool(card["pickup_var"].get())
        elif field_name == "output_filename":
            item.output_filename = card["filename_var"].get()
        elif field_name == "tuning":
            try:
                pitches = parse_tuning(
                    " ".join(v.get().strip() for v in card["custom_tuning_vars"])
                )
                item.tuning = tuple(pitches)  # type: ignore[assignment]
                item.tuning_preset = CUSTOM_TUNING_LABEL
            except ValueError:
                pass
        card["summary_label"].configure(text=self._detail_card_subtitle(item))

    def _on_card_tuning_preset_changed(self, item_id: int) -> None:
        card = self._card_widgets.get(item_id)
        item = self._find_item(item_id)
        if card is None or item is None or card["syncing"]:
            return
        preset = card["tuning_preset_var"].get()
        item.user_edited_fields.add("tuning")
        item.tuning_preset = preset
        if preset in TUNING_PRESETS:
            pitches = TUNING_PRESETS[preset]
            item.tuning = pitches
            card["syncing"] = True
            try:
                for var, p in zip(card["custom_tuning_vars"], pitches):
                    var.set(str(p))
            finally:
                card["syncing"] = False
        self._update_card_tuning_preview(card)
        card["summary_label"].configure(text=self._detail_card_subtitle(item))
        self.root.after_idle(self._on_content_configure)

    def _update_card_tuning_preview(self, card: dict) -> None:
        preset = card["tuning_preset_var"].get()
        if preset == CUSTOM_TUNING_LABEL:
            card["tuning_preview"].configure(
                text="从 6 弦到 1 弦填写 MIDI 音高", style="Muted.TLabel"
            )
            card["custom_tuning_frame"].grid(
                row=3, column=1, sticky="w", pady=(0, self._dp(8))
            )
        else:
            pitches = TUNING_PRESETS.get(preset, TUNING_PRESETS[DEFAULT_TUNING_NAME])
            card["tuning_preview"].configure(
                text=" ".join(str(p) for p in pitches), style="MonoMuted.TLabel"
            )
            card["custom_tuning_frame"].grid_forget()

    def _sync_card_from_item(self, item_id: int) -> None:
        card = self._card_widgets.get(item_id)
        item = self._find_item(item_id)
        if card is None or item is None:
            return
        is_open = item_id in self._expanded_ids
        card["arrow_label"].configure(text="▾" if is_open else "▸")
        name = item.title.strip() or item.source.stem
        card["title_label"].configure(text=f"{card['index'] + 1}. {name}")
        badge_text, badge_bg, badge_fg = self._item_badge_style(item)
        card["status_badge"].configure(text=badge_text, bg=badge_bg, fg=badge_fg)
        card["summary_label"].configure(text=self._detail_card_subtitle(item))
        card["remove_btn"].configure(state="disabled" if self._converting else "normal")

        if not card["body_built"]:
            return
        card["syncing"] = True
        try:
            card["title_var"].set(item.title)
            card["artist_var"].set(item.artist)
            card["tracks_var"].set(str(item.tracks))
            card["tempo_var"].set(str(item.tempo))
            ts_text, _ = format_time_signature_display(item.time_signature)
            card["time_sig_var"].set(ts_text)
            card["tuning_preset_var"].set(item.tuning_preset)
            for var, p in zip(card["custom_tuning_vars"], item.tuning):
                var.set(str(p))
            card["pickup_var"].set(item.pickup)
            card["dir_var"].set(
                str(resolve_item_output_dir(item, self._global_output_dir))
            )
            card["filename_var"].set(item.output_filename)
            self._update_card_tuning_preview(card)
        finally:
            card["syncing"] = False

        w_state = "disabled" if self._converting else "normal"
        for key in (
            "title_entry",
            "artist_entry",
            "tracks_spin",
            "tempo_spin",
            "pickup_check",
            "dir_change_btn",
            "filename_entry",
            "reset_probe_btn",
        ):
            card[key].configure(state=w_state)
        card["tuning_combo"].configure(
            state="disabled" if self._converting else "readonly"
        )
        for ent in card["custom_tuning_entries"]:
            ent.configure(state=w_state)
        card["dir_reset_btn"].configure(
            state="normal" if (not self._converting and item.output_dir_custom) else "disabled"
        )

    def _sync_all_cards(self) -> None:
        for item in self._items:
            if item.item_id in self._card_widgets:
                self._sync_card_from_item(item.item_id)

    def _toggle_card_expanded(self, item_id: int) -> None:
        card = self._card_widgets.get(item_id)
        item = self._find_item(item_id)
        if card is None or item is None:
            return
        if item_id in self._expanded_ids:
            self._expanded_ids.discard(item_id)
            card["body_wrap"].pack_forget()
        else:
            self._expanded_ids.add(item_id)
            self._build_card_body(card, item)
            card["body_wrap"].pack(
                fill="x", padx=self._dp(16), pady=(0, self._dp(14))
            )
        self._sync_card_from_item(item_id)
        self._refresh_detail_header()
        self.root.after_idle(self._on_content_configure)

    def _toggle_all_expanded(self) -> None:
        if not self._items:
            return
        all_expanded = all(it.item_id in self._expanded_ids for it in self._items)
        if all_expanded:
            self._expanded_ids.clear()
        else:
            self._expanded_ids.update(it.item_id for it in self._items)
        for item in self._items:
            card = self._card_widgets.get(item.item_id)
            if card is None:
                continue
            if item.item_id in self._expanded_ids:
                self._build_card_body(card, item)
                if not card["body_wrap"].winfo_ismapped():
                    card["body_wrap"].pack(
                        fill="x", padx=self._dp(16), pady=(0, self._dp(14))
                    )
            else:
                card["body_wrap"].pack_forget()
            self._sync_card_from_item(item.item_id)
        self._refresh_detail_header()
        self.root.after_idle(self._on_content_configure)

    def _choose_item_output_dir(self, item_id: int) -> None:
        if self._converting:
            return
        item = self._find_item(item_id)
        if item is None:
            return
        cur_dir = resolve_item_output_dir(item, self._global_output_dir)
        selected = filedialog.askdirectory(
            parent=self.root,
            title=f"选择输出文件夹 — {item.source.name}",
            initialdir=str(cur_dir) if cur_dir.exists() else None,
        )
        if not selected:
            return
        item.output_dir = Path(selected)
        item.output_dir_custom = True
        self._sync_card_from_item(item_id)

    def _reset_item_output_dir(self, item_id: int) -> None:
        if self._converting:
            return
        item = self._find_item(item_id)
        if item is None:
            return
        item.output_dir_custom = False
        item.output_dir = (
            self._global_output_dir
            if self._global_output_dir is not None
            else item.source.parent
        )
        self._sync_card_from_item(item_id)

    def _reset_item_to_probed(self, item_id: int) -> None:
        if self._converting:
            return
        item = self._find_item(item_id)
        if item is None:
            return
        apply_probe_to_item(item, item.probed_info, force=True)
        self._sync_card_from_item(item_id)
        self._refresh_simple_view()

    def _refresh_convert_state(self) -> None:
        count = len(self._items)
        if self._converting:
            if self._batch_total <= 1:
                text = "正在转换…"
            else:
                cur_idx = min(self._batch_done + 1, self._batch_total)
                short_name = shorten_path(self._batch_current_name, max_chars=26)
                text = f"正在转换 ({cur_idx}/{self._batch_total})：{short_name}…"
            self._convert_btn.configure(text=text, state="disabled")
        elif count == 0:
            self._convert_btn.configure(text="转换为 .gp", state="disabled")
        elif count == 1:
            self._convert_btn.configure(text="转换为 .gp", state="normal")
        else:
            self._convert_btn.configure(
                text=f"批量转换 {count} 首为 .gp", state="normal"
            )

    def _set_busy(self, busy: bool) -> None:
        self._converting = busy
        self._refresh_convert_state()
        btn_state = "disabled" if busy else "normal"
        for btn in self._global_change_btns + self._add_pdf_btns + self._clear_btns:
            btn.configure(state=btn_state)
        self._refresh_global_dir_ui()
        self._refresh_detail_header()
        self._sync_all_cards()
        if busy:
            self._start_progress()
        else:
            self._stop_progress()

    def _start_progress(self) -> None:
        self._stop_progress()
        self._progress_pos = 0.0
        self._progress_dir = 1
        self._progress_canvas.pack(fill="x", pady=(self._dp(8), 0))
        self._animate_progress()

    def _stop_progress(self) -> None:
        _cancel_after(self.root, self._progress_after_id)
        self._progress_after_id = None
        self._progress_canvas.pack_forget()

    def _animate_progress(self) -> None:
        if not self._converting:
            return
        width = self._progress_canvas.winfo_width()
        height = self._progress_canvas.winfo_height()
        if width > 1 and height > 0:
            if self._batch_total > 1:
                ratio = max(0.06, min(1.0, self._batch_done / self._batch_total))
                self._progress_canvas.coords(
                    self._progress_bar_item, 0, 0, width * ratio, height
                )
            else:
                bar_w = width * 0.30
                max_x = max(1.0, width - bar_w)
                self._progress_pos += self._progress_dir * 0.025
                if self._progress_pos >= 1.0:
                    self._progress_pos = 1.0
                    self._progress_dir = -1
                elif self._progress_pos <= 0.0:
                    self._progress_pos = 0.0
                    self._progress_dir = 1
                x0 = self._progress_pos * max_x
                self._progress_canvas.coords(
                    self._progress_bar_item, x0, 0, x0 + bar_w, height
                )
        self._progress_after_id = self.root.after(
            40 if self._batch_total > 1 else 16, self._animate_progress
        )

    def _validate_ui_inputs(self, target_items: Sequence[BatchItem]) -> None:
        """在启动批量转换前校验并同步已展开详细卡片上的当前文本输入。"""
        for idx, item in enumerate(target_items, start=1):
            card = self._card_widgets.get(item.item_id)
            if card is None or not card.get("body_built"):
                continue
            label = f"第 {idx} 首《{item.source.name}》"

            tracks_raw = card["tracks_var"].get().strip()
            if not re.fullmatch(r"\d+", tracks_raw) or int(tracks_raw) < 1:
                raise ValueError(f"{label}：轨数必须为正整数（至少 1 轨）。")
            item.tracks = int(tracks_raw)

            tempo_raw = card["tempo_var"].get().strip()
            if not re.fullmatch(r"\d+", tempo_raw) or int(tempo_raw) <= 0:
                raise ValueError(f"{label}：速度（BPM）必须为正整数。")
            item.tempo = int(tempo_raw)

            preset = card["tuning_preset_var"].get()
            item.tuning_preset = preset
            if preset == CUSTOM_TUNING_LABEL:
                try:
                    pitches = parse_tuning(
                        " ".join(v.get().strip() for v in card["custom_tuning_vars"])
                    )
                except ValueError as exc:
                    raise ValueError(f"{label}：{exc}") from exc
                item.tuning = tuple(pitches)  # type: ignore[assignment]
            else:
                item.tuning = TUNING_PRESETS[preset]

            item.pickup = bool(card["pickup_var"].get())
            item.title = card["title_var"].get()
            item.artist = card["artist_var"].get()
            item.output_filename = card["filename_var"].get()

    def _start_convert(self, only_failed: bool = False) -> None:
        if self._converting or self._destroyed or not self._items:
            return
        if self._drain_probe_queue():
            self._refresh_simple_view()
            self._refresh_detail_header()
            self._sync_all_cards()

        if only_failed:
            target_items = [
                it
                for it in self._items
                if it.item_id in self._last_batch_item_ids and it.convert_state == "err"
            ]
            if not target_items:
                return
        else:
            target_items = list(self._items)

        self._clear_result()
        try:
            self._validate_ui_inputs(target_items)
            task_specs: list[dict] = []
            for idx, item in enumerate(target_items, start=1):
                try:
                    (
                        source,
                        out_dir,
                        filename,
                        tracks,
                        pickup,
                        tuning,
                        tempo,
                        title,
                        artist,
                    ) = validate_item_for_convert(item, self._global_output_dir)
                except Exception as exc:
                    if len(target_items) == 1:
                        raise
                    summary, _ = friendly_error(exc)
                    raise ValueError(
                        f"第 {idx} 首《{item.source.name}》参数无效：{summary}"
                    ) from exc

                task_specs.append(
                    {
                        "item_id": item.item_id,
                        "source": source,
                        "out_dir": out_dir,
                        "filename": filename,
                        "tracks": tracks,
                        "pickup": pickup,
                        "tuning": tuning,
                        "tempo": tempo,
                        "title": title,
                        "artist": artist,
                        "needs_probe": item.probe_state != "done",
                        "edited": set(item.user_edited_fields),
                        "raw_title": item.title,
                        "raw_artist": item.artist,
                    }
                )
        except Exception as exc:
            self._show_single_error(exc)
            return

        for item in target_items:
            item.convert_state = "idle"
            item.result_path = None
            item.error_summary = ""
            item.error_detail = ""

        self._batch_id += 1
        batch_id = self._batch_id
        self._batch_total = len(task_specs)
        self._batch_done = 0
        self._batch_current_name = task_specs[0]["source"].name
        self._last_batch_item_ids = [spec["item_id"] for spec in task_specs]

        self._set_busy(True)
        worker = threading.Thread(
            target=self._convert_batch_worker,
            args=(batch_id, task_specs),
            daemon=True,
        )
        worker.start()
        self._convert_poll_after_id = self.root.after(60, self._poll_convert_queue)

    def _convert_batch_worker(self, batch_id: int, task_specs: list[dict]) -> None:
        reserved: set[str] = set()
        total = len(task_specs)
        for idx, spec in enumerate(task_specs, start=1):
            if self._destroyed:
                return
            item_id = spec["item_id"]
            source: Path = spec["source"]
            self._convert_queue.put(
                ("item_start", batch_id, item_id, (idx, total, source.name))
            )

            track_count = spec["tracks"]
            pickup = spec["pickup"]
            tuning = spec["tuning"]
            tempo = spec["tempo"]
            title = spec["title"]
            artist = spec["artist"]

            try:
                if spec["needs_probe"]:
                    try:
                        info = probe_pdf(source)
                    except Exception:
                        info = None
                    self._convert_queue.put(("item_probed", batch_id, item_id, info))
                    edited: set[str] = spec["edited"]
                    if "tracks" not in edited:
                        track_count = (
                            info.tracks
                            if (info and info.tracks is not None and info.tracks >= 1)
                            else 2
                        )
                    if "tempo" not in edited:
                        tempo = (
                            info.tempo
                            if (info and info.tempo is not None)
                            else 120
                        )
                    if "tuning" not in edited:
                        tuning = (
                            list(info.tuning)
                            if (info and info.tuning is not None)
                            else list(TUNING_PRESETS[DEFAULT_TUNING_NAME])
                        )
                    if "title" not in edited:
                        probed_title = (
                            info.title.strip() if (info and info.title) else ""
                        )
                        title = probed_title or source.stem
                    if "artist" not in edited:
                        artist = info.artist.strip() if (info and info.artist) else ""

                out_dir: Path = spec["out_dir"]
                out_dir.mkdir(parents=True, exist_ok=True)
                destination = plan_batch_output_path(
                    out_dir, spec["filename"], reserved
                )
                measures, notes = convert(
                    source,
                    destination,
                    track_count,
                    pickup,
                    tuning,
                    tempo,
                    title,
                    artist,
                )
                self._convert_queue.put(
                    (
                        "item_ok",
                        batch_id,
                        item_id,
                        (destination, track_count, measures, notes),
                    )
                )
            except Exception as exc:
                self._convert_queue.put(("item_err", batch_id, item_id, exc))

        self._convert_queue.put(("batch_done", batch_id, 0, None))

    def _poll_convert_queue(self) -> None:
        self._convert_poll_after_id = None
        if self._destroyed:
            return

        finished = False
        while True:
            try:
                kind, batch_id, item_id, payload = self._convert_queue.get_nowait()
            except queue.Empty:
                break
            if batch_id != self._batch_id:
                continue

            item = self._find_item(item_id) if item_id else None
            if kind == "item_start":
                _idx, _total, name = payload
                self._batch_current_name = name
                if item is not None:
                    item.convert_state = "converting"
                    self._sync_card_from_item(item_id)
                self._refresh_convert_state()
            elif kind == "item_probed":
                if item is not None:
                    apply_probe_to_item(item, payload)
                    self._sync_card_from_item(item_id)
            elif kind == "item_ok":
                destination, track_count, measures, notes = payload
                self._batch_done += 1
                if item is not None:
                    item.convert_state = "ok"
                    item.result_path = destination
                    item.result_tracks = track_count
                    item.result_measures = measures
                    item.result_notes = notes
                    self._sync_card_from_item(item_id)
            elif kind == "item_err":
                self._batch_done += 1
                summary, raw_detail = friendly_error(payload)
                if item is not None:
                    item.convert_state = "err"
                    item.error_summary = summary
                    item.error_detail = raw_detail
                    self._sync_card_from_item(item_id)
            elif kind == "batch_done":
                finished = True

        if finished:
            self._set_busy(False)
            self._refresh_simple_view()
            self._show_result()
        elif self._converting and not self._destroyed:
            self._convert_poll_after_id = self.root.after(60, self._poll_convert_queue)

    def _clear_result(self) -> None:
        self._raw_error_open = False
        for child in self._result_slot.winfo_children():
            child.destroy()
        self.root.after_idle(self._on_content_configure)

    def _show_result(self) -> None:
        batch_items = [
            it
            for iid in self._last_batch_item_ids
            if (it := self._find_item(iid)) is not None
        ]
        if not batch_items:
            return
        if len(batch_items) == 1:
            only = batch_items[0]
            if only.convert_state == "ok" and only.result_path is not None:
                self._show_single_success(
                    only.result_path,
                    only.result_tracks,
                    only.result_measures,
                    only.result_notes,
                )
            else:
                self._show_single_error_text(
                    only.error_summary or "转换失败", only.error_detail
                )
            return
        self._show_batch_summary(batch_items)

    def _show_single_success(
        self, destination: Path, track_count: int, measures: int, notes: int
    ) -> None:
        self._clear_result()
        card = self._make_card_box(
            self._result_slot,
            bg=PALETTE["success_bg"],
            border=PALETTE["success_border"],
            pady_bottom=0,
        )
        inner = tk.Frame(card, bg=PALETTE["success_bg"])
        inner.pack(fill="x", padx=self._dp(18), pady=self._dp(14))

        header = tk.Frame(inner, bg=PALETTE["success_bg"])
        header.pack(fill="x")
        tk.Label(
            header,
            text="转换成功",
            font=(FONT_ZH, 10, "bold"),
            bg=PALETTE["success_bg"],
            fg=PALETTE["success_fg"],
        ).pack(side="left")
        tk.Label(
            header,
            text=f"{track_count} 轨 · {measures} 小节 · {notes} 音符",
            font=(FONT_ZH, 10),
            bg=PALETTE["success_bg"],
            fg=PALETTE["text_primary"],
        ).pack(side="right")

        path_label = tk.Label(
            inner,
            text=shorten_path(destination, max_chars=60),
            font=(FONT_MONO, 9),
            bg=PALETTE["success_bg"],
            fg=PALETTE["text_secondary"],
            anchor="w",
        )
        path_label.pack(fill="x", pady=(self._dp(6), self._dp(10)))
        _HoverTooltip(path_label, lambda p=destination: str(p))

        actions = tk.Frame(inner, bg=PALETTE["success_bg"])
        actions.pack(fill="x")
        ttk.Button(
            actions,
            text="打开文件",
            style="SuccessAction.TButton",
            command=lambda p=destination: self._safe_open(p, reveal=False),
        ).pack(side="left")
        ttk.Button(
            actions,
            text="打开所在文件夹",
            style="Secondary.TButton",
            command=lambda p=destination: self._safe_open(p, reveal=True),
        ).pack(side="left", padx=(self._dp(8), 0))
        self.root.after_idle(self._scroll_to_result)

    def _show_single_error(self, exc: Exception) -> None:
        summary, raw_detail = friendly_error(exc)
        self._show_single_error_text(summary, raw_detail)

    def _show_single_error_text(self, summary: str, raw_detail: str) -> None:
        self._clear_result()
        card = self._make_card_box(
            self._result_slot,
            bg=PALETTE["error_bg"],
            border=PALETTE["error_border"],
            pady_bottom=0,
        )
        inner = tk.Frame(card, bg=PALETTE["error_bg"])
        inner.pack(fill="x", padx=self._dp(18), pady=self._dp(14))

        tk.Label(
            inner,
            text="转换失败",
            font=(FONT_ZH, 10, "bold"),
            bg=PALETTE["error_bg"],
            fg=PALETTE["error_fg"],
            anchor="w",
        ).pack(fill="x")

        msg_label = tk.Label(
            inner,
            text=summary,
            font=(FONT_ZH, 10),
            bg=PALETTE["error_bg"],
            fg=PALETTE["text_primary"],
            justify="left",
            anchor="w",
            wraplength=self._dp(600),
        )
        msg_label.pack(fill="x", pady=(self._dp(4), self._dp(8)))

        if raw_detail:
            detail_toggle = tk.Label(
                inner,
                text="▸ 查看原始错误信息",
                font=(FONT_ZH, 9),
                bg=PALETTE["error_bg"],
                fg=PALETTE["error_fg"],
                cursor="hand2",
                anchor="w",
            )
            detail_toggle.pack(anchor="w")

            detail_box = tk.Text(
                inner,
                height=3,
                font=(FONT_MONO, 9),
                bg=PALETTE["bg_card"],
                fg=PALETTE["text_primary"],
                relief="flat",
                highlightbackground=PALETTE["error_border"],
                highlightthickness=1,
                wrap="word",
                padx=self._dp(8),
                pady=self._dp(6),
            )
            detail_box.insert("1.0", raw_detail)
            detail_box.configure(state="disabled")

            def toggle_raw(_event=None) -> None:
                self._raw_error_open = not self._raw_error_open
                if self._raw_error_open:
                    detail_toggle.configure(text="▾ 隐藏原始错误信息")
                    detail_box.pack(fill="x", pady=(self._dp(6), 0))
                else:
                    detail_toggle.configure(text="▸ 查看原始错误信息")
                    detail_box.pack_forget()
                self.root.after_idle(self._scroll_to_result)

            detail_toggle.bind("<Button-1>", toggle_raw)
        self.root.after_idle(self._scroll_to_result)

    def _show_batch_summary(self, batch_items: Sequence[BatchItem]) -> None:
        self._clear_result()
        ok_items = [it for it in batch_items if it.convert_state == "ok"]
        err_items = [it for it in batch_items if it.convert_state != "ok"]
        all_ok = len(err_items) == 0

        bg = PALETTE["success_bg"] if all_ok else PALETTE["error_bg"]
        border = PALETTE["success_border"] if all_ok else PALETTE["error_border"]
        fg = PALETTE["success_fg"] if all_ok else PALETTE["error_fg"]

        card = self._make_card_box(self._result_slot, bg=bg, border=border, pady_bottom=0)
        inner = tk.Frame(card, bg=bg)
        inner.pack(fill="x", padx=self._dp(18), pady=self._dp(14))

        header = tk.Frame(inner, bg=bg)
        header.pack(fill="x")
        if all_ok:
            title_text = f"批量转换完成（{len(ok_items)}/{len(batch_items)} 首成功）"
        else:
            title_text = f"批量转换结束：成功 {len(ok_items)} 首，失败 {len(err_items)} 首"
        tk.Label(
            header,
            text=title_text,
            font=(FONT_ZH, 10, "bold"),
            bg=bg,
            fg=fg,
        ).pack(side="left")

        total_bars = sum(it.result_measures for it in ok_items)
        total_notes = sum(it.result_notes for it in ok_items)
        if ok_items:
            tk.Label(
                header,
                text=f"共 {total_bars} 小节 · {total_notes} 音符",
                font=(FONT_ZH, 9),
                bg=bg,
                fg=PALETTE["text_primary"],
            ).pack(side="right")

        actions = tk.Frame(inner, bg=bg)
        actions.pack(fill="x", pady=(self._dp(8), self._dp(10)))
        if err_items:
            ttk.Button(
                actions,
                text="重试失败项",
                style="Secondary.TButton",
                command=lambda: self._start_convert(only_failed=True),
            ).pack(side="left", padx=(0, self._dp(8)))
        if ok_items and ok_items[0].result_path is not None:
            first_out = ok_items[0].result_path
            ttk.Button(
                actions,
                text="打开输出文件夹",
                style="SuccessAction.TButton" if all_ok else "Secondary.TButton",
                command=lambda p=first_out: self._safe_open_dir(p.parent),
            ).pack(side="left")

        # 逐首结果明细列表
        list_box = tk.Frame(
            inner,
            bg=PALETTE["bg_card"],
            highlightbackground=border,
            highlightthickness=1,
        )
        list_box.pack(fill="x")

        for row_idx, item in enumerate(batch_items):
            if row_idx > 0:
                tk.Frame(list_box, bg=PALETTE["border"], height=1).pack(fill="x")
            row = tk.Frame(list_box, bg=PALETTE["bg_card"])
            row.pack(fill="x", padx=self._dp(10), pady=self._dp(7))

            if item.convert_state == "ok" and item.result_path is not None:
                dest = item.result_path
                tk.Label(
                    row,
                    text="✓",
                    font=(FONT_ZH, 9, "bold"),
                    bg=PALETTE["bg_card"],
                    fg=PALETTE["success_fg"],
                ).pack(side="left", padx=(0, self._dp(6)))

                name_lbl = tk.Label(
                    row,
                    text=dest.name,
                    font=(FONT_ZH, 9, "bold"),
                    bg=PALETTE["bg_card"],
                    fg=PALETTE["text_primary"],
                    anchor="w",
                )
                name_lbl.pack(side="left")
                _HoverTooltip(name_lbl, lambda p=dest: str(p))

                ttk.Button(
                    row,
                    text="定位",
                    style="SmallSecondary.TButton",
                    command=lambda p=dest: self._safe_open(p, reveal=True),
                ).pack(side="right", padx=(self._dp(6), 0))
                ttk.Button(
                    row,
                    text="打开",
                    style="SmallSuccess.TButton",
                    command=lambda p=dest: self._safe_open(p, reveal=False),
                ).pack(side="right", padx=(self._dp(8), 0))

                tk.Label(
                    row,
                    text=f"{item.result_tracks} 轨 · {item.result_measures} 小节 · {item.result_notes} 音符",
                    font=(FONT_ZH, 9),
                    bg=PALETTE["bg_card"],
                    fg=PALETTE["text_secondary"],
                ).pack(side="right")
            else:
                top = tk.Frame(row, bg=PALETTE["bg_card"])
                top.pack(fill="x")
                tk.Label(
                    top,
                    text="✕",
                    font=(FONT_ZH, 9, "bold"),
                    bg=PALETTE["bg_card"],
                    fg=PALETTE["error_fg"],
                ).pack(side="left", padx=(0, self._dp(6)))
                tk.Label(
                    top,
                    text=item.source.name,
                    font=(FONT_ZH, 9, "bold"),
                    bg=PALETTE["bg_card"],
                    fg=PALETTE["text_primary"],
                    anchor="w",
                ).pack(side="left")

                err_msg = tk.Label(
                    row,
                    text=item.error_summary or "转换失败",
                    font=(FONT_ZH, 9),
                    bg=PALETTE["bg_card"],
                    fg=PALETTE["error_fg"],
                    anchor="w",
                    justify="left",
                    wraplength=self._dp(560),
                )
                err_msg.pack(fill="x", padx=(self._dp(18), 0), pady=(self._dp(2), 0))
                if item.error_detail:
                    raw_lbl = tk.Label(
                        row,
                        text=shorten_path(item.error_detail, max_chars=90),
                        font=(FONT_MONO, 8),
                        bg=PALETTE["bg_card"],
                        fg=PALETTE["text_secondary"],
                        anchor="w",
                    )
                    raw_lbl.pack(fill="x", padx=(self._dp(18), 0))
                    _HoverTooltip(raw_lbl, lambda d=item.error_detail: d)

        self.root.after_idle(self._scroll_to_result)

    def _safe_open(self, path: Path, reveal: bool) -> None:
        try:
            if reveal:
                _reveal_in_folder(path)
            else:
                _open_with_default_app(path)
        except Exception as exc:
            self._show_single_error(exc)

    def _safe_open_dir(self, folder: Path) -> None:
        try:
            _open_with_default_app(folder)
        except Exception as exc:
            self._show_single_error(exc)


def main() -> int:
    """GUI 启动入口。"""
    _enable_windows_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
