#!/usr/bin/env python3
"""wander.py 单元测试：启停、状态转换、动效意图、帧率无关性。

运行方式：
    python test_wander.py          # 直接运行
    pytest test_wander.py -v       # pytest 方式
"""
import os
import sys
import math

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication

app = QApplication.instance() or QApplication([])

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from slime_ball import SlimeBall
from slime.states import IDLE, FLY, STICK, MENU, FALL
from slime.behavior.controllers.wander import WanderController
from slime.config import SlimeConfig

errors = []


def check(name, cond):
    status = "OK" if cond else "FAIL"
    print(f"  {status}  {name}")
    if not cond:
        errors.append(name)


def make_ctx():
    """创建一个 SlimeBall 实例用于测试。"""
    w = SlimeBall()
    w.timer.stop()
    w.wander = WanderController(w.cfg)
    return w


# ---- 启停测试 ----
def test_start_stop():
    w = make_ctx()
    check("初始 inactive", not w.wander.active)
    w.wander.start(w)
    check("start 后 active", w.wander.active)
    check("start 后 wander_waves 初始化为空列表", w.wander_waves == [])
    check("start 后 wander_shape=0", w.wander_shape == 0.0)
    w.wander.stop(w)
    check("stop 后 inactive", not w.wander.active)
    check("stop 后意图字段清零", w.wander_shape == 0.0 and w.wander_dir_x == 0.0 and w.wander_waves == [])


# ---- IDLE → FLY 转换测试 ----
def test_idle_to_fly():
    w = make_ctx()
    w.wander.start(w)
    w.state = IDLE
    # 设置极短的 idle 时间，强制下一帧起飞
    w.wander._idle_t = 0.001
    w.wander.update(w, 0.016)
    check("IDLE 倒计时结束后进入 FLY", w.state == FLY)
    check("FLY 有非零速度", math.hypot(w.fly_vx, w.fly_vy) > 0.1)


# ---- FLY 巡航速度维持测试 ----
def test_fly_cruise_maintain():
    w = make_ctx()
    w.wander.start(w)
    w.state = FLY
    w.fly_vx = w.cfg.wander_fly_speed
    w.fly_vy = 0.0
    # 模拟阻尼衰减
    for _ in range(10):
        w.fly_vx *= 0.985
        w.wander.update(w, 0.016)
    spd = math.hypot(w.fly_vx, w.fly_vy)
    check(f"巡航速度维持在目标附近 (spd={spd:.2f}, target={w.cfg.wander_fly_speed})",
          spd > w.cfg.wander_fly_speed * 0.5)


# ---- 动效意图字段测试 ----
def test_effects_fields():
    w = make_ctx()
    w.wander.start(w)
    w.state = FLY
    w.fly_vx = 5.0
    w.fly_vy = 0.0
    # 多帧更新让动效平滑上升
    for _ in range(30):
        w.wander.update(w, 0.016)
    check("移动时 wander_shape > 0", w.wander_shape > 0.01)
    check("移动时 wander_dir_x 非零", abs(w.wander_dir_x) > 0.01)
    check("wander_dir 是单位向量", abs(math.hypot(w.wander_dir_x, w.wander_dir_y) - 1.0) < 0.1)


# ---- 帧率无关性测试（关键回归测试） ----
def test_frame_rate_independence():
    """验证 30fps 和 60fps 下动效推进量一致（修复 dt*dt_scale bug 的回归测试）。"""
    w60 = make_ctx()
    w60.wander.start(w60)
    w60.state = FLY
    w60.fly_vx = 5.0
    w60.fly_vy = 0.0

    w30 = make_ctx()
    w30.wander.start(w30)
    w30.state = FLY
    w30.fly_vx = 5.0
    w30.fly_vy = 0.0

    # 60fps: 60 帧 × 1/60s = 1秒
    for _ in range(60):
        w60.dt = 1.0 / 60.0
        w60.dt_scale = 1.0
        w60.wander.update(w60, w60.dt)

    # 30fps: 30 帧 × 1/30s = 1秒
    for _ in range(30):
        w30.dt = 1.0 / 30.0
        w30.dt_scale = 2.0
        w30.wander.update(w30, w30.dt)

    # 两者的 wander_shape 应该接近（帧率无关）
    diff = abs(w60.wander_shape - w30.wander_shape)
    check(f"帧率无关性: 60fps shape={w60.wander_shape:.4f}, 30fps shape={w30.wander_shape:.4f}, diff={diff:.4f}",
          diff < 0.15)

    # 行波推进也应该一致
    if w60.wander_waves and w30.wander_waves:
        wave_diff = abs(w60.wander_waves[0] - w30.wander_waves[0])
        check(f"行波帧率无关性: diff={wave_diff:.4f}", wave_diff < 0.2)


