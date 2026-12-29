#!/usr/bin/env python3
"""离屏冒烟测试：验证修改后的代码路径不报错。"""

import os, sys

os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QPointF, QPoint, Qt

app = QApplication.instance() or QApplication([])
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from slime_ball import SlimeBall
from slime.states import IDLE, DRAG, HANG, FALL, MENU, RELEASE
from slime.behavior.effects import compute_membrane, _shape_normalized_dist
from slime.behavior.body.path import build_body_path

w = SlimeBall()
w.show()
# 测试中停止 QTimer，改由 grab() 触发 paintEvent 中的 catch-up tick
# （固定 dt=REF_DT, dt_scale=1.0），保证物理步进确定性、不依赖墙钟。
w.timer.stop()
app.processEvents()

errors = []


def check(name, cond):
    print(f"  {'OK' if cond else 'FAIL'}  {name}")
    if not cond:
        errors.append(name)


check("R=18", abs(w.R - 18.0) < 0.01)
check("IW=650", w.IW == 650)
check("enter_R/exit_R 已删除", not hasattr(w, "enter_R") and not hasattr(w, "exit_R"))
check("boundary.R 同步", abs(w.boundary.R - 36.0) < 0.01)

for _ in range(10):
    w.grab()
    app.processEvents()
check("IDLE 10 帧无异常", w.state == IDLE)

center = w.mapToGlobal(QPoint(int(w.cx * w.S), int(w.cy * w.S)))
far = w.mapToGlobal(QPoint(5, 5))
check("_hit_body 球心命中", w._hit_body(center) == True)
check("_hit_body 远处不命中", w._hit_body(far) == False)

w.state = DRAG
w.dragging = True
w.press_time = w.engine_time - 1.0  # 长按判定改用引擎累计时间（帧率无关，P3-4）
w.grab()
app.processEvents()
check("DRAG 长按 -> HANG", w.state == HANG)

w.mouse_vx = 0
w.mouse_vy = 0
bx_s = w.x() + w.bx * w.S
by_s = w.y() + w.by * w.S
w.move(int(bx_s - w.cx * w.S), int(by_s - w.cy * w.S))
w.ax = 2 * w.cx - w.bx
w.ay = 2 * w.cy - w.by
w.ax_v = w.ay_v = 0.0
w.bx = float(w.cx)
w.by = float(w.cy)
w.bx_v = w.by_v = 0.0
w.state = FALL
w.fall_vy = 0.0
w.squash = 0.0
w.stick_nx = 0.0
w.stick_ny = 1.0
w.fall_ground_y = by_s + w.cfg.fall_drop_dist * w.R * w.S
for _ in range(300):
    w.grab()
    app.processEvents()
    if w.state == IDLE:
        break
check("FALL 最终 -> IDLE", w.state == IDLE)

w.state = FALL
w.fall_vy = 15.0
w.squash = 0.0
w.squash_v = 0.0
w.fall_ground_y = w.y() + w.cy * w.S + 5
w.stick_nx = 0.0
w.stick_ny = 1.0
w.grab()
app.processEvents()
check("FALL 撞底反弹 (vy<0)", w.fall_vy < 0)
check("FALL 撞底触发 squash", w.squash > 0.1)
check("FALL squash 用反弹前速度 (>0.7)", w.squash > 0.7)

g = w.screen_geo
w.move(g.width() - 200, 0)
app.processEvents()
w.state = MENU
w.menu.open_amount = 1.0
w.menu.closing = False
w.grab()
app.processEvents()
mcx, mcy = w.menu.shape_center(w)
ox, oy = w.menu.screen_offset(w)
nd_center = _shape_normalized_dist(w, mcx, mcy)
check(f"MENU 避让触发 (ox={ox:.1f})", ox < -1.0)
check(f"MENU 形状中心 nd~0 ({nd_center:.3f})", nd_center < 0.05)
nd_old = ((mcx - w.cx) ** 2 + (mcy - w.cy) ** 2) ** 0.5 / w.R
check(f"MENU 膜判定用避让后中心 (旧中心 nd={nd_old:.2f})", nd_old > 0.5)
w.state = IDLE

