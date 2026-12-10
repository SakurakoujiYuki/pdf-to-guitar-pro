"""详细模式曲目编辑卡片与单首/批量结果汇总卡片。"""
from __future__ import annotations

from pathlib import Path
import re
import tkinter as tk
from tkinter import filedialog, ttk
from typing import Sequence

from .model import (
    CUSTOM_TUNING_LABEL,
    DEFAULT_TUNING_NAME,
    TUNING_PRESETS,
    BatchItem,
    apply_probe_to_item,
    format_item_summary,
    format_time_signature_display,
    friendly_error,
    parse_tuning,
    resolve_item_output_dir,
    shorten_path,
)
from .platform import _HoverTooltip
from .theme import FONT_MONO, FONT_ZH, PALETTE


class DetailAndResultCardsMixin:
    """提供详细模式曲目卡片、编辑同步及结果区成功/失败/汇总卡片构建能力。"""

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

    def _build_card_meta_rows(self, grid: tk.Frame, card_vars: dict) -> dict:
        """构建卡片表单的标题/艺人行与轨数/BPM/拍号行。"""
        ttk.Label(grid, text="标题", style="FieldLabel.TLabel").grid(
            row=0, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row0 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row0.grid(row=0, column=1, sticky="ew", pady=(0, self._dp(8)))
        row0.columnconfigure(0, weight=3)
        row0.columnconfigure(2, weight=2)

        title_entry = ttk.Entry(
            row0, textvariable=card_vars["title_var"], style="App.TEntry", font=(FONT_ZH, 10)
        )
        title_entry.grid(row=0, column=0, sticky="ew")
        ttk.Label(row0, text="艺人", style="FieldLabel.TLabel").grid(
            row=0, column=1, sticky="w", padx=(self._dp(12), self._dp(6))
        )
        artist_entry = ttk.Entry(
            row0, textvariable=card_vars["artist_var"], style="App.TEntry", font=(FONT_ZH, 10)
        )
        artist_entry.grid(row=0, column=2, sticky="ew")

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
            textvariable=card_vars["tracks_var"],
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
            textvariable=card_vars["tempo_var"],
            style="App.TSpinbox",
            font=(FONT_MONO, 10),
        )
        tempo_spin.pack(side="left")

        ttk.Label(row1, text="拍号", style="FieldLabel.TLabel").pack(
            side="left", padx=(self._dp(16), self._dp(6))
        )
        time_sig_badge = tk.Label(
            row1,
            textvariable=card_vars["time_sig_var"],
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
        return {
            "title_entry": title_entry,
            "artist_entry": artist_entry,
            "tracks_spin": tracks_spin,
            "tempo_spin": tempo_spin,
        }

    def _build_card_tuning_and_output_rows(
        self, grid: tk.Frame, card_vars: dict, item_id: int
    ) -> dict:
        """构建卡片表单的调弦/弱起、自定义 6 弦输入与输出目录/文件名行。"""
        ttk.Label(grid, text="调弦", style="FieldLabel.TLabel").grid(
            row=2, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row2 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row2.grid(row=2, column=1, sticky="ew", pady=(0, self._dp(8)))

        preset_values = [*TUNING_PRESETS.keys(), CUSTOM_TUNING_LABEL]
        tuning_combo = ttk.Combobox(
            row2,
            textvariable=card_vars["tuning_preset_var"],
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
            variable=card_vars["pickup_var"],
            style="App.TCheckbutton",
        )
        pickup_check.pack(side="right")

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
                textvariable=card_vars["custom_tuning_vars"][s_idx],
                width=4,
                style="App.TEntry",
                font=(FONT_MONO, 10),
                justify="center",
            )
            ent.pack()
            custom_tuning_entries.append(ent)

        ttk.Label(grid, text="输出目录", style="FieldLabel.TLabel").grid(
            row=4, column=0, sticky="w", padx=(0, self._dp(10)), pady=(0, self._dp(8))
        )
        row4 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row4.grid(row=4, column=1, sticky="ew", pady=(0, self._dp(8)))
        row4.columnconfigure(0, weight=1)

        dir_var = card_vars["dir_var"]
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
            command=lambda iid=item_id: self._choose_item_output_dir(iid),
        )
        dir_change_btn.grid(row=0, column=1, padx=(self._dp(6), 0))

        dir_reset_btn = ttk.Button(
            row4,
            text="跟随全局",
            style="SmallSecondary.TButton",
            command=lambda iid=item_id: self._reset_item_output_dir(iid),
        )
        dir_reset_btn.grid(row=0, column=2, padx=(self._dp(6), 0))

        ttk.Label(grid, text="输出文件", style="FieldLabel.TLabel").grid(
            row=5, column=0, sticky="w", padx=(0, self._dp(10))
        )
        row5 = tk.Frame(grid, bg=PALETTE["bg_card"])
        row5.grid(row=5, column=1, sticky="ew")
        row5.columnconfigure(0, weight=1)

        filename_entry = ttk.Entry(
            row5,
            textvariable=card_vars["filename_var"],
            style="App.TEntry",
            font=(FONT_MONO, 9),
        )
        filename_entry.grid(row=0, column=0, sticky="ew")

        reset_probe_btn = ttk.Button(
            row5,
            text="恢复自动识别",
            style="SmallSecondary.TButton",
            command=lambda iid=item_id: self._reset_item_to_probed(iid),
        )
        reset_probe_btn.grid(row=0, column=1, padx=(self._dp(8), 0))

        return {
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

        ts_text, _ = format_time_signature_display(item.time_signature)
        eff_dir = resolve_item_output_dir(item, self._global_output_dir)
        card_vars = {
            "title_var": tk.StringVar(value=item.title),
            "artist_var": tk.StringVar(value=item.artist),
            "tracks_var": tk.StringVar(value=str(item.tracks)),
            "tempo_var": tk.StringVar(value=str(item.tempo)),
            "time_sig_var": tk.StringVar(value=ts_text),
            "tuning_preset_var": tk.StringVar(value=item.tuning_preset),
            "custom_tuning_vars": [tk.StringVar(value=str(p)) for p in item.tuning],
            "pickup_var": tk.BooleanVar(value=item.pickup),
            "dir_var": tk.StringVar(value=str(eff_dir)),
            "filename_var": tk.StringVar(value=item.output_filename),
        }

        meta_widgets = self._build_card_meta_rows(grid, card_vars)
        tail_widgets = self._build_card_tuning_and_output_rows(
            grid, card_vars, item.item_id
        )

        card.update(card_vars)
        card.update(meta_widgets)
        card.update(tail_widgets)

        # 绑定用户编辑监听
        iid = item.item_id
        card_vars["title_var"].trace_add("write", lambda *_: self._on_card_field_edited(iid, "title"))
        card_vars["artist_var"].trace_add("write", lambda *_: self._on_card_field_edited(iid, "artist"))
        card_vars["tracks_var"].trace_add("write", lambda *_: self._on_card_field_edited(iid, "tracks"))
        card_vars["tempo_var"].trace_add("write", lambda *_: self._on_card_field_edited(iid, "tempo"))
        card_vars["pickup_var"].trace_add("write", lambda *_: self._on_card_field_edited(iid, "pickup"))
        card_vars["filename_var"].trace_add(
            "write", lambda *_: self._on_card_field_edited(iid, "output_filename")
        )
        tail_widgets["tuning_combo"].bind(
            "<<ComboboxSelected>>",
            lambda _e: self._on_card_tuning_preset_changed(iid),
        )
        for v in card_vars["custom_tuning_vars"]:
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
            item.track_tunings = None
            raw_vals = [v.get().strip() for v in card["custom_tuning_vars"] if v.get().strip()]
            try:
                pitches = parse_tuning(" ".join(raw_vals), expected_strings=None)
                item.tuning = tuple(pitches)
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
        item.track_tunings = None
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
            for idx_v, var in enumerate(card["custom_tuning_vars"]):
                var.set(str(item.tuning[idx_v]) if idx_v < len(item.tuning) else "")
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