# ---- STICK 弹离测试 ----
def test_stick_detach():
    w = make_ctx()
    w.wander.start(w)
    w.state = STICK
    # boundary 的法线指向屏幕外：右墙向外法线 nx=+1，向内（屏幕中心）为 -x，
    # 弹离后期望 fly_vx<0（向左飞回场内）
    w.stick_nx = 1.0
    w.stick_ny = 0.0
    w.stick_side = 'right'
    # 设置极短的 stick 时间，强制下一帧弹离
    w.wander._stick_t = 0.001
    w.wander._stick_pause_t = 0.0
    w.wander.update(w, 0.016)
    check("STICK 倒计时结束后进入 FLY", w.state == FLY)
    check("弹离后速度向内（x<0）", w.fly_vx < 0)


# ---- 用户交互停止测试 ----
def test_user_interaction_stops():
    w = make_ctx()
    w.wander.start(w)
    check("漫游 active", w.wander.active)
    # 模拟用户点击（slime_ball 中会调 wander.stop）
    w.wander.stop(w)
    check("用户交互后漫游停止", not w.wander.active)
    check("停止后意图字段清零", w.wander_shape == 0.0)


# ---- 触手缺字段 KeyError 保护测试 ----
def test_tentacle_missing_fields():
    """验证 prim_tentacle_path 对缺字段 dict 不崩溃（v0.1.10 由
    _tentacle_cap_points 重构为 prim_tentacle_path，返回 QPainterPath）。"""
    from slime.shapes import prim_tentacle_path
    w = make_ctx()
    # 完整 dict
    full = {'base_angle': 0.0, 'tip_dist': 36.0, 'tip_hw': 2.0, 'growth': 1.0}
    result_full = prim_tentacle_path(w, full)
    check("完整触手 dict 返回非空", result_full is not None)
    # 缺 tip_dist（.get() 默认值兜底）
    missing_tip_dist = {'base_angle': 0.0, 'tip_hw': 2.0, 'growth': 1.0}
    result_missing = prim_tentacle_path(w, missing_tip_dist)
    check("缺 tip_dist 不崩溃（用默认值）", result_missing is not None)
    # 空 dict（growth 默认 0 → None）
    result_empty = prim_tentacle_path(w, {})
    check("空 dict 不崩溃（growth 默认 0 → None）", result_empty is None)


# ---- 多触手 + 跨 0/2π 测试 ----
def test_multiple_tentacles_cross_zero():
    """验证多触手和跨越 0/2π 边界的触手不崩溃。"""
    from slime.behavior.body.path import build_body_path
    w = make_ctx()
    w.state = IDLE
    # 两个触手，一个在 0 附近（跨边界），一个在 π
    w.tentacles = [
        {'base_angle': -0.1, 'tip_dist': 36.0, 'tip_hw': 2.0, 'growth': 1.0},
        {'base_angle': math.pi, 'tip_dist': 36.0, 'tip_hw': 2.0, 'growth': 1.0},
    ]
    try:
        path = build_body_path(w)
        check("多触手+跨0/2π不崩溃", path is not None and path.elementCount() > 0)
    except Exception as e:
        check(f"多触手+跨0/2π不崩溃 (异常: {e})", False)
    w.tentacles = []


# ---- 配置合法性校验测试 ----
def test_config_validation():
    """验证 SlimeConfig __post_init__ 对非法值的钳位。"""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        cfg = SlimeConfig(pixel_scale=0, radius_screen=0.0, win_size=10)
    check("pixel_scale=0 钳位到 1", cfg.pixel_scale == 1)
    check("radius_screen=0 钳位到 1.0", cfg.radius_screen == 1.0)
    check("win_size=10 钳位到 100", cfg.win_size == 100)


# ---- 极小/极大半径测试 ----
def test_extreme_radius():
    """验证极小和极大半径下 build_body_path 不崩溃。"""
    from slime.behavior.body.path import build_body_path
    for r in [1.0, 5.0, 100.0, 200.0]:
        w = make_ctx()
        w.cfg.radius_screen = r
        w._init_geometry()
        try:
            path = build_body_path(w)
            ok = path is not None and path.elementCount() > 0
        except Exception:
            ok = False
        check(f"半径 r={r} 不崩溃", ok)


