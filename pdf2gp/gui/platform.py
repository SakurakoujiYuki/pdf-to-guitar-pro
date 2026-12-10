"""跨平台系统能力封装、悬停提示与 Windows 原生文件拖拽钩子。"""
from __future__ import annotations

import os
from pathlib import Path
import queue
import subprocess
import sys
import tkinter as tk
from typing import Callable

from .theme import FONT_MONO, PALETTE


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
