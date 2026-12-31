"""
像素风天蓝色发光水球悬浮球（弹性膜 + 长按悬挂 + 甩出粘墙）
主窗口只负责：窗口标志、鼠标事件、主循环编排。
物理/渲染/形状/粒子/边界/状态机/膜交互均拆分到 slime/ 包：
    slime.config       SlimeConfig 全部可调参数
    slime.physics      spring / 角度插值 / 平滑路径
    slime.boundary     屏幕圆角矩形约束
    slime.particles    粒子系统
    slime.shapes       圆形 / 水滴纯几何
    slime.render       辉光/身体/涟漪/粒子/眼睛绘制管线
    slime.behavior     膜交互/眼睛/形变/控制器等主动行为（Layer2）
    slime.states       状态机（IDLE/DRAG/HANG/FLY/STICK/RELEASE/FALL/MENU）
    slime.legacy       旧顶层路径的统一兼容门面（内部代码勿用，直接导入真身）
扩展点：
    - 行为树：self.brain = Brain()，每帧物理后调用 brain.update(self, dt)，
      brain 可设置 self.expression（表情）、self.desired_vx/vy（自主移动）。
    - 交互设置：修改/序列化 self.cfg（SlimeConfig dataclass）即可。
依赖: pip install PySide6
"""

import logging
import os
import sys
import time
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from slime import SlimeConfig, __version__
from slime.autostart import AutostartHost
from slime.behavior import BehaviorHost
from slime.behavior.body.path import begin_body_path_cache
from slime.boundary import ScreenBoundary
from slime.config.persist import apply_prefs, load_prefs, prefs_path, save_pref, toggle_bool_pref
from slime.containers import EyeState, FrameCache, IntentFields, KinematicState, LegacyFields, MembraneState
from slime.containers.menu_snapshot import clear as clear_menu_snapshot
from slime.input_router import MouseVelocityTracker, PressAction, hit_body, route_move, route_press, route_release
from slime.logging_setup import enable_faulthandler, install_excepthooks, setup_logging
from slime.panels.form_controller import FormController
from slime.panels.form_view import FormView
from slime.panels.panel_protocol import PanelProtocol
from slime.particles import ParticleSystem
from slime.physics import REF_DT
from slime.render.compositor import SlimeRenderer
from slime.runtime.control import ControlServer
from slime.runtime.instance_state import InstanceState
from slime.runtime.ipc import ControlClient, ControlError
from slime.runtime.single_instance import SingleInstanceGuard
from slime.script import ScriptManager
from slime.script.thread_guard import assert_main_thread, is_main_thread
from slime.script_host import ScriptMenuHost
from slime.states import IDLE, STICK, reset_kinematics
from slime.ui.menu.builder import build_settings_submenu, cycle_text_theme
from slime.ui.menu.view import SlimeMenu
from slime.update.service import UpdateService
from slime.vision.capture import ScreenCapture
from slime.vision.frame_sources import end_frame_caches, fetch_cursor_pixmap, prepare_background
from slime.vision.lens import begin_edge_table_cache

# 脚本系统目录：脚本包放在 scripts/，运行期配置与编号状态放在 script_configs/
_SCRIPT_PKG_DIR = Path(__file__).parent / "slime" / "script"
_SCRIPTS_DIR = _SCRIPT_PKG_DIR / "scripts"
_SCRIPT_CONFIG_DIR = _SCRIPT_PKG_DIR / "script_configs"

_logger = logging.getLogger(__name__)


