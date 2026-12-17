"""屏幕抓帧：为伪折射提供球后的屏幕画面，未来可复用于录屏。

设计要点
--------
- 独立模块，不依赖 renderer / physics；主窗口持有一个实例即可。
- 降频抓帧（默认 100ms），缓存最新一帧 QPixmap 及其屏幕几何，渲染时按需裁剪。
- 排除自身窗口（避免反馈循环）有两种模式：
  * 'affinity'（Windows 10 2004+ 推荐）：启动时一次性设置
    SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)，窗口在屏幕上照常显示，
    但对所有抓屏 API（BitBlt / DXGI / WGC / 系统截图）不可见，零闪烁。
    副作用：用户手动截图也截不到球；可用 set_excluded(False) 临时关闭。
  * 'opacity'（旧系统 / 跨平台回退）：每次抓帧瞬间 setWindowOpacity(0) +
    processEvents，抓完恢复；可能有极轻微闪烁。
- 已知系统限制（0.1.29 起处理）：Win10（如 19045）不支持对「逐像素透明分层窗口」
  （WS_EX_LAYERED，即 WA_TranslucentBackground 窗口）设置 affinity，固定返回错误码 8
  （错误码有误导性，并非内存不足）；Win11 已修复。此时按 capture_fallback_on_unsupported：
  * 'off'（默认，安全降级）：不抓帧、窗口全程可见，杜绝闪烁（本版本默认行为）；
  * 'opacity'：保留旧的回退行为。
- 实验性顺序 hack（capture_affinity_hack，默认关闭）：临时移除 WS_EX_LAYERED → 设置
  affinity → 恢复，让 Win10 分层窗口也能成功排除、保留折射；_ensure_affinity 在每次
  抓帧前自愈窗口重建导致的 affinity 丢失。
- 后端可替换：未来接 Windows Graphics Capture（windows-capture 库）做高性能
  连续抓帧 / 视频录制时，新增一个 Backend 即可，对外接口不变。
"""
from __future__ import annotations

import sys
import logging
from PySide6.QtCore import QObject, QTimer, QRect, Qt, QEventLoop
# Layer0 叶子禁止依赖 QtWidgets：本模块只用 screenAt / primaryScreen /
# platformName / processEvents，这些在 QGuiApplication（QApplication 父类）
# 上都有，故从 QtGui 取，保持 capture 为零 QtWidgets 依赖的叶子模块。
from PySide6.QtGui import QGuiApplication, QPixmap
from typing import TYPE_CHECKING, Optional, Tuple
if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

# Windows SetWindowDisplayAffinity 常量
_WDA_NONE = 0x00000000
_WDA_EXCLUDEFROMCAPTURE = 0x00000011

_logger = logging.getLogger(__name__)