w._prev_inside = True
w._inside = True
w.state = HANG
compute_membrane(w)
check("HANG 时 _prev_inside 重置为 None", w._prev_inside is None)
w.state = IDLE
w.grab()
app.processEvents()
check("IDLE 首帧 crossing 保护", w._prev_inside is None or w._prev_inside == w._inside)

w.state = RELEASE
w.ax = w.cx + w.R * 0.9
w.ay = w.cy
w.ax_v = w.ay_v = 0.0
w.grab()
app.processEvents()
check("RELEASE 尖端 0.9R 不瞬间完成", w.state == RELEASE)

import slime.render.compositor as R
import inspect

src = inspect.getsource(R)
check("renderer 不 import STICK", "STICK" not in src.split("class")[0])

w.state = IDLE


class FakeEvent:
    def __init__(self, pos, btn=Qt.RightButton):
        self._pos = pos
        self._btn = btn

    def button(self):
        return self._btn

    def globalPosition(self):
        class P:
            def __init__(self, p):
                self.p = p

            def toPoint(self):
                return self.p

        return P(self._pos)

    def ignore(self):
        pass


w.mousePressEvent(FakeEvent(far))
check("右键身体外不开菜单", w.state == IDLE)

w.cfg.radius_screen = 50.0
w._init_geometry()
check("改 radius 后 boundary.R 更新", abs(w.boundary.R - 50.0) < 0.01)
check("改 radius 后 R 更新", abs(w.R - 25.0) < 0.01)
w.cfg.radius_screen = 36.0
w._init_geometry()

import slime.config as C

# P3-11：直接比对 SETTINGS 列表中的编号顺序，而非检查源码字符串位置
_ids = [s.id for s in C.SETTINGS]
check("6028 在 6027 之后", _ids.index(6028) > _ids.index(6027))

# 窗口之前被 move 过，重新计算当前位置下的身体中心
w.move(0, 0)
app.processEvents()
center = w.mapToGlobal(QPoint(int(w.cx * w.S), int(w.cy * w.S)))
far = w.mapToGlobal(QPoint(5, 5))
w.state = IDLE
w.dragging = False
w.mousePressEvent(FakeEvent(far, Qt.LeftButton))
check("左键身体外不开始 DRAG", w.state == IDLE and w.dragging == False)

w.mousePressEvent(FakeEvent(center, Qt.LeftButton))
check("左键身体内开始 DRAG", w.state == DRAG and w.dragging == True)
check("DRAG 开始 squash_v 清零", w.squash_v == 0.0)

w.state = MENU
w.menu.open_amount = 1.0
w.menu.closing = False
w.menu._closing = False
w.mousePressEvent(FakeEvent(far, Qt.LeftButton))
check("MENU 左键形状外穿透(菜单仍开)", w.menu.is_active())

# 眼睛表情：三种 expression 各渲染一帧不报错
from slime.render.layers.face import EXPR_NORMAL, EXPR_SQUEEZE, EXPR_HOLLOW

w.state = IDLE
w.dragging = False
for _ in range(3):
    w.grab()
    app.processEvents()
expr_ok = True
for _expr in (EXPR_NORMAL, EXPR_SQUEEZE, EXPR_HOLLOW):
    w.expression = _expr
    try:
        w.grab()
        app.processEvents()
    except Exception as ex:
        expr_ok = False
        print(f"    expression {_expr} raised: {ex}")
check("三种眼睛表情渲染无异常", expr_ok)
w.expression = EXPR_NORMAL
# 未识别 expression 回退 normal 不报错
w.expression = "nonexistent"
try:
    w.grab()
    app.processEvents()
    unknown_ok = True
except Exception:
    unknown_ok = False
check("未识别表情回退normal", unknown_ok)
w.expression = EXPR_NORMAL
# 新 config 字段与 SettingSpec 存在
from slime import get_setting_by_id

check("5015 eye_squeeze_stroke_ratio", get_setting_by_id(5015).key == "eye_squeeze_stroke_ratio")
check("5016 eye_hollow_ratio", get_setting_by_id(5016).key == "eye_hollow_ratio")
check("eye_hollow_ratio 默认 2/3", abs(w.cfg.eye_hollow_ratio - 2 / 3) < 1e-3)

