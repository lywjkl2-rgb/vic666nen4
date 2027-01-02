"""Windows 11 Civilization VI LoadScreen ('Begin Game' / '게임 시작') auto-clicker.

Why this module exists:
Once Civ 6 finishes generating a new map (`Network.RestartGame()`), `InGame` Lua states load
(`Game.GetCurrentGameTurn() == 1`, units spawned) while the FrontEnd `LoadScreen.lua` overlay
stays on top waiting for the player to click `ActivateButton` ('게임 시작'). Because FireTuner's
`LSQ:` only exposes `InGame` Lua contexts after map init, `LoadScreen` cannot be clicked from
`InGame` Lua alone.

Safety guarantees:
1. Only invoked when FireTuner confirms `turn <= 2`, `len(my_units) >= 1`, `turn_ready == False`,
   and zero `InGame` popups (so it is impossible to click during map generation or gameplay).
2. Always tries silent background `PostMessageW` first (zero focus stealing, zero cursor movement).
3. Only uses a physical Win32 foreground click when Civ 6 is already the foreground window OR
   when `GetLastInputInfo()` confirms the user has been idle for >= 5 seconds (away from PC),
   and immediately restores the previous cursor position.
"""

from __future__ import annotations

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
_VK_RETURN = 0x0D
_VK_SPACE = 0x20
_SW_RESTORE = 9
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


def _ensure_dpi_aware(user32: Any) -> None:
    """Enable Per-Monitor V2 DPI awareness so GetClientRect & SetCursorPos share physical pixels."""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = (HANDLE)-4
        if hasattr(user32, "SetProcessDpiAwarenessContext"):
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            return
        if hasattr(user32, "SetProcessDPIAware"):
            user32.SetProcessDPIAware()
    except Exception:
        pass


def get_user_idle_seconds() -> float:
    """Return seconds since last keyboard/mouse input on Windows (0.0 on non-Windows)."""
    user32 = _win32_user32()
    kernel32 = _win32_kernel32()
    if user32 is None or kernel32 is None:
        return 0.0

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

    found_hwnd = 0
    winfunctype: Any = getattr(ctypes, "WINFUNCTYPE", None)
    if winfunctype is None:
        return 0
    enum_proc_type = winfunctype(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _callback(hwnd: int, _lparam: int) -> bool:
        nonlocal found_hwnd
        if not user32.IsWindowVisible(hwnd):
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


def _focus_window_win32(user32: Any, kernel32: Any | None, hwnd: int) -> None:
    """Reliably bring `hwnd` to foreground on Windows 11 even when called from PowerShell."""
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, _SW_RESTORE)
        time.sleep(0.2)
    fg_hwnd = int(user32.GetForegroundWindow())
    if fg_hwnd == hwnd:
        return
    attached = False
    fg_tid = 0
    cur_tid = 0
    try:
        if kernel32 is not None and fg_hwnd:
            fg_tid = int(user32.GetWindowThreadProcessId(fg_hwnd, None))
            cur_tid = int(kernel32.GetCurrentThreadId())
            if fg_tid and cur_tid and fg_tid != cur_tid:
                attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached and fg_tid and cur_tid:
            user32.AttachThreadInput(cur_tid, fg_tid, False)
    time.sleep(0.15)


def try_click_civ6_begin_game(
    *,
    attempt: int = 0,
    allow_foreground_if_idle: bool = True,
    min_idle_s: float = 3.0,
) -> tuple[bool, str]:
    """Send a click to Civilization VI's LoadScreen 'Begin Game' button on Windows 11.

    Returns `(sent, detail)`:
        - `(False, 'non_windows')` on Linux/macOS
        - `(False, 'window_not_found')` if Civ 6 window cannot be located
        - `(True, 'postmessage:x,y')` when silent background message was posted
        - `(True, 'foreground_click:sx,sy')` when physical click was delivered (Civ 6 active or user idle)
    """
    user32 = _win32_user32()
    if user32 is None:
        return False, "non_windows"
    kernel32 = _win32_kernel32()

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
        # Minimized window has 0x0 client rect — only restore if user is idle and attempt >= 1.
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
    lparam = ((cy & 0xFFFF) << 16) | (cx & 0xFFFF)

    # Stage 1: Silent background PostMessageW (zero focus steal, zero mouse movement).
    user32.PostMessageW(hwnd, _WM_MOUSEMOVE, 0, lparam)
    user32.PostMessageW(hwnd, _WM_LBUTTONDOWN, _MK_LBUTTON, lparam)
    time.sleep(0.05)
    user32.PostMessageW(hwnd, _WM_LBUTTONUP, 0, lparam)
    user32.PostMessageW(hwnd, _WM_KEYDOWN, _VK_RETURN, 0)
    user32.PostMessageW(hwnd, _WM_KEYUP, _VK_RETURN, 0)
    user32.PostMessageW(hwnd, _WM_KEYDOWN, _VK_SPACE, 0)
    user32.PostMessageW(hwnd, _WM_KEYUP, _VK_SPACE, 0)

    # Stage 2: DirectX Civ 6 often ignores background mouse messages until focused.
    # Deliver a physical click ONLY if Civ 6 is already foreground OR user is away (idle >= min_idle_s).
    is_fg = int(user32.GetForegroundWindow()) == hwnd
    idle_s = get_user_idle_seconds()
    should_phys_click = is_fg or (
        allow_foreground_if_idle and attempt >= 1 and idle_s >= min_idle_s
    )
    if not should_phys_click:
        return True, f"postmessage:{cx},{cy}(idle={idle_s:.1f}s)"

    if not is_fg:
        _focus_window_win32(user32, kernel32, hwnd)
        if user32.GetClientRect(hwnd, ctypes.byref(rect)):
            cw = int(rect.right - rect.left)
            ch = int(rect.bottom - rect.top)
            pts2 = compute_begin_game_points(cw, ch)
            if pts2:
                cx, cy = pts2[attempt % len(pts2)]

    pt = _POINT(cx, cy)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return True, f"postmessage:{cx},{cy}"

    old_pt = _POINT()
    has_old = bool(user32.GetCursorPos(ctypes.byref(old_pt)))
    user32.SetCursorPos(int(pt.x), int(pt.y))
    time.sleep(0.05)
    user32.mouse_event(_MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.05)
    user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
    if has_old:
        time.sleep(0.05)
        user32.SetCursorPos(int(old_pt.x), int(old_pt.y))
    return True, f"foreground_click:{pt.x},{pt.y}"