class ScreenCapture(QObject):
    """降频抓屏并缓存最新帧。

    参数
    ----
    window : QWidget
        需要从抓屏中排除的自身窗口。
    interval_ms : int
        抓帧间隔（毫秒），折射用 100ms 足够。
    mode : str
        'affinity' | 'opacity' | 'off'。非 Windows 强制 'opacity'。
    """

    def __init__(self, window: "QWidget", interval_ms: int = 100,
                 mode: str = "affinity") -> None:
        super().__init__()
        self._window = window
        self._interval = interval_ms
        # 非 Windows 没有 SetWindowDisplayAffinity，强制回退
        self._requested_mode = mode
        self._mode = mode if sys.platform == "win32" else (
            "opacity" if mode != "off" else "off")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._grab)
        self._frame = None          # QPixmap，最新一帧
        self._frame_geo = None      # QRect，该帧对应的屏幕全局几何
        self._affinity_ok = False   # affinity 是否成功启用
        self._unsupported_reason: Optional[str] = None  # affinity 不被系统支持的原因

    def _cfg_value(self, key: str, default):
        """经宿主窗口的 cfg 安全读取配置；独立使用/测试无 cfg 时回退默认值。"""
        cfg = getattr(self._window, "cfg", None)
        if cfg is None:
            return default
        return getattr(cfg, key, default)

    # ---------- 对外只读状态 ----------
    @property
    def affinity_ok(self) -> bool:
        return self._affinity_ok

    @property
    def effective_mode(self) -> str:
        """实际生效模式：affinity 失败安全降级后可能与请求模式不同。"""
        return self._mode

    @property
    def unsupported_reason(self) -> Optional[str]:
        return self._unsupported_reason

    # ---------- 生命周期 ----------
    def start(self) -> None:
        if self._mode == "off":
            return
        # offscreen 平台没有真实屏幕，抓帧无意义
        if QGuiApplication.platformName() in ("offscreen", "minimal"):
            return
        if self._mode == "affinity":
            # 实验性顺序 hack（默认关闭）优先，否则走常规 affinity
            if self._cfg_value("capture_affinity_hack", False):
                self._affinity_ok = self._apply_affinity_order_hack()
            else:
                self._affinity_ok = self._set_affinity(True)
            if not self._affinity_ok:
                # 系统不支持：如 Win10 逐像素分层窗口（错误码 8，非真内存不足）
                self._unsupported_reason = (
                    "SetWindowDisplayAffinity rejected on this window "
                    "(e.g. Win10 per-pixel layered window, error 8)")
                if self._cfg_value(
                        "capture_fallback_on_unsupported", "off") == "opacity":
                    # 旧行为：回退 opacity，可能有轻微闪烁
                    self._mode = "opacity"
                else:
                    # 安全降级：不抓帧、窗口保持可见，从源头杜绝闪烁
                    self._mode = "off"
                    _logger.warning(
                        "Screen capture affinity unavailable; safe fallback to "
                        "off (no flicker). Reason: %s", self._unsupported_reason)
                    return
        self._timer.start(self._interval)
        self._grab()  # 立即抓一帧，避免开局空白

    def stop(self) -> None:
        self._timer.stop()
        if self._affinity_ok:
            self._set_affinity(False)
            self._affinity_ok = False

    def set_excluded(self, exclude: bool) -> None:
        """运行时开关 affinity（例如用户要截图时临时 False）。"""
        if self._mode == "affinity":
            self._affinity_ok = self._set_affinity(exclude)

    # ---------- 取帧 ----------
    def latest(self) -> Tuple[Optional["QPixmap"], Optional[QRect]]:
        """返回 (QPixmap | None, QRect | None)。"""
        return self._frame, self._frame_geo

    def sample_global(self, rect: QRect) -> Optional["QPixmap"]:
        """从最新帧裁剪一块全局坐标区域，返回 QPixmap 或 None。"""
        if not self._frame or self._frame_geo is None:
            return None
        g = self._frame_geo
        x = rect.x() - g.x()
        y = rect.y() - g.y()
        w = rect.width()
        h = rect.height()
        # 裁剪到帧范围内（球可能部分在屏幕外）
        if x < 0:
            w += x
            x = 0
        if y < 0:
            h += y
            y = 0
        w = min(w, self._frame.width() - x)
        h = min(h, self._frame.height() - y)
        if w <= 0 or h <= 0:
            return None
        return self._frame.copy(x, y, w, h)

    # ---------- 内部 ----------
    def _set_affinity(self, exclude: bool) -> bool:
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            # 64 位 Windows 上 HWND 是指针宽度，必须声明 argtypes，
            # 否则 ctypes 默认按 c_int(32位) 传参会截断/溢出
            if not getattr(user32, "_slime_proto_set", False):
                user32.SetWindowDisplayAffinity.argtypes = [
                    wintypes.HWND, wintypes.DWORD]
                user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
                user32._slime_proto_set = True
            hwnd = int(self._window.winId())
            val = _WDA_EXCLUDEFROMCAPTURE if exclude else _WDA_NONE
            ok = user32.SetWindowDisplayAffinity(hwnd, val)
            return bool(ok)
        except Exception:
            return False

    def _apply_affinity_order_hack(self) -> bool:
        """实验性（P1）：Win10 逐像素分层窗口无法直接设 affinity（错误码 8）。
        临时移除 WS_EX_LAYERED → 设置 EXCLUDE → 恢复 LAYERED，使 affinity 生效。
        仅 Windows；成功并读回验证返回 True，异常/失败返回 False 由上层安全降级。"""
        if sys.platform != "win32":
            return False
        try:
            import ctypes
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.GetWindowLongW.argtypes = [
                ctypes.wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [
                ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long
            user32.SetWindowDisplayAffinity.argtypes = [
                ctypes.wintypes.HWND, ctypes.wintypes.DWORD]
            user32.SetWindowDisplayAffinity.restype = ctypes.wintypes.BOOL
            user32.GetWindowDisplayAffinity.argtypes = [
                ctypes.wintypes.HWND,
                ctypes.POINTER(ctypes.wintypes.DWORD)]
            user32.GetWindowDisplayAffinity.restype = ctypes.wintypes.BOOL
            user32.SetWindowPos.argtypes = [
                ctypes.wintypes.HWND, ctypes.wintypes.HWND,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.wintypes.UINT]
            user32.SetWindowPos.restype = ctypes.wintypes.BOOL

            GWL_EXSTYLE, WS_EX_LAYERED = -20, 0x00080000
            # NOMOVE|NOSIZE|NOZORDER|FRAMECHANGED：让样式更改立即生效
            FRAME_FLAGS = 0x2 | 0x1 | 0x4 | 0x20
            hwnd = int(self._window.winId())
            ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            if not (ex & WS_EX_LAYERED):
                return self._set_affinity(True)

            def _frame_changed():
                user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, FRAME_FLAGS)

            try:
                # 1) 移除分层样式并刷新，使其真正生效
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex & ~WS_EX_LAYERED)
                _frame_changed()
                # 2) 此时窗口已非 layered，系统允许设置排除
                ctypes.set_last_error(0)
                set_ok = user32.SetWindowDisplayAffinity(
                    hwnd, _WDA_EXCLUDEFROMCAPTURE)
            finally:
                # 3) 无论成败都恢复分层样式并刷新，避免窗口停留在非透明状态
                ex2 = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(hwnd, GWL_EXSTYLE, ex2 | WS_EX_LAYERED)
                _frame_changed()
            if not set_ok:
                return False
            rb = ctypes.wintypes.DWORD(0)
            user32.GetWindowDisplayAffinity(hwnd, ctypes.byref(rb))
            return rb.value == _WDA_EXCLUDEFROMCAPTURE
        except Exception:
            _logger.debug("affinity order hack failed", exc_info=True)
            return False

    def _read_affinity(self) -> Optional[int]:
        """读回当前窗口的 display affinity；异常返回 None。"""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            user32.GetWindowDisplayAffinity.argtypes = [
                ctypes.wintypes.HWND,
                ctypes.POINTER(ctypes.wintypes.DWORD)]
            rb = ctypes.wintypes.DWORD(0)
            user32.GetWindowDisplayAffinity(
                int(self._window.winId()), ctypes.byref(rb))
            return rb.value
        except Exception:
            _logger.debug("read affinity failed", exc_info=True)
            return None

    def _ensure_affinity(self) -> None:
        """抓帧前确认窗口仍处于排除状态；Qt 重建原生窗口后重新应用（自愈）。
        若无法恢复则安全降级为 off，避免反馈循环与闪烁。读不到时不擅动。"""
        if self._mode != "affinity" or not self._affinity_ok:
            return
        current = self._read_affinity()
        if current is None:
            return
        if current != _WDA_EXCLUDEFROMCAPTURE:
            if self._cfg_value("capture_affinity_hack", False):
                self._affinity_ok = self._apply_affinity_order_hack()
            else:
                self._affinity_ok = self._set_affinity(True)
            if not self._affinity_ok:
                self._timer.stop()
                self._mode = "off"
                self._unsupported_reason = (
                    "affinity lost after window recreate; safe off")
                _logger.warning(self._unsupported_reason)

    def _grab(self) -> None:
        self._ensure_affinity()
        if self._mode == "off":
            return
        screen = (QGuiApplication.screenAt(self._window.geometry().center())
                  or QGuiApplication.primaryScreen())
        if screen is None:
            return

        # opacity 模式：抓帧瞬间把自身窗口变透明
        if self._mode == "opacity":
            self._window.setWindowOpacity(0.0)
            # 仅处理绘制事件，排除用户输入事件（鼠标/键盘），防止抓帧期间
            # 触发鼠标事件导致状态不一致（DEV §9.12）
            QGuiApplication.processEvents(QEventLoop.ExcludeUserInputEvents)

        try:
            pm = screen.grabWindow(0)
        finally:
            if self._mode == "opacity":
                self._window.setWindowOpacity(1.0)

        if pm is not None and not pm.isNull():
            # grabWindow 返回的是物理像素，QPixmap.devicePixelRatio() 为屏幕
            # 缩放比（125% 时为 1.25），而 self._frame_geo = screen.geometry()
            # 是逻辑像素。若不做归一化，sample_global() 用逻辑坐标去裁剪物理
            # 像素帧，会在 125%/150% 等缩放下出现裁剪区域偏移、尺寸偏小，导致
            # 折射背景与真实屏幕不对齐。这里把帧缩放到逻辑像素并重置 DPR=1，
            # 使帧尺寸与 screen.geometry() 一致，下游坐标全部无需改动。
            dpr = pm.devicePixelRatio()
            if dpr and dpr != 1.0:
                pm = pm.scaled(
                    int(round(pm.width() / dpr)),
                    int(round(pm.height() / dpr)),
                    Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                pm.setDevicePixelRatio(1.0)
            self._frame = pm
            self._frame_geo = screen.geometry()
