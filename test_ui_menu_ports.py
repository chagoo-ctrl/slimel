#!/usr/bin/env python3
"""菜单黑盒三端口单测（C0）。

覆盖：
- MenuInput.from_context 以与历史逐字一致的公式把宿主值打包成内部坐标快照，
  screen_to_internal 换算正确，且快照不可变；
- FontMetricsMeasurer 与 QFontMetrics.horizontalAdvance 等价；
- MenuIntent 输出词汇构造正确；
- 源码护栏：ports.py 属 Layer0，不得 import QtWidgets、不得 import 任何 slime.*。
运行：python test_ui_menu_ports.py
"""

import ast
import os
import dataclasses

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint
from PySide6.QtGui import QFont, QFontMetrics, QGuiApplication

_APP = QGuiApplication.instance() or QGuiApplication([])

from slime.ui.menu.ports import (
    FontMetricsMeasurer,
    MenuInput,
    MenuIntent,
    MenuIntentKind,
)

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


class _FakeCfg:
    eye_dx_screen = 8.0


class _FakeCtx:
    """最小宿主桩：只实现 MenuInput.from_context 会碰到的成员。"""

    S = 2.0
    dt_scale = 0.5
    cfg = _FakeCfg()

    def __init__(self):
        self._cursor_pos = QPoint(14, 26)

    def x(self):
        return 10.0

    def y(self):
        return 20.0


def test_menu_input_from_context():
    ctx = _FakeCtx()
    inp = MenuInput.from_context(ctx)
    check(inp.S == 2.0, "S 透传")
    check(abs(inp.dt_scale - 0.5) < 1e-12, "dt_scale 透传")
    check(inp.origin_x == 10.0 and inp.origin_y == 20.0, "球心窗口坐标")
    # (14-10)/2 = 2, (26-20)/2 = 3
    check(abs(inp.cursor_mx - 2.0) < 1e-12 and abs(inp.cursor_my - 3.0) < 1e-12, "指针内部坐标公式")
    check(abs(inp.eye_dx - 4.0) < 1e-12, "眼睛半距内部值 = eye_dx_screen/S")
    mx, my = inp.screen_to_internal(18.0, 30.0)
    check(abs(mx - 4.0) < 1e-12 and abs(my - 5.0) < 1e-12, "screen_to_internal 换算")
    # 不可变快照
    frozen = False
    try:
        inp.S = 3.0  # noqa
    except dataclasses.FrozenInstanceError:
        frozen = True
    check(frozen, "MenuInput 必须 frozen")


def test_font_metrics_measurer():
    fm = QFontMetrics(QFont())
    measurer = FontMetricsMeasurer(fm)
    for text in ("设置", "脚本", "← 返回", "abc 123"):
        check(
            abs(measurer.advance_screen(text) - float(fm.horizontalAdvance(text))) < 1e-9,
            f"测量宽度须与 QFontMetrics 等价：{text}",
        )


def test_menu_intent_vocabulary():
    close = MenuIntent.close_requested()
    finished = MenuIntent.closed_finished()
    check(close.kind is MenuIntentKind.CLOSE_REQUESTED, "close_requested 种类")
    check(finished.kind is MenuIntentKind.CLOSED_FINISHED, "closed_finished 种类")
    check(close != finished, "两种意图不同")
    try:
        hash(close)
    except TypeError:
        check(False, "MenuIntent 应可哈希（frozen）")


def test_ports_are_layer0_pure():
    src_path = os.path.join(os.path.dirname(__file__), "slime", "ui", "menu", "ports.py")
    with open(src_path, "r", encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6.QtWidgets"), "ports 不得 import QtWidgets")
                check(not a.name.startswith("slime"), "ports 不得 import slime.*")
        elif isinstance(node, ast.ImportFrom) and node.module:
            check(not node.module.startswith("PySide6.QtWidgets"), "ports 不得 from QtWidgets")
            check(not node.module.startswith("slime"), "ports 不得 from slime.*")


ALL_TESTS = [
    test_menu_input_from_context,
    test_font_metrics_measurer,
    test_menu_intent_vocabulary,
    test_ports_are_layer0_pure,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI MENU PORTS TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI MENU PORTS TESTS PASSED")


if __name__ == "__main__":
    run_all()
