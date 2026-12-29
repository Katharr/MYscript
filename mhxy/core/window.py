# -*- coding: utf-8 -*-
"""
游戏窗口与屏幕截图。封装“找窗口 / 取窗口矩形 / 截图 / 窗口内坐标换算”，
让上层任务不用关心 mss / pygetwindow 细节。
"""

import os
import math
import time
import ctypes
import ctypes.wintypes
import threading

from .window_probe import (DEFAULT_GAME_PROCESS_SPEC, _proc_basename,
                           is_game_window, parse_process_names,
                           position_sort_key, proc_image_path, proc_path_by_pid)


def __getattr__(name):
    """按需懒加载重库（cv2/numpy/mss/pygetwindow/vision），避免窗口扫描和启动期卡顿。"""
    if name == "np":
        import numpy as mod
    elif name == "cv2":
        import cv2 as mod
    elif name == "mss":
        import mss as mod
    elif name == "gw":
        import pygetwindow as mod
    elif name == "vision":
        from . import vision as mod
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = mod
    return mod


def _get_gw():
    mod = globals().get("gw")
    return mod if mod is not None else __getattr__("gw")


def _get_cv2():
    mod = globals().get("cv2")
    return mod if mod is not None else __getattr__("cv2")


def _get_np():
    mod = globals().get("np")
    return mod if mod is not None else __getattr__("np")


def _get_mss():
    mod = globals().get("mss")
    return mod if mod is not None else __getattr__("mss")


def _get_vision():
    mod = globals().get("vision")
    return mod if mod is not None else __getattr__("vision")


# 句柄相关的 user32 函数：必须显式声明 restype/argtypes 为 HWND(=void*)，
# 否则 64 位 Python 下默认 c_int 会把窗口句柄截断，比较/传参全错。
_user32 = ctypes.windll.user32
_user32.GetForegroundWindow.restype = ctypes.wintypes.HWND
_user32.SetForegroundWindow.argtypes = [ctypes.wintypes.HWND]
_user32.SetForegroundWindow.restype = ctypes.wintypes.BOOL
_user32.BringWindowToTop.argtypes = [ctypes.wintypes.HWND]
_user32.SetActiveWindow.argtypes = [ctypes.wintypes.HWND]
_user32.ShowWindow.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
_user32.GetWindowThreadProcessId.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPDWORD]
_user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD


class _WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", ctypes.wintypes.UINT),
                ("flags", ctypes.wintypes.UINT),
                ("showCmd", ctypes.wintypes.UINT),
                ("ptMinPosition", ctypes.wintypes.POINT),
                ("ptMaxPosition", ctypes.wintypes.POINT),
                ("rcNormalPosition", ctypes.wintypes.RECT)]


_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = ctypes.wintypes.HWND
_user32.IsWindow.argtypes = [ctypes.wintypes.HWND]
_user32.IsWindow.restype = ctypes.wintypes.BOOL
_user32.IsIconic.argtypes = [ctypes.wintypes.HWND]
_user32.IsIconic.restype = ctypes.wintypes.BOOL
_user32.GetWindowPlacement.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(_WINDOWPLACEMENT)]
_user32.GetWindowPlacement.restype = ctypes.wintypes.BOOL
_EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM)
_user32.EnumWindows.argtypes = [_EnumWindowsProc, ctypes.wintypes.LPARAM]
_user32.EnumWindows.restype = ctypes.wintypes.BOOL
_user32.GetWindowTextW.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowTextLengthW.argtypes = [ctypes.wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowRect.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.RECT)]
_user32.GetWindowRect.restype = ctypes.wintypes.BOOL
_user32.IsZoomed.argtypes = [ctypes.wintypes.HWND]
_user32.IsZoomed.restype = ctypes.wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    ctypes.wintypes.HWND, ctypes.wintypes.HWND,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.wintypes.UINT,
]
_user32.SetWindowPos.restype = ctypes.wintypes.BOOL
_user32.PostMessageW.argtypes = [
    ctypes.wintypes.HWND, ctypes.wintypes.UINT, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM,
]
_user32.PostMessageW.restype = ctypes.wintypes.BOOL


class _Win32Window:
    """轻量原生 Win32 顶层窗口包装，替代 pygetwindow.Win32Window 避免重库导入与枚举开销。"""

    def __init__(self, hwnd, title=None):
        self._hWnd = int(hwnd)
        self._cached_title = title

    def _rect(self):
        rect = ctypes.wintypes.RECT()
        if not _user32.GetWindowRect(self._hWnd, ctypes.byref(rect)):
            return (0, 0, 0, 0)
        return (int(rect.left), int(rect.top), int(rect.right - rect.left), int(rect.bottom - rect.top))

    @property
    def title(self):
        if self._cached_title is not None:
            return self._cached_title
        length = _user32.GetWindowTextLengthW(self._hWnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(self._hWnd, buf, length + 1)
        return buf.value

    @property
    def left(self):
        return self._rect()[0]

    @property
    def top(self):
        return self._rect()[1]

    @property
    def width(self):
        return self._rect()[2]

    @property
    def height(self):
        return self._rect()[3]

    @property
    def isMinimized(self):
        return bool(_user32.IsIconic(self._hWnd))

    @property
    def isMaximized(self):
        return bool(_user32.IsZoomed(self._hWnd))

    @property
    def isActive(self):
        return int(_user32.GetForegroundWindow() or 0) == self._hWnd

    def restore(self):
        _user32.ShowWindow(self._hWnd, 9)

    def minimize(self):
        _user32.ShowWindow(self._hWnd, 6)

    def maximize(self):
        _user32.ShowWindow(self._hWnd, 3)

    def activate(self):
        _user32.SetForegroundWindow(self._hWnd)

    def moveTo(self, x, y):
        _user32.SetWindowPos(self._hWnd, 0, int(x), int(y), 0, 0, 0x0001 | 0x0004)

    def resizeTo(self, w, h):
        _user32.SetWindowPos(self._hWnd, 0, 0, 0, int(w), int(h), 0x0002 | 0x0004)

    def close(self):
        _user32.PostMessageW(self._hWnd, 0x0010, 0, 0)


def _enum_windows(title_substr=""):
    """原生 EnumWindows 枚举顶层窗口；若外部/测试显式访问或 patch 了 gw，则优先沿用 gw。"""
    if "gw" in globals():
        return globals()["gw"].getAllWindows()
    results = []
    buf = ctypes.create_unicode_buffer(512)

    def _cb(hwnd, _lp):
        try:
            if not hwnd:
                return True
            if title_substr:
                n = _user32.GetWindowTextW(hwnd, buf, 512)
                if not n or title_substr not in buf.value:
                    return True
                results.append(_Win32Window(hwnd, buf.value))
            else:
                results.append(_Win32Window(hwnd))
        except Exception:
            pass
        return True

    _user32.EnumWindows(_EnumWindowsProc(_cb), 0)
    return results

_kernel32 = ctypes.windll.kernel32
_kernel32.OpenProcess.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.BOOL, ctypes.wintypes.DWORD]
_kernel32.OpenProcess.restype = ctypes.wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD,
    ctypes.wintypes.LPWSTR, ctypes.POINTER(ctypes.wintypes.DWORD)]