# ---- 非 Windows 回退路径测试 ----
def test_non_windows_fallback():
    """验证 cursor_capture 在非 Windows 平台返回 None（不崩溃）。"""
    import slime.vision.cursor_capture as cc
    # 模拟非 Windows
    original_platform = sys.platform
    try:
        sys.platform = 'linux'
        result = cc.get_system_cursor()
        check("非 Windows get_system_cursor 返回 None", result is None)
    finally:
        sys.platform = original_platform


# ---- QColor 序列化工具测试 ----
def test_qcolor_serialization():
    """验证 qcolor_to_tuple / qcolor_from_tuple 往返一致。"""
    from PySide6.QtGui import QColor
    from slime.config import qcolor_to_tuple, qcolor_from_tuple
    c = QColor(12, 42, 88, 235)
    t = qcolor_to_tuple(c)
    check("qcolor_to_tuple 返回 4 元组", len(t) == 4 and t == (12, 42, 88, 235))
    c2 = qcolor_from_tuple(t)
    check("qcolor_from_tuple 往返一致", c2.red() == 12 and c2.green() == 42 and c2.blue() == 88 and c2.alpha() == 235)
    # 3 元组（无 alpha）
    c3 = qcolor_from_tuple((100, 150, 200))
    check("3 元组构造 QColor", c3.red() == 100 and c3.alpha() == 255)


# ---- lens.distort 输出测试 ----
def test_lens_distort_output():
    """验证 lens.distort 输出尺寸正确且球外透明。"""
    from PySide6.QtGui import QPixmap, QImage
    from slime.vision.lens import distort
    w = make_ctx()
    w.state = IDLE
    # 创建一个测试背景
    bg = QPixmap(100, 100)
    bg.fill()
    try:
        result = distort(bg, 0, 0, w, w.cfg)
        check("lens.distort 返回 QImage", isinstance(result, QImage))
        check("lens.distort 输出尺寸与输入一致", result.width() == 100 and result.height() == 100)
    except Exception as e:
        check(f"lens.distort 不崩溃 (异常: {e})", False)


# ---- FALL 靠边松手测试 ----
def test_fall_edge_release():
    """验证 FALL 状态下靠边松手不崩溃（水平钳位）。"""
    w = make_ctx()
    w.state = FALL
    w.fall_vy = 0.0
    w.squash = 0.0
    w.stick_nx = 0.0
    w.stick_ny = 1.0
    w.fall_ground_y = w.y() + w.cy * w.S + 100
    w.fall_screen_width = w.screen_geo.width()
    # 把窗口移到屏幕左边缘外
    w.move(-100, w.y())
    try:
        for _ in range(5):
            w.grab()
            app.processEvents()
        check("FALL 靠边松手不崩溃", True)
    except Exception as e:
        check(f"FALL 靠边松手不崩溃 (异常: {e})", False)


# ---- 菜单超四边测试 ----
def test_menu_beyond_edges():
    """验证菜单在屏幕边缘时屏幕避让不崩溃。"""
    w = make_ctx()
    w.state = MENU
    w.menu.open_amount = 1.0
    w.menu.closing = False
    # 移到左上角
    w.move(0, 0)
    try:
        ox, oy = w.menu.screen_offset(w)
        check(f"菜单左上角避让不崩溃 (ox={ox:.1f}, oy={oy:.1f})", True)
    except Exception as e:
        check(f"菜单左上角避让不崩溃 (异常: {e})", False)


