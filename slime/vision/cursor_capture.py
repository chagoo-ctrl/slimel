"""抓取系统鼠标光标图案（Windows）。

方案：GetCursorInfo 拿到当前光标句柄 → GetIconInfo 拿到原生彩色位图
hbmColor（32 位带 alpha）→ GetDIBits 直接读像素转 QPixmap。
相比 DrawIconEx 画到固定 32×32 DIB：
  - 原生分辨率（高 DPI 光标可能是 48/64px，不会被压糊）
  - alpha 通道直接来自位图，透明背景干净
  - 按句柄缓存，光标图案没变就零开销
老式单色/低色深光标（hbmColor 为空或非 32 位）回退到 DrawIconEx。
非 Windows 平台返回 None。
"""

from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes
from typing import Any, Optional, Tuple

from PySide6.QtGui import QImage, QPixmap

# 句柄缓存：{hCursor: (QPixmap, hs_x, hs_y)}
# 光标句柄种类有限（箭头/文本/手型/等待等），但长时间运行切换大量光标后
# 仍会缓慢增长。设上限，超过时清空（简单策略，光标图案会重新抓取一次）。
_cache: dict = {}
_last_handle = None
_CACHE_MAX = 64

# 高 DPI 缩放比（首次抓取时初始化）；None 表示尚未检测
_dpr = None


def _setup_prototypes(user32: Any, gdi32: Any) -> None:
    """显式声明 Win32 函数签名（64 位安全，避免 ctypes 默认 c_int 截断句柄）。"""
    user32.GetCursorInfo.argtypes = [ctypes.c_void_p]
    user32.GetCursorInfo.restype = wintypes.BOOL
    user32.GetIconInfo.argtypes = [wintypes.HICON, ctypes.c_void_p]
    user32.GetIconInfo.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.DrawIconEx.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HICON,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
        wintypes.HBRUSH,
        wintypes.UINT,
    ]
    user32.DrawIconEx.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.GetDeviceCaps.restype = ctypes.c_int

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC,
        ctypes.c_void_p,
        wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p),
        wintypes.HANDLE,
        wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL
    gdi32.GetObjectW.argtypes = [wintypes.HGDIOBJ, ctypes.c_int, ctypes.c_void_p]
    gdi32.GetObjectW.restype = ctypes.c_int
    gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.UINT,
    ]
    gdi32.GetDIBits.restype = ctypes.c_int


class CURSORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hCursor", wintypes.HICON),
        ("ptScreenPos", wintypes.POINT),
    ]


class ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wintypes.BOOL),
        ("xHotspot", wintypes.DWORD),
        ("yHotspot", wintypes.DWORD),
        ("hbmMask", wintypes.HBITMAP),
        ("hbmColor", wintypes.HBITMAP),
    ]


class BITMAP(ctypes.Structure):
    _fields_ = [
        ("bmType", wintypes.LONG),
        ("bmWidth", wintypes.LONG),
        ("bmHeight", wintypes.LONG),
        ("bmWidthBytes", wintypes.LONG),
        ("bmPlanes", wintypes.WORD),
        ("bmBitsPixel", wintypes.WORD),
        ("bmBits", ctypes.c_void_p),
    ]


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


def _bmp_to_pixmap_getdibits(gdi32: Any, user32: Any, hbm: int) -> Optional[QPixmap]:
    """用 GetDIBits 直接从 32 位彩色位图读像素，返回 QPixmap。"""
    bm = BITMAP()
    if not gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm)):
        return None
    if bm.bmBitsPixel != 32 or bm.bmWidth <= 0 or bm.bmHeight <= 0:
        return None  # 非 32 位位图，交给 DrawIconEx 回退

    w, h = int(bm.bmWidth), int(bm.bmHeight)
    bih = BITMAPINFOHEADER()
    bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bih.biWidth = w
    bih.biHeight = -h  # top-down，和 QImage 行序一致
    bih.biPlanes = 1
    bih.biBitCount = 32
    bih.biCompression = 0  # BI_RGB

    buf = ctypes.create_string_buffer(w * h * 4)
    hdc = user32.GetDC(None)
    try:
        copied = gdi32.GetDIBits(hdc, hbm, 0, h, buf, ctypes.byref(bih), 0)  # DIB_RGB_COLORS=0
    finally:
        user32.ReleaseDC(None, hdc)
    if copied == 0:
        return None

    img = QImage(buf, w, h, w * 4, QImage.Format.Format_ARGB32)  # type: ignore[call-overload]  # ctypes/Popen 动态缓冲
    return QPixmap.fromImage(img.copy())  # copy 脱离临时 buffer


