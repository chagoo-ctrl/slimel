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
- 后端可替换：未来接 Windows Graphics Capture（windows-capture 库）做高性能
  连续抓帧 / 视频录制时，新增一个 Backend 即可，对外接口不变。
"""
import sys
from PySide6.QtCore import QObject, QTimer, QRect, Qt, QEventLoop
from PySide6.QtWidgets import QApplication

# Windows SetWindowDisplayAffinity 常量
_WDA_NONE = 0x00000000
_WDA_EXCLUDEFROMCAPTURE = 0x00000011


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

    def __init__(self, window, interval_ms: int = 100, mode: str = "affinity"):
        super().__init__()
        self._window = window
        self._interval = interval_ms
        # 非 Windows 没有 SetWindowDisplayAffinity，强制回退
        self._mode = mode if sys.platform == "win32" else (
            "opacity" if mode != "off" else "off")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._grab)
        self._frame = None          # QPixmap，最新一帧
        self._frame_geo = None      # QRect，该帧对应的屏幕全局几何
        self._affinity_ok = False   # affinity 是否成功启用

    # ---------- 生命周期 ----------
    def start(self):
        if self._mode == "off":
            return
        # offscreen 平台没有真实屏幕，抓帧无意义
        if QApplication.platformName() in ("offscreen", "minimal"):
            return
        if self._mode == "affinity":
            self._affinity_ok = self._set_affinity(True)
            if not self._affinity_ok:
                # 旧系统不支持，回退 opacity
                self._mode = "opacity"
        self._timer.start(self._interval)
        self._grab()  # 立即抓一帧，避免开局空白

    def stop(self):
        self._timer.stop()
        if self._affinity_ok:
            self._set_affinity(False)
            self._affinity_ok = False

    def set_excluded(self, exclude: bool):
        """运行时开关 affinity（例如用户要截图时临时 False）。"""
        if self._mode == "affinity":
            self._affinity_ok = self._set_affinity(exclude)

    # ---------- 取帧 ----------
    def latest(self):
        """返回 (QPixmap | None, QRect | None)。"""
        return self._frame, self._frame_geo

    def sample_global(self, rect: QRect):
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

    def _grab(self):
        screen = (QApplication.screenAt(self._window.geometry().center())
                  or QApplication.primaryScreen())
        if screen is None:
            return

        # opacity 模式：抓帧瞬间把自身窗口变透明
        if self._mode == "opacity":
            self._window.setWindowOpacity(0.0)
            # 仅处理绘制事件，排除用户输入事件（鼠标/键盘），防止抓帧期间
            # 触发鼠标事件导致状态不一致（DEV §9.12）
            QApplication.processEvents(QEventLoop.ExcludeUserInputEvents)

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