_kernel32.QueryFullProcessImageNameW.restype = ctypes.wintypes.BOOL
_kernel32.CloseHandle.argtypes = [ctypes.wintypes.HANDLE]
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


# ---- SendInput（仅用于新外壳窗口的「拖边缩放」，见 GameWindow.resize_to）----
_user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
_user32.SetCursorPos.restype = ctypes.wintypes.BOOL
_user32.GetCursorPos.argtypes = [ctypes.POINTER(ctypes.wintypes.POINT)]
_user32.GetCursorPos.restype = ctypes.wintypes.BOOL
_user32.SendInput.argtypes = [ctypes.wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
_user32.SendInput.restype = ctypes.wintypes.UINT

_INPUT_MOUSE = 0
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.wintypes.LONG), ("dy", ctypes.wintypes.LONG),
                ("mouseData", ctypes.wintypes.DWORD), ("dwFlags", ctypes.wintypes.DWORD),
                ("time", ctypes.wintypes.DWORD),
                ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.wintypes.DWORD), ("mi", _MOUSEINPUT)]


def _mouse_button(down):
    inp = _INPUT(type=_INPUT_MOUSE,
                 mi=_MOUSEINPUT(0, 0, 0, _MOUSEEVENTF_LEFTDOWN if down else _MOUSEEVENTF_LEFTUP, 0, None))
    _user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(inp))


# ---- 游戏窗口识别：规则实现在 window_probe，调用点仍保留原模块属性。----
_GAME_PROCESSES = parse_process_names(DEFAULT_GAME_PROCESS_SPEC)
_parse_process_names = parse_process_names


def set_game_process(name):
    """配置「只认这些 exe 进程的窗口」。空值时退回纯标题匹配。"""
    global _GAME_PROCESSES
    _GAME_PROCESSES = parse_process_names(name)


def _match_basic(w, title_substr, allow_minimized=False):
    """兼容旧入口，并把当前进程白名单显式传给底层规则。"""
    return is_game_window(w, title_substr, _GAME_PROCESSES,
                          allow_minimized=allow_minimized)


