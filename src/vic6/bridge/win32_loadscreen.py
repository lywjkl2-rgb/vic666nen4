"""Windows 11 Civilization VI LoadScreen ('Begin Game' / '게임 시작') auto-clicker.

Official Firaxis `FrontEnd/LoadScreen.lua` mechanics:
- Once map generation finishes (`OnLoadGameViewStateDone`), `m_isLoadComplete = true` and
  `Controls.ActivateButton` ('게임 시작') appears.
- `LoadScreen.lua:OnInput()` explicitly handles `KeyEvents.KeyUp` for `Keys.VK_ESCAPE` (`0x1B`):
  when `m_isLoadComplete` is true, `VK_ESCAPE` immediately calls `OnActivateButtonClicked()`
  (and is a harmless no-op while still loading!).
- Therefore, sending `VK_ESCAPE` (with proper hardware scan code `0x01`) works on EVERY
  resolution, aspect ratio (16:9 / 16:10), windowed/fullscreen mode, and Windows DPI scale,
  backed up by a calibrated physical DX12 hover+click on `'게임 시작'`.

Safety guarantees:
1. Only invoked while FireTuner confirms Civ 6 is waiting on `LoadScreen` (never during turns).
2. Stage 1 tries silent background `PostMessageW` (`VK_ESCAPE` with proper scan-code lParam +
   client click) with zero focus stealing and zero mouse movement.
3. Stage 2 uses 64-bit-safe `SendInput` (`VK_ESCAPE` + hover-wiggle click on `'게임 시작'`)
   ONLY when Civ 6 is already foreground OR user has been idle >= `min_idle_s`, restoring cursor.
"""

from __future__ import annotations

import contextlib
import ctypes
import sys
import time
from typing import Any

# Measured directly on Civ 6 16:9 LoadScreen (`ActivateButton` '게임 시작' teal ribbon):
# x-center = 0.3844 * client_width, y-center = 0.8431 * client_height (284x82px hitbox at 1080p).
BEGIN_GAME_RATIOS: tuple[tuple[float, float], ...] = (
    (0.3844, 0.8431),
    (0.3844, 0.8620),
    (0.3844, 0.8220),
)

_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_WM_KEYDOWN = 0x0100
_WM_KEYUP = 0x0101
_MK_LBUTTON = 0x0001
_VK_MENU = 0x12
_VK_ESCAPE = 0x1B
_SCAN_ESCAPE = 0x01
_SW_RESTORE = 9

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_SCANCODE = 0x0008
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004


def compute_begin_game_points(client_w: int, client_h: int) -> list[tuple[int, int]]:
    """Compute candidate client-area pixel coordinates for Civ 6's 'Begin Game' button."""
    if client_w <= 0 or client_h <= 0:
        return []
    return [(int(client_w * rx), int(client_h * ry)) for rx, ry in BEGIN_GAME_RATIOS]


def _win32_user32() -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    return getattr(windll, "user32", None)


def _win32_kernel32() -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    return getattr(windll, "kernel32", None)


