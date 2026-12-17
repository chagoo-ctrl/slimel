#!/usr/bin/env python3
"""菜单交互/动画控制器单测（C4，纯逻辑、零 Qt：不创建 QApplication）。

覆盖交接 6.3 的全部状态机要点：
- 开合缓动收敛（单调逼近、不越界）；
- 关闭动画归零的那一帧恰好发一条 CLOSED_FINISHED，同时清栈/退忙碌/停动画；
- 显示尺寸缓动首帧对齐目标、之后吸附并精确到位；
- 悬停：开合度不足阈值不高亮、足够时按盒模型命中、忙碌强制无高亮；
- 忙碌吞点击；叶子 keep_open/关闭/禁用三种返回；子菜单/返回导航并重置 hover；
  点面板外请求关闭；硬关闭 hard_reset；toggle/常量正名。
- 源码护栏：controller.py 运行时零 Qt、不 import 业务模块、无裸 print。
运行：python test_ui_menu_controller.py
"""
import ast
import os

from slime.ui.config import UILayout
from slime.ui.menu.model import MenuModel
from slime.ui.menu.controller import (
    ACTIVE_EPSILON,
    DRAW_MIN_OPEN,
    HOVER_NONE,
    OPEN_CLOSED,
    OPEN_FULL,
    SIZE_SNAP_EPSILON,
    MenuController,
    MenuGeometry,
)
from slime.ui.menu.ports import MenuIntentKind
from slime.panels.panel_base import CLOSE_EPSILON

errors = []
def check(cond, msg):
    if not cond:
        errors.append(msg)


class _FakeInput:
    """MenuInput 的最小桩（控制器只读 S/dt_scale/cursor_mx/cursor_my）。"""

    def __init__(self, mx=0.0, my=0.0, ds=1.0, S=2.0):
        self.S = S
        self.dt_scale = ds
        self.cursor_mx = mx
        self.cursor_my = my


def _geometry(n, target=(50.0, 60.0), center=(0.0, 0.0),
              item_h=20.0, eye_area=10.0):
    return MenuGeometry(
        target_hw=target[0], target_hh=target[1],
        center_x=center[0], center_y=center[1],
        item_h=item_h, eye_area=eye_area, row_count=n)


def _step(ctrl, inp, layout, geom):
    """视图 update 的等价编排：先缓动、再用缓动后几何更新悬停。"""
    intents = ctrl.advance(inp, layout, geom.target_hw, geom.target_hh)
    ctrl.settle_hover(inp, layout, geom)
    return intents


def _open_up(ctrl, layout, geom, frames=120):
    ctrl.request_open()
    inp = _FakeInput()
    for _ in range(frames):
        _step(ctrl, inp, layout, geom)


# ---------- 1. 开合缓动 ----------
def test_open_converges():
    m = MenuModel()
    c = MenuController(m)
    layout = UILayout()
    geom = _geometry(2)
    c.request_open()
    inp = _FakeInput()
    prev = -1.0
    for _ in range(120):
        _step(c, inp, layout, geom)
        check(c.open_amount >= prev, "开合度单调不减")
        check(c.open_amount <= OPEN_FULL + 1e-12, "开合度不越界 >1")
        prev = c.open_amount
    check(c.open_amount > 0.9999, f"足够帧后应收敛到 1，实际 {c.open_amount}")
    check(not c.closing, "打开后 closing=False")


def test_active_threshold():
    c = MenuController(MenuModel())
    c.open_amount = ACTIVE_EPSILON - 1e-6
    check(not c.is_active(), "低于 ACTIVE_EPSILON 不算展开")
    c.open_amount = ACTIVE_EPSILON + 1e-6
    check(c.is_active(), "高于 ACTIVE_EPSILON 算展开")


def test_toggle():
    c = MenuController(MenuModel())
    c.toggle()
    check(not c.closing, "未展开时 toggle=请求打开")
    c.open_amount = OPEN_FULL
    c.toggle()
    check(c.closing, "展开中 toggle=请求关闭")


# ---------- 2. 关闭归零发意图 ----------
def test_close_finished_intent():
    m = MenuModel()
    c = MenuController(m)
    layout = UILayout()
    geom = _geometry(2)
    _open_up(c, layout, geom)
    m.goto_page("子页", [("x", None)], add_back=False)
    m.set_busy(True)
    c.request_close()
    inp = _FakeInput()
    finished = 0
    frames = 0
    while c.closing and frames < 500:
        intents = _step(c, inp, layout, geom)
        frames += 1
        for it in intents:
            if it.kind is MenuIntentKind.CLOSED_FINISHED:
                finished += 1
                check(c.open_amount == OPEN_CLOSED, "发意图时已归零")
    check(finished == 1, f"整段关闭只应发 1 条 CLOSED_FINISHED，实际 {finished}")
    check(c.open_amount == 0.0 and not c.closing, "关闭结束状态归零")
    check(not m.busy, "关闭结束退忙碌")
    check(len(m.stack) == 0, "关闭结束清空页面栈")
    check(frames >= 1, "确实播放了关闭动画而非立即归零")


