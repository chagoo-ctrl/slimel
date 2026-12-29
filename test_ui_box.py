#!/usr/bin/env python3
"""ui.box 三段槽盒模型单测（C3，纯 Python，不依赖 Qt）。

覆盖：面板半尺寸公式、行矩形排布、文字槽（无图标=整行/有前后槽收缩）、
命中行号边界、零 Qt 依赖。
运行：python test_ui_box.py
"""

import ast
import os

from slime.ui.box import Rect, RowLattice, panel_half_size

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


def approx(a, b, eps=1e-9):
    return abs(a - b) <= eps


def test_panel_half_size():
    hw, hh = panel_half_size(
        item_h=10.0,
        pad=4.0,
        eye_dx=6.0,
        min_hw=20.0,
        height_item_factor=0.7,
        height_pad_factor=0.7,
        row_count=3,
        max_label_w=20.0,
    )
    # max(文字10+4=14, 双眼6+4=10, 最小20) = 20
    check(approx(hw, 20.0), f"半宽取最大项，实际 {hw}")
    # 7 + 3*10*0.5=15 + 4*0.7=2.8 = 24.8
    check(approx(hh, 24.8), f"半高公式，实际 {hh}")
    # 最宽文字主导时取文字项
    hw2, _ = panel_half_size(
        item_h=10.0,
        pad=4.0,
        eye_dx=6.0,
        min_hw=5.0,
        height_item_factor=0.7,
        height_pad_factor=0.7,
        row_count=1,
        max_label_w=40.0,
    )
    check(approx(hw2, 24.0), f"文字主导半宽，实际 {hw2}")


def _lattice():
    # cx=cy=0, hw=50, hh=40, item_h=10, eye_area=5, 3 行
    # top_y = -40+5 = -35；行：[-35,-25] [-25,-15] [-15,-5]
    return RowLattice(0.0, 0.0, 50.0, 40.0, 10.0, 5.0, 3)


def test_row_rects():
    lat = _lattice()
    check(approx(lat.top_y, -35.0), "首行顶部")
    r0, r1, r2 = lat.row_rects()
    check(
        (
            approx(r0.y0, -35)
            and approx(r0.y1, -25)
            and approx(r0.x0, -50)
            and approx(r0.x1, 50)
            and approx(r0.width, 100)
            and approx(r0.height, 10)
        ),
        "第0行矩形",
    )
    check(approx(r1.y0, -25) and approx(r2.y0, -15), "行纵向排布")


def test_label_slot():
    lat = _lattice()
    # 无图标：文字槽=整行
    whole = lat.label_slot(0, S=1.0)
    check(approx(whole.x0, -50) and approx(whole.x1, 50), "无前后槽时文字槽=整行")
    # 屏幕宽 4/6，S=2 → 内部 2/3
    slot = lat.label_slot(0, S=2.0, leading_w_screen=4.0, trailing_w_screen=6.0)
    check(approx(slot.x0, -48) and approx(slot.x1, 47), f"三段槽收缩，实际 {slot}")


def test_row_index():
    lat = _lattice()
    check(lat.row_index_at(0.0, -30.0) == 0, "命中第0行")
    check(lat.row_index_at(0.0, -15.0) == 2, "行边界归属下一行")
    check(lat.row_index_at(0.0, -35.0) == 0, "恰在首行顶")
    check(lat.row_index_at(0.0, -35.01) == -1, "首行上方落空")
    check(lat.row_index_at(51.0, -30.0) == -1, "水平越界落空")
    check(lat.row_index_at(0.0, -4.0) == -1, "末行下方落空")
    check(lat.row_index_at(0.0, 39.0) == -1, "面板内但眼睛区落空")


def test_rect_helpers():
    r = Rect(1, 2, 5, 8)
    check(approx(r.width, 4) and approx(r.height, 6), "Rect 宽高")


