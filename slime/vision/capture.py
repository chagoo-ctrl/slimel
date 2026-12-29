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
- 并发与生命周期保护（AUD2-6）：
  * ``_grabbing`` 标志做重入保护：QTimer 回调重入 ``_grab`` 时直接跳过，不重复抓帧；
  * ``_running`` 标志记录启动/停止状态：offscreen/minimal 早退或安全降级时保持 False；
  * opacity 分支在 ``processEvents``（仅排用户输入事件）之后复查运行状态与窗口存活，
    若期间已 stop 或窗口已销毁，直接放弃本帧、不再把透明度恢复为 1.0；
  * 所有 ``setWindowOpacity`` 调用包 ``try/except RuntimeError``；窗口存活判断优先用
    ``shiboken6.isValid``（懒导入，不可用或判断异常时回退为 True，交由 try/except 兜底）。
- 后端可替换：未来接 Windows Graphics Capture（windows-capture 库）做高性能
  连续抓帧 / 视频录制时，新增一个 Backend 即可，对外接口不变。
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING, Any, Optional, Tuple

from PySide6.QtCore import QEventLoop, QObject, QRect, Qt, QTimer

# Layer0 叶子禁止依赖 QtWidgets：本模块只用 screenAt / primaryScreen /
# platformName / processEvents，这些在 QGuiApplication（QApplication 父类）
# 上都有，故从 QtGui 取，保持 capture 为零 QtWidgets 依赖的叶子模块。
from PySide6.QtGui import QGuiApplication, QPixmap

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

# Windows SetWindowDisplayAffinity 常量
_WDA_NONE = 0x00000000
_WDA_EXCLUDEFROMCAPTURE = 0x00000011

_logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 跨平台纯逻辑（不依赖 Win32 / Qt 运行时对象，便于离线单测覆盖，AUD1-4）
# ---------------------------------------------------------------------------
def normalize_frame_size(width: int, height: int, dpr: float | None) -> tuple[int, int]:
    """把物理像素帧尺寸按 DPR 归一化到逻辑像素。

    dpr 为 None / <= 0 / 近似 1（非法或无需归一化）时原样返回；否则分别按
    ``round(width / dpr)``、``round(height / dpr)`` 取整。
    """
    if dpr is None or dpr <= 0 or abs(dpr - 1.0) < 1e-6:
        return width, height
    return int(round(width / dpr)), int(round(height / dpr))


def clamp_crop_rect(x: int, y: int, w: int, h: int, frame_w: int, frame_h: int) -> tuple[int, int, int, int] | None:
    """把目标裁剪矩形钳位到帧几何内；完全在外或零尺寸返回 None。

    语义与 sample_global 原有内联逻辑一致：负偏移先平移进帧，再按帧宽/高截断，
    最终宽或高 <= 0 视为完全不可见。
    """
    if x < 0:
        w += x
        x = 0
    if y < 0:
        h += y
        y = 0
    w = min(w, frame_w - x)
    h = min(h, frame_h - y)
    if w <= 0 or h <= 0:
        return None
    return x, y, w, h


def resolve_effective_mode(requested: str, platform: str, fallback_on_unsupported: str) -> str:
    """按平台归一化初始抓屏模式。

    非 Windows 没有 SetWindowDisplayAffinity：``off`` 保持 off，其余请求
    （affinity/opacity）降级为 opacity；Windows 原样保留。

    ``fallback_on_unsupported`` 为 affinity 被系统拒绝后的回退偏好，在本归一化层
    仅透传保留，实际降级决策由 :func:`decide_affinity_fallback` 在启动失败时使用。
    """
    if platform != "win32":
        return "off" if requested == "off" else "opacity"
    return requested