def test_busy_wave():
    """忙碌边缘行波：形变数学、相位推进方向（顺时针）、强度缓动、管线接入。"""
    from slime.behavior.body.deform import _deform_busy_wave
    from slime.behavior.busy_wave import update_busy_wave
    cfg = SlimeConfig()
    ca, sa = 1.0, 0.0
    # strength=0 / 关闭开关时不动
    x, y = _deform_busy_wave(10, 0, 0.0, ca, sa, 0.0, 1.0, cfg)
    check("strength=0 不位移", x == 10 and y == 0)
    cfg2 = SlimeConfig(); cfg2.busy_wave_enabled = False
    x, y = _deform_busy_wave(10, 0, 0.0, ca, sa, 1.0, 1.0, cfg2)
    check("关闭开关不位移", x == 10)
    # phase=0 时 a=0 处 sin(0)=0；phase=π/2 处内缩一个振幅
    x, _ = _deform_busy_wave(10, 0, 0.0, ca, sa, 1.0, 0.0, cfg)
    check("零相位零位移", abs(x - 10) < 1e-9)
    x, _ = _deform_busy_wave(10, 0, 0.0, ca, sa, 1.0, math.pi / 2, cfg)
    check("π/2 相位内缩一个振幅", abs(x - 10 + cfg.busy_wave_amp) < 1e-9)
    # 强度缓入缓出 + 相位随时间递增
    w = make_ctx()
    w.busy_wave_target = 1.0
    for _ in range(300):
        update_busy_wave(w)
    check("强度缓入到 1", abs(w.busy_wave_strength - 1.0) < 0.01)
    p0 = w.busy_wave_phase
    update_busy_wave(w)
    check("相位随时间递增（顺时针）", w.busy_wave_phase >= p0)
    w.busy_wave_target = 0.0
    for _ in range(300):
        update_busy_wave(w)
    check("强度缓出到 0", w.busy_wave_strength < 0.01)
    # 整条管线接入：开波后轮廓确实变化
    from slime.behavior.body.path import build_body_path
    w.busy_wave_strength = 0.0
    p_off = build_body_path(w, use_cache=False)
    off = [(p_off.elementAt(i).x, p_off.elementAt(i).y)
           for i in range(p_off.elementCount())]
    w.busy_wave_strength = 1.0; w.busy_wave_phase = 0.5
    p_on = build_body_path(w, use_cache=False)
    maxd = max(math.hypot(p_on.elementAt(i).x - x0,
                          p_on.elementAt(i).y - y0)
               for i, (x0, y0) in enumerate(off))
    check("开波后轮廓有可见位移", maxd > 0.5)


