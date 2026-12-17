#!/usr/bin/env python3
"""阶段二：输入路由 input_router 的纯逻辑分支矩阵回归（不建 QApplication）。

鼠标判定已从 slime_ball 收编进 slime/input_router.py。逐帧对拍只覆盖帧循环，
覆盖不到事件分支，故本测试用假 ctx + 可桩的 hit_body/open_menu 离线锁死：
  1. hit_body：正常 contains 真/假；build_body_path 抛异常时放行 False 且限流计数；
  2. MouseVelocityTracker：60fps 与高刷屏（dt 减半、位移减半）得到相同等效速度；
  3. route_press：表单拦截（左/右）、菜单左键命中/穿透、菜单右键关闭/安装中取消/
     穿透、身体左键抓起（真实 begin_drag）、HANG 左键不重起 drag、身体右键开菜单、
     右键穿透、拖动/悬挂中右键 NONE、中键 NONE；
  4. route_move：DRAG 拖动返回目标点，其余 None；
  5. route_release：HANG 高速甩 -> FLY、低速落 -> FALL（真实 release_hang 阈值）、
     DRAG -> IDLE、非左键不消费且不改 dragging。

运行：python test_input_router.py
"""
import os
import sys
from types import SimpleNamespace

# 纯逻辑测试：不实例化 QApplication（只用 Qt 枚举常量与 QPoint，无需 GUI）。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import QPoint, Qt

from slime.physics import REF_DT
from slime.states import IDLE, DRAG, HANG, FLY, FALL, MENU
import slime.input_router as ir
from slime.input_router import (hit_body, route_press, route_move, route_release,
                                MouseVelocityTracker, PressAction)

errors = []


def check(name, cond):
    print(f"  {'OK' if cond else 'FAIL'}  {name}")
    if not cond:
        errors.append(name)


# ---------------------------------------------------------------------------
# 测试替身
# ---------------------------------------------------------------------------
class FakeForm:
    def __init__(self):
        self.req = None
        self.pressed = []
        self.cancelled = 0

    def press(self, gp):
        self.pressed.append(gp)

    def cancel(self):
        self.cancelled += 1


class FakeMenu:
    def __init__(self):
        self.active = False
        self.busy = False
        self.clicks = []
        self.closed = 0

    def is_active(self):
        return self.active

    def handle_click(self, ctx, gp):
        self.clicks.append(gp)

    def close(self):
        self.closed += 1


class FakeBehavior:
    def __init__(self):
        self.interacts = 0

    def on_user_interact(self, ctx):
        self.interacts += 1


class FakeScriptHost:
    def __init__(self):
        self.cancelled = 0

    def cancel_install(self, ctx):
        self.cancelled += 1


class FakeScreenGeo:
    def width(self):
        return 1920

    def height(self):
        return 1080


class FakeCtx:
    """最小 ctx：覆盖 input_router 与真实 states 迁移入口会读写的字段。"""

    def __init__(self, state=IDLE, **kw):
        self.S = 1
        self.R = 50.0
        self.state = state
        self.engine_time = 3.5
        self.dt = REF_DT
        self.dragging = False
        self.press_time = 0.0
        self.drag_offset = QPoint(0, 0)
        self.mouse_vx = 0.0
        self.mouse_vy = 0.0
        # 质心/尖端/飞行下坠/挤压粘滞（release_hang / begin_drag 会写）
        self.cx = self.cy = 50.0
        self.bx = self.by = 50.0
        self.bx_v = self.by_v = 0.0
        self.ax = self.ay = 50.0
        self.ax_v = self.ay_v = 0.0
        self.fly_vx = self.fly_vy = self.fall_vy = 0.0
        self.fall_ground_y = 0.0
        self.fall_screen_width = 0
        self.squash = self.squash_v = 0.0
        self.stretch_amt = 0.0
        self.stick_nx = self.stick_ny = 0.0
        self.stick_grace = False
        self.stick_side = None
        # hit_body 异常限流计数（仍挂 ctx）
        self._hit_body_error_count = 0
        self._hit_body_last_log = 0.0
        self.cfg = SimpleNamespace(
            mouse_vel_smooth=0.45, fly_threshold=13.0, fly_speed_mul=1.0,
            fall_drop_dist=2.0, R=50.0, click_particle_count=0,
            click_particle_speed=0)
        self.screen_geo = FakeScreenGeo()
        self.form_controller = FakeForm()
        self.menu = FakeMenu()
        self.behavior = FakeBehavior()
        self.script_host = FakeScriptHost()
        self.moves = []
        for k, v in kw.items():
            setattr(self, k, v)

    # QWidget 侧能力（route_release / begin_drag / 命中坐班会调）
    def x(self):
        return 0

    def y(self):
        return 0

    def move(self, *a):
        self.moves.append(a)

    def frameGeometry(self):
        geo = SimpleNamespace()
        geo.topLeft = lambda: QPoint(0, 0)
        return geo

    def mapFromGlobal(self, gp):
        return QPoint(gp.x(), gp.y())  # S=1，内部坐标即全局坐标