def test_box_lattice_aligns_with_panel_base():
    """M2.4 对拍：RowLattice 必须以 PanelBase 的 display_size/shape_center 为锚，
    行矩形水平中心=面板形状中心、宽=2*半宽，且命中可往返；屏幕避让偏移时行格跟随。"""
    from slime.panels.panel_base import PanelBase

    class _Geo:
        def __init__(self, l, r, t, b):
            self._l, self._r, self._t, self._b = l, r, t, b

        def left(self):
            return self._l

        def right(self):
            return self._r

        def top(self):
            return self._t

        def bottom(self):
            return self._b

    class _Layout:
        screen_edge_margin = 1.0

    class _UI:
        layout = _Layout()

    class _Cfg:
        ui = _UI()

    class _StubPanel(PanelBase):
        def __init__(self, hw, hh):
            self.cfg = _Cfg()
            self.open_amount = 1.0
            self.closing = False
            self._disp_hw, self._disp_hh = hw, hh

        def target_size(self, ctx):
            return self._disp_hw, self._disp_hh, 0.0

    class _Ctx:
        def __init__(self, S, x, y, cx, cy, geo):
            self.S = S
            self._x, self._y, self.cx, self.cy = x, y, cx, cy
            self.screen_geo = geo

        def x(self):
            return self._x

        def y(self):
            return self._y

    # 情形1：球远离屏幕边缘，无避让偏移
    ctx = _Ctx(2.0, 0.0, 0.0, 100.0, 100.0, _Geo(-10000, 10000, -10000, 10000))
    panel = _StubPanel(50.0, 40.0)
    hw, hh, _ = panel.display_size(ctx)
    sx, sy = panel.shape_center(ctx)
    check(approx(sx, 100.0) and approx(sy, 100.0), "无偏移时形状中心=球心")
    lat = RowLattice(sx, sy, hw, hh, 10.0, 5.0, 3)
    for i, rect in enumerate(lat.row_rects()):
        check(approx((rect.x0 + rect.x1) * 0.5, sx), "行矩形水平中心=面板中心")
        check(approx(rect.width, 2 * hw), "行宽=2*半宽")
        cy_i = (rect.y0 + rect.y1) * 0.5
        check(lat.row_index_at(sx, cy_i) == i, "行中心命中本行（往返一致）")

    # 情形2：左边缘避让——面板被整体推向右，行格必须跟随 shape_center
    ctx2 = _Ctx(2.0, 0.0, 0.0, 100.0, 100.0, _Geo(150, 10000, -10000, 10000))
    hw2, hh2, _ = panel.display_size(ctx2)
    px, py2 = panel.shape_center(ctx2)
    # 屏幕：面板左边 200-100=100，需推到 151 → 屏幕偏移 51 → 内部 25.5
    check(approx(px, 125.5), f"屏幕避让后形状中心，实际 {px}")
    lat2 = RowLattice(px, py2, hw2, hh2, 10.0, 5.0, 3)
    for rect in lat2.row_rects():
        check(approx((rect.x0 + rect.x1) * 0.5, 125.5), "避让后行矩形仍以形状中心为锚（而非球心 100）")


def test_box_is_qt_free():
    src_path = os.path.join(os.path.dirname(__file__), "slime", "ui", "box.py")
    tree = ast.parse(open(src_path, "r", encoding="utf-8").read())
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6"), "box 不得 import PySide6")
                check(not a.name.startswith("slime"), "box 不得 import slime.*")
        elif isinstance(node, ast.ImportFrom) and node.module:
            check(not node.module.startswith("PySide6"), "box 不得 from PySide6")
            check(not node.module.startswith("slime"), "box 不得 from slime.*")


ALL_TESTS = [
    test_panel_half_size,
    test_row_rects,
    test_label_slot,
    test_row_index,
    test_rect_helpers,
    test_box_lattice_aligns_with_panel_base,
    test_box_is_qt_free,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI BOX TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI BOX TESTS PASSED")


if __name__ == "__main__":
    run_all()