def _force_foreground(hwnd, tries=3):
    """把 hwnd 强制切到前台并校验。成功返回 True。

    为什么不直接用 pygetwindow.activate()：它只是 `SetForegroundWindow(hwnd)`，而 Windows 的
    『防焦点抢占』会在前台属于别的窗口/进程时【拒绝】这次调用(返回0)——多开轮转里这极常见，
    结果目标号没真正到前台，随后的点击落在后台号上被吞/点歪（曾导致秘境点「挑战」点到聊天）。
    这里用业界通行的解法：先 ShowWindow+BringWindowToTop，再 AttachThreadInput 把本线程附到
    当前前台线程后 SetForegroundWindow（绕过抢占锁），最后用 GetForegroundWindow 校验、失败重试。"""
    if not hwnd:
        return False
    hwnd = int(hwnd)
    SW_SHOW = 5
    kernel32 = ctypes.windll.kernel32
    cur_tid = kernel32.GetCurrentThreadId()
    for _ in range(max(1, tries)):
        try:
            if int(_user32.GetForegroundWindow() or 0) == hwnd:
                return True
        except Exception:
            pass
        try:
            _user32.ShowWindow(hwnd, SW_SHOW)
            _user32.BringWindowToTop(hwnd)
            fg = _user32.GetForegroundWindow()
            fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
            tgt_tid = _user32.GetWindowThreadProcessId(hwnd, None)
            attached = []
            for tid in (fg_tid, tgt_tid):
                if tid and tid != cur_tid:
                    _user32.AttachThreadInput(cur_tid, tid, True)
                    attached.append(tid)
            _user32.SetForegroundWindow(hwnd)
            _user32.SetActiveWindow(hwnd)
            for tid in attached:
                _user32.AttachThreadInput(cur_tid, tid, False)
        except Exception:
            pass
        time.sleep(0.12)
    try:
        return int(_user32.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


def is_admin():
    """本进程是否有管理员权限。新客户端（requireAdministrator 外壳）高 IL 运行，
    非管理员脚本对其窗口的 SetWindowPos/拖拽缩放/SendInput 都会被 UIPI 静默拒绝。"""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def set_dpi_aware():
    """让脚本按真实像素工作，避免 Win 缩放(125%/150%)导致坐标错位。进程级，调一次即可。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


# ---- 窗口归位（启动登录把每个号摆到屏幕四角）----
_user32.SetWindowPos.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                 ctypes.wintypes.UINT]
_user32.SetWindowPos.restype = ctypes.wintypes.BOOL
# z 序遍历（挖洞前判断自家窗口有没有盖在目标窗口上、以及把自家窗口压到目标窗口下面）：
# 句柄必须声明成 HWND(=void*)，否则 64 位下默认 c_int 会截断句柄。
_user32.GetTopWindow.argtypes = [ctypes.wintypes.HWND]
_user32.GetTopWindow.restype = ctypes.wintypes.HWND
_user32.GetWindow.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
_user32.GetWindow.restype = ctypes.wintypes.HWND
_user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.UINT]
_user32.GetAncestor.restype = ctypes.wintypes.HWND
_user32.WindowFromPoint.argtypes = [ctypes.wintypes.POINT]
_user32.WindowFromPoint.restype = ctypes.wintypes.HWND
_user32.MonitorFromWindow.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.DWORD]
_user32.MonitorFromWindow.restype = ctypes.wintypes.HANDLE
_user32.GetMonitorInfoW.argtypes = [ctypes.wintypes.HANDLE, ctypes.c_void_p]
_user32.GetMonitorInfoW.restype = ctypes.wintypes.BOOL
_user32.SystemParametersInfoW.argtypes = [ctypes.wintypes.UINT, ctypes.wintypes.UINT,
                                          ctypes.c_void_p, ctypes.wintypes.UINT]
_user32.SystemParametersInfoW.restype = ctypes.wintypes.BOOL

_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_GW_HWNDNEXT = 2
_GA_ROOT = 2
_MONITOR_DEFAULTTONEAREST = 0x0002
_SPI_GETWORKAREA = 0x0030

# 四角顺序（用户拍板）：左上 → 右上 → 右下 → 左下；窗口多于 4 个时循环使用。
CORNER_ORDER = ("top_left", "top_right", "bottom_right", "bottom_left")


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.wintypes.DWORD),
                ("rcMonitor", ctypes.wintypes.RECT),
                ("rcWork", ctypes.wintypes.RECT),
                ("dwFlags", ctypes.wintypes.DWORD)]


def foreground_evidence(win):
    """只读核验目标 HWND、前台及几何；失败返回 None，不激活或注入。"""
    try:
        handle = win.hwnd
        hwnd = int(handle() if callable(handle) else handle)
        rect = win.rect()
        if not hwnd or rect is None or not _user32.IsWindow(hwnd):
            return None
        if _user32.IsIconic(hwnd) or int(_user32.GetForegroundWindow() or 0) != hwnd:
            return None
        rect = tuple(int(v) for v in rect)
        if len(rect) != 4 or rect[2] <= 0 or rect[3] <= 0:
            return None
        return hwnd, rect
    except Exception:
        return None


def monitor_work_area(hwnd=None):
    """目标窗口所在显示器的可用工作区 (left, top, right, bottom)，已排除任务栏。

    多显示器下按【窗口所在那块屏】算角，而不是永远用主屏；查不到退回主显示器工作区。
    """
    if hwnd:
        try:
            mon = _user32.MonitorFromWindow(int(hwnd), _MONITOR_DEFAULTTONEAREST)
            if mon:
                info = _MONITORINFO()
                info.cbSize = ctypes.sizeof(_MONITORINFO)
                if _user32.GetMonitorInfoW(mon, ctypes.byref(info)):
                    r = info.rcWork
                    return (int(r.left), int(r.top), int(r.right), int(r.bottom))
        except Exception:
            pass
    try:
        r = ctypes.wintypes.RECT()
        if _user32.SystemParametersInfoW(_SPI_GETWORKAREA, 0, ctypes.byref(r), 0):
            return (int(r.left), int(r.top), int(r.right), int(r.bottom))
    except Exception:
        pass
    return None


def corner_left_top(corner, win_w, win_h, hwnd=None, margin=0):
    """按角名 + 窗口尺寸算出窗口左上角坐标，保证整窗落在该显示器工作区内。

    corner: top_left / top_right / bottom_right / bottom_left（不认得按 top_left）。
    工作区查不到返回 None。窗口比工作区还大时钳到左上角——绝不让标题栏被推到屏幕外拖不回来。
    """
    work = monitor_work_area(hwnd)
    if work is None:
        return None
    left, top, right, bottom = work
    m = max(0, int(margin))
    win_w, win_h = max(1, int(win_w)), max(1, int(win_h))
    x = left + m if corner in ("top_left", "bottom_left") else right - win_w - m
    y = top + m if corner in ("top_left", "top_right") else bottom - win_h - m
    x = max(left + m, min(int(x), right - m - 1))
    y = max(top + m, min(int(y), bottom - m - 1))
    return (int(x), int(y))


def is_own_window(hwnd):
    """该 HWND 是否属于脚本自己（主界面/悬浮日志窗）。

    ⚠ 启动登录是【整屏找图】，而悬浮日志窗是置顶的：它的日志文字里恰好含「开始游戏/进入游戏/
    切换/已有角色」等字样，会被模板匹配当成命中 —— 实测导致脚本把自己的悬浮窗认成游戏窗口并搬走。
    故候选窗口和截屏都必须先排掉本进程的窗口。
    """
    if not hwnd:
        return False
    try:
        pid = ctypes.wintypes.DWORD()
        _user32.GetWindowThreadProcessId(int(hwnd), ctypes.byref(pid))
        return int(pid.value) == os.getpid()
    except Exception:
        return False


def own_window_frames():
    """脚本自身可见窗口 [(hwnd, [left,top,w,h]), ...]，供整屏截图挖洞用（带句柄，便于比 z 序）。

    为什么要带句柄：挖洞只能挖【确实压在目标窗口上面】的自家窗口。按矩形一刀切会把目标窗口
    自己的像素也涂黑 —— 实测就是「小窗和启动器矩形相交时，启动器的『开始游戏』被整块涂黑、
    永远认不出来，把窗口挪开一点就正常」。见 own_window_rects / launch_login._scene。
    """
    out = []
    try:
        wins = _enum_windows("")
    except Exception:
        return out
    for w in wins:
        try:
            hwnd = int(w._hWnd)
            if not is_own_window(hwnd):
                continue
            if w.isMinimized or w.width <= 0 or w.height <= 0:
                continue
            out.append((hwnd, [int(w.left), int(w.top), int(w.width), int(w.height)]))
        except Exception:
            continue
    return out


def own_window_rects():
    """脚本自身可见窗口的屏幕矩形 [[left,top,w,h], ...]（只坐标，见 own_window_frames）。"""
    return [rect for _hwnd, rect in own_window_frames()]


def top_level_z_order(limit=4000):
    """所有顶层窗口的句柄，按 z 序【从前到后】。查不到返回 []。"""
    order = []
    try:
        hwnd = _user32.GetTopWindow(None)
        while hwnd and len(order) < limit:
            order.append(int(hwnd))
            hwnd = _user32.GetWindow(hwnd, _GW_HWNDNEXT)
    except Exception:
        return order
    return order


def is_window_above(hwnd_a, hwnd_b, order=None):
    """a 是否在 z 序里【压在】b 上面（同一个窗口视为 True）。

    用途：截屏挖洞前判断「自家窗口到底有没有盖在目标窗口上」。两个句柄都不在顶层 z 序里
    （例如已销毁）时返回 False——宁可少挖，也不能把目标窗口的真实像素涂黑。
    """
    a, b = int(hwnd_a or 0), int(hwnd_b or 0)
    if not a or not b:
        return False
    if a == b:
        return True
    for hwnd in (order if order is not None else top_level_z_order()):
        hwnd = int(hwnd)
        if hwnd == a:
            return True
        if hwnd == b:
            return False
    return False


def toplevel_hwnd(hwnd):
    """把任意窗口句柄提升成它的【顶层】窗口句柄。Tk 的 winfo_id() 给的不是顶层窗口，
    拿它去比 z 序/压 z 序会落空，故统一先过一遍这个函数。取不到返回 0。"""
    if not hwnd:
        return 0
    try:
        return int(_user32.GetAncestor(int(hwnd), _GA_ROOT) or 0)
    except Exception:
        return 0


def place_below(hwnd, other_hwnd):
    """把 hwnd 压到 other_hwnd【下面】（只改 z 序，不动位置/尺寸/焦点）。成功返回 True。

    用途：脚本自己的窗口绝不能盖住它需要识别的窗口（启动器/游戏号）——盖住就永远认不出来。
    """
    if not hwnd or not other_hwnd:
        return False
    try:
        return bool(_user32.SetWindowPos(int(hwnd), int(other_hwnd), 0, 0, 0, 0,
                                         _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOACTIVATE))
    except Exception:
        return False


def mask_rects(image, base_rect, rects):
    """把 image（其左上角对应屏幕 base_rect[0:2]）里 rects 覆盖的区域涂黑，返回原图。

    纯图像操作、不改坐标映射：只是为了不让脚本自己的窗口出现在整屏匹配里。
    """
    if image is None or not rects:
        return image
    try:
        img_h, img_w = image.shape[:2]
        bx, by = int(base_rect[0]), int(base_rect[1])
        for r in rects:
            x0 = max(0, int(r[0]) - bx)
            y0 = max(0, int(r[1]) - by)
            x1 = min(img_w, int(r[0]) + int(r[2]) - bx)
            y1 = min(img_h, int(r[1]) + int(r[3]) - by)
            if x1 > x0 and y1 > y0:
                image[y0:y1, x0:x1] = 0
    except Exception:
        pass
    return image


def _window_action_stopped():
    """手动窗口操作没有任务会话，任务内的缩放和移动要响应急停。"""
    from .input_session import current_session
    session = current_session()
    return session is not None and session.stop_event.is_set()


class GameWindow:
    """对一个游戏窗口的封装。"""

    def __init__(self, title_substr, offset=(0, 0)):
        self.title_substr = title_substr
        self.offset = tuple(offset)
        self._win = None

    # ---- 查找与激活 ----
    def locate(self):
        """按标题关键字找窗口，找到返回 True。"""
        candidates = []
        for w in _enum_windows(self.title_substr):
            if _match_basic(w, self.title_substr):
                candidates.append(w)
        if not candidates:
            self._win = None
            return False
        candidates.sort(key=lambda x: (not x.isMinimized, x.width * x.height), reverse=True)
        self._win = candidates[0]
        return True

    @property
    def found(self):
        return self._win is not None

    @property
    def title(self):
        return self._win.title if self._win else ""

    def bind(self, win):
        """直接绑定一个已找到的窗口对象（多开枚举用），返回 self。
        绑定后 rect()/activate() 等都作用在这个固定窗口上，不再自动选最大。"""
        self._win = win
        return self

    def rect(self):
        """[left, top, width, height]（屏幕绝对坐标，已叠加 offset）。未定位/窗口已关返回 None。"""
        if not self._win:
            return None
        try:
            return [self._win.left + self.offset[0], self._win.top + self.offset[1],
                    self._win.width, self._win.height]
        except Exception:
            # 绑定的窗口被关闭后，访问 .left/.width 会抛异常（win32 句柄失效）。
            return None

    def activate(self):
        from .input_session import current_session
        session = current_session()
        if session is not None and not session._foreground(self):
            session.invalidate()  # 真正切前台后必须重新截图；同窗无操作激活仍可保留观察
        try:
            ok = self._activate()
        except Exception:
            if session is not None:
                session.activated(self, False)
            raise
        if session is not None:
            session.activated(self, ok)
        return ok

    def normal_size(self):
        """只读正常窗口尺寸；最小化时读取还原矩形，不唤窗。"""
        try:
            if self._win.isMinimized:
                placement = _WINDOWPLACEMENT()
                placement.length = ctypes.sizeof(placement)
                if not _user32.GetWindowPlacement(int(self._win._hWnd), ctypes.byref(placement)):
                    return None
                rect = placement.rcNormalPosition
                size = (rect.right - rect.left, rect.bottom - rect.top)
            else:
                rect = self.rect()
                size = tuple(rect[2:4]) if rect else None
            return size if size and min(size) > 0 else None
        except Exception:
            return None

    def _activate(self):
        """把本窗口切到前台并【校验确实成功】，成功返回 True、失败返回 False。

        关键：多开时若没真正切到前台就点击，点击会落在后台号上被吞/点歪。故这里用 _force_foreground
        （AttachThreadInput 绕过焦点抢占锁 + GetForegroundWindow 校验 + 重试），调用方据返回值决定是否点击。"""
        if not self._win:
            return False
        try:
            if self._win.isMinimized:
                self._win.restore()
                time.sleep(0.15)
        except Exception:
            pass
        try:
            hwnd = self._win._hWnd
        except Exception:
            hwnd = None
        if not hwnd:
            # 拿不到句柄时退回 pygetwindow 的 activate（尽力而为）
            try:
                self._win.activate()
                time.sleep(0.2)
                return True
            except Exception:
                return False
        ok = _force_foreground(hwnd)
        time.sleep(0.15 if ok else 0.05)
        return ok

    # 新标签外壳（MyTabCtrl_x64r.exe）把缩放热区画在客户区【内侧】：实测右下角
    # (right-14..right-2, bottom-14..bottom-2) 命中 HTBOTTOMRIGHT，边中点内侧 0~6px 命中
    # HTLEFT/HTTOP 等。取 -8 稳在双向热区里。
    _GRIP_INSET = 8

    def _drag_resize(self, w, h):
        """一次连续拖动右下角到目标，再按实际尺寸验收。

        MyTabCtrl 锁定内容区比例，外框还包含固定高度的标题栏。拖动以目标
        右下角为终点，不用每帧回报的旧宽高计算下一步，也不把等步长当作停滞。
        """
        if not self._win or _window_action_stopped() or not self.activate():
            return False
        try:
            hwnd = self.hwnd()
            rect = self.rect()
            if not hwnd or not rect or _window_action_stopped():
                return False
            left, top, cw, ch = rect
            if abs(cw - w) <= 4 and abs(ch - h) <= 4:
                return True
            # 窗口偏移只用于截图，拖边要按原生窗口的真实边界。
            x = left - self.offset[0] + cw - self._GRIP_INSET
            y = top - self.offset[1] + ch - self._GRIP_INSET
            dx, dy = w - cw, h - ch
            vx, vy, vw, vh = (_user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))
            if not (vx < x < vx + vw - 1 and vy < y < vy + vh - 1):
                return False

            def active():
                return not _window_action_stopped() and _user32.GetForegroundWindow() == hwnd

            if not active() or not _user32.SetCursorPos(x, y):
                return False
            time.sleep(0.09)
            point = ctypes.wintypes.POINT(x, y)
            if (not active() or self.rect() != rect
                    or toplevel_hwnd(_user32.WindowFromPoint(point)) != hwnd):
                return False
            steps = max(5, min(16, math.ceil(math.hypot(dx, dy) / 45)))
            _mouse_button(True)
            try:
                time.sleep(0.08)
                for n in range(1, steps + 1):
                    if not active():
                        return False
                    t = n / steps
                    fraction = t * t * (3 - 2 * t)
                    px = min(max(x + round(dx * fraction), vx + 1), vx + vw - 2)
                    py = min(max(y + round(dy * fraction), vy + 1), vy + vh - 2)
                    if not _user32.SetCursorPos(px, py):
                        return False
                    time.sleep(0.018)
                time.sleep(0.06)
            finally:
                _mouse_button(False)
            # 部分客户端只在松手后提交最后几帧。
            for _ in range(8):
                if not active():
                    return False
                time.sleep(0.05)
                rr = self.rect()
                if not rr:
                    return False
                if abs(rr[2] - w) <= 4 and abs(rr[3] - h) <= 4:
                    return True
            return False
        except Exception:
            return False

    def resize_to(self, w, h, move_to=None):
        """把窗口尺寸还原到 [w, h]（可选 move_to=(left,top) 一并复位位置）。
        成功(尺寸误差≤4px)返回 True；否则返回 False（窗口失效/不支持自由缩放/档位吸附不到）。

        标签外壳直接拖边，避免程序缩放被外壳回滚。其它窗口优先使用程序缩放。"""
        if not self._win:
            return False
        w, h = int(w), int(h)
        try:
            if self._win.isMinimized:
                self._win.restore()
                time.sleep(0.15)

            def reached():
                rr = self.rect()
                return rr is not None and abs(rr[2] - w) <= 4 and abs(rr[3] - h) <= 4

            if reached():
                return move_to is None or self.move_to(*move_to)
            if _proc_basename(self.hwnd()) != "mytabctrl_x64r.exe":
                try:
                    for _ in range(2):
                        if _window_action_stopped():
                            return False
                        self._win.resizeTo(w, h)
                        if move_to is not None:
                            self._win.moveTo(int(move_to[0]), int(move_to[1]))
                        time.sleep(0.15)
                        if reached():
                            return True
                except Exception:
                    pass

            # 路径二：新标签外壳——拖缩放热区（闭环纠偏）
            if self._drag_resize(w, h):
                if move_to is not None:
                    try:
                        self._win.moveTo(int(move_to[0]), int(move_to[1]))
                    except Exception:
                        pass
                return True
            return False
        except Exception:
            return False

    # ---- 归位到屏幕角落（启动登录统一调完尺寸后再排列）----
    def hwnd(self):
        """窗口句柄（int）；无效返回 0。"""
        try:
            return int(self._win._hWnd) if self._win else 0
        except Exception:
            return 0

    def move_to(self, left, top, tries=3):
        """把窗口左上角移到 (left, top)。位置误差 ≤8px 视为成功。

        新标签外壳会约束【尺寸】但允许【移动】，故 SetWindowPos + pygetwindow 两条路径都试、
        每次读回真实矩形闭环校验（和 resize_to 同一套「假成功」防御）。
        """
        if not self._win:
            return False
        left, top = int(left), int(top)
        for _ in range(max(1, int(tries))):
            if _window_action_stopped():
                return False
            try:
                if self._win.isMinimized:
                    self._win.restore()
                    time.sleep(0.15)
            except Exception:
                pass
            if _window_action_stopped():
                return False
            handle = self.hwnd()
            if handle:
                try:
                    _user32.SetWindowPos(handle, None, left, top, 0, 0,
                                         _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE)
                except Exception:
                    pass
            try:
                self._win.moveTo(left, top)
            except Exception:
                pass
            time.sleep(0.15)
            r = self.rect()
            if r is not None and abs(r[0] - left) <= 8 and abs(r[1] - top) <= 8:
                return True
        return False

    def move_to_corner(self, corner, margin=0):
        """把窗口移到【它所在显示器】工作区的指定角，返回移动后的 [left,top,w,h]，失败返回 None。"""
        r = self.rect()
        if r is None:
            return None
        target = corner_left_top(corner, r[2], r[3], hwnd=self.hwnd(), margin=margin)
        if target is None or not self.move_to(target[0], target[1]):
            return None
        return self.rect()

    # ---- 坐标换算 ----
    def region_to_screen_rect(self, region):
        """窗口内 [x,y,w,h] -> 屏幕绝对 [left,top,w,h]。"""
        r = self.rect()
        if r is None or not region:
            return None
        return [r[0] + region[0], r[1] + region[1], region[2], region[3]]

    def region_center_screen(self, region):
        """窗口内 [x,y,w,h] 的中心点 -> 屏幕绝对 (x,y)。"""
        sr = self.region_to_screen_rect(region)
        if sr is None:
            return None
        return (sr[0] + sr[2] // 2, sr[1] + sr[3] // 2)


# ---- 多窗口枚举与目标选择（多开/选择窗口基础特性）----
def _normal_position(win):
    """返回窗口正常还原后的 (left, top)；取不到时退回当前报告的位置。

    Windows 会把最小化窗口的当前坐标报成屏幕外值。目标窗口配置按摆放位置保存序号，
    因此包含最小化窗口时必须读 rcNormalPosition，才能不打乱原有号序。"""
    try:
        if not win.isMinimized:
            return int(win.left), int(win.top)
        placement = _WINDOWPLACEMENT()
        placement.length = ctypes.sizeof(_WINDOWPLACEMENT)
        hwnd = int(win._hWnd)
        if hwnd and _user32.GetWindowPlacement(hwnd, ctypes.byref(placement)):
            rect = placement.rcNormalPosition
            return int(rect.left), int(rect.top)
    except Exception:
        pass
    try:
        return int(win.left), int(win.top)
    except Exception:
        return (0, 0)


def _window_position_sort_key(win):
    """按窗口正常位置排序，最小化窗口沿用其还原前的位置。"""
    left, top = _normal_position(win)
    return (top // 120, left)


def locate_all(title_substr, offset=(0, 0), max_n=0, include_minimized=False):
    """枚举所有标题含 title_substr 的窗口，按屏幕位置排序后各包一个 GameWindow 返回。

    用于「选择窗口/多开」：用户把多个号并排摆在桌面上，这里把它们稳定地认成 号1/号2/号3…
    排序规则：先按正常还原位置的上边缘分行（每 120px 一带），同一行内按左边缘左→右——
    和肉眼「从左到右数」一致；最小化窗口也沿用其还原前的位置，避免打乱已保存的号序。
    max_n>0 时最多取前 max_n 个。找不到返回空列表。

    include_minimized=False（默认）：滤掉最小化的窗口，供「选择窗口/标定」等需要用户看见窗口的入口使用。
    include_minimized=True：连最小化的一起返回，供运行态检测和任务目标解析使用；任务实际操作前会由
      GameWindow.activate() 还原并置前。此时最小化窗口的尺寸门槛也一并放宽（见 _match_basic）。
    """
    found = []
    for w in _enum_windows(title_substr):
        try:
            if not _match_basic(w, title_substr, allow_minimized=include_minimized):
                continue
            if w.isMinimized and not include_minimized:
                continue
            found.append(w)
        except Exception:
            continue
    found.sort(key=_window_position_sort_key)
    if max_n and max_n > 0:
        found = found[:max_n]
    return [GameWindow(title_substr, offset).bind(w) for w in found]


def locate_desktop_windows(title_substr="", offset=(0, 0), min_size=(200, 160)):
    """枚举所有可见的大型顶层桌面窗口，不按标题或进程名过滤。

    仅用于“启动登录”的启动器标定：官方启动器可与最终游戏窗口使用不同标题/进程，不能走
    locate_all 的游戏白名单。调用者必须在后续用模板确认界面，禁止把此函数用于通用任务点击。
    """
    min_w, min_h = min_size
    found = []
    for w in _enum_windows(""):
        try:
            if w.isMinimized or w.width <= min_w or w.height <= min_h:
                continue
            if not int(w._hWnd):
                continue
            found.append(w)
        except Exception:
            continue
    found.sort(key=position_sort_key)
    return [GameWindow(title_substr, offset).bind(w) for w in found]


def desktop_window_at_point(title_substr, offset, x, y):
    """返回坐标所在的可见桌面窗口；只供启动器标定的相对坐标换算。"""
    cands = []
    for w in locate_desktop_windows(title_substr, offset):
        r = w.rect()
        if r and r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]:
            cands.append((w, r))
    if not cands:
        return None
    try:
        fg = int(_user32.GetForegroundWindow() or 0)
    except Exception:
        fg = 0
    for w, _r in cands:
        try:
            if fg and int(w._win._hWnd) == fg:
                return w
        except Exception:
            pass
    cands.sort(key=lambda wr: wr[1][2] * wr[1][3])
    return cands[0][0]


def wake_all_to_front(title_substr, offset=(0, 0), max_n=0, on_woken=None):
    """把所有游戏窗口（含最小化的）唤到前台：还原最小化 + 强制前置并校验。

    返回 (total, woken)：total=检测到的窗口数，woken=确实切到前台（GetForegroundWindow 校验通过）的窗口数。
    为什么逆序（号N→号1）处理：一次只能有一个前台窗口，最后一个被激活的才留在前台；逆序可让
    「号1」（最左那个）笑到最后，与脚本默认操作的号一致。
    最小化窗口也能被唤醒（locate_all 默认会滤掉最小化窗口，故这里显式 include_minimized=True；
    真正 restore 由 GameWindow.activate 负责）。前台抢占锁由 _force_foreground 绕过。
    """
    wins = locate_all(title_substr, offset, max_n=max_n, include_minimized=True)
    ok = 0
    for w in reversed(wins):
        try:
            if w.activate():
                ok += 1
                if callable(on_woken):
                    on_woken(w)
        except Exception:
            pass
    return (len(wins), ok)


# ---- 关闭所有游戏窗口：强杀游戏进程（见 close_all）----
_PROCESS_TERMINATE = 0x0001
_SYNCHRONIZE = 0x00100000
_WAIT_TIMEOUT = 258
_TH32CS_SNAPPROCESS = 0x00000002
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class _PROCESSENTRY32W(ctypes.Structure):
    """PROCESSENTRY32W：CreateToolhelp32Snapshot 的进程快照条目（只用到 PID 与 exe 名）。"""
    _fields_ = [("dwSize", ctypes.wintypes.DWORD),
                ("cntUsage", ctypes.wintypes.DWORD),
                ("th32ProcessID", ctypes.wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.wintypes.DWORD),
                ("cntThreads", ctypes.wintypes.DWORD),
                ("th32ParentProcessID", ctypes.wintypes.DWORD),
                ("pcPriClassBase", ctypes.wintypes.LONG),
                ("dwFlags", ctypes.wintypes.DWORD),
                ("szExeFile", ctypes.wintypes.WCHAR * 260)]


_kernel32.CreateToolhelp32Snapshot.argtypes = [ctypes.wintypes.DWORD, ctypes.wintypes.DWORD]
_kernel32.CreateToolhelp32Snapshot.restype = ctypes.wintypes.HANDLE
_kernel32.Process32FirstW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_kernel32.Process32FirstW.restype = ctypes.wintypes.BOOL
_kernel32.Process32NextW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
_kernel32.Process32NextW.restype = ctypes.wintypes.BOOL
_kernel32.TerminateProcess.argtypes = [ctypes.wintypes.HANDLE, ctypes.wintypes.UINT]
_kernel32.TerminateProcess.restype = ctypes.wintypes.BOOL
_kernel32.WaitForSingleObject.argtypes = [ctypes.wintypes.HANDLE, ctypes.wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = ctypes.wintypes.DWORD


def game_pids():
    """当前所有「游戏进程」的 PID 集合：exe basename 落在进程白名单 _GAME_PROCESSES 内的全部进程。
    白名单为空（用户清掉了 config.window_process）时返回 None，调用方改用「命中窗口的 PID」。

    为什么不只看窗口：新版客户端一个外壳进程挂一个号，真正的渲染进程(MyGame_x64r.exe)是它
    没有可见顶层窗口的子进程，只按窗口 PID 杀会留下孤儿渲染进程。
    """
    names = _GAME_PROCESSES
    if not names:
        return None
    pids = set()
    snap = _kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE:
        return pids
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        if not _kernel32.Process32FirstW(snap, ctypes.byref(entry)):
            return pids
        while True:
            try:
                if os.path.basename(entry.szExeFile or "").lower() in names:
                    pids.add(int(entry.th32ProcessID))
            except Exception:
                pass
            if not _kernel32.Process32NextW(snap, ctypes.byref(entry)):
                break
    finally:
        _kernel32.CloseHandle(snap)
    return pids


def _window_pids(title_substr, offset=(0, 0)):
    """当前所有游戏窗口（含最小化的）所属进程的 PID 集合。"""
    pids = set()
    for w in locate_all(title_substr, offset, include_minimized=True):
        try:
            pid = ctypes.wintypes.DWORD()
            _user32.GetWindowThreadProcessId(w.hwnd(), ctypes.byref(pid))
            if pid.value:
                pids.add(int(pid.value))
        except Exception:
            continue
    return pids


def _pid_alive(pid):
    """进程是否还在跑：拿 SYNCHRONIZE 句柄 Wait(0) 判定——进程一退出，其句柄立刻置信号。

    ⚠ 别用「OpenProcess 能不能成功」探活：进程已被杀、但系统里还有别的句柄引用着它时，
    OpenProcess 仍会成功（实测：目标已从进程快照里消失，OpenProcess 却一直返回有效句柄），
    于是「关了却说没关」。故这里必须用 WaitForSingleObject。
    """
    hp = _kernel32.OpenProcess(_SYNCHRONIZE | _PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not hp:
        return False
    try:
        return _kernel32.WaitForSingleObject(hp, 0) == _WAIT_TIMEOUT
    finally:
        _kernel32.CloseHandle(hp)


def close_all(title_substr, offset=(0, 0), wait_sec=2.0):
    """最快方式关掉所有游戏窗口：直接结束游戏进程（与任务管理器「结束进程」同一手段）。

    返回 (total, killed)：total=待结束的游戏进程数，killed=确认已退出的进程数。

    为什么强杀、不逐个发 WM_CLOSE：等客户端自己退出要逐窗发消息、还可能弹「确认退出」框
    （关不掉 or 更慢）。用户拍板要「最快」，故 OpenProcess(PROCESS_TERMINATE)+TerminateProcess。
    待杀 PID 取两来源并集：① 白名单进程名枚举到的全部游戏进程（含无窗口的渲染子进程）；
    ② 命中窗口（含最小化）所属 PID——白名单为空时的兜底，保证仍能关掉看得见的号。
    全部 PID 先一次性发完击杀请求（无 sleep、不等回复），再统一 WaitForSingleObject 确认退出，
    故总耗时通常 <1s（只剩「等它真的消失」这一小段）。
    ⚠ 非管理员脚本杀不掉以管理员运行的游戏（OpenProcess 失败）→ killed<total，调用方据此提示提权。
    """
    pids = game_pids()
    pids = (set() if pids is None else set(pids)) | _window_pids(title_substr, offset)
    if not pids:
        return (0, 0)
    handles = []
    for pid in pids:
        try:
            hp = _kernel32.OpenProcess(_PROCESS_TERMINATE | _SYNCHRONIZE, False, int(pid))
            if not hp:
                continue
            handles.append(hp)
            _kernel32.TerminateProcess(hp, 1)
        except Exception:
            pass
    if not handles:
        return (len(pids), 0)          # 一个都打不开：权限不够（游戏以管理员运行时必然如此）
    deadline = time.time() + max(0.0, float(wait_sec))
    killed = 0
    for hp in handles:
        left = max(0, int((deadline - time.time()) * 1000))
        try:
            if _kernel32.WaitForSingleObject(hp, left) == 0:   # WAIT_OBJECT_0 = 已退出
                killed += 1
        except Exception:
            pass
    for hp in handles:
        _kernel32.CloseHandle(hp)
    return (len(pids), killed)


def resolve_targets(title_substr, offset, targets):
    """按 targets 配置从 locate_all 结果里选出要操作的窗口列表（纯函数，供任务与 GUI 共用）。

    targets 结构见 config.DEFAULT_CONFIG["targets"]（「选择窗口」里勾 1 个=单开、勾多个=多开，
    multi 由勾选数量派生）：
      - Qt window_handles：固定启动快照，按句柄及原顺序返回；任一缺失返回 []。
      - Qt selected_hwnds：明确的当前集合，空集合返回 []，不执行旧序号兜底。
      - 单开(multi=False)：返回 [第 single_index 个窗口]（序号越界自动回退 0）。
      - 多开(multi=True) ：按 multi_indices 选子集（空=全部），再按 max_windows 截断。
    找不到任何窗口返回 []。
    """
    targets = targets or {}
    # 任务目标需要把最小化窗口也视作仍存在；真正开始操作前 GameWindow.activate()
    # 会先还原窗口再校验前台，不能因用户暂时最小化而误判窗口已经消失。
    wins = locate_all(title_substr, offset, include_minimized=True)
    # Qt 启动快照必须完整保留顺序；任何目标缺失都不能回退到其它窗口或压缩队长索引。
    if "window_handles" in targets or "selected_hwnds" in targets:
        handles = targets.get("window_handles", targets.get("selected_hwnds", []))
        by_handle = {int(w._win._hWnd): w for w in wins}
        if "window_handles" in targets and any(h not in by_handle for h in handles):
            return []
        return [by_handle[h] for h in handles if h in by_handle]
    if not wins:
        return []
    if targets.get("multi"):
        idxs = targets.get("multi_indices") or list(range(len(wins)))
        sel = [wins[i] for i in idxs if 0 <= i < len(wins)]
        if not sel:                       # 选中的序号全失效 → 兜底用全部
            sel = wins
        cap = targets.get("max_windows", 0)
        if cap and cap > 0:
            sel = sel[:cap]
        return sel
    i = targets.get("single_index", 0)
    if not (isinstance(i, int) and 0 <= i < len(wins)):
        i = 0
    return [wins[i]]


def window_at_point(title_substr, offset, x, y):
    """返回屏幕坐标 (x,y) 落在其内的游戏窗口（标定时按「框在哪个号上」定位参照窗口，不必激活）。
    多个窗口重叠都含该点时，优先当前前台窗口，否则取面积最小（最贴合）的那个。找不到返回 None。"""
    cands = []
    for w in locate_all(title_substr, offset):
        r = w.rect()
        if r and r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]:
            cands.append((w, r))
    if not cands:
        return None
    try:
        fg = int(_user32.GetForegroundWindow() or 0)
    except Exception:
        fg = 0
    if fg:
        for w, _r in cands:
            try:
                if int(w._win._hWnd) == fg:
                    return w
            except Exception:
                pass
    cands.sort(key=lambda wr: wr[1][2] * wr[1][3])   # 面积最小=最贴合
    return cands[0][0]


def restore_targets_size(title_substr, offset, targets, base_size):
    """把当前选中的目标窗口（单开1个/多开多个）逐个还原到 base_size=[w,h]。

    复用 resolve_targets 选窗，保证和任务实际操作的是同一批号。操作每个号前先 activate()
    切前台再 resize。返回 (ok_count, total, actual_sizes)：
      - ok_count : 成功还原(尺寸误差≤4px)的号数
      - total    : 选中的号数
      - actual_sizes : 各号 resize 后的实际 [w,h]（窗口失效为 None），供上层判断是否真生效。
    base_size 非法(空/非两元素)时返回 (0, 0, [])。
    """
    if not base_size or len(base_size) < 2:
        return (0, 0, [])
    w, h = int(base_size[0]), int(base_size[1])
    wins = resolve_targets(title_substr, offset, targets)
    ok = 0
    actual = []
    for win in wins:
        try:
            success = bool(win.activate()) and win.resize_to(w, h)
            r = win.rect()
        except Exception:
            success, r = False, None
        actual.append([r[2], r[3]] if r else None)
        if success:
            ok += 1
    return (ok, len(wins), actual)


# ---- 截图 ----
# mss 用 GDI，srcdc 等句柄存在「线程本地」里：在 A 线程建的实例不能在 B 线程用，
# 否则报 'object has no attribute srcdc'。任务跑在后台线程，故每个线程各持一份。
_tls = threading.local()


def _get_sct():
    sct = getattr(_tls, "sct", None)
    if sct is None:
        sct = _get_mss().mss()
        _tls.sct = sct
    return sct


def grab(rect):
    """截取屏幕矩形 [left, top, w, h]，返回 OpenCV BGR 图像。"""
    from .input_session import current_session
    session = current_session()
    token = session.capture_token() if session is not None else None
    try:
        left, top, w, h = rect
        raw = _get_sct().grab({"left": int(left), "top": int(top),
                               "width": int(w), "height": int(h)})
        np_mod = _get_np()
        cv2_mod = _get_cv2()
        img = np_mod.array(raw)  # BGRA
        result = cv2_mod.cvtColor(img, cv2_mod.COLOR_BGRA2BGR)
    except Exception:
        if session is not None:
            session.invalidate()
        raise
    if session is not None:
        session.observed(token, rect, result is not None)
    return result


# ----------------------------------------------------------------------
# 跨分辨率识别（方案二）：截图在内存里预缩放回「标定基准尺度」+ 坐标反算
# ----------------------------------------------------------------------
# 为什么在这层做：识别前把画面缩回标定时的尺度，模板就能照原样匹配（详见 vision.scaled_threshold 的
# 实测依据）。用户拍板的铁律是【绝不动游戏窗口本身】（也绝不改窗口尺寸来迁就识别），
# 所以这里只在内存里的 numpy 数组上缩放，一个游戏像素都不动。
#
# ⚠ 最容易出 bug 的点（识别对了却点歪）：缩放后的命中坐标是【缩放后画面】的坐标系，
#   必须乘 1/scale 换回当前屏幕坐标。约定：一律走 ScaledScene.to_screen()/
#   ScaledScene.match_local()，别在任务里自己乘。
SIZE_TOL = 4          # 与标定尺寸相差 ≤4px 视为同尺寸（窗口外壳会吸附到档位），不缩放


def _resize(img, w, h):
    """按目标宽高缩放（缩小时 INTER_AREA、放大时 INTER_LINEAR，与 list_row._scaled 一致）。"""
    cv2_mod = _get_cv2()
    interp = cv2_mod.INTER_AREA if (w * h) < (img.shape[1] * img.shape[0]) else cv2_mod.INTER_LINEAR
    return cv2_mod.resize(img, (max(6, int(w)), max(6, int(h))), interpolation=interp)


class ScaledScene:
    """一次截图的「可归一化」包装：懒缩放 + 屏幕坐标反算。任务侧只需：

        sc = win_mod.grab_scene(rect, calib_size)     # calib_size 见 core/calib_profiles.active_size
        m = sc.match_local(tpl, threshold)            # 在【缩放后画面】里匹配（返回缩放后坐标）
        if m: mouse.click(*sc.to_screen(m[0], m[1]))  # 一键换回当前屏幕坐标

    约定（务必遵守，否则会点歪）：
    - match_local 返回的坐标属于【缩放后画面】，只允许经 to_screen() 使用；
    - sc.img / sc.local_rect 也是缩放后坐标系（配 sc.scale）；
    - calib_size=None 或与窗口尺寸一致（±4px）时 scale=1.0、img 就是原图、坐标原样，
      与「直接 grab() + vision.match()」逐字节等价（零回归）。
    """

    __slots__ = ("_rect", "_calib", "_img", "_norm", "_scale")

    def __init__(self, rect, calib_size=None, img=None):
        self._rect = [int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])]
        self._calib = [int(calib_size[0]), int(calib_size[1])] if calib_size and len(calib_size) >= 2 else None
        self._img = img
        self._norm = None          # 缩放后的缓存图（懒算一次，别每次访问重采样）
        self._scale = self._compute_scale()

    # ---- 基本属性 ----
    @property
    def screen_rect(self):
        """截图时用的屏幕矩形 [left,top,w,h]（当前尺寸，未缩放）。"""
        return list(self._rect)

    @property
    def scale(self):
        """「标定基准尺寸 ÷ 当前窗口尺寸」的缩放比（几何平均，抗单维误差）。
        =1.0 表示不需要归一化（尺寸一致或没标定过）。"""
        return self._scale

    @property
    def normalized(self):
        """是否真的做了预缩放（scale 明显偏离 1）。"""
        return abs(self._scale - 1.0) >= 0.02

    # ---- 图像（懒加载：第一次访问才截图/缩放，只用坐标不算的场景不付截图代价）----
    def _compute_scale(self):
        if not self._calib:
            return 1.0
        w, h, bw, bh = self._rect[2], self._rect[3], self._calib[0], self._calib[1]
        if w <= 0 or h <= 0 or bw <= 0 or bh <= 0:
            return 1.0
        if abs(w - bw) <= SIZE_TOL and abs(h - bh) <= SIZE_TOL:
            return 1.0
        scale = max(0.5, min(2.0, math.sqrt((bw / w) * (bh / h))))
        # 未重采样时，所有坐标和阈值都必须按恒等变换处理。
        return 1.0 if abs(scale - 1.0) < 0.02 else scale

    def _image_size(self):
        if self._img is not None:
            h, w = self._img.shape[:2]
            return w, h
        return self._rect[2], self._rect[3]

    def _target_size(self):
        w, h = self._image_size()
        if not self.normalized:
            return w, h
        return max(6, int(round(w * self._scale))), max(6, int(round(h * self._scale)))

    def _axis_scales(self):
        """取整后的真实逐轴变换；坐标换算不触发截图。"""
        w, h = self._image_size()
        nw, nh = self._target_size()
        return nw / float(w), nh / float(h)

    @property
    def raw_image(self):
        """同一帧的未缩放截图，供不同尺寸组的模板共用。"""
        if self._img is None:
            self._img = grab(self._rect)
        return self._img

    @property
    def img(self):
        """要拿去匹配的画面：需要归一化时是【预缩放回基准尺度】的图，否则就是原始截图。
        缩放结果缓存一次（同一张场景常被多个模板反复匹配，别每次访问都重采样）。"""
        image = self.raw_image
        if not self.normalized:
            return image
        if self._norm is None:
            self._norm = _resize(self._img, *self._target_size())
        return self._norm

    @property
    def local_rect(self):
        """缩放后画面在原屏幕矩形内的比例矩形：[x, y, w, h]（x/y 恒为 0，尺寸按 scale）。
        仅供绘制/调试；坐标换算一律用 to_screen()。"""
        w, h = self._target_size()
        return [0, 0, w, h]

    # ---- 坐标换算（唯一出口）----
    def to_screen(self, x, y):
        """把【缩放后画面】里的点换回当前屏幕绝对坐标。"""
        if x is None or y is None:
            return None
        sx, sy = self._axis_scales()
        return (self._rect[0] + int(round(x / sx)), self._rect[1] + int(round(y / sy)))

    def to_screen_box(self, box):
        """把缩放后坐标系里的 [x,y,w,h] 换回屏幕绝对 [left,top,w,h]。"""
        if not box:
            return None
        sx, sy = self._axis_scales()
        return [self._rect[0] + int(round(box[0] / sx)), self._rect[1] + int(round(box[1] / sy)),
                int(round(box[2] / sx)), int(round(box[3] / sy))]

    # ---- 匹配（阈值按 scale 动态放宽，见 vision.scaled_threshold）----
    def match(self, template_bgr, threshold):
        """在【缩放后画面】里匹配模板；命中返回缩放后坐标 (cx, cy, score)，否则 None。
        ⚠ 拿去点击前必须 to_screen()。"""
        return _get_vision().match_scaled(self.img, template_bgr, threshold, 1.0 / self._scale)


def grab_scene(rect, calib_size=None):
    """截取屏幕矩形，返回可归一化坐标的 ScaledScene（识别 + 点击坐标一次搞定，见 ScaledScene 约定）。
    calib_size 传「激活尺寸组的尺寸」（core/calib_profiles.active_size）；None=不归一化（同旧行为）。"""
    return ScaledScene(rect, calib_size)