class FakePath:
    def __init__(self, inside):
        self._inside = inside

    def contains(self, pt):
        return self._inside


# ---------------------------------------------------------------------------
# 1. hit_body：正常判定 + 异常限流
# ---------------------------------------------------------------------------
print("[test_hit_body]")
ctx = FakeCtx()
orig_bbp = ir.build_body_path
try:
    ir.build_body_path = lambda c, use_cache=True: FakePath(True)
    check("命中（contains True）", hit_body(ctx, QPoint(50, 50)) is True)
    ir.build_body_path = lambda c, use_cache=True: FakePath(False)
    check("不命中（contains False）-> 放行", hit_body(ctx, QPoint(999, 999)) is False)
    check("正常路径不增加异常计数", ctx._hit_body_error_count == 0)

    def boom(c, use_cache=True):
        raise RuntimeError("boom")

    ir.build_body_path = boom
    r1 = hit_body(ctx, QPoint(50, 50))
    first_log = ctx._hit_body_last_log
    r2 = hit_body(ctx, QPoint(50, 50))
    check("异常时放行 False", r1 is False and r2 is False)
    check("异常计数累加（2 次）", ctx._hit_body_error_count == 2)
    check("5 秒内限流：last_log 不重复刷新",
          first_log > 0 and ctx._hit_body_last_log == first_log)
finally:
    ir.build_body_path = orig_bbp

# ---------------------------------------------------------------------------
# 2. MouseVelocityTracker：平滑 + 帧率无关归一
# ---------------------------------------------------------------------------
print("[test_velocity_tracker]")
t = MouseVelocityTracker(QPoint(0, 0))
c60 = FakeCtx(dt=REF_DT)
t.update(c60, QPoint(60, -30))
check("60fps 平滑 x（0.45*60=27）", abs(c60.mouse_vx - 27.0) < 1e-9)
check("60fps 平滑 y（0.45*-30=-13.5）", abs(c60.mouse_vy + 13.5) < 1e-9)
check("tracker 记住上一帧位置", t.prev_gpos == QPoint(60, -30))

# 高刷屏：dt 减半、每帧位移也减半，归一化后等效速度必须一致
t2 = MouseVelocityTracker(QPoint(0, 0))
c120 = FakeCtx(dt=REF_DT / 2)
t2.update(c120, QPoint(30, -15))
check("高刷屏帧率无关：x 仍为 27", abs(c120.mouse_vx - 27.0) < 1e-9)
check("高刷屏帧率无关：y 仍为 -13.5", abs(c120.mouse_vy + 13.5) < 1e-9)