# ---- 超椭圆圆角与平顶水滴几何 ----
from slime.shapes import _corner_blend_points, _rounded_rect_edge
from slime.behavior.body.path import build_teardrop_path
from slime import states as _st
import math as _math

# 11005-11007 注册；9017 已随联邦配置迁入 ui 切片（去数字编号）
check("11005 teardrop_tip_width_screen", get_setting_by_id(11005).key == "teardrop_tip_width_screen")
check("11006 teardrop_corner_ratio", get_setting_by_id(11006).key == "teardrop_corner_ratio")
check("11007 teardrop_corner_n", get_setting_by_id(11007).key == "teardrop_corner_n")
check("9017 数字编号已退场", get_setting_by_id(9017) is None)
check("9017 对应值只在 ui.theme.panel_corner_size_screen", abs(w.cfg.ui.theme.panel_corner_size_screen - 14.0) < 1e-9)
check("teardrop_tip_width_screen 默认 8", abs(w.cfg.teardrop_tip_width_screen - 8.0) < 1e-3)
# _corner_blend_points: n=2 直角退化为圆弧（圆心 V+s*e_prev+s*e_next，半径 s）
_cpts = _corner_blend_points((0, 0), (1, 0), (0, 1), 2.0, 2.0, 64)
_dists = [_math.hypot(p[0] - 2.0, p[1] - 2.0) for p in _cpts]
check("圆角 n=2 退化为圆弧", max(_dists) - min(_dists) < 1e-6 and abs(_dists[0] - 2.0) < 1e-6)
# _corner_blend_points: n=1 为直切角（u+v=s）
_cpts1 = _corner_blend_points((0, 0), (1, 0), (0, 1), 2.0, 1.0, 20)
check("圆角 n=1 为直切角", all(abs((p[0] + p[1]) - 2.0) < 1e-9 for p in _cpts1))
# _corner_blend_points: 端点在边上、G1 切线沿边方向
check("圆角起点在入边", abs(_cpts[0][0] - 2.0) < 1e-9 and abs(_cpts[0][1]) < 1e-9)
check("圆角终点在出边", abs(_cpts[-1][0]) < 1e-9 and abs(_cpts[-1][1] - 2.0) < 1e-9)
# _rounded_rect_edge: 直边命中
_rx, _ry = _rounded_rect_edge(0, 0, 50, 30, 10, 2, 0.0, 1.0)
check("圆角矩形直边命中", abs(_rx) < 1e-9 and abs(_ry - 30.0) < 1e-9)
# _rounded_rect_edge: 圆角区命中（n=2 在圆上）
_rx, _ry = _rounded_rect_edge(0, 0, 50, 30, 10, 2, 2.0, 1.0)
check("圆角矩形圆角命中", abs((_ry - 20) ** 2 + (_rx - 40) ** 2 - 100) < 1e-3)
# _rounded_rect_edge: corner_s=0 退化为尖角矩形（用陡射线命中右上角）
_rx, _ry = _rounded_rect_edge(0, 0, 50, 30, 0, 2, 2.0, 1.0)
check("圆角矩形 s=0 尖角", abs(_rx - 50) < 1e-9 and abs(_ry - 25) < 1e-9)
# 平顶水滴：切线点在圆上且切线垂直半径（acos 修正）
w.state = _st.HANG
w.body_cx = w.cx
w.body_cy = w.cy
w.ax = w.cx
w.ay = w.cy - 2 * w.R
w.cfg.teardrop_tip_width_screen = 8
_p = build_teardrop_path(w)
_el0 = _p.elementAt(0)
_B = (w.body_cx, w.body_cy)
_R = w.R
check("平顶水滴切点在圆上", abs(_math.hypot(_el0.x - _B[0], _el0.y - _B[1]) - _R) < 1e-6)
# 平顶水滴路径元素数 > 尖顶（有圆角点）
w.cfg.teardrop_tip_width_screen = 0
_p0 = build_teardrop_path(w)
w.cfg.teardrop_tip_width_screen = 8
_p1 = build_teardrop_path(w)
check("平顶水滴路径比尖顶长", _p1.elementCount() > _p0.elementCount())
# 平顶水滴 smoothstep 收回（tip≈R 时退回圆形路径）
w.cfg.teardrop_tip_width_screen = 8
w.ay = w.cy - w.R - 1  # 刚出圆面
_pm = build_teardrop_path(w)
check("水滴收回时近圆形", _pm.elementCount() <= w.cfg.circle_segments + 2)