class SlimeBall(LegacyFields, QWidget):
    # 脚本后台任务线程请求在主线程刷新「脚本」任务菜单（跨线程，AutoConnection 排队）
    scriptMenuDirty = Signal()
    # 脚本后台任务线程请求在主线程弹出「可编辑表格确认框」（载荷 _TablePrompt）
    scriptTablePrompt = Signal(object)
    # 脚本后台任务线程请求在主线程执行一段无参回调（载荷 callable，AUD2-4）
    callOnMain = Signal(object)

    def __init__(self, config=None, guard=None):
        super().__init__()
        self._install_root = Path(__file__).resolve().parent
        self.cfg = config or SlimeConfig()
        # 用户偏好（菜单改过的标量项）回填：显式传 config 的测试/嵌入场景不读盘
        self._prefs_path = prefs_path(self._install_root) if config is None else None
        self._prefs_applied = []
        if self._prefs_path is not None:
            self._prefs_applied = apply_prefs(self.cfg, load_prefs(self._prefs_path))
            if self._prefs_applied:
                _logger.info("已应用用户偏好：%s", ",".join(self._prefs_applied))
        self.version = __version__
        self.guard = guard
        self.control = None
        self._shutdown_done = False  # 统一退出收尾只执行一次（AUD2-2）
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(self.cfg.win_size, self.cfg.win_size)
        self._init_geometry()
        self._init_membrane_state()
        self._init_body_state()
        self._init_modules()
        # 行为树钩子（默认 None；未来注入 Brain 实例）
        self.brain = None
        # 簇 4.4 IntentFields（demo/wander/brain 写、形状/渲染读；旧名经 mixin 兼容）
        self.intent = IntentFields()
        # 帧率缩放：dt_scale = 实际帧间隔 / REF_DT(1/60s)，物理积分按此缩放
        self.dt = 0.016
        self.dt_scale = 1.0
        self.frames = FrameCache()  # 帧缓存/帧来源（4.1，旧名经下方 property 兼容）
        # 物理/渲染解耦：QTimer 驱动 _tick（窗口遮挡时物理仍推进）；
        # paintEvent 若在无 timer tick 时被触发（系统重绘/grab/首帧），
        # 用固定 REF_DT 补一帧，保证每次重绘恰好一步物理（测试确定性）。
        self._tick_pending = False
        self._last_time = None
        self._place_bottom_right()
        # 全部 ctx 字段就绪后加载脚本：brain 的 on_load/on_enable 在此触发。
        # 必须在 QTimer 启动之前完成，避免钩子执行期间插入 _tick。
        self.script_mgr.load_all(ctx=self)
        self._build_menu()
        # 后台脚本任务完成后，经信号回主线程刷新任务菜单
        self.scriptMenuDirty.connect(self._refresh_menu_keep_page)
        # 后台脚本请求弹「可编辑表格确认框」，回主线程模态执行
        # 后台线程弹表格：信号排队到主线程，槽在 FormController（接缝①：信号留主窗口）
        self.scriptTablePrompt.connect(self.form_controller.on_table_prompt)
        # 后台脚本请求在主线程执行回调（AutoConnection 跨线程自动排队到主线程）
        self.callOnMain.connect(self._run_on_main)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._frame)
        self.timer.start(self.cfg.frame_interval_ms)
        # 抓屏延迟到当前 show 事件处理完、原生窗口完全建立后再启动；
        # 否则 Win10 顺序 hack 在窗口尚未稳定时会失败（见 0.1.29）。
        # 折射关闭时这里不会启动抓屏（见 _apply_capture_state）。
        QTimer.singleShot(0, self._apply_capture_state)
        # 菜单/脚本/信号全部就绪后，再按声明把自启脚本排进事件循环
        self.autostart.schedule_startup(self)
        # 本地控制通道：第二实例唤醒、helper 两阶段更新、只读 status
        self.control = ControlServer(self._install_root.name, self._handle_control, self)
        self.control.start()
        if self.guard is not None:
            self.guard.write_state(
                InstanceState(
                    pid=os.getpid(),
                    version=self.version,
                    control_address=self.control.address,
                    control_token=self.control.token,
                    install_dir=str(self._install_root),
                )
            )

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
        if hasattr(self, "boundary"):
            self.boundary.R = float(c.radius_screen)
            if hasattr(self, "screen_geo"):
                self.boundary.update_geometry(self.screen_geo)

    def _init_membrane_state(self):
        # 簇 4.3 MembraneState（interaction 独写，已收编；旧名经 property 兼容）
        self.membrane = MembraneState()
        self.membrane.initialize(self.cx, self.cy, QPointF)
        self.eyes = EyeState()  # 簇4.2 眼睛（eye 独写，旧名经 property 兼容）
        self.eyes.initialize(self.cx, self.cy - self.cfg.eye_y_offset_screen / self.S, self.cfg.eye_dx_screen / self.S)

    def _init_body_state(self):
        # 簇 4.5 KinematicState（states 为主 + 多模块共享写，已收编；旧名经 mixin 兼容）
        self.kin = KinematicState()
        self.kin.initialize(self.cx, QPoint)
        # _hit_body 异常限流计数（实例级，非运动状态，留主窗口；input_router 经 ctx 读写）
        self._hit_body_error_count = 0
        self._hit_body_last_log = 0.0
        # 鼠标速度采样器（阶段二收编进 input_router）：只持上一帧全局位置，
        # 平滑速度仍写回 kin（经 ctx.mouse_vx/vy）
        self.velocity_tracker = MouseVelocityTracker(QCursor.pos())

    def _init_modules(self):
        self.screen_geo = QApplication.primaryScreen().availableGeometry()
        self.boundary = ScreenBoundary(self.screen_geo, self.cfg.radius_screen)
        self.particles = ParticleSystem(
            self.cfg.particle_colors,
            self.cfg.particle_drag,
            self.cfg.particle_min_speed_ratio,
            self.cfg.particle_life_min,
            self.cfg.particle_life_max,
            self.cfg.particle_alpha_max,
            self.cfg.particle_sizes,
        )
        self.renderer = SlimeRenderer(self.cfg)
        # 屏幕抓帧（真背景折射）；offscreen 或 mode='off' 时不抓
        self.capture = ScreenCapture(self, self.cfg.capture_interval_ms, self.cfg.capture_mode)
        # 背景折射 / 光标倒影已收进 self.frames（阶段 4.1，@property 兼容旧名）
        self._cursor_pos = QCursor.pos()
        self._last_cursor_fetch = 0.0
        # 脚本系统：总调度器 + 脚本配置访问入口（脚本内通过 ctx.script_cfg 使用）
        # 此处只构造对象，真正 load_all 在 __init__ 末尾、全部 ctx 字段就绪后进行
        self.script_mgr = ScriptManager(
            self.cfg,
            script_dir=_SCRIPTS_DIR,
            config_dir=_SCRIPT_CONFIG_DIR,
            allow_third_party=bool(getattr(self.cfg, "allow_third_party_scripts", False)),
        )
        self.script_cfg = self.script_mgr.config_store
        # 更新服务只读脚本状态、启动 helper；不在 UI 线程里做下载/替换
        self.update_service = UpdateService(self, parent=self)
        # 右键菜单（脚本子菜单为动态内容，抽成 _build_menu 便于刷新重建）
        self.menu = SlimeMenu(self.cfg)
        # 球内表单/可编辑表格视图（脚本 request_table/request_input 复用）；
        # 未打开时 active_panel() 回退到普通菜单。表单生命周期/复用输入框/
        # 跨线程同步全部收进 FormController（DEV §16，阶段 1.2 外迁）。
        self.form = FormView(self.cfg)
        self.form_controller = FormController(self, self.form)
        # 行为层宿主：统一持有演示/漫游控制器（互斥仲裁、忙碌波、D4 起统一编排）
        self.behavior = BehaviorHost(self.cfg)
        self.behavior.bind(self)
        # 主窗口保留 demo/wander 别名：states/menu_builder/既有测试经 ctx.demo、
        # ctx.wander 直接访问（与 behavior 内部是同一对象）
        self.demo = self.behavior.demo
        self.wander = self.behavior.wander
        # 脚本宿主 UI 协调层：脚本子菜单构建 + pip 安装状态机（阶段一收编）。
        # 注入根菜单组装回调，保证 toggle/action/安装完成后的 replace_root 与
        # _build_menu 走同一份 root；QObject 信号仍留主窗口（见 request_* 接缝）。
        self.script_host = ScriptMenuHost(self.cfg, self._root_menu_items)
        # 脚本随主程序自启动：勾选状态落 script_configs/_autostart.json，
        # 延迟调度在 __init__ 末尾排入事件循环（不阻塞首帧）。
        self.autostart = AutostartHost(self.cfg, _SCRIPT_CONFIG_DIR)

    def active_panel(self) -> PanelProtocol:
        """当前驱动圆角矩形变形的面板：表单打开/关闭动画中是 FormView，否则菜单。
        states/shapes/eye/interaction 统一经此取面板，无需区分菜单还是表单。"""
        if self.form_controller.is_panel_active():
            return self.form
        return self.menu

    def _root_menu_items(self):
        """构造根菜单条目（设置 / 脚本 / 退出），供全量构建与页面保持式刷新复用。
        「设置」是主体子菜单（menu_builder），「脚本」是脚本宿主接线，二者分开。"""
        return [
            ("设置", ("submenu", build_settings_submenu(self))),
            ("脚本", ("submenu", self.script_host.build_script_menu(self))),
            ("退出", QApplication.quit),
        ]

    def _cycle_text_theme(self):
        """菜单回调：循环切换文字可读性主题（描边清晰→柔和阴影→原版无效果）。
        返回 True 保持菜单打开并停留在设置页，标签即时刷新。"""
        cycle_text_theme(self.cfg)
        self._refresh_menu_keep_page()
        return True

    def _toggle_menu_bold(self):
        """菜单回调：切换菜单字体加粗。"""
        self.cfg.ui.theme.font_bold = not self.cfg.ui.theme.font_bold
        self._refresh_menu_keep_page()
        return True

    def _toggle_refract(self):
        """菜单回调：切换真背景折射（透镜折射总开关）。

        0.1.34 起写 ``user_prefs.json``，重启后保持；同时启停抓屏，
        关掉折射后不再每 100ms 抓一次屏幕。"""
        self.cfg.refract_enabled = toggle_bool_pref(self._prefs_path, "refract_enabled", self.cfg.refract_enabled)
        self._apply_capture_state()
        self._refresh_menu_keep_page()
        return True

    def _set_allow_third_party(self, enabled: bool) -> bool:
        """菜单回调接缝：切换 14012「允许第三方脚本」并立即重载脚本。

        三处同步：``user_prefs.json``（save_pref）→ cfg → script_mgr；随后
        重载脚本、重置自启调度并刷新菜单。``_prefs_path is None`` 的嵌入 /
        测试模式不写盘（只改内存），仍按成功返回。
        """
        enabled = bool(enabled)
        if self._prefs_path is not None:
            save_pref(self._prefs_path, "allow_third_party_scripts", enabled)
        self.cfg.allow_third_party_scripts = enabled
        self.script_mgr.set_allow_third_party(enabled, ctx=self)
        autostart = getattr(self, "autostart", None)
        if autostart is not None:
            autostart.reset_after_reload(self)
        self._refresh_menu_keep_page()
        _logger.warning("允许第三方脚本 已切换为 %s", enabled)
        return True

    def _apply_capture_state(self):
        """按「折射开关 + 抓屏模式」启停 ScreenCapture。

        折射关闭或抓屏模式为 off 时停抓屏并清空球后背景帧；重新打开时再启动。
        """
        want = bool(getattr(self.cfg, "refract_enabled", True)) and self.cfg.capture_mode != "off"
        if want:
            self.capture.start()
            return
        self.capture.stop()
        self._bg_pix = None
        self._bg_ox = 0
        self._bg_oy = 0

    def _handle_control(self, req):
        """本地控制通道处理器；由 ControlServer 在 Qt 主线程调用。"""
        action = str(req.get("action") or "")
        if action == "ping":
            return {"ok": True, "pid": os.getpid(), "version": self.version}
        if action == "show":
            self.showNormal()
            self.raise_()
            self.activateWindow()
            return {"ok": True}
        if action == "status":
            data = self.update_service.status_snapshot()
            data["core_running"] = True
            data["pid"] = os.getpid()
            return {"ok": True, "data": data}
        if action == "unload_script":
            sid = str(req.get("script_id") or "")
            self.script_mgr.unload_script(sid, reclaim_id=False, ctx=self)
            self._build_menu()
            return {"ok": True}
        if action == "load_script":
            sid = str(req.get("script_id") or "")
            path = _SCRIPTS_DIR / sid
            inst = self.script_mgr.load_script(path, ctx=self) if path.exists() else None
            self._build_menu()
            return {"ok": inst is not None, "script_id": sid}
        if action == "stop":
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, QApplication.quit)
            return {"ok": True}
        return {"ok": False, "error": "UNKNOWN_ACTION", "action": action}

    def _build_menu(self):
        """（重新）构建右键菜单。结构变化（初始化/刷新脚本列表）时使用，回到根页面。"""
        self.menu.clear()
        for label, cb in self._root_menu_items():
            if isinstance(cb, tuple) and cb[0] == "submenu":
                self.menu.add_submenu(label, cb[1])
            else:
                self.menu.add_item(label, cb)

    def _refresh_menu_keep_page(self):
        """脚本启停后刷新菜单条目，但保持当前所在的子菜单页面（✓/○ 即时更新）。"""
        self.menu.replace_root(self._root_menu_items())

    def _open_in_slime_form(self, req):
        self.form_controller.open_in_slime_form(req)

    def _form_press(self, gp):
        self.form_controller.press(gp)

    def _commit_form_editor(self):
        self.form_controller.commit_editor()

    def _finish_form_close_if_done(self):
        self.form_controller.finish_close_if_done()

    @property
    def _form_req(self):
        return self.form_controller.req

    @property
    def _form_editor(self):
        return self.form_controller.editor

    @property
    def _form_closing_panel(self):
        return self.form_controller.closing_panel

    @property
    def _form_opened_without_menu(self):
        return self.form_controller.opened_without_menu

    def keyPressEvent(self, e):
        """表单激活时 Enter/Esc 由 FormController 处理；其余走默认。"""
        if self.form_controller.on_key_press(e):
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        """表单激活时滚轮翻数据行；其余状态不消费滚轮。"""
        if self.form_controller.on_wheel(e):
            e.accept()
            return
        super().wheelEvent(e)

    def eventFilter(self, obj, ev):
        """表单输入框键盘事件委托 FormController；未拦截再走默认。"""
        if self.form_controller.event_filter(obj, ev):
            return True
        return super().eventFilter(obj, ev)

    def _place_bottom_right(self):
        g = self.screen_geo
        m = int(self.cfg.init_margin_screen)
        self.move(g.width() - self.width() - m, g.height() - self.height() - m)

    # ---------- 给模块用的小工具 ----------

    def mouse_local_pos(self):
        return self.mapFromGlobal(QCursor.pos())

    def _hit_body(self, gpos):
        """命中判定（薄壳）：判定体 + 异常限流已收编进 input_router.hit_body。
        方法名保留——FormController 经 ctx._hit_body 调用、冒烟用例直接断言，
        签名/返回不变（panels 为 Layer0，不能反向依赖 Layer2 的 router）。"""
        return hit_body(self, gpos)

    def add_ripple(self, x, y):
        self.ripples.append([x, y, 0.0, self.cfg.ripple_initial_alpha])

    @property
    def wander_active(self):
        """states.py 通过 getattr(ctx,'wander_active',False) 读取，
        漫游时 FLY 不因低速停 IDLE。"""
        return self.wander.active

    def _start_demo(self):
        """菜单回调：启动演示。
        与 _toggle_wander 不同：demo 必须立即在 IDLE 状态下运行（_freeze 每帧强制 IDLE），
        若走 menu.close() 动画，关闭过程中 state=MENU 会被 _freeze 强制改为 IDLE，
        导致菜单状态机中断、open_amount 残留。因此这里立即重置菜单状态到完全关闭，
        并清空 _menu_snapshot 确保恢复到 IDLE 而非开菜单前的状态（如 STICK）。
        _toggle_wander 则可走正常关闭流程，因为 wander 在任意状态下都能工作。"""
        self.menu.hard_reset()  # C4：硬关闭（归零+停动画+清栈）收进菜单控制器
        clear_menu_snapshot(self)
        self.state = IDLE
        # 控制器互斥仲裁收进 BehaviorHost（停漫游、启演示）
        self.behavior.start_demo(self)

    def _toggle_wander(self):
        """菜单回调：切换漫游开关。
        不清空 _menu_snapshot、不强制 IDLE——让菜单正常关闭动画并恢复
        开菜单前的状态（STICK/IDLE/FLY），避免粘滞中开关漫游后变回 IDLE。
        控制器互斥仲裁委托 BehaviorHost，菜单关闭动画留主窗口。"""
        self.behavior.toggle_wander(self)
        self.menu.close()

    def reset_kinematics(self):
        """统一物理复位入口（实现见 states.reset_kinematics，阶段 2.2）。"""
        reset_kinematics(self)

    def stick_at(self, px, py, nx, ny, side):
        """进入粘滞状态：窗口移到球心(px,py)，记录法线与方向。"""
        self.move(int(px - self.cx * self.S), int(py - self.cy * self.S))
        self.state = STICK
        self.stick_side = side
        self.stick_nx, self.stick_ny = nx, ny
        self.squash = self.cfg.stick_impact_squash
        self.squash_v = 0.0
        self.stretch_amt = 0.0
        self.particles.emit(self.cx, self.cy, self.cfg.stick_particle_count, self.cfg.stick_particle_speed)

    # ---------- 鼠标事件 ----------

    def set_busy(self, flag):
        """开关忙碌态：委托行为层设置边缘行波目标强度（方法名保留，安装流程调用）。

        主线程专属入口：脚本动作 worker 线程越线调用抛 ``ThreadAccessError``（AUD2-4）。
        """
        assert_main_thread("ctx.set_busy")
        self.behavior.set_busy_target(flag)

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

    def mousePressEvent(self, e):
        # 判定与状态迁移收编进 input_router.route_press；本壳只补 Qt 副作用：
        # 透明区 e.ignore() 穿透、命中身体左键后的涟漪/粒子发射。
        result = route_press(self, e.button(), e.globalPosition().toPoint())
        if result.action == PressAction.IGNORE:
            e.ignore()
        elif result.action == PressAction.GRAB:
            lx, ly = result.grab_local  # type: ignore[misc]  # 动态迭代/生成器
            self.add_ripple(lx, ly)
            self.particles.emit(lx, ly, self.cfg.click_particle_count, self.cfg.click_particle_speed)

    def mouseMoveEvent(self, e):
        # 仅短按拖动阶段直接移窗（目标点由 router 算）；长按悬挂在状态机里跟随
        target = route_move(self, e.globalPosition().toPoint())
        if target is not None:
            self.move(target)

    def mouseReleaseEvent(self, e):
        # HANG 高速甩/低速落、DRAG 回 IDLE 的判定与迁移收编进 route_release
        route_release(self, e.button())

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
        # 脚本配置定期落盘（AUD2-3）：store.set() 只标脏，这里按 store 自带 1s
        # 防抖 flush（脏集为空直接返回）。原先只有 closeEvent 落盘，走 quit 或崩溃会丢设置。
        self.script_mgr.config_store.flush()
        self.update()

    def _tick(self):
        """推进一帧物理/交互状态（不含渲染）。

        三段式：前置（时间/屏幕几何/光标/鼠标速度）留主窗口；中间整条行为链委托
        BehaviorHost.update（顺序固化在 behavior/host.py），粒子积分属 Layer0 留
        主窗口；后置构建本帧 body/edge 缓存并准备背景。"""
        # —— 前置：主窗口专属（屏幕/光标/输入）——
        self.engine_time += self.dt
        gpos = QCursor.pos()
        self._cursor_pos = gpos
        self._update_screen_geo(gpos)
        fetch_cursor_pixmap(self, time.time())
        self.velocity_tracker.update(self, gpos)
        # —— 中间：行为层统一编排（状态机/控制器/brain/膜眼弹簧/尾迹涟漪/表情/忙碌波）——
        self.behavior.update(self, self.dt, gpos)
        # 粒子纯积分属 Layer0，留在主窗口（behavior 不收编 particles）
        self.particles.update(self.dt_scale)
        # —— 后置：本帧缓存（body path + edge table），供 prepare_background 与
        # paintEvent 渲染复用，避免一帧构造 10+ 次 QPainterPath ——
        begin_body_path_cache(self)
        begin_edge_table_cache(self)
        self._grad_dist_cache = None
        prepare_background(self)

    def paintEvent(self, _):
        # 若本次重绘前没有 QTimer tick（系统触发重绘/grab/首帧），用固定
        # REF_DT 补一帧物理，保证每次 paintEvent 恰好一步、测试确定性。
        if not self._tick_pending:
            self.dt = REF_DT
            self.dt_scale = 1.0
            self._last_time = time.time()
            self._tick()
        self._tick_pending = False
        # paintEvent 只管 QPainter 生命周期与缓存释放；内部画布逐层绘制、
        # 放大 blit、面板文字叠加的显式序列收在 renderer.render_frame（DEV §10.2）
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        try:
            self.renderer.render_frame(self, painter)
        finally:
            painter.end()
            # 渲染结束（含异常路径），无条件释放本帧缓存，
            # 避免异常时缓存残留到下一帧导致形状错位
            end_frame_caches(self)

    def shutdown(self) -> None:
        """统一、幂等的退出收尾（AUD2-2）。

        closeEvent（关窗）与 aboutToQuit（菜单退出 / 控制通道 stop）都必须走这里：
        此前两条路径各做一半，菜单退出会丢脚本配置、不收线程池、不停自启服务。
        重复调用安全（第二次直接返回）。顺序：先放行等待表单的脚本线程，再停
        抓屏/更新/控制通道，再停自启服务，再落盘配置、关脚本后台线程池，最后
        释放单实例锁。
        """
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self.form_controller.release_all_pending()
        self.capture.stop()
        if self.update_service is not None:
            self.update_service.shutdown()
        if self.control is not None:
            self.control.stop()
        # 自启服务（同步调用停止钩子）要在落盘/关池之前停
        self.autostart.shutdown(self)
        # 退出前落盘全部脚本配置（启用状态、用户修改的值），关闭脚本后台线程池
        self.script_mgr.flush_config()
        self.script_mgr.shutdown()
        if self.guard is not None:
            self.guard.release()

    def closeEvent(self, e):
        self.shutdown()
        super().closeEvent(e)

    # ===== 脚本宿主接线（对接 slime.script，勿混入主体逻辑；本计划不重构脚本侧）=====

    def request_table(self, title, columns, rows):
        """脚本宿主冻结契约：委托 FormController（名字/入参/返回不变）。"""
        return self.form_controller.request_table(title, columns, rows)

    def request_input(self, title, fields):
        """脚本宿主冻结契约：委托 FormController（名字/入参/返回不变）。"""
        return self.form_controller.request_input(title, fields)

    def request_script_menu_refresh(self):
        """供脚本后台 worker 线程调用：线程安全地请求主线程刷新任务菜单。"""
        self.scriptMenuDirty.emit()

    def call_on_main(self, fn):
        """把无参可调用对象投递到主线程执行（AUD2-4）。

        主线程调用时直接同步执行；非主线程调用时经 :attr:`callOnMain` 信号
        排队到主线程（AutoConnection 跨线程自动 Queued）。``fn`` 抛异常只记
        日志，不崩宿主。供脚本后台动作（``on_action`` 等）需要触碰菜单 / 表单 /
        任何主线程 UI 时使用；后台线程不要直接调用主线程专属入口。
        """
        if is_main_thread():
            self._run_on_main(fn)
        else:
            self.callOnMain.emit(fn)

    def _run_on_main(self, fn):
        """主线程槽：执行投递过来的回调，异常隔离只记日志。"""
        try:
            fn()
        except Exception:
            _logger.error("call_on_main 投递的回调执行异常", exc_info=True)

    def _reload_scripts(self):
        """菜单回调「刷新脚本列表」（薄壳）：引擎 reload 委托 ScriptMenuHost，
        全量重建回根页面是主窗口装配职责、_build_menu 留此，保持历史语义。
        跨线程后台刷新不走这里，走 request_script_menu_refresh 的信号接缝。"""
        self.script_host.reload_scripts(self)
        self._build_menu()


def main():
    root = Path(__file__).resolve().parent
    # 统一日志与崩溃记录（AUD2-5）：先装滚动文件 handler，再挂未处理异常钩子，
    # 打包模式无 stderr 时故障现场仍落在 logs/slimel.log。
    setup_logging(root)
    install_excepthooks()
    enable_faulthandler()
    guard = SingleInstanceGuard(root, version=__version__)
    result = guard.acquire()
    if not result.acquired:
        inst = result.instance
        if inst is not None and inst.control_address and inst.control_token:
            try:
                ControlClient.request(inst.control_address, {"action": "show"}, inst.control_token, timeout=2.0)
            except ControlError:
                pass
        return
    app = QApplication(sys.argv)
    w = SlimeBall(guard=guard)

    def _cleanup():
        # app.quit() 不一定会触发 closeEvent；这里兜底走统一收尾（幂等，见 shutdown）
        w.shutdown()

    app.aboutToQuit.connect(_cleanup)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