def test_form_view():
    """球内表单 FormView：布局/命中/滚动/跳格/校验 + slime_ball 开关流程。"""
    from types import SimpleNamespace
    import threading
    from PySide6.QtCore import QPoint
    from slime.panels.form_view import FormView
    cols = [("name", "收件人", "str"), ("pieces", "件数", "int"),
            ("weight", "重量", "float")]

    def mkrows(n):
        return [{"name": f"人{i}", "pieces": str(i + 1),
                 "weight": f"{(i + 1) * 1.5:.1f}"} for i in range(n)]

    # ---- 纯逻辑：12 行只显示 7 行窗口 ----
    w = make_ctx()
    fv = FormView(w.cfg)
    fv.set_form("核对", cols, mkrows(12))
    fv.open_amount = 1.0
    check("可编辑格只含 int/float（12行*2=24）", len(fv.edit_cells) == 24)
    geo = fv._geometry(w)
    check("可见格=7行*3列=21", len(geo["cells"]) == 21)
    check("底栏左确认/右取消", set(geo["buttons"]) == {"confirm", "cancel"})
    hw, hh, _ = fv.target_size(w)
    check("面板尺寸为正", hw > 0 and hh > 0)
    fv2 = FormView(w.cfg); fv2.set_form("t", cols, mkrows(3)); fv2.open_amount = 1
    _, hh_small, _ = fv2.target_size(w)
    check("行数越少面板越矮", hh_small < hh)

    # ---- 命中分类 ----
    rc = geo["cells"][(1, 1)]
    check("命中可编辑格", fv.hit_test(w, rc.center().x(), rc.center().y()) == ("cell", 1, 1))
    rr = geo["cells"][(1, 0)]
    check("命中只读格", fv.hit_test(w, rr.center().x(), rr.center().y()) == ("cell", 1, 0))
    bc = geo["buttons"]["confirm"].center()
    check("左半=确认", fv.hit_test(w, bc.x(), bc.y()) == "confirm")
    bc = geo["buttons"]["cancel"].center()
    check("右半=取消", fv.hit_test(w, bc.x(), bc.y()) == "cancel")
    check("面板外不命中", fv.hit_test(w, -9999, -9999) is None)

    # ---- 滚动窗口与钳制 ----
    check("最大滚动=12-7=5", fv._max_scroll() == 5)
    fv.wheel(-100)
    check("下滚钳制到 5", fv.scroll == 5)
    fv.wheel(100)
    check("上滚钳制到 0", fv.scroll == 0)

    # ---- Tab 跳格：跳过只读 str 列、行优先、可循环 ----
    fv.focus = None
    seq = [fv.move_focus(1) for _ in range(4)]
    check("跳格序列跳过只读列", seq == [(0, 1), (0, 2), (1, 1), (1, 2)])
    fv.focus = fv.edit_cells[-1]
    wrap = fv.move_focus(1)
    check("末尾跳格回到首个", wrap == fv.edit_cells[0])

    # ---- 数值校验：合法转型 / 非法报错并聚焦 ----
    vals = fv.read_values()
    check("int/float 正确转型",
          vals[0]["pieces"] == 1 and isinstance(vals[0]["pieces"], int)
          and vals[0]["weight"] == 1.5 and vals[0]["name"] == "人0")
    fv.set_cell_text(2, 2, "abc")
    try:
        fv.read_values(); ok = False
    except ValueError:
        ok = True
    check("非法 float 抛错", ok and fv.focus == (2, 2))
    fv.set_cell_text(2, 2, "3.14159")
    check("float 保留两位", fv.read_values()[2]["weight"] == 3.14)

    # ---- text 自由文本列（request_input 用，支持中文） ----
    fv3 = FormView(w.cfg)
    fv3.set_form("录入", [("c", "快递", "text"), ("q", "数量", "int")],
                 [{"c": "顺丰", "q": "2"}]); fv3.open_amount = 1
    check("text 列可编辑", fv3.is_editable(0, 0))
    check("text 原样保留中文", fv3.read_values()[0]["c"] == "顺丰")

    # ---- slime_ball 流程：IDLE 开表单→确认→动画结束恢复 IDLE ----
    ball = make_ctx(); ball.show()
    req = SimpleNamespace(title="核对", columns=cols, rows=mkrows(2),
                          event=threading.Event(), result=None, _sync=False)
    ball._open_in_slime_form(req)
    check("打开进入 MENU 且面板切到表单",
          ball.state == MENU and ball.active_panel() is ball.form)
    for _ in range(40):
        ball._tick()
    check("展开动画到 1", abs(ball.form.open_amount - 1.0) < 0.01)
    check("首个可编辑格出现输入框", ball._form_editor.isVisible())
    ball._form_editor.setText("9"); ball._commit_form_editor()
    bc = ball.form._geometry(ball)["buttons"]["confirm"].center()
    ball._form_press(QPoint(int(ball.x() + bc.x() * ball.S),
                            int(ball.y() + bc.y() * ball.S)))
    check("确认返回转型结果", req.result is not None
          and req.result[0]["pieces"] == 9 and req.event.is_set())
    for _ in range(40):
        ball._tick()
    check("关闭动画后恢复 IDLE", ball.state == IDLE
          and ball.form.open_amount == 0.0)

    # ---- 菜单下层开表单→取消→菜单仍在 ----
    ball.menu.open(); ball.state = MENU
    for _ in range(30):
        ball._tick()
    req2 = SimpleNamespace(title="t", columns=cols, rows=mkrows(1),
                           event=threading.Event(), result=None, _sync=False)
    ball._open_in_slime_form(req2)
    check("菜单在下层时标记", not ball._form_opened_without_menu)
    for _ in range(40):
        ball._tick()
    bc = ball.form._geometry(ball)["buttons"]["cancel"].center()
    ball._form_press(QPoint(int(ball.x() + bc.x() * ball.S),
                            int(ball.y() + bc.y() * ball.S)))
    check("取消返回 None", req2.result is None)
    check("取消后面板切回仍开的菜单",
          ball.active_panel() is ball.menu and ball.menu.is_active())


def run_all():
    tests = [
        test_start_stop,
        test_idle_to_fly,
        test_fly_cruise_maintain,
        test_effects_fields,
        test_frame_rate_independence,
        test_stick_detach,
        test_user_interaction_stops,
        test_tentacle_missing_fields,
        test_multiple_tentacles_cross_zero,
        test_config_validation,
        test_extreme_radius,
        test_non_windows_fallback,
        test_qcolor_serialization,
        test_lens_distort_output,
        test_fall_edge_release,
        test_menu_beyond_edges,
        test_busy_wave,
        test_form_view,
    ]
    for test in tests:
        print(f"\n[{test.__name__}]")
        test()
    print()
    if errors:
        print(f"FAILED: {len(errors)} tests - {errors}")
        sys.exit(1)
    else:
        print("ALL WANDER TESTS PASSED")


if __name__ == "__main__":
    run_all()