# ---- 多边形身体 ----
from slime.shapes import smooth_polygon, _polygon_edge_radii, _interp_angle, prim_tentacle_path
from slime.config import SETTINGS

w.state = _st.IDLE
w.poly_sides = 0
w.poly_morph = 0.0
w.tentacles = []
_sp = smooth_polygon([(0, -10), (8.66, 5), (-8.66, 5)], 3.0, 4, 8)
check("smooth_polygon 点数", len(_sp) == 3 * (8 + 1))
import math as _m

# 平顶正方形（rotation=π/4），0°方向为右边中点，半径=inradius
_angs, _rads = _polygon_edge_radii(0, 0, 4, 10, 2.0, 4, rotation=_m.pi / 4)
_r0 = _interp_angle(_angs, _rads, 0.0)
check("正方形边中点半径=inradius", abs(_r0 - 10 * _m.cos(_m.pi / 4)) < 0.5)
w.poly_sides = 3
w.poly_morph = 1.0
_pp = build_body_path(w)
check("多边形路径元素数>圆", _pp.elementCount() > w.cfg.circle_segments)
w.poly_sides = 0
w.poly_morph = 0.0

# ---- 触手（纯梯形+布尔并集，v0.1.10） ----
_tc = {"base_angle": -_m.pi / 2, "tip_dist": 36.0, "tip_hw": 2.0, "growth": 1.0}
_cap = prim_tentacle_path(w, _tc)
check("触手梯形路径非空", _cap is not None and _cap.elementCount() > 4)
check("触手 growth=0 返回 None", prim_tentacle_path(w, dict(_tc, growth=0.0)) is None)
# 触手方向旋转 180° 后路径应对称（朝下）
_tc_down = dict(_tc, base_angle=_m.pi / 2)
_cap_down = prim_tentacle_path(w, _tc_down)
check("触手朝下路径非空", _cap_down is not None and _cap_down.elementCount() > 4)
# 触手是本体轮廓的一部分：单一子路径，无内部边缘
w.tentacles = [_tc]
_pt = build_body_path(w)
check("body+触手为单一闭合路径", _pt.elementCount() > w.cfg.circle_segments and _pt.contains(QPointF(w.cx, w.cy)))
check("body+触手路径比纯圆长", _pt.elementCount() > w.cfg.circle_segments)
w.tentacles = []

# ---- config 编号 ----
check("11008 poly_corner_ratio", any(i.id == 11008 for i in SETTINGS))
check("11009 poly_corner_n", any(i.id == 11009 for i in SETTINGS))
check("11010 已废弃不存在", not any(i.id == 11010 for i in SETTINGS))
check("11011 已废弃不存在", not any(i.id == 11011 for i in SETTINGS))

# ---- demo 模块 ----
from slime.behavior.controllers.demo import Demo, SEQUENCE

_d = Demo(w.cfg)
check("Demo 初始 inactive", not _d.active)
_d.start(w)
check("Demo start active", _d.active)
check("Demo 序列非空", len(SEQUENCE) > 10)
_d.stop(w)
check("Demo stop 复原", w.expression == "normal" and w.poly_sides == 0 and w.tentacles == [])

print()
if errors:
    print(f"FAILED: {errors}")
    if __name__ == "__main__":
        sys.exit(1)
else:
    print("ALL TESTS PASSED")


def test_smoke():
    """pytest 入口：验证冒烟测试全部通过。
    模块级代码在 import 时已执行，此处检查结果。"""
    assert len(errors) == 0, f"Smoke tests failed: {errors}"
