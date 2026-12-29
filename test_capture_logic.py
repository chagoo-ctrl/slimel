#!/usr/bin/env python3
"""capture.py 跨平台纯逻辑与生命周期保护单测（AUD1-4 / AUD2-6）。

offscreen 平台即可跑，不依赖 Win32；与 test_capture.py（非 win32 skip）互补：
  1. 纯函数：DPR 归一化 / 裁剪钳位 / 平台模式归一化 / affinity 失败降级；
  2. 重入保护：``_grabbing=True`` 时再进 ``_grab`` 不重复抓帧；
  3. processEvents 期间 stop：不恢复透明度、不抛异常；
  4. setWindowOpacity 抛 RuntimeError：``_grab`` 不崩；
  5. 正常 opacity 抓帧：恢复 1.0 并缓存帧；
  6. sample_global 钳位语义（公开方法）；start 早退时 ``_running`` 保持 False。

运行：python test_capture_logic.py（或 pytest test_capture_logic.py）
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import sys
from typing import Optional
from unittest.mock import patch

import pytest
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

_APP = QApplication.instance() or QApplication([])

from slime.vision.capture import (  # noqa: E402
    ScreenCapture,
    clamp_crop_rect,
    decide_affinity_fallback,
    normalize_frame_size,
    resolve_effective_mode,
)


# ---------------------------------------------------------------------------
# 纯函数：normalize_frame_size
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "width,height,dpr,expected",
    [
        (800, 600, 1.0, (800, 600)),  # dpr=1 原样
        (800, 600, 1.25, (640, 480)),  # 125% 缩放
        (1500, 900, 1.5, (1000, 600)),  # 150% 缩放
        (801, 601, 1.25, (641, 481)),  # 非整除走四舍五入
        (800, 600, 0.0, (800, 600)),  # 非法 0 原样
        (800, 600, -1.0, (800, 600)),  # 负数原样
        (800, 600, None, (800, 600)),  # None 原样
    ],
)
def test_normalize_frame_size(width: int, height: int, dpr: Optional[float], expected: tuple[int, int]) -> None:
    assert normalize_frame_size(width, height, dpr) == expected


# ---------------------------------------------------------------------------
# 纯函数：clamp_crop_rect
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "x,y,w,h,frame_w,frame_h,expected",
    [
        (10, 20, 50, 40, 100, 100, (10, 20, 50, 40)),  # 正常，全在帧内
        (-10, 20, 50, 40, 100, 100, (0, 20, 40, 40)),  # 左负偏移：宽度扣掉越界部分
        (10, -20, 50, 40, 100, 100, (10, 0, 50, 20)),  # 上负偏移：高度扣掉越界部分
        (80, 20, 50, 40, 100, 100, (80, 20, 20, 40)),  # 右侧超界截断
        (10, 80, 50, 40, 100, 100, (10, 80, 50, 20)),  # 下侧超界截断
        (-30, -20, 20, 20, 100, 100, None),  # 完全在左上外
        (110, 20, 50, 40, 100, 100, None),  # 完全在右侧外
        (10, 20, 0, 40, 100, 100, None),  # 零宽
        (10, 20, 50, 0, 100, 100, None),  # 零高
    ],
)
def test_clamp_crop_rect(
    x: int,
    y: int,
    w: int,
    h: int,
    frame_w: int,
    frame_h: int,
    expected: Optional[tuple[int, int, int, int]],
) -> None:
    assert clamp_crop_rect(x, y, w, h, frame_w, frame_h) == expected


# ---------------------------------------------------------------------------
# 纯函数：模式归一化 / affinity 失败降级
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "requested,platform,expected",
    [
        ("affinity", "win32", "affinity"),
        ("opacity", "win32", "opacity"),
        ("off", "win32", "off"),
        ("affinity", "linux", "opacity"),
        ("affinity", "darwin", "opacity"),
        ("opacity", "linux", "opacity"),
        ("off", "linux", "off"),
    ],
)
def test_resolve_effective_mode(requested: str, platform: str, expected: str) -> None:
    assert resolve_effective_mode(requested, platform, "off") == expected


@pytest.mark.parametrize("pref,expected", [("opacity", "opacity"), ("off", "off"), ("bogus", "off"), ("", "off")])
def test_decide_affinity_fallback(pref: str, expected: str) -> None:
    assert decide_affinity_fallback(pref) == expected


# ---------------------------------------------------------------------------
# 轻量 fake（不构造真实 QWidget / 真实屏幕）
# ---------------------------------------------------------------------------
class FakeWindow(QWidget):
    """最小宿主窗口：记录透明度调用，可模拟 setWindowOpacity 抛 RuntimeError。"""

    def __init__(self, opacity_error: Optional[RuntimeError] = None) -> None:
        super().__init__()
        self.cfg = None
        self._geo = QRect(100, 100, 400, 300)
        self.opacity_calls: list[float] = []
        self.opacity_error = opacity_error

    def geometry(self) -> QRect:
        return self._geo

    def winId(self) -> int:
        return 12345

    def setWindowOpacity(self, v: float) -> None:
        if self.opacity_error is not None:
            raise self.opacity_error
        self.opacity_calls.append(v)


class FakeScreen:
    """最小屏幕：记录 grabWindow 调用次数，返回预置 QPixmap。"""

    def __init__(self, pm: Optional[QPixmap]) -> None:
        self._pm = pm
        self.grab_count = 0
        self.geo = QRect(0, 0, 800, 600)

    def grabWindow(self, wid: int) -> Optional[QPixmap]:
        self.grab_count += 1
        return self._pm

    def geometry(self) -> QRect:
        return self.geo


def _make_cap(window: FakeWindow, mode: str = "opacity") -> ScreenCapture:
    cap = ScreenCapture(window, interval_ms=100, mode=mode)
    cap._running = True  # 模拟已 start 进入运行态
    return cap


def _patch_screen(screen: FakeScreen):
    return (
        patch.object(QGuiApplication, "screenAt", return_value=screen),
        patch.object(QGuiApplication, "primaryScreen", return_value=screen),
    )


# ---------------------------------------------------------------------------
# 行为模拟：重入 / 退出 / 销毁保护
# ---------------------------------------------------------------------------
def test_grab_reentry_guard() -> None:
    """_grabbing=True 时再进 _grab：不抓帧、不碰透明度。"""
    win = FakeWindow()
    cap = _make_cap(win)
    screen = FakeScreen(QPixmap(200, 150))
    with (
        patch.object(QGuiApplication, "screenAt", return_value=screen),
        patch.object(QGuiApplication, "primaryScreen", return_value=screen),
    ):
        cap._grabbing = True  # 模拟上一帧仍在处理
        cap._grab()
    assert screen.grab_count == 0
    assert win.opacity_calls == []


def test_stop_during_process_events_no_restore() -> None:
    """processEvents 期间 stop：停止后不再恢复透明度为 1.0，且不抛异常。"""
    win = FakeWindow()
    cap = _make_cap(win)
    screen = FakeScreen(QPixmap(200, 150))

    def _stop_on_pump(flags: object) -> None:
        cap.stop()  # 模拟 pump 期间触发退出（closeEvent / 菜单退出）

    with (
        patch.object(QGuiApplication, "screenAt", return_value=screen),
        patch.object(QGuiApplication, "primaryScreen", return_value=screen),
        patch.object(QGuiApplication, "processEvents", side_effect=_stop_on_pump),
    ):
        cap._grab()

    assert cap._running is False
    # 只记录了置 0.0，没有恢复 1.0
    assert win.opacity_calls == [0.0]
    # 已退出，本帧放弃抓取
    assert screen.grab_count == 0


def test_opacity_runtime_error_does_not_crash() -> None:
    """setWindowOpacity 抛 RuntimeError（窗口已销毁）：_grab 不崩、帧仍缓存。"""
    win = FakeWindow(opacity_error=RuntimeError("window destroyed"))
    cap = _make_cap(win)
    screen = FakeScreen(QPixmap(200, 150))
    with (
        patch.object(QGuiApplication, "screenAt", return_value=screen),
        patch.object(QGuiApplication, "primaryScreen", return_value=screen),
    ):
        cap._grab()  # 不得抛出
    assert cap._frame is not None
    assert not cap._frame.isNull()


def test_opacity_grab_restores_opacity_and_caches_frame() -> None:
    """正常 opacity 抓帧：透明度 0.0 → 1.0 成对出现，帧与几何被缓存。"""
    win = FakeWindow()
    cap = _make_cap(win)
    pm = QPixmap(200, 150)
    screen = FakeScreen(pm)
    with (
        patch.object(QGuiApplication, "screenAt", return_value=screen),
        patch.object(QGuiApplication, "primaryScreen", return_value=screen),
    ):
        cap._grab()
    assert win.opacity_calls == [0.0, 1.0]
    assert cap._frame is not None
    assert not cap._frame.isNull()
    assert cap._frame_geo == screen.geo


def test_sample_global_clamps_to_frame() -> None:
    """公开裁剪方法：帧内取到、完全在外返回 None、部分越界仍可取。"""
    win = FakeWindow()
    cap = _make_cap(win)
    cap._frame = QPixmap(100, 100)
    cap._frame_geo = QRect(0, 0, 100, 100)
    inside = cap.sample_global(QRect(10, 10, 50, 50))
    assert inside is not None and not inside.isNull()
    outside = cap.sample_global(QRect(120, 120, 50, 50))
    assert outside is None
    partial = cap.sample_global(QRect(-10, -10, 50, 50))
    assert partial is not None and not partial.isNull()


def test_start_explicit_off_keeps_running_false() -> None:
    """显式 off：start 早退，_running 保持 False，timer 不启动。"""
    win = FakeWindow()
    cap = ScreenCapture(win, mode="off")
    cap.start()
    assert cap._running is False
    assert not cap._timer.isActive()


def test_start_offscreen_platform_keeps_running_false() -> None:
    """offscreen/minimal 平台：start 早退，_running 保持 False。"""
    win = FakeWindow()
    cap = ScreenCapture(win, mode="opacity")
    with patch.object(QGuiApplication, "platformName", return_value="offscreen"):
        cap.start()
    assert cap._running is False
    assert not cap._timer.isActive()


def test_init_non_win32_normalizes_affinity_to_opacity() -> None:
    """非 Windows 环境初始化：affinity 请求归一化为 opacity。"""
    win = FakeWindow()
    cap = ScreenCapture(win, mode="affinity")
    assert cap.effective_mode == "opacity"