# ---------------------------------------------------------------------------
# 3. route_press：表单拦截
# ---------------------------------------------------------------------------
print("[test_press_form]")
ctx = FakeCtx()
ctx.form_controller.req = object()  # 表单打开
orig_hit = ir.hit_body
try:
    ir.hit_body = lambda c, g: True
    gp = QPoint(50, 50)
    r = route_press(ctx, Qt.LeftButton, gp)
    check("表单打开左键 -> FORM_PRESS 且交表单",
          r.action == PressAction.FORM_PRESS and ctx.form_controller.pressed == [gp])
    r = route_press(ctx, Qt.RightButton, gp)
    check("表单打开右键命中 -> FORM_CANCEL",
          r.action == PressAction.FORM_CANCEL and ctx.form_controller.cancelled == 1)

    ir.hit_body = lambda c, g: False
    r = route_press(ctx, Qt.LeftButton, gp)
    check("表单打开左键不判命中（始终交表单）",
          r.action == PressAction.FORM_PRESS and len(ctx.form_controller.pressed) == 2)
    r = route_press(ctx, Qt.RightButton, gp)
    check("表单打开右键未命中 -> IGNORE", r.action == PressAction.IGNORE)
finally:
    ir.hit_body = orig_hit

# ---------------------------------------------------------------------------
# 4. route_press：菜单打开时
# ---------------------------------------------------------------------------
print("[test_press_menu]")
ctx = FakeCtx(state=MENU)
ctx.menu.active = True
try:
    ir.hit_body = lambda c, g: True
    gp = QPoint(50, 50)
    r = route_press(ctx, Qt.LeftButton, gp)
    check("菜单左键命中 -> MENU_CLICK",
          r.action == PressAction.MENU_CLICK and ctx.menu.clicks == [gp])
    ctx.menu.busy = True
    r = route_press(ctx, Qt.RightButton, gp)
    check("菜单右键命中且安装忙碌 -> INSTALL_CANCEL",
          r.action == PressAction.INSTALL_CANCEL
          and ctx.script_host.cancelled == 1 and ctx.menu.closed == 0)
    ctx.menu.busy = False
    r = route_press(ctx, Qt.RightButton, gp)
    check("菜单右键命中非忙碌 -> MENU_CLOSE",
          r.action == PressAction.MENU_CLOSE and ctx.menu.closed == 1)

    ir.hit_body = lambda c, g: False
    check("菜单左键未命中 -> IGNORE",
          route_press(ctx, Qt.LeftButton, gp).action == PressAction.IGNORE)
    check("菜单右键未命中 -> IGNORE",
          route_press(ctx, Qt.RightButton, gp).action == PressAction.IGNORE)
finally:
    ir.hit_body = orig_hit

# ---------------------------------------------------------------------------
# 5. route_press：身体抓起 / 开菜单 / 穿透 / 中键
# ---------------------------------------------------------------------------
print("[test_press_body]")
ctx = FakeCtx(state=IDLE)
try:
    ir.hit_body = lambda c, g: True
    gp = QPoint(40, 60)
    r = route_press(ctx, Qt.LeftButton, gp)
    check("非菜单左键命中 -> GRAB", r.action == PressAction.GRAB)
    check("GRAB 给出内部坐标", r.grab_local == (40.0, 60.0))
    check("抓起先停 demo/wander（on_user_interact）", ctx.behavior.interacts == 1)
    check("dragging/press_time 已置位",
          ctx.dragging is True and ctx.press_time == 3.5)
    check("IDLE 起抓起走真实 begin_drag -> DRAG", ctx.state == DRAG)
    check("begin_drag 设置 drag_offset", ctx.drag_offset == gp)

    # HANG 左键命中：仍抓起给涟漪，但不重起 begin_drag（状态保持 HANG）
    ctx2 = FakeCtx(state=HANG)
    r2 = route_press(ctx2, Qt.LeftButton, gp)
    check("HANG 左键命中仍 GRAB（涟漪/粒子照发）", r2.action == PressAction.GRAB)
    check("HANG 下不调用 begin_drag（状态保持 HANG）", ctx2.state == HANG)

    # 右键开菜单（open_menu 桩，避免菜单快照依赖）
    opened = []
    orig_open = ir.open_menu
    ir.open_menu = lambda c: opened.append(1)
    ctx3 = FakeCtx(state=IDLE)
    r3 = route_press(ctx3, Qt.RightButton, gp)
    check("非菜单右键命中 -> OPEN_MENU", r3.action == PressAction.OPEN_MENU)
    check("open_menu 被调用一次", opened == [1])

    # DRAG/HANG 中右键：不弹菜单、不穿透（NONE，事件保持默认接受）
    ctx4 = FakeCtx(state=DRAG)
    check("拖动中右键 -> NONE",
          route_press(ctx4, Qt.RightButton, gp).action == PressAction.NONE)
    ir.open_menu = orig_open

    # 中键：不处理
    check("中键 -> NONE",
          route_press(FakeCtx(state=IDLE), Qt.MiddleButton, gp).action
          == PressAction.NONE)

    ir.hit_body = lambda c, g: False
    check("非菜单左键未命中 -> IGNORE",
          route_press(FakeCtx(state=IDLE), Qt.LeftButton, gp).action
          == PressAction.IGNORE)
    ctx5 = FakeCtx(state=IDLE)
    check("非菜单右键未命中 -> IGNORE",
          route_press(ctx5, Qt.RightButton, gp).action == PressAction.IGNORE)
    check("穿透时不触发 on_user_interact", ctx5.behavior.interacts == 0)
