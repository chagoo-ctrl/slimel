"""
像素风天蓝色发光水球悬浮球（弹性膜 + 长按悬挂 + 甩出粘墙）
主窗口只负责：窗口标志、鼠标事件、主循环编排。
物理/渲染/形状/粒子/边界/状态机/膜交互均拆分到 slime/ 包：
    slime.config       SlimeConfig 全部可调参数
    slime.physics      spring / 角度插值 / 平滑路径
    slime.boundary     屏幕圆角矩形约束
    slime.particles    粒子系统
    slime.shapes       圆形 / 水滴轮廓
    slime.renderer     辉光/身体/涟漪/粒子/眼睛绘制
    slime.interaction  膜交互/wake/涟漪/交互粒子
    slime.states       状态机（IDLE/DRAG/HANG/FLY/STICK/RELEASE/FALL/MENU）
扩展点：
    - 行为树：self.brain = Brain()，每帧物理后调用 brain.update(self, dt)，
      brain 可设置 self.expression（表情）、self.desired_vx/vy（自主移动）。
    - 交互设置：修改/序列化 self.cfg（SlimeConfig dataclass）即可。
依赖: pip install PySide6
"""
import sys
import os
import math
import time
import logging
import subprocess
from pathlib import Path
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import Qt, QTimer, QPointF, QPoint, QRect
from PySide6.QtGui import QPainter, QPixmap, QCursor
from slime import SlimeConfig
from slime.physics import spring, lerp_angle, REF_DT
from slime.boundary import ScreenBoundary
from slime.particles import ParticleSystem
from slime.renderer import SlimeRenderer
from slime.interaction import (compute_membrane, update_wake, update_ripples,
                               check_membrane_crossing, emit_interaction_particles,
                               update_eye_base, finalize_eyes)
from slime.states import (update_state, IDLE, DRAG, HANG, FLY, STICK, RELEASE, FALL, MENU)
from slime.shapes import (build_body_path, begin_body_path_cache,
                          end_body_path_cache)
from slime.capture import ScreenCapture
from slime.lens import (distort as lens_distort,
                        begin_edge_table_cache, end_edge_table_cache)
from slime.cursor_capture import get_system_cursor
from slime.menu import SlimeMenu
from slime.demo import Demo
from slime.wander import WanderController
from slime.script import ScriptManager

# 脚本系统目录：脚本包放在 scripts/，运行期配置与编号状态放在 script_configs/
_SCRIPT_PKG_DIR = Path(__file__).parent / "slime" / "script"
_SCRIPTS_DIR = _SCRIPT_PKG_DIR / "scripts"
_SCRIPT_CONFIG_DIR = _SCRIPT_PKG_DIR / "script_configs"

_logger = logging.getLogger(__name__)
_hit_body_error_count = 0
_hit_body_last_log = 0.0


