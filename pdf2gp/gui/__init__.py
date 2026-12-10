"""pdf-to-guitar-pro 图形界面子包对外导出入口（纯模型先导，Tk 组件按需懒加载）。"""
from __future__ import annotations

from .model import (
    CUSTOM_TUNING_LABEL,
    DEFAULT_TUNING_NAME,
    TUNING_PRESETS,
    BatchItem,
    apply_probe_to_item,
    create_batch_item,
    format_batch_status,
    format_item_summary,
    format_probe_status,
    format_time_signature_display,
    friendly_error,
    match_tuning_preset,
    merge_batch_paths,
    next_free_output,
    parse_tuning,
    pick_dropped_pdfs,
    plan_batch_output_path,
    resolve_item_output_dir,
    shorten_path,
    validate_item_for_convert,
)

__all__ = [
    "App",
    "BatchItem",
    "CUSTOM_TUNING_LABEL",
    "DEFAULT_TUNING_NAME",
    "FONT_MONO",
    "FONT_ZH",
    "PALETTE",
    "TUNING_PRESETS",
    "_WindowsFileDrop",
    "apply_probe_to_item",
    "create_batch_item",
    "format_batch_status",
    "format_item_summary",
    "format_probe_status",
    "format_time_signature_display",
    "friendly_error",
    "main",
    "match_tuning_preset",
    "merge_batch_paths",
    "next_free_output",
    "parse_tuning",
    "pick_dropped_pdfs",
    "plan_batch_output_path",
    "resolve_item_output_dir",
    "shorten_path",
    "validate_item_for_convert",
]


def __getattr__(name: str):
    if name in ("App", "main"):
        from . import app

        return getattr(app, name)
    if name == "_WindowsFileDrop":
        from .platform import _WindowsFileDrop

        return _WindowsFileDrop
    if name in ("FONT_MONO", "FONT_ZH", "PALETTE"):
        from . import theme

        return getattr(theme, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