finally:
    ir.hit_body = orig_hit

# ---------------------------------------------------------------------------
# 6. route_move
# ---------------------------------------------------------------------------
print("[test_route_move]")
ctx = FakeCtx(state=DRAG)
ctx.dragging = True
ctx.drag_offset = QPoint(10, 20)
target = route_move(ctx, QPoint(110, 220))
check("DRAG 拖动返回目标窗口点", target == QPoint(100, 200))
ctx.dragging = False
check("未拖动返回 None", route_move(ctx, QPoint(110, 220)) is None)
ctx.dragging = True
ctx.state = HANG
check("悬挂中移动返回 None（状态机跟随）", route_move(ctx, QPoint(110, 220)) is None)

# ---------------------------------------------------------------------------
# 7. route_release：HANG 高速甩 / 低速落 / DRAG / 非左键
# ---------------------------------------------------------------------------
print("[test_route_release]")
# 高速：speed=100 > fly_threshold(13) -> FLY
hi = FakeCtx(state=HANG)
hi.dragging = True
hi.mouse_vx, hi.mouse_vy = 100.0, 0.0
consumed = route_release(hi, Qt.LeftButton)
check("HANG 高速松手消费事件", consumed is True)
check("HANG 高速 -> FLY", hi.state == FLY)
check("FLY 速度取鼠标速度 *fly_speed_mul", abs(hi.fly_vx - 100.0) < 1e-9)
check("松手即清 dragging", hi.dragging is False)

# 低速：speed=1 < 13 -> FALL
lo = FakeCtx(state=HANG)
lo.dragging = True
lo.mouse_vx, lo.mouse_vy = 1.0, 0.0
route_release(lo, Qt.LeftButton)
check("HANG 低速松手 -> FALL", lo.state == FALL)
check("FALL 记录屏宽", lo.fall_screen_width == 1920)

# DRAG -> IDLE
d = FakeCtx(state=DRAG)
d.dragging = True
route_release(d, Qt.LeftButton)
check("DRAG 松手 -> IDLE", d.state == IDLE)

# 非左键：不消费、不改 dragging
n = FakeCtx(state=HANG)
n.dragging = True
check("右键松手不消费", route_release(n, Qt.RightButton) is False)
check("非左键不改 dragging/状态", n.dragging is True and n.state == HANG)

# ---------------------------------------------------------------------------
# 汇总
# ---------------------------------------------------------------------------
print()
if errors:
    print(f"INPUT ROUTER TESTS FAILED: {len(errors)} -> {errors}")
    sys.exit(1)
print("ALL INPUT ROUTER TESTS PASSED")