class SlimeBall(QWidget):
    def __init__(self, config=None):
        super().__init__()
        self.cfg = config or SlimeConfig()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.resize(self.cfg.win_size, self.cfg.win_size)
        self._init_geometry()
        self._init_membrane_state()
        self._init_body_state()
        self._init_modules()
        # 行为树钩子（默认 None；未来注入 Brain 实例）
        self.brain = None
        self.expression = 'normal'
        self.desired_vx = 0.0
        self.desired_vy = 0.0
        # 演示/意图字段（brain/demo 写入，渲染/形状读取）
        self.poly_sides = 0      # 0=圆, 3/4/5/6=多边形
        self.poly_morph = 0.0    # 0=圆 1=多边形
        self.tentacles = []      # 触手参数 dict 列表
        self.extra_shapes = []   # 附加形状 dict 列表（布尔并集：圆/矩形等）
        # 漫游动效意图字段（wander.py 写入，shapes.py 读取）
        self.wander_shape = 0.0       # 台型变形量 0~1（平滑后）
        self.wander_dir_x = 0.0       # 前进方向单位向量 x
        self.wander_dir_y = 0.0       # 前进方向单位向量 y
        self.wander_waves = []        # 行波相位列表（每项 0~1，0=前方 1=后方）
        # 帧率缩放：dt_scale = 实际帧间隔 / REF_DT(1/60s)，物理积分按此缩放
        self.dt = 0.016
        self.dt_scale = 1.0
        # 帧缓存（每帧物理更新后构建，渲染结束后释放）
        self._body_path_cache = None
        self._edge_table_cache = None
        self._grad_dist_cache = None
        # 物理/渲染解耦：QTimer 驱动 _tick（窗口遮挡时物理仍推进）；
        # paintEvent 若在无 timer tick 时被触发（系统重绘/grab/首帧），
        # 用固定 REF_DT 补一帧，保证每次重绘恰好一步物理（测试确定性）。
        self._tick_pending = False
        self._last_time = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._frame)
        self.timer.start(self.cfg.frame_interval_ms)
        self._place_bottom_right()
        self.capture.start()
        # 全部 ctx 字段就绪后加载脚本：brain 的 on_load/on_enable 在此触发，
        # 加载后重建菜单，使「脚本」子菜单列出实际脚本
        self.script_mgr.load_all(ctx=self)
        self._build_menu()

    # ---------- 初始化 ----------
    def _init_geometry(self):
        c = self.cfg
        self.S = c.pixel_scale
        self.IW = self.width() // self.S
        self.IH = self.height() // self.S
        self.cx = self.IW / 2
        self.cy = self.IH / 2
        self.body_cx = self.cx
        self.body_cy = self.cy
        self.R = c.radius_screen / self.S
        self.press_range = c.press_range_screen / self.S
        self.max_dent = c.max_dent_screen / self.S
        self.max_bump = c.max_bump_screen / self.S
        self.pupil_max = c.pupil_max_screen / self.S
        self.pupil_dist = c.pupil_dist_screen / self.S
        self.wake_cap = c.wake_cap_screen / self.S
        # boundary 在 _init_modules 中创建；改 radius 后重建几何时同步其半径
        if hasattr(self, 'boundary'):
            self.boundary.R = float(c.radius_screen)
            if hasattr(self, 'screen_geo'):
                self.boundary.update_geometry(self.screen_geo)

    def _init_membrane_state(self):
        # 膜动画状态
        self.px = self.py = 0.0
        self.px_v = self.py_v = 0.0
        self.deform = 0.0
        self.deform_v = 0.0
        self.deform_angle = 0.0
        self.wake_x = self.wake_y = 0.0
        self.wake_amt = 0.0
        self.wake_angle = 0.0
        self.prev_im = QPointF(self.cx, self.cy)
        self._first = True
        self._prev_inside = None
        self._inside = False
        self._tpx = self._tpy = 0.0
        self._tdeform = 0.0
        self._tangle = 0.0
        # 眼睛基准位置平滑（状态切换时不瞬移）
        self._eye_bx = self.cx
        self._eye_by = self.cy - self.cfg.eye_y_offset_screen / self.S
        self._eye_rot = 0.0  # 眼睛旋转角（度，STICK 用）
        self._eye_lx = self._eye_bx - self.cfg.eye_dx_screen / self.S
        self._eye_ly = self._eye_by
        self._eye_rx = self._eye_bx + self.cfg.eye_dx_screen / self.S
        self._eye_ry = self._eye_by

    def _init_body_state(self):
        self.state = IDLE
        self._prev_state = IDLE
        self._menu_snapshot = {}
        self.press_time = 0.0
        self.dragging = False
        self.drag_offset = QPoint()
        self.stick_grace = False
        # 水滴质心 / 尖端
        self.bx = float(self.cx)
        self.by = float(self.cy)
        self.bx_v = self.by_v = 0.0
        self.ax = float(self.cx)
        self.ay = float(self.cy)
        self.ax_v = self.ay_v = 0.0
        # 飞行
        self.fly_vx = self.fly_vy = 0.0
        # 下坠
        self.fall_vy = 0.0
        self.fall_ground_y = 0.0
        self.fall_screen_width = 0  # 进入 FALL 时缓存的屏幕宽度，防跨屏突变
        self.stretch_amt = 0.0
        self.stretch_dir = 0.0
        # 粘墙
        self.stick_side = None
        self.stick_nx = 0.0
        self.stick_ny = 0.0
        self.squash = 0.0
        self.squash_v = 0.0
        # 鼠标速度（归一化到 60fps 等效像素/帧，帧率无关）
        self.prev_gpos = QCursor.pos()
        self.mouse_vx = self.mouse_vy = 0.0
        # 涟漪
        self.ripples = []

    def _init_modules(self):
        self.screen_geo = QApplication.primaryScreen().availableGeometry()
        self.boundary = ScreenBoundary(self.screen_geo, self.cfg.radius_screen)
        self.particles = ParticleSystem(
            self.cfg.particle_colors, self.cfg.particle_drag,
            self.cfg.particle_min_speed_ratio,
            self.cfg.particle_life_min, self.cfg.particle_life_max,
            self.cfg.particle_alpha_max, self.cfg.particle_sizes)
        self.renderer = SlimeRenderer(self.cfg)
        # 屏幕抓帧（真背景折射）；offscreen 或 mode='off' 时不抓
        self.capture = ScreenCapture(
            self, self.cfg.capture_interval_ms, self.cfg.capture_mode)
        # 背景折射缓存（内部坐标）
        self._bg_pix = None
        self._bg_ox = 0.0
        self._bg_oy = 0.0
        # 鼠标镜像倒影：光标图案/热点/位置/上次抓取时间
        self._cursor_pm = None
        self._cursor_hs = (0, 0)
        self._cursor_pos = QCursor.pos()
        self._last_cursor_fetch = 0.0
        # 脚本系统：总调度器 + 脚本配置访问入口（脚本内通过 ctx.script_cfg 使用）
        # 此处只构造对象，真正 load_all 在 __init__ 末尾、全部 ctx 字段就绪后进行
        self.script_mgr = ScriptManager(
            self.cfg, script_dir=_SCRIPTS_DIR, config_dir=_SCRIPT_CONFIG_DIR)
        self.script_cfg = self.script_mgr.config_store
        # 右键菜单（脚本子菜单为动态内容，抽成 _build_menu 便于刷新重建）
        self.menu = SlimeMenu(self.cfg)
        self._build_menu()
        # 演示控制器
        self.demo = Demo(self.cfg)
        # 漫游控制器
        self.wander = WanderController(self.cfg)

    def _build_menu(self):
        """（重新）构建右键菜单。脚本列表是动态的，加载/刷新/启停后重建。"""
        self.menu.clear()
        self.menu.add_submenu("设置", [
            ("演示", self._start_demo),
            ("漫游", self._toggle_wander),
        ])
        self.menu.add_submenu("脚本", self._build_script_menu_items())
        self.menu.add_item("退出", QApplication.quit)

    def _build_script_menu_items(self):
        """生成「脚本」子菜单的动态条目。"""
        items = []
        for item in self.script_mgr.get_menu_items():
            sid = item["script_id"]
            label = item["label"]
            if item["broken"]:
                # 异常脚本：点击只记录错误，不尝试运行
                cb = lambda x=sid: self._show_script_error(x)
            elif item["type"] == "brain":
                cb = lambda x=sid: self._toggle_script(x)
            else:
                cb = lambda x=sid: self._run_script(x)
            items.append((label, cb))
        items.append(("— 刷新脚本列表", self._reload_scripts))
        items.append(("— 打开脚本目录", self._open_script_dir))
        return items

    def _run_script(self, script_id):
        """菜单回调：执行一次 tool 型脚本。"""
        if not self.script_mgr.run_tool(script_id, self):
            inst = self.script_mgr.get_script(script_id)
            _logger.warning("脚本 %s 运行失败：%s", script_id,
                            inst.last_error if inst else "脚本不存在")

    def _toggle_script(self, script_id):
        """菜单回调：切换 brain 型脚本启用状态，并重建菜单刷新 ✓/○ 标记。"""
        self.script_mgr.toggle_brain(script_id, self)
        self._build_menu()

    def _reload_scripts(self):
        """菜单回调：重新扫描脚本目录并重建菜单。"""
        self.script_mgr.reload_all(ctx=self)
        self._build_menu()

    def _show_script_error(self, script_id):
        inst = self.script_mgr.get_script(script_id)
        if inst is not None:
            _logger.error("脚本 %s 当前不可用：%s", script_id, inst.last_error)

    def _open_script_dir(self):
        """跨平台打开脚本目录，便于用户放入/编辑脚本。"""
        path = str(self.script_mgr.script_dir)
        try:
            if sys.platform.startswith("win"):
                os.startfile(path)  # noqa: S606 - Windows 资源管理器
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except Exception as exc:
            _logger.error("打开脚本目录失败：%s", exc)

    @property
    def wander_active(self):
        """states.py 通过 getattr(ctx,'wander_active',False) 读取，
        漫游时 FLY 不因低速停 IDLE。"""
        return self.wander.active

    def _place_bottom_right(self):
        g = self.screen_geo
        m = int(self.cfg.init_margin_screen)
        self.move(g.width() - self.width() - m,
                  g.height() - self.height() - m)

    # ---------- 给模块用的小工具 ----------
    @staticmethod
    def _spring(cur, vel, target, k, d, dt_scale=1.0):
        return spring(cur, vel, target, k, d, dt_scale)

    def mouse_local_pos(self):
        return self.mapFromGlobal(QCursor.pos())

    def _hit_body(self, gpos):
        """全局点击位置是否落在当前身体轮廓内（MENU 时为超椭圆菜单形状）。
        1300×1300 透明窗口远大于球，身体外的透明区域必须放行事件，否则会挡住下层窗口。
        注意：build_body_path 用内部坐标（IW×IH），窗口像素坐标需除以 S。
        轮廓构造异常时放行事件（返回 False）并限流记录日志，避免整个窗口吞掉鼠标
        事件挡住下层窗口——异常应被暴露而非掩盖，但高频异常不应刷屏。"""
        global _hit_body_error_count, _hit_body_last_log
        lm = self.mapFromGlobal(gpos)
        try:
            return build_body_path(self).contains(QPointF(lm.x() / self.S, lm.y() / self.S))
        except Exception as ex:
            _hit_body_error_count += 1
            now = time.time()
            # 限流：每 5 秒最多输出一次，附带累计计数
            if now - _hit_body_last_log > 5.0:
                _logger.warning(
                    "_hit_body build_body_path raised %s (累计 %d 次): %s",
                    type(ex).__name__, _hit_body_error_count, ex, exc_info=True)
                _hit_body_last_log = now
            return False

    def add_ripple(self, x, y):
        self.ripples.append([x, y, 0.0, self.cfg.ripple_initial_alpha])

    def _start_demo(self):
        """菜单回调：启动演示。
        与 _toggle_wander 不同：demo 必须立即在 IDLE 状态下运行（_freeze 每帧强制 IDLE），
        若走 menu.close() 动画，关闭过程中 state=MENU 会被 _freeze 强制改为 IDLE，
        导致菜单状态机中断、open_amount 残留。因此这里立即重置菜单状态到完全关闭，
        并清空 _menu_snapshot 确保恢复到 IDLE 而非开菜单前的状态（如 STICK）。
        _toggle_wander 则可走正常关闭流程，因为 wander 在任意状态下都能工作。"""
        self.menu.open_amount = 0.0
        self.menu.closing = False
        self.menu._page_stack.clear()
        self._menu_snapshot = {}
        self.state = IDLE
        self.wander.stop(self)
        self.demo.start(self)

    def _toggle_wander(self):
        """菜单回调：切换漫游开关。
        不清空 _menu_snapshot、不强制 IDLE——让菜单正常关闭动画并恢复
        开菜单前的状态（STICK/IDLE/FLY），避免粘滞中开关漫游后变回 IDLE。"""
        self.demo.stop(self)
        if self.wander.active:
            self.wander.stop(self)
        else:
            self.wander.start(self)
        self.menu.close()

    def stick_at(self, px, py, nx, ny, side):
        """进入粘滞状态：窗口移到球心(px,py)，记录法线与方向。"""
        self.move(int(px - self.cx * self.S), int(py - self.cy * self.S))
        self.state = STICK
        self.stick_side = side
        self.stick_nx, self.stick_ny = nx, ny
        self.squash = self.cfg.stick_impact_squash
        self.squash_v = 0.0
        self.stretch_amt = 0.0
        self.particles.emit(self.cx, self.cy,
                             self.cfg.stick_particle_count,
                             self.cfg.stick_particle_speed)

    # ---------- 鼠标事件 ----------
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            gp = e.globalPosition().toPoint()
            # 菜单打开时，左键在菜单形状内交给菜单处理；形状外穿透
            if self.state == MENU and self.menu.is_active():
                if self._hit_body(gp):
                    self.menu.handle_click(self, gp)
                else:
                    e.ignore()
                return
            # 非菜单态：只有点在身体上才响应，透明区域放行给下层窗口
            if not self._hit_body(gp):
                e.ignore()
                return
            # 用户交互时停止演示和漫游
            if self.demo.active:
                self.demo.stop(self)
            if self.wander.active:
                self.wander.stop(self)
            self.dragging = True
            self.press_time = time.time()
            if self.state in (IDLE, STICK, FLY, RELEASE, FALL):
                was_stick = self.state == STICK
                self.state = DRAG
                self.drag_offset = gp - self.frameGeometry().topLeft()
                self.squash = 0.0
                self.squash_v = 0.0
                self.ax, self.ay = self.cx, self.cy
                self.stretch_amt = 0.0
                self.stick_grace = was_stick
            lm = self.mapFromGlobal(gp)
            self.add_ripple(lm.x() / self.S, lm.y() / self.S)
            self.particles.emit(lm.x() / self.S, lm.y() / self.S,
                                 self.cfg.click_particle_count,
                                 self.cfg.click_particle_speed)
        elif e.button() == Qt.RightButton:
            gp = e.globalPosition().toPoint()
            if self.menu.is_active():
                # 菜单打开时右键：在形状内关闭，形状外穿透
                if self._hit_body(gp):
                    self.menu.close()
                else:
                    e.ignore()
                return
            if self.state not in (DRAG, HANG):
                # 右键也必须点在身体上才弹菜单
                if not self._hit_body(gp):
                    e.ignore()
                    return
                # 拖动/悬挂中不弹菜单
                self._prev_state = self.state
                self._menu_snapshot = {
                    'state': self.state,
                    'stick_side': self.stick_side,
                    'stick_nx': self.stick_nx,
                    'stick_ny': self.stick_ny,
                    'squash': self.squash,
                    'squash_v': self.squash_v,
                    'stretch_amt': self.stretch_amt,
                }
                self.state = MENU
                self.menu.open()

    def mouseMoveEvent(self, e):
        # 仅短按拖动阶段直接移窗；长按悬挂时在状态机里中心跟随指针
        if self.dragging and self.state == DRAG:
            self.move(e.globalPosition().toPoint() - self.drag_offset)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.dragging = False
        if self.state == HANG:
            spd = math.hypot(self.mouse_vx, self.mouse_vy)
            # 松手时把窗口中心平移到质心，圆身留在原位不跳
            bx_s = self.x() + self.bx * self.S
            by_s = self.y() + self.by * self.S
            self.move(int(bx_s - self.cx * self.S),
                      int(by_s - self.cy * self.S))
            # 尖端在新窗口坐标中的位置（原指针处）
            self.ax = 2 * self.cx - self.bx
            self.ay = 2 * self.cy - self.by
            self.ax_v = self.ay_v = 0.0
            self.bx = float(self.cx)
            self.by = float(self.cy)
            self.bx_v = self.by_v = 0.0
            if spd > self.cfg.fly_threshold:
                self.state = FLY
                self.fly_vx = self.mouse_vx * self.cfg.fly_speed_mul
                self.fly_vy = self.mouse_vy * self.cfg.fly_speed_mul
            else:
                # 低速松手：下坠 + 撞底弹跳（尖端同时收回）
                self.state = FALL
                self.fall_vy = 0.0
                self.squash = 0.0
                self.stick_nx = 0.0
                self.stick_ny = 1.0
                # 缓存进入 FALL 时的屏幕宽度，下坠过程中跨屏时 gw 不突变
                self.fall_screen_width = self.screen_geo.width()
                # 虚拟地面：松手质心下方 fall_drop_dist*R 处（屏幕坐标）
                self.fall_ground_y = by_s + self.cfg.fall_drop_dist * self.R * self.S
        elif self.state == DRAG:
            self.state = IDLE

    # ---------- 主循环：物理与渲染解耦 ----------
    def _frame(self):
        """QTimer 回调：按真实墙钟时间推进一帧物理，再请求重绘。
        物理不再绑定 paintEvent——窗口被遮挡/最小化时 QTimer 仍驱动物理，
        恢复显示时球不会卡在旧位置（DEV.md §4）。"""
        now = time.time()
        if self._last_time is not None:
            self.dt = min(now - self._last_time, self.cfg.max_dt)
        else:
            self.dt = REF_DT
        self._last_time = now
        # dt_scale：以 60fps(16.7ms) 为基准 1.0，帧率波动时物理按此缩放
        self.dt_scale = max(0.001, self.dt / REF_DT)
        self._tick()
        self._tick_pending = True
        self.update()

    def _tick(self):
        """推进一帧物理/交互状态（不含渲染）。"""
        gpos = QCursor.pos()
        self._cursor_pos = gpos
        self._update_screen_geo(gpos)
        self._fetch_cursor_pixmap(time.time())
        self._update_mouse_velocity(gpos)
        update_state(self, gpos)
        # 演示控制器（脚本化 brain；在状态机之后、膜交互之前写入意图字段）
        if self.demo.active:
            self.demo.update(self, self.dt)
        # 漫游控制器（IDLE→FLY→STICK 自主循环；与 demo 互斥）
        if self.wander.active:
            self.wander.update(self, self.dt)
        # 行为树钩子（默认无）
        if self.brain is not None:
            self.brain.update(self, self.dt)
        # 脚本 brain：在核心 brain 之后调用，脚本写入的意图字段可覆盖核心 brain
        self.script_mgr.update_brains(self, self.dt)
        compute_membrane(self)
        update_eye_base(self)
        self._smooth_springs()
        update_wake(self)
        update_ripples(self)
        check_membrane_crossing(self)
        emit_interaction_particles(self)
        self.particles.update(self.dt_scale)
        # 物理更新完成：构建本帧缓存（body path + edge table），供 _prepare_background
        # 和 paintEvent 渲染复用，避免一帧构造 10+ 次 QPainterPath
        begin_body_path_cache(self)
        begin_edge_table_cache(self)
        self._grad_dist_cache = None
        self._prepare_background()

    def _update_screen_geo(self, gpos):
        """多显示器支持：球心移到哪个屏幕，边界约束就切换到哪个屏幕。
        capture._grab 已用 screenAt(center) 抓对应屏幕。"""
        screen = QApplication.screenAt(gpos) or QApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        if geo != self.screen_geo:
            self.screen_geo = geo
            self.boundary.update_geometry(geo)

    # ---------- 主绘制 ----------
    def paintEvent(self, _):
        # 若本次重绘前没有 QTimer tick（系统触发重绘/grab/首帧），用固定
        # REF_DT 补一帧物理，保证每次 paintEvent 恰好一步、测试确定性。
        if not self._tick_pending:
            self.dt = REF_DT
            self.dt_scale = 1.0
            self._last_time = time.time()
            self._tick()
        self._tick_pending = False
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        pix = QPixmap(self.IW, self.IH)
        pix.fill(Qt.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.Antialiasing, False)
        has_bg = self._bg_pix is not None
        self.renderer.draw_glow(p, self)
        if has_bg:
            self.renderer.draw_background_refraction(p, self)
        self.renderer.draw_body(p, self, 1.0)
        self.renderer.draw_refraction(p, self)
        self.renderer.draw_glass_edge(p, self)
        self.renderer.draw_specular(p, self)
        self.renderer.draw_cursor_mirror(p, self)
        self.renderer.draw_ripples(p, self)
        self.particles.draw(p)
        self.renderer.draw_eyes(p, self)
        p.end()
        scaled = pix.scaled(self.width(), self.height(),
                            Qt.IgnoreAspectRatio, Qt.FastTransformation)
        painter.drawPixmap(0, 0, scaled)
        # 菜单文字（屏幕分辨率，抗锯齿清晰可读）
        if self.state == MENU:
            self.menu.draw_text(painter, self)
        painter.end()
        # 渲染结束，释放本帧缓存
        end_body_path_cache(self)
        end_edge_table_cache(self)

    def _fetch_cursor_pixmap(self, now):
        """降频抓取系统光标图案（Windows），非 Windows 保持 None。"""
        if now - self._last_cursor_fetch < self.cfg.mirror_cursor_interval_ms / 1000.0:
            return
        self._last_cursor_fetch = now
        result = get_system_cursor()
        if result is not None:
            self._cursor_pm, hsx, hsy = result
            self._cursor_hs = (hsx, hsy)

    def _prepare_background(self):
        """从抓屏缓存裁剪球后区域，缩放到内部画布坐标。"""
        self._bg_pix = None
        frame, geo = self.capture.latest()
        if frame is None or geo is None:
            return
        path = build_body_path(self)
        br = path.boundingRect()
        m = self.R * self.cfg.refract_bg_margin
        # 内部坐标 -> 屏幕全局坐标
        gx = int(self.x() + (br.x() - m) * self.S)
        gy = int(self.y() + (br.y() - m) * self.S)
        gw = int((br.width() + 2 * m) * self.S)
        gh = int((br.height() + 2 * m) * self.S)
        sample = self.capture.sample_global(QRect(gx, gy, gw, gh))
        if sample is None or sample.isNull():
            return
        iw = max(1, int(sample.width() / self.S))
        ih = max(1, int(sample.height() / self.S))
        raw = sample.scaled(
            iw, ih, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        self._bg_ox = br.x() - m
        self._bg_oy = br.y() - m
        # 按实时轮廓做球面透镜扭曲（圆/椭球/水滴锥尖/膜变形/粘墙自适应）
        self._bg_pix = lens_distort(raw, self._bg_ox, self._bg_oy,
                                    self, self.cfg)

    def closeEvent(self, e):
        self.capture.stop()
        # 退出前落盘全部脚本配置（启用状态、用户修改的值）
        self.script_mgr.flush_config()
        super().closeEvent(e)

    def _update_mouse_velocity(self, gpos):
        """指数平滑鼠标速度，归一化到 60fps 等效像素/帧。

        原始 dvx 是实际帧间隔内的屏幕位移，高刷屏上每帧位移约为 60fps 的一半，
        直接平滑会导致 HANG 冲量/FLY 阈值随帧率变化。除以 dt 得像素/秒后乘
        REF_DT，得到「60fps 等效像素/帧」，使 fly_threshold 等阈值帧率无关。
        """
        dvx = gpos.x() - self.prev_gpos.x()
        dvy = gpos.y() - self.prev_gpos.y()
        self.prev_gpos = gpos
        # 归一化到基准帧率（dt 很小时避免除零）
        f = REF_DT / max(self.dt, 0.001)
        dvx *= f
        dvy *= f
        s = self.cfg.mouse_vel_smooth
        self.mouse_vx = self.mouse_vx * (1 - s) + dvx * s
        self.mouse_vy = self.mouse_vy * (1 - s) + dvy * s

    def _smooth_springs(self):
        c = self.cfg
        ds = self.dt_scale
        self.px, self.px_v = spring(self.px, self.px_v, self._tpx, c.mem_k, c.mem_d, ds)
        self.py, self.py_v = spring(self.py, self.py_v, self._tpy, c.mem_k, c.mem_d, ds)
        finalize_eyes(self)
        self.deform, self.deform_v = spring(
            self.deform, self.deform_v, self._tdeform, c.deform_k, c.deform_d, ds)
        self.deform_angle = lerp_angle(self.deform_angle, self._tangle,
                                       c.deform_angle_lerp, ds)


def main():
    app = QApplication(sys.argv)
    w = SlimeBall()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