def _configure_win32_signatures(user32: Any, kernel32: Any | None) -> None:
    """Set explicit 64-bit-safe ctypes signatures so HWND / LPARAM never truncate on Win11 x64."""
    c_hwnd = ctypes.c_void_p
    c_wparam = ctypes.c_size_t
    c_lparam = ctypes.c_ssize_t
    with contextlib.suppress(Exception):
        user32.IsWindowVisible.argtypes = [c_hwnd]
        user32.IsWindowVisible.restype = ctypes.c_bool
        user32.IsIconic.argtypes = [c_hwnd]
        user32.IsIconic.restype = ctypes.c_bool
        user32.GetWindowTextLengthW.argtypes = [c_hwnd]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [c_hwnd, ctypes.c_wchar_p, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.GetForegroundWindow.argtypes = []
        user32.GetForegroundWindow.restype = c_hwnd
        user32.SetForegroundWindow.argtypes = [c_hwnd]
        user32.SetForegroundWindow.restype = ctypes.c_bool
        user32.BringWindowToTop.argtypes = [c_hwnd]
        user32.BringWindowToTop.restype = ctypes.c_bool
        user32.ShowWindow.argtypes = [c_hwnd, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_bool
        user32.GetWindowThreadProcessId.argtypes = [c_hwnd, ctypes.c_void_p]
        user32.GetWindowThreadProcessId.restype = ctypes.c_uint32
        user32.AttachThreadInput.argtypes = [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_bool]
        user32.AttachThreadInput.restype = ctypes.c_bool
        user32.PostMessageW.argtypes = [c_hwnd, ctypes.c_uint, c_wparam, c_lparam]
        user32.PostMessageW.restype = ctypes.c_bool
        user32.GetClientRect.argtypes = [c_hwnd, ctypes.c_void_p]
        user32.GetClientRect.restype = ctypes.c_bool
        user32.ClientToScreen.argtypes = [c_hwnd, ctypes.c_void_p]
        user32.ClientToScreen.restype = ctypes.c_bool
        user32.GetCursorPos.argtypes = [ctypes.c_void_p]
        user32.GetCursorPos.restype = ctypes.c_bool
        user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        user32.SetCursorPos.restype = ctypes.c_bool
        user32.GetLastInputInfo.argtypes = [ctypes.c_void_p]
        user32.GetLastInputInfo.restype = ctypes.c_bool
        if kernel32 is not None:
            kernel32.GetCurrentThreadId.argtypes = []
            kernel32.GetCurrentThreadId.restype = ctypes.c_uint32
            kernel32.GetTickCount.argtypes = []
            kernel32.GetTickCount.restype = ctypes.c_uint32


def _ensure_dpi_aware(user32: Any) -> None:
    """Enable Per-Monitor V2 DPI awareness so GetClientRect & SetCursorPos share physical pixels."""
    with contextlib.suppress(Exception):
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            return
        if hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware()


def _build_sendinput_types() -> tuple[Any, Any, Any, Any]:
    """Construct 64-bit-accurate Win32 `INPUT` union structs for `user32.SendInput`."""
    ulong_ptr = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_long),
            ("dy", ctypes.c_long),
            ("mouseData", ctypes.c_uint32),
            ("dwFlags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ulong_ptr),
        ]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_uint16),
            ("wScan", ctypes.c_uint16),
            ("dwFlags", ctypes.c_uint32),
            ("time", ctypes.c_uint32),
            ("dwExtraInfo", ulong_ptr),
        ]

    class _HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", ctypes.c_uint32),
            ("wParamL", ctypes.c_uint16),
            ("wParamH", ctypes.c_uint16),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", _MOUSEINPUT),
            ("ki", _KEYBDINPUT),
            ("hi", _HARDWAREINPUT),
        ]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", ctypes.c_uint32), ("union", _INPUT_UNION)]

    return _INPUT, _INPUT_UNION, _MOUSEINPUT, _KEYBDINPUT


def _send_key_input(user32: Any, vk: int, scan: int, *, hold_s: float = 0.06) -> None:
    """Deliver a real hardware-level keydown + keyup via `SendInput` (works in DX12)."""
    inp_cls, union_cls, _, kb_cls = _build_sendinput_types()
    down = inp_cls(
        type=_INPUT_KEYBOARD,
        union=union_cls(ki=kb_cls(wVk=vk, wScan=scan, dwFlags=0, time=0, dwExtraInfo=0)),
    )
    up = inp_cls(
        type=_INPUT_KEYBOARD,
        union=union_cls(
            ki=kb_cls(wVk=vk, wScan=scan, dwFlags=_KEYEVENTF_KEYUP, time=0, dwExtraInfo=0)
        ),
    )
    user32.SendInput(1, ctypes.byref(down), ctypes.sizeof(inp_cls))
    if hold_s > 0:
        time.sleep(hold_s)
    user32.SendInput(1, ctypes.byref(up), ctypes.sizeof(inp_cls))


def _send_mouse_input(user32: Any, flags: int, dx: int = 0, dy: int = 0) -> None:
    """Deliver a hardware-level mouse event via `SendInput` (recognized by DX12 DirectInput)."""
    inp_cls, union_cls, mouse_cls, _ = _build_sendinput_types()
    ev = inp_cls(
        type=_INPUT_MOUSE,
        union=union_cls(
            mi=mouse_cls(dx=dx, dy=dy, mouseData=0, dwFlags=flags, time=0, dwExtraInfo=0)
        ),
    )
    user32.SendInput(1, ctypes.byref(ev), ctypes.sizeof(inp_cls))


