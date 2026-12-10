"""pdf-to-guitar-pro tkinter 主窗口与后台探测/转换编排。"""
from __future__ import annotations

from pathlib import Path
import queue
import re
import sys
import threading
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Sequence

from ..__main__ import convert
from ..probe import probe_pdf
from ..tuning import default_tuning_for_strings
from .cards import DetailAndResultCardsMixin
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
    friendly_error,
    merge_batch_paths,
    parse_tuning,
    pick_dropped_pdfs,
    plan_batch_output_path,
    shorten_path,
    validate_item_for_convert,
)
from .platform import (
    _HoverTooltip,
    _WindowsFileDrop,
    _cancel_after,
    _enable_windows_dpi_awareness,
    _open_with_default_app,
    _reveal_in_folder,
)
from .theme import FONT_MONO, FONT_ZH, PALETTE, make_card, make_card_box, setup_styles


class App(DetailAndResultCardsMixin):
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

        setup_styles(self.root, self._dp)
        self._setup_window_geometry()
        self._build_ui()
        self._bind_events()
        self._refresh_all()
        self._setup_drag_and_drop()

    def _dp(self, px: int) -> int:
        return max(1, round(px * self._scale))

    def _make_card_box(
        self,
        parent: tk.Widget,
        bg: str | None = None,
        border: str | None = None,
        pady_bottom: int = 16,
    ) -> tk.Frame:
        return make_card_box(parent, self._dp, bg=bg, border=border, pady_bottom=pady_bottom)

    def _make_card(self, parent: tk.Widget, pady_bottom: int = 16) -> tuple[tk.Frame, tk.Frame]:
        return make_card(parent, self._dp, pady_bottom=pady_bottom)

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
            text="矢量吉他六线谱 PDF 转为可编辑 .gp 工程",
            font=(FONT_ZH, 10),
            bg=PALETTE["bg_paper"],
            fg=PALETTE["text_secondary"],
            padx=0,
            pady=0,
        ).pack(anchor="w", padx=(0, self._dp(16)), pady=(self._dp(2), 0))
        self._title_box = title_box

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

        for key in ("<Button-1>", "<Return>", "<space>"):
            self._mode_simple_btn.bind(key, lambda _e: self._set_view_mode("simple"))
            self._mode_detail_btn.bind(key, lambda _e: self._set_view_mode("detail"))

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
                bg=PALETTE["accent"], fg="#FFFFFF", font=(FONT_ZH, 9, "bold")
            )
            self._mode_detail_btn.configure(
                bg=PALETTE["bg_subtle"], fg=PALETTE["text_secondary"], font=(FONT_ZH, 9)
            )
        else:
            self._mode_simple_btn.configure(
                bg=PALETTE["bg_subtle"], fg=PALETTE["text_secondary"], font=(FONT_ZH, 9)
            )
            self._mode_detail_btn.configure(
                bg=PALETTE["accent"], fg="#FFFFFF", font=(FONT_ZH, 9, "bold")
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

        _, top_card = self._make_card(self._detail_frame, pady_bottom=12)

        self._detail_empty_wrap = tk.Frame(top_card, bg=PALETTE["bg_card"])
        self._detail_drop = self._create_drop_zone_widget(
            self._detail_empty_wrap, pady_bottom=0
        )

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

        self._detail_cards_container = tk.Frame(
            self._detail_frame, bg=PALETTE["bg_paper"]
        )
        self._detail_cards_container.pack(fill="x")

    def _build_action_bar(self, parent: tk.Widget) -> None:
        bar = tk.Frame(parent, bg=PALETTE["bg_paper"])
        bar.pack(side="bottom", fill="x")

        tk.Frame(bar, bg=PALETTE["border"], height=1).pack(fill="x")

        action_wrap = tk.Frame(bar, bg=PALETTE["bg_paper"])
        action_wrap.pack(fill="x", padx=self._dp(24), pady=self._dp(16))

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
                raw_vals = [v.get().strip() for v in card["custom_tuning_vars"] if v.get().strip()]
                expected_n = len(item.tuning) if 4 <= len(item.tuning) <= 6 else None
                try:
                    pitches = parse_tuning(" ".join(raw_vals), expected_strings=expected_n)
                except ValueError as exc:
                    raise ValueError(f"{label}：{exc}") from exc
                item.tuning = tuple(pitches)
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
                        "track_tunings": (
                            None if "tuning" in item.user_edited_fields else item.track_tunings
                        ),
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
                track_tunings = spec.get("track_tunings")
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
                        if info and info.tuning is not None:
                            tuning = list(info.tuning)
                        elif info and info.track_string_counts:
                            tuning = list(default_tuning_for_strings(info.track_string_counts[0]))
                        else:
                            tuning = list(TUNING_PRESETS[DEFAULT_TUNING_NAME])
                        track_tunings = info.track_tunings if info is not None else None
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
                    track_tunings=track_tunings,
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