# ---------- 3. 尺寸缓动与吸附 ----------
def test_size_easing_snap():
    m = MenuModel()
    c = MenuController(m)
    layout = UILayout()
    inp = _FakeInput()
    # 首帧：disp 未初始化，直接对齐目标
    g1 = _geometry(2, target=(50.0, 60.0))
    c.advance(inp, layout, g1.target_hw, g1.target_hh)
    hw, hh = c.display_half_size(g1)
    check(hw == 50.0 and hh == 60.0, "首帧对齐目标尺寸")
    # 目标突变：逐帧逼近后精确吸附
    g2 = _geometry(2, target=(120.0, 140.0))
    last_hw = hw
    moved = False
    for _ in range(200):
        c.advance(inp, layout, g2.target_hw, g2.target_hh)
        hw, hh = c.display_half_size(g2)
        moved = moved or hw != last_hw
        last_hw = hw
    check(moved, "尺寸确实发生了缓动")
    check(hw == 120.0 and hh == 140.0, "吸附后精确等于目标（无残差）")
    # 再跑也不漂
    c.advance(inp, layout, g2.target_hw, g2.target_hh)
    hw, hh = c.display_half_size(g2)
    check(hw == 120.0 and hh == 140.0, "到位后保持稳定")


def test_snap_constant_value():
    check(0.0 < SIZE_SNAP_EPSILON and SIZE_SNAP_EPSILON == 0.15,
          "吸附阈值锁定 0.15（内部坐标）")


# ---------- 4. 悬停阈值/忙碌 ----------
def test_hover_threshold_and_busy():
    m = MenuModel()
    m.add_item("r0", lambda: None)
    m.add_item("r1", lambda: None)
    m.add_item("r2", lambda: None)
    c = MenuController(m)
    layout = UILayout()
    geom = _geometry(3)
    # top_y=-50；行0中心 y=-40、行2中心 y=0
    c.advance(_FakeInput(), layout, geom.target_hw, geom.target_hh)
    # 开合度不足阈值：即便指针在行上也不高亮
    c.open_amount = layout.hover_open_threshold - 0.01
    c.settle_hover(_FakeInput(0.0, -40.0), layout, geom)
    check(m.hover_index == HOVER_NONE, "半开阶段不做悬停高亮")
    # 超过阈值：命中行 0 / 行 2
    c.open_amount = layout.hover_open_threshold + 0.01
    c.settle_hover(_FakeInput(0.0, -40.0), layout, geom)
    check(m.hover_index == 0, "超过阈值后悬停行0")
    c.settle_hover(_FakeInput(0.0, 0.0), layout, geom)
    check(m.hover_index == 2, "悬停行2")
    # 面板外：-1
    c.settle_hover(_FakeInput(999.0, 0.0), layout, geom)
    check(m.hover_index == -1, "面板外无悬停")
    # 忙碌：强制无高亮
    m.set_busy(True)
    c.settle_hover(_FakeInput(0.0, -40.0), layout, geom)
    check(m.hover_index == HOVER_NONE, "忙碌时禁悬停")


# ---------- 5. 忙碌吞点击 ----------
def test_busy_swallows_click():
    m = MenuModel()
    m.add_item("a", lambda: None)
    c = MenuController(m)
    geom = _geometry(1)
    c.advance(_FakeInput(), UILayout(), geom.target_hw, geom.target_hh)
    c.open_amount = OPEN_FULL
    m.set_busy(True)
    intents = c.click_at(0.0, -40.0, geom)
    check(intents == [], "忙碌点击不产出意图")
    check(not c.closing, "忙碌点击不关闭")
    check(len(m.stack) == 0, "忙碌点击不导航")


# ---------- 6. 叶子分发 ----------
def test_leaf_dispatch():
    m = MenuModel()
    m.add_item("keep", lambda: True)       # 行0：保持打开
    m.add_item("close", lambda: None)      # 行1：返回 None → 关闭
    m.add_item("dis", None)                # 行2：禁用项
    c = MenuController(m)
    layout = UILayout()
    geom = _geometry(3)
    c.advance(_FakeInput(), layout, geom.target_hw, geom.target_hh)
    c.open_amount = OPEN_FULL
    # 行0：keep_open
    c.click_at(0.0, -40.0, geom)
    check(not c.closing, "叶子返回 True 保持打开")
    # 行1：关闭（top_y=-50，行1中心 y=-20）
    c.click_at(0.0, -20.0, geom)
    check(c.closing, "叶子返回非 True 请求关闭")
    # 行2：禁用项无反应
    c.request_open()
    c.click_at(0.0, 0.0, geom)
    check(not c.closing, "禁用项（callback=None）点击无反应")