def _bmp_to_pixmap_drawicon(user32: Any, gdi32: Any, hCursor: int) -> Optional[QPixmap]:
    """回退方案：DrawIconEx 画到 32 位 DIB（兼容老式单色光标）。"""
    cx = user32.GetSystemMetrics(13) or 32  # SM_CXCURSOR
    cy = user32.GetSystemMetrics(14) or 32  # SM_CYCURSOR

    hdc_screen = user32.GetDC(None)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbm = None
    old = None
    try:
        bih = BITMAPINFOHEADER()
        bih.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bih.biWidth = cx
        bih.biHeight = -cy
        bih.biPlanes = 1
        bih.biBitCount = 32
        bih.biCompression = 0

        bits = ctypes.c_void_p()
        hbm = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bih), 0, ctypes.byref(bits), None, 0)
        if not hbm or not bits.value:
            return None
        ctypes.memset(bits, 0, cx * cy * 4)

        old = gdi32.SelectObject(hdc_mem, hbm)
        user32.DrawIconEx(hdc_mem, 0, 0, hCursor, cx, cy, 0, None, 0x0003)
        gdi32.SelectObject(hdc_mem, old)
        old = None

        img = QImage(bits, cx, cy, cx * 4, QImage.Format.Format_ARGB32)  # type: ignore[call-overload]  # ctypes/Popen 动态缓冲
        return QPixmap.fromImage(img.copy())
    finally:
        if old is not None:
            gdi32.SelectObject(hdc_mem, old)
        if hbm is not None:
            gdi32.DeleteObject(hbm)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        if hdc_screen:
            user32.ReleaseDC(None, hdc_screen)


def _get_dpi_scale(user32: Any, gdi32: Any) -> float:
    """获取系统 DPI 缩放比（相对 96 DPI），用于把物理像素光标位图归一化到
    逻辑像素。高 DPI 屏幕（125%/150%）下 GetDIBits 返回的 hbmColor 是物理
    像素尺寸，不缩放会导致光标倒影偏大。"""
    global _dpr
    if _dpr is not None:
        return _dpr
    try:
        hdc = user32.GetDC(None)
        try:
            dpi = gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        finally:
            user32.ReleaseDC(None, hdc)
        _dpr = dpi / 96.0 if dpi and dpi > 0 else 1.0
    except Exception:
        _dpr = 1.0
    return _dpr


def get_system_cursor() -> Optional[Tuple[QPixmap, int, int]]:
    """返回 (QPixmap, hotspot_x, hotspot_y) 或 None。
    QPixmap 为光标原生分辨率，绘制到内部画布时需除以 pixel_scale。
    结果按光标句柄缓存，光标图案没变时直接返回缓存。
    高 DPI 屏幕上位图与热点均缩放到 96 DPI 逻辑像素。
    """
    global _last_handle

    if sys.platform != "win32":
        return None

    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    _setup_prototypes(user32, gdi32)

    ci = CURSORINFO()
    ci.cbSize = ctypes.sizeof(CURSORINFO)
    if not user32.GetCursorInfo(ctypes.byref(ci)):
        return None
    if ci.flags != 1:  # 光标隐藏
        return None

    hCursor = ci.hCursor
    # 句柄没变 → 返回缓存
    if hCursor == _last_handle and hCursor in _cache:
        return _cache[hCursor]

    ii = ICONINFO()
    if not user32.GetIconInfo(hCursor, ctypes.byref(ii)):
        return None
    hs_x, hs_y = int(ii.xHotspot), int(ii.yHotspot)

    pm = None
    try:
        # 优先：直接从 32 位彩色位图拿原生分辨率 + alpha
        if ii.hbmColor:
            pm = _bmp_to_pixmap_getdibits(gdi32, user32, ii.hbmColor)
        # 回退：DrawIconEx（单色/低色深光标）
        if pm is None:
            pm = _bmp_to_pixmap_drawicon(user32, gdi32, hCursor)
    finally:
        if ii.hbmMask:
            gdi32.DeleteObject(ii.hbmMask)
        if ii.hbmColor:
            gdi32.DeleteObject(ii.hbmColor)

    if pm is None:
        return None

    # 高 DPI 归一化：物理像素 → 96 DPI 逻辑像素（位图与热点同比例缩放）
    dpr = _get_dpi_scale(user32, gdi32)
    if dpr > 1.01:
        from PySide6.QtCore import Qt

        nw = max(1, int(round(pm.width() / dpr)))
        nh = max(1, int(round(pm.height() / dpr)))
        pm = pm.scaled(nw, nh, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        hs_x = int(round(hs_x / dpr))
        hs_y = int(round(hs_y / dpr))
    # 缓存上限保护：超过则清空（光标种类有限，重建开销可忽略）
    if len(_cache) >= _CACHE_MAX:
        _cache.clear()
    _cache[hCursor] = (pm, hs_x, hs_y)
    _last_handle = hCursor
    return pm, hs_x, hs_y