def decide_affinity_fallback(fallback_pref: str) -> str:
    """affinity 被系统拒绝后的降级决策：偏好 opacity 则回退 opacity，否则 off。"""
    return "opacity" if fallback_pref == "opacity" else "off"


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

    def __init__(self, window: "QWidget", interval_ms: int = 100, mode: str = "affinity") -> None:
        super().__init__()
        self._window = window
        self._interval = interval_ms
        # 非 Windows 没有 SetWindowDisplayAffinity，强制回退
        self._requested_mode = mode
        fallback_pref = self._cfg_value("capture_fallback_on_unsupported", "off")
        self._mode = resolve_effective_mode(mode, sys.platform, fallback_pref)
        self._running = False  # start 成功后置 True；stop / 早退 / 安全降级保持 False
        self._grabbing = False  # _grab 重入保护（AUD2-6）
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._grab)
        self._frame: Optional[QPixmap] = None  # 最新一帧
        self._frame_geo: Optional[QRect] = None  # 该帧对应的屏幕全局几何
        self._affinity_ok = False  # affinity 是否成功启用
        self._unsupported_reason: Optional[str] = None  # affinity 不被系统支持的原因

    def _cfg_value(self, key: str, default: Any) -> Any:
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
                    "SetWindowDisplayAffinity rejected on this window (e.g. Win10 per-pixel layered window, error 8)"
                )
                fallback = decide_affinity_fallback(self._cfg_value("capture_fallback_on_unsupported", "off"))
                self._mode = fallback
                if fallback != "opacity":
                    # 安全降级：不抓帧、窗口保持可见，从源头杜绝闪烁
                    _logger.warning(
                        "Screen capture affinity unavailable; safe fallback to off (no flicker). Reason: %s",
                        self._unsupported_reason,
                    )
                    return
        self._running = True
        self._timer.start(self._interval)
        self._grab()  # 立即抓一帧，避免开局空白

    def stop(self) -> None:
        self._running = False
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
        clamped = clamp_crop_rect(
            rect.x() - g.x(),
            rect.y() - g.y(),
            rect.width(),
            rect.height(),
            self._frame.width(),
            self._frame.height(),
        )
        if clamped is None:
            return None
        x, y, w, h = clamped
        return self._frame.copy(x, y, w, h)

    # ---------- 内部 ----------
    def _window_alive(self) -> bool:
        """窗口原生对象是否仍存活。

        优先用 shiboken6.isValid（懒导入）；模块不可用或判断异常时回退为 True，
        交由调用处的 try/except RuntimeError 兜底。
        """
        try:
            import shiboken6

            return bool(shiboken6.isValid(self._window))
        except Exception:
            return True

    def _set_affinity(self, exclude: bool) -> bool:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32  # type: ignore[attr-defined]  # 仅 Windows 提供 ctypes.windll
            # 64 位 Windows 上 HWND 是指针宽度，必须声明 argtypes，
            # 否则 ctypes 默认按 c_int(32位) 传参会截断/溢出
            if not getattr(user32, "_slime_proto_set", False):
                user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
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
            user32.GetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [ctypes.wintypes.HWND, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long
            user32.SetWindowDisplayAffinity.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.DWORD]
            user32.SetWindowDisplayAffinity.restype = ctypes.wintypes.BOOL
            user32.GetWindowDisplayAffinity.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
            user32.GetWindowDisplayAffinity.restype = ctypes.wintypes.BOOL
            user32.SetWindowPos.argtypes = [
                ctypes.wintypes.HWND,
                ctypes.wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.wintypes.UINT,
            ]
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
                set_ok = user32.SetWindowDisplayAffinity(hwnd, _WDA_EXCLUDEFROMCAPTURE)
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

            user32 = ctypes.windll.user32  # type: ignore[attr-defined]  # 仅 Windows 提供 ctypes.windll
            user32.GetWindowDisplayAffinity.argtypes = [ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
            rb = ctypes.wintypes.DWORD(0)
            user32.GetWindowDisplayAffinity(int(self._window.winId()), ctypes.byref(rb))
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
                self._unsupported_reason = "affinity lost after window recreate; safe off"
                _logger.warning(self._unsupported_reason)

    def _grab(self) -> None:
        if self._grabbing:
            # 重入保护：上一帧尚未处理完（如 timer 回调嵌套），直接跳过，不重复抓帧
            return
        self._grabbing = True
        try:
            self._ensure_affinity()
            if self._mode == "off":
                return
            screen = QGuiApplication.screenAt(self._window.geometry().center()) or QGuiApplication.primaryScreen()
            if screen is None:
                return

            # opacity 模式：抓帧瞬间把自身窗口变透明
            if self._mode == "opacity":
                if self._window_alive():
                    try:
                        self._window.setWindowOpacity(0.0)
                    except RuntimeError:
                        pass
                # 仅处理绘制事件，排除用户输入事件（鼠标/键盘），防止抓帧期间
                # 触发鼠标事件导致状态不一致（DEV §9.12）
                QGuiApplication.processEvents(QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents)
                # processEvents 期间可能触发 paint/close/quit：已 stop 或窗口已销毁时
                # 放弃本帧，不再恢复透明度（AUD2-6，避免碰已删除的原生对象）
                if not self._running or not self._window_alive():
                    return

            try:
                try:
                    pm = screen.grabWindow(0)
                except RuntimeError:
                    pm = None
            finally:
                if self._mode == "opacity" and self._running and self._window_alive():
                    try:
                        self._window.setWindowOpacity(1.0)
                    except RuntimeError:
                        pass

            if pm is not None and not pm.isNull():
                # grabWindow 返回的是物理像素，QPixmap.devicePixelRatio() 为屏幕
                # 缩放比（125% 时为 1.25），而 self._frame_geo = screen.geometry()
                # 是逻辑像素。若不做归一化，sample_global() 用逻辑坐标去裁剪物理
                # 像素帧，会在 125%/150% 等缩放下出现裁剪区域偏移、尺寸偏小，导致
                # 折射背景与真实屏幕不对齐。这里把帧缩放到逻辑像素并重置 DPR=1，
                # 使帧尺寸与 screen.geometry() 一致，下游坐标全部无需改动。
                dpr = pm.devicePixelRatio()
                norm_w, norm_h = normalize_frame_size(pm.width(), pm.height(), dpr)
                if (norm_w, norm_h) != (pm.width(), pm.height()):
                    pm = pm.scaled(
                        norm_w,
                        norm_h,
                        Qt.AspectRatioMode.IgnoreAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    pm.setDevicePixelRatio(1.0)
                self._frame = pm  # type: ignore[assignment]  # 遗留：None/float/int 兼容
                self._frame_geo = screen.geometry()  # type: ignore[assignment]  # 遗留：None/float/int 兼容
        finally:
            self._grabbing = False