# ---------- 7. 导航重置 hover ----------
def test_navigation_resets_hover():
    m = MenuModel()
    m.add_submenu("子", [("动作", lambda: None)])
    c = MenuController(m)
    geom = _geometry(1)
    c.advance(_FakeInput(), UILayout(), geom.target_hw, geom.target_hh)
    c.open_amount = OPEN_FULL
    m.hover_index = 0
    c.click_at(0.0, -40.0, geom)  # 点子菜单入口
    check(len(m.stack) == 1, "进入子菜单压栈")
    check(m.hover_index == HOVER_NONE, "进入子菜单重置 hover")
    # 子页面 = [动作, 返回]，共 2 行；top_y=-50，返回项行区间[-30,-10]、中心 y=-20
    geom2 = _geometry(2)
    m.hover_index = 1
    c.click_at(0.0, -20.0, geom2)
    check(len(m.stack) == 0, "点返回出栈")
    check(m.hover_index == HOVER_NONE, "返回也重置 hover")


# ---------- 8. 点面板外关闭 ----------
def test_click_outside_closes():
    m = MenuModel()
    m.add_item("a", lambda: True)
    c = MenuController(m)
    geom = _geometry(1)
    c.advance(_FakeInput(), UILayout(), geom.target_hw, geom.target_hh)
    c.open_amount = OPEN_FULL
    c.click_at(800.0, 800.0, geom)
    check(c.closing, "点面板外请求关闭")


# ---------- 9. 硬关闭 ----------
def test_hard_reset():
    m = MenuModel()
    c = MenuController(m)
    c.request_open()
    c.open_amount = 0.7
    m.goto_page("页", [("x", None)], add_back=False)
    m.set_busy(True)
    c.hard_reset()
    check(c.open_amount == OPEN_CLOSED, "硬关闭归零")
    check(not c.closing, "硬关闭停动画")
    check(len(m.stack) == 0, "硬关闭清栈")
    check(m.busy, "硬关闭刻意不动 busy（与历史三行直写逐字一致）")


# ---------- 10. 常量正名 ----------
def test_named_constants():
    check(OPEN_CLOSED == 0.0 and OPEN_FULL == 1.0, "开合端点常量")
    check(HOVER_NONE == -1, "无悬停哨兵")
    check(ACTIVE_EPSILON == CLOSE_EPSILON == 0.001,
          "ACTIVE_EPSILON 复用 panel_base.CLOSE_EPSILON，单一真相源")
    check(DRAW_MIN_OPEN == 0.01 and DRAW_MIN_OPEN != ACTIVE_EPSILON,
          "绘制门 0.01 独立存在，禁止与 0.001 合并")


# ---------- 11. 源码护栏：零 Qt / 无业务依赖 / 无裸 print ----------
def test_controller_source_pure():
    here = os.path.dirname(__file__)
    src_path = os.path.join(here, "slime", "ui", "menu", "controller.py")
    with open(src_path, "r", encoding="utf-8") as fh:
        src = fh.read()
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                check(not a.name.startswith("PySide6"), "controller 不得 import Qt")
                check(not a.name.startswith("slime"), "controller 不得绝对 import slime.*")
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                check(not node.module.startswith("PySide6"), "controller 不得 from Qt")
                check(not node.module.startswith("slime"),
                      "controller 只用相对导入，不得绝对 from slime.*")
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "print":
            check(False, "controller 不得裸 print")


ALL_TESTS = [
    test_open_converges,
    test_active_threshold,
    test_toggle,
    test_close_finished_intent,
    test_size_easing_snap,
    test_snap_constant_value,
    test_hover_threshold_and_busy,
    test_busy_swallows_click,
    test_leaf_dispatch,
    test_navigation_resets_hover,
    test_click_outside_closes,
    test_hard_reset,
    test_named_constants,
    test_controller_source_pure,
]


def run_all():
    for t in ALL_TESTS:
        print(f"[{t.__name__}]")
        t()
    print()
    if errors:
        print(f"UI MENU CONTROLLER TESTS FAILED: {len(errors)} -> {errors}")
        raise SystemExit(1)
    print("ALL UI MENU CONTROLLER TESTS PASSED")


if __name__ == "__main__":
    run_all()
