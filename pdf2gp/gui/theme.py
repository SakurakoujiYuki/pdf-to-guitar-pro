"""暖纸面视觉色板、字体常量、ttk 样式配置与通用卡片容器。"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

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


def setup_styles(root: tk.Tk, dp: Callable[[int], int]) -> None:
    """初始化暖纸面主题下的全部 ttk 样式与控件字体配色。"""
    style = ttk.Style(root)
    style.theme_use("clam")

    # 统一 Combobox 弹出列表的字体与配色
    root.option_add("*TCombobox*Listbox.font", (FONT_ZH, 10))
    root.option_add("*TCombobox*Listbox.background", PALETTE["bg_card"])
    root.option_add("*TCombobox*Listbox.foreground", PALETTE["text_primary"])
    root.option_add("*TCombobox*Listbox.selectBackground", PALETTE["accent"])
    root.option_add("*TCombobox*Listbox.selectForeground", "#FFFFFF")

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
        padding=(dp(16), dp(8)),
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
        padding=(dp(12), dp(5)),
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
        padding=(dp(9), dp(3)),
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
        padding=(dp(12), dp(5)),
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
        padding=(dp(9), dp(3)),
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
        padding=(dp(8), dp(5)),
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
        arrowsize=dp(12),
        padding=(dp(6), dp(4)),
    )
    style.configure(
        "App.TCombobox",
        fieldbackground=PALETTE["bg_card"],
        background=PALETTE["bg_subtle"],
        foreground=PALETTE["text_primary"],
        bordercolor=PALETTE["border_strong"],
        arrowsize=dp(12),
        padding=(dp(6), dp(4)),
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
        width=dp(8),
    )
    style.map(
        "Thin.Vertical.TScrollbar",
        background=[("pressed", "#A79B88"), ("active", "#B9AE9C")],
        lightcolor=[("pressed", "#A79B88"), ("active", "#B9AE9C")],
        darkcolor=[("pressed", "#A79B88"), ("active", "#B9AE9C")],
    )


def make_card_box(
    parent: tk.Widget,
    dp: Callable[[int], int],
    bg: str | None = None,
    border: str | None = None,
    pady_bottom: int = 16,
) -> tk.Frame:
    """创建带 1px 描边和底部留白的通用卡片外框。"""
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
    outer.pack(fill="x", pady=(0, dp(pady_bottom)) if pady_bottom else 0)
    return outer


def make_card(
    parent: tk.Widget, dp: Callable[[int], int], pady_bottom: int = 16
) -> tuple[tk.Frame, tk.Frame]:
    """创建带统一内边距的白色卡片外框与内层容器。"""
    outer = make_card_box(parent, dp, pady_bottom=pady_bottom)
    inner = tk.Frame(outer, bg=PALETTE["bg_card"])
    pad = dp(20)
    inner.pack(fill="both", expand=True, padx=pad, pady=pad)
    return outer, inner
