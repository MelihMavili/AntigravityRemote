"""Zero-dependency Windows desktop window & screen capture via Win32 API.

Uses Python standard library only (ctypes, struct, zlib) so no extra pip
dependencies or CVE surface are added to requirements.txt.

Note: On Windows 11, desktop/window capture (BitBlt / PrintWindow) requires
an unlocked desktop session; while the screen is locked (Win+L), Windows DWM
suspends desktop rendering and captures may appear black.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import zlib
from typing import Any

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32

    # Make coordinates DPI-aware on Windows 10/11
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

    # Win32 constants
    SRCCOPY = 0x00CC0020
    DIB_RGB_COLORS = 0
    BI_RGB = 0
    PW_RENDERFULLCONTENT = 0x00000002
    SM_CXSCREEN = 0
    SM_CYSCREEN = 1

    # Explicit 64-bit safe prototypes
    user32.GetDesktopWindow.restype = wintypes.HWND
    user32.GetWindowDC.argtypes = [wintypes.HWND]
    user32.GetWindowDC.restype = wintypes.HDC
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    user32.PrintWindow.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    gdi32.BitBlt.restype = wintypes.BOOL
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL


    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]


    class BITMAPINFO(ctypes.Structure):
        _fields_ = [
            ("bmiHeader", BITMAPINFOHEADER),
            ("bmiColors", wintypes.DWORD * 3),
        ]


    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(BITMAPINFO),
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int

    _ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [_ENUM_WINDOWS_PROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

_IGNORED_TITLES = {
    "Program Manager",
    "Windows Input Experience",
    "Microsoft Text Input Application",
}


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _encode_bgra_to_png(raw_bgra: bytearray, width: int, height: int) -> bytes:
    """Fast pure-Python PNG encoder from top-down 32-bit BGRA buffer."""
    # Swap B and R channels in-place (C-speed slice ops) and force opaque alpha
    raw_bgra[0::4], raw_bgra[2::4] = raw_bgra[2::4], raw_bgra[0::4]
    raw_bgra[3::4] = b"\xff" * (width * height)

    stride = width * 4
    rows = bytearray((stride + 1) * height)
    dst_stride = stride + 1
    mv_src = memoryview(raw_bgra)
    mv_dst = memoryview(rows)
    for y in range(height):
        src_off = y * stride
        dst_off = y * dst_stride
        mv_dst[dst_off] = 0  # Filter type 0 (None)
        mv_dst[dst_off + 1 : dst_off + dst_stride] = mv_src[src_off : src_off + stride]

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    compressed = zlib.compress(bytes(rows), level=1)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", compressed)
        + _png_chunk(b"IEND", b"")
    )


def _bitmap_to_png(mem_dc: int, hbitmap: int, width: int, height: int) -> bytes:
    bmi = BITMAPINFO()
    bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.bmiHeader.biWidth = width
    bmi.bmiHeader.biHeight = -height  # Top-down DIB
    bmi.bmiHeader.biPlanes = 1
    bmi.bmiHeader.biBitCount = 32
    bmi.bmiHeader.biCompression = BI_RGB

    buf = bytearray(width * height * 4)
    c_buf = (ctypes.c_ubyte * len(buf)).from_buffer(buf)
    lines = gdi32.GetDIBits(
        mem_dc, hbitmap, 0, height, c_buf, ctypes.byref(bmi), DIB_RGB_COLORS
    )
    if lines == 0:
        raise RuntimeError("Win32 GetDIBits failed to read pixel buffer")
    return _encode_bgra_to_png(buf, width, height)


def list_windows() -> list[dict[str, Any]]:
    """List visible top-level desktop windows with non-empty titles."""
    if not IS_WINDOWS:
        return []
    windows: list[dict[str, Any]] = []

    def _callback(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if not title or title in _IGNORED_TITLES:
            return True

        rect = wintypes.RECT()
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return True
        width = rect.right - rect.left
        height = rect.bottom - rect.top
        if width < 80 or height < 50:
            return True

        windows.append(
            {
                "hwnd": int(hwnd),
                "title": title[:120],
                "width": int(width),
                "height": int(height),
            }
        )
        return True

    user32.EnumWindows(_ENUM_WINDOWS_PROC(_callback), 0)
    return windows


def capture_window(hwnd: int) -> bytes:
    """Capture a specific Windows desktop window by HWND as PNG bytes."""
    if not IS_WINDOWS:
        raise NotImplementedError(
            "Desktop window capture is currently Windows-only; use Antigravity IDE (CDP) on Linux/macOS."
        )
    if not isinstance(hwnd, int) or hwnd <= 0:
        raise ValueError("Invalid window handle (hwnd)")
    if not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd):
        raise ValueError("Target window is closed or not visible")
    if user32.IsIconic(hwnd):
        raise ValueError("Target window is minimized; restore it to capture")

    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        raise RuntimeError("Failed to get window bounds")
    width = rect.right - rect.left
    height = rect.bottom - rect.top
    if width <= 0 or height <= 0:
        raise ValueError("Target window has zero size")

    win_dc = user32.GetWindowDC(hwnd)
    if not win_dc:
        raise RuntimeError("Failed to acquire window DC")
    mem_dc = gdi32.CreateCompatibleDC(win_dc)
    hbitmap = gdi32.CreateCompatibleBitmap(win_dc, width, height)
    old_obj = gdi32.SelectObject(mem_dc, hbitmap)
    try:
        # PW_RENDERFULLCONTENT works for DWM/Tkinter/Electron/hardware-accelerated apps
        ok = user32.PrintWindow(hwnd, mem_dc, PW_RENDERFULLCONTENT)
        if not ok:
            ok = user32.PrintWindow(hwnd, mem_dc, 0)
        if not ok:
            gdi32.BitBlt(mem_dc, 0, 0, width, height, win_dc, 0, 0, SRCCOPY)
        return _bitmap_to_png(mem_dc, hbitmap, width, height)
    finally:
        gdi32.SelectObject(mem_dc, old_obj)
        gdi32.DeleteObject(hbitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, win_dc)


def capture_fullscreen() -> bytes:
    """Capture the primary Windows desktop monitor as PNG bytes."""
    if not IS_WINDOWS:
        raise NotImplementedError(
            "Full desktop capture is currently Windows-only; use Antigravity IDE (CDP) on Linux/macOS."
        )
    width = int(user32.GetSystemMetrics(SM_CXSCREEN))
    height = int(user32.GetSystemMetrics(SM_CYSCREEN))
    if width <= 0 or height <= 0:
        raise RuntimeError("Unable to determine screen dimensions")

    screen_dc = user32.GetDC(0)
    if not screen_dc:
        raise RuntimeError("Failed to acquire screen DC")
    mem_dc = gdi32.CreateCompatibleDC(screen_dc)
    hbitmap = gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    old_obj = gdi32.SelectObject(mem_dc, hbitmap)
    try:
        if not gdi32.BitBlt(mem_dc, 0, 0, width, height, screen_dc, 0, 0, SRCCOPY):
            raise RuntimeError("BitBlt screen capture failed")
        return _bitmap_to_png(mem_dc, hbitmap, width, height)
    finally:
        gdi32.SelectObject(mem_dc, old_obj)
        gdi32.DeleteObject(hbitmap)
        gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(0, screen_dc)
