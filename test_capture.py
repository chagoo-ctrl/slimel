#!/usr/bin/env python3
"""ScreenCapture 抓屏模块的离屏回归（0.1.29 新增）。

offscreen 平台下 start() 会在 affinity 分支之前直接返回，覆盖不到回退逻辑；
本测试用 patch 伪装平台名 + MagicMock 锁死 affinity/hack 结果，离线验证：
  1. affinity 失败 + 默认 off：安全降级（不启动 timer、不进 opacity、不抓帧）；
  2. affinity 失败 + fallback=opacity：走旧回退路径；
  3. affinity 常规成功：模式/状态正确；
  4. 显式 off / opacity：行为不变；
  5. 顺序 hack 成功/失败两路径（hack 优先于常规 affinity）；
  6. _ensure_affinity：窗口重建后 affinity 丢失的自愈与无法恢复时的安全降级；
  7. config 非法 fallback 取值归一化。

运行：python test_capture.py
"""

import os
import sys
from unittest.mock import patch, MagicMock

import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication

_APP = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# TEST-2：affinity 抓屏为 Windows 特性，非 win32 平台跳过而非失败
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="affinity 为 Windows 特性")

from slime import SlimeConfig
from slime.vision.capture import ScreenCapture

errors = []


def check(name, cond):
    assert cond, name


class FakeWindow:
    """最小宿主窗口：带 cfg 与 capture 会访问的方法。"""

    def __init__(self, cfg):
        self.cfg = cfg
        self._geo = QRect(0, 0, 400, 400)
        self.opacity_calls = []

    def geometry(self):
        return self._geo

    def winId(self):
        return 12345

    def setWindowOpacity(self, v):
        self.opacity_calls.append(v)


def _make(mode="affinity", **cfgkw):
    cfg = SlimeConfig(**cfgkw)
    win = FakeWindow(cfg)
    cap = ScreenCapture(win, interval_ms=100, mode=mode)
    cap._grab = MagicMock()  # 屏蔽真实抓帧（含 start 内的立即首帧）
    return cfg, win, cap


def _windows_platform():
    return patch.object(QGuiApplication, "platformName", return_value="windows")


# 1. affinity 失败 + 默认 off -> 安全降级
def test_affinity_fail_safe_off():
    cfg, win, cap = _make(mode="affinity")
    cap._set_affinity = MagicMock(return_value=False)
    with _windows_platform():
        cap.start()
    check("默认安全降级 effective_mode=off", cap.effective_mode == "off")
    check("affinity_ok=False", cap.affinity_ok is False)
    check("timer 未启动", not cap._timer.isActive())
    check("记录不支持原因", cap.unsupported_reason is not None)
    check("未抓帧", cap._grab.call_count == 0)
    check("未触碰 opacity", win.opacity_calls == [])


# 2. affinity 失败 + fallback=opacity -> 旧路径
def test_affinity_fail_fallback_opacity():
    cfg, win, cap = _make(mode="affinity", capture_fallback_on_unsupported="opacity")
    cap._set_affinity = MagicMock(return_value=False)
    with _windows_platform():
        cap.start()
    check("回退 opacity", cap.effective_mode == "opacity")
    check("timer 已启动", cap._timer.isActive())
    check("首帧已抓", cap._grab.call_count == 1)
    cap.stop()


# 3. affinity 常规成功
def test_affinity_success():
    cfg, win, cap = _make(mode="affinity")
    cap._set_affinity = MagicMock(return_value=True)
    with _windows_platform():
        cap.start()
    check("成功保持 affinity", cap.effective_mode == "affinity")
    check("affinity_ok=True", cap.affinity_ok is True)
    check("timer 已启动", cap._timer.isActive())
    cap.stop()


# 4a. 显式 off
def test_explicit_off():
    cfg, win, cap = _make(mode="off")
    cap.start()  # 不依赖平台伪装
    check("显式 off 模式", cap.effective_mode == "off")
    check("timer 未启动", not cap._timer.isActive())
    check("未抓帧", cap._grab.call_count == 0)


# 4b. 显式 opacity
def test_explicit_opacity():
    cfg, win, cap = _make(mode="opacity")
    with _windows_platform():
        cap.start()
    check("显式 opacity 模式", cap.effective_mode == "opacity")
    check("timer 已启动", cap._timer.isActive())
    cap.stop()


# 5a. hack 成功（优先于常规 affinity）
def test_hack_success():
    cfg, win, cap = _make(mode="affinity", capture_affinity_hack=True)
    cap._apply_affinity_order_hack = MagicMock(return_value=True)
    cap._set_affinity = MagicMock(return_value=True)
    with _windows_platform():
        cap.start()
    check("走 hack 分支", cap._apply_affinity_order_hack.call_count == 1)
    check("未走常规 affinity", cap._set_affinity.call_count == 0)
    check("affinity_ok=True", cap.affinity_ok is True)
    check("模式保持 affinity", cap.effective_mode == "affinity")
    cap.stop()


# 5b. hack 失败 + 默认 off -> 安全降级
def test_hack_fail_safe_off():
    cfg, win, cap = _make(mode="affinity", capture_affinity_hack=True)
    cap._apply_affinity_order_hack = MagicMock(return_value=False)
    with _windows_platform():
        cap.start()
    check("hack 失败降级 off", cap.effective_mode == "off")
    check("timer 未启动", not cap._timer.isActive())
    check("记录不支持原因", cap.unsupported_reason is not None)


# 6a. _ensure_affinity：丢失后成功恢复
def test_ensure_affinity_recovered():
    cfg, win, cap = _make(mode="affinity")
    cap._affinity_ok = True
    cap._mode = "affinity"
    cap._set_affinity = MagicMock(return_value=True)
    cap._read_affinity = MagicMock(return_value=0)  # 读回 NONE，模拟丢失
    cap._ensure_affinity()
    check("丢失后重新应用", cap._set_affinity.call_count == 1)
    check("恢复后仍 affinity", cap.effective_mode == "affinity")
    check("affinity_ok 保持 True", cap.affinity_ok is True)


# 6b. _ensure_affinity：无法恢复 -> 安全降级
def test_ensure_affinity_unrecoverable():
    cfg, win, cap = _make(mode="affinity")
    cap._affinity_ok = True
    cap._mode = "affinity"
    cap._timer.start(100)
    cap._set_affinity = MagicMock(return_value=False)
    cap._read_affinity = MagicMock(return_value=0)
    cap._ensure_affinity()
    check("无法恢复降级 off", cap.effective_mode == "off")
    check("timer 已停止", not cap._timer.isActive())


# 7. config 非法 fallback 归一化
def test_config_fallback_normalization():
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cfg = SlimeConfig(capture_fallback_on_unsupported="bogus")
    check("非法值归一化 off", cfg.capture_fallback_on_unsupported == "off")
    cfg2 = SlimeConfig(capture_fallback_on_unsupported="opacity")
    check("合法 opacity 保留", cfg2.capture_fallback_on_unsupported == "opacity")


def main():
    test_affinity_fail_safe_off()
    test_affinity_fail_fallback_opacity()
    test_affinity_success()
    test_explicit_off()
    test_explicit_opacity()
    test_hack_success()
    test_hack_fail_safe_off()
    test_ensure_affinity_recovered()
    test_ensure_affinity_unrecoverable()
    test_config_fallback_normalization()
    if errors:
        print(f"\n{len(errors)} 项失败：{errors}")
        sys.exit(1)
    print("\nALL CAPTURE TESTS PASSED (10)")


if __name__ == "__main__":
    main()