def get_user_idle_seconds() -> float:
    """Return seconds since last keyboard/mouse input on Windows (0.0 on non-Windows)."""
    user32 = _win32_user32()
    kernel32 = _win32_kernel32()
    if user32 is None or kernel32 is None:
        return 0.0
    _configure_win32_signatures(user32, kernel32)

    class _LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    lii = _LASTINPUTINFO()
    lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
    if not user32.GetLastInputInfo(ctypes.byref(lii)):
        return 0.0
    tick_now = int(kernel32.GetTickCount()) & 0xFFFFFFFF
    elapsed_ms = (tick_now - int(lii.dwTime)) & 0xFFFFFFFF
    return elapsed_ms / 1000.0


def find_civ6_hwnd() -> int:
    """Locate the main visible Civilization VI window handle (`HWND`) on Windows."""
    user32 = _win32_user32()
    if user32 is None:
        return 0
    _configure_win32_signatures(user32, _win32_kernel32())

    found_hwnd = 0
    winfunctype: Any = getattr(ctypes, "WINFUNCTYPE", None)
    if winfunctype is None:
        return 0
    enum_proc_type = winfunctype(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _callback(hwnd: int | None, _lparam: int | None) -> bool:
        nonlocal found_hwnd
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return True
        length = int(user32.GetWindowTextLengthW(hwnd))
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.lower()
        if "civilization vi" in title or "civilization 6" in title:
            found_hwnd = int(hwnd)
            return False
        return True

    cb = enum_proc_type(_callback)
    user32.EnumWindows(cb, 0)
    return found_hwnd


def _focus_window_win32(user32: Any, kernel32: Any | None, hwnd: int) -> bool:
    """Reliably bring `hwnd` to foreground on Windows 11 even when called from PowerShell."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
        time.sleep(0.25)
    fg_hwnd = int(user32.GetForegroundWindow() or 0)
    if fg_hwnd == hwnd:
        return True

    # Windows 11 foreground-lock bypass: tap Alt (VK_MENU) + attach input threads to fg & target.
    with contextlib.suppress(Exception):
        _send_key_input(user32, _VK_MENU, 0x38, hold_s=0.01)

    attached_fg = False
    attached_tgt = False
    fg_tid = 0
    tgt_tid = 0
    cur_tid = 0
    try:
        if kernel32 is not None:
            cur_tid = int(kernel32.GetCurrentThreadId())
            if fg_hwnd:
                fg_tid = int(user32.GetWindowThreadProcessId(fg_hwnd, None))
            tgt_tid = int(user32.GetWindowThreadProcessId(hwnd, None))
            if fg_tid and cur_tid and fg_tid != cur_tid:
                attached_fg = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
            if tgt_tid and cur_tid and tgt_tid != cur_tid and tgt_tid != fg_tid:
                attached_tgt = bool(user32.AttachThreadInput(cur_tid, tgt_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached_tgt and tgt_tid and cur_tid:
            user32.AttachThreadInput(cur_tid, tgt_tid, False)
        if attached_fg and fg_tid and cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    time.sleep(0.25)
    return int(user32.GetForegroundWindow() or 0) == hwnd


def try_click_civ6_begin_game(
    *,
    attempt: int = 0,
    allow_foreground_if_idle: bool = True,
    min_idle_s: float = 2.0,
) -> tuple[bool, str]:
    """Dismiss Civilization VI's LoadScreen ('Begin Game' / '게임 시작') on Windows 11.

    Uses official `FrontEnd/LoadScreen.lua` `VK_ESCAPE` shortcut + calibrated DX12 button click.

    Returns `(sent, detail)`:
        - `(False, 'non_windows')` on Linux/macOS
        - `(False, 'window_not_found')` if Civ 6 window cannot be located
        - `(True, 'postmessage_esc:x,y(idle=...)')` when silent background message was posted
        - `(True, 'foreground_esc+click:sx,sy(fg=OK|FAIL)')` when hardware SendInput was delivered
    """
    user32 = _win32_user32()
    if user32 is None:
        return False, "non_windows"
    kernel32 = _win32_kernel32()
    _configure_win32_signatures(user32, kernel32)

    _ensure_dpi_aware(user32)
    hwnd = find_civ6_hwnd()
    if not hwnd:
        return False, "window_not_found"

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", ctypes.c_long),
            ("top", ctypes.c_long),
            ("right", ctypes.c_long),
            ("bottom", ctypes.c_long),
        ]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    rect = _RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rect)):
        return False, "rect_failed"

    cw = int(rect.right - rect.left)
    ch = int(rect.bottom - rect.top)
    points = compute_begin_game_points(cw, ch)
    if not points:
        if (
            allow_foreground_if_idle
            and attempt >= 1
            and user32.IsIconic(hwnd)
            and get_user_idle_seconds() >= min_idle_s
        ):
            user32.ShowWindow(hwnd, _SW_RESTORE)
            time.sleep(0.25)
            if user32.GetClientRect(hwnd, ctypes.byref(rect)):
                cw = int(rect.right - rect.left)
                ch = int(rect.bottom - rect.top)
                points = compute_begin_game_points(cw, ch)
        if not points:
            return False, "minimized_waiting_idle"

    cx, cy = points[attempt % len(points)]
    lparam_xy = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)
    lparam_esc_down = (_SCAN_ESCAPE << 16) | 1
    lparam_esc_up = 0xC0000001 | (_SCAN_ESCAPE << 16)

    # Stage 1: Silent background PostMessageW (`VK_ESCAPE` -> LoadScreen.lua OnActivateButtonClicked!).
    user32.PostMessageW(hwnd, _WM_KEYDOWN, _VK_ESCAPE, lparam_esc_down)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, _WM_KEYUP, _VK_ESCAPE, lparam_esc_up)
    user32.PostMessageW(hwnd, _WM_MOUSEMOVE, 0, lparam_xy)
    user32.PostMessageW(hwnd, _WM_LBUTTONDOWN, _MK_LBUTTON, lparam_xy)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, _WM_LBUTTONUP, 0, lparam_xy)

    # Stage 2: Hardware `SendInput` (VK_ESCAPE + DX12 hover-wiggle click on '게임 시작').
    # Only runs if Civ 6 is already foreground OR user is away (idle >= min_idle_s).
    is_fg = int(user32.GetForegroundWindow() or 0) == hwnd
    idle_s = get_user_idle_seconds()
    should_phys_click = is_fg or (
        allow_foreground_if_idle and attempt >= 1 and idle_s >= min_idle_s
    )
    if not should_phys_click:
        return True, f"postmessage_esc:{cx},{cy}(idle={idle_s:.1f}s)"

    fg_ok = True if is_fg else _focus_window_win32(user32, kernel32, hwnd)
    if not is_fg and user32.GetClientRect(hwnd, ctypes.byref(rect)):
        cw = int(rect.right - rect.left)
        ch = int(rect.bottom - rect.top)
        pts2 = compute_begin_game_points(cw, ch)
        if pts2:
            cx, cy = pts2[attempt % len(pts2)]

    # First press hardware ESC (works at ANY resolution/DPI on LoadScreen.lua line 71!).
    _send_key_input(user32, _VK_ESCAPE, _SCAN_ESCAPE, hold_s=0.07)
    time.sleep(0.18)

    # Also deliver a calibrated DX12 hover-wiggle click on '게임 시작' in case ESC wasn't ready yet.
    pt = _POINT(cx, cy)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return True, f"foreground_esc:{cx},{cy}(fg={'OK' if fg_ok else 'FAIL'})"

    old_pt = _POINT()
    has_old = bool(user32.GetCursorPos(ctypes.byref(old_pt)))
    user32.SetCursorPos(int(pt.x), int(pt.y))
    time.sleep(0.10)
    # Small relative SendInput move triggers DX12/DirectInput cursor hover state on ActivateButton.
    _send_mouse_input(user32, _MOUSEEVENTF_MOVE, dx=2, dy=0)
    time.sleep(0.05)
    _send_mouse_input(user32, _MOUSEEVENTF_MOVE, dx=-2, dy=0)
    time.sleep(0.10)
    _send_mouse_input(user32, _MOUSEEVENTF_LEFTDOWN)
    time.sleep(0.10)
    _send_mouse_input(user32, _MOUSEEVENTF_LEFTUP)
    if has_old:
        time.sleep(0.05)
        user32.SetCursorPos(int(old_pt.x), int(old_pt.y))
    return True, f"foreground_esc+click:{pt.x},{pt.y}(fg={'OK' if fg_ok else 'FAIL'})"
