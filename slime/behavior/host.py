"""BehaviorHost：Layer2 行为统一编排宿主。

职责：
- 持有 demo / wander 自主控制器并仲裁二者互斥（start_demo/stop_demo/
  toggle_wander/on_user_interact）；
- set_busy_target 收编忙碌行波目标强度（主窗口 set_busy 委托）；
- D4 起 update(ctx, dt, gpos) 严格按原 slime_ball._tick 顺序统一编排一帧行为链。

设计约束（见 docs/BEHAVIOR_GUIDE.md 与集成计划）：
- 本模块为 Layer2，只可向下依赖 Layer0/Layer1，禁止 import slime.script；
- 不直接持有脚本，脚本 brain 经 ``ctx.script_mgr.update_brains`` 鸭子调用；
- 菜单 hard_reset/close/snapshot、窗口 move、粒子积分等仍留主窗口。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional

from ..states import update_state
from .busy_wave import update_busy_wave
from .controllers import Demo, WanderController
from .effects import (
    check_membrane_crossing,
    compute_membrane,
    emit_interaction_particles,
    update_ripples,
    update_wake,
)
from .expression import finalize_expression
from .eye import finalize_eyes, update_eye_base
from .springs import smooth_membrane_springs

if TYPE_CHECKING:
    from PySide6.QtCore import QPoint

    from slime_ball import SlimeBall

    from ..config import SlimeConfig


class BehaviorHost:
    """统一持有控制器、按固定顺序编排一帧行为。"""

    def __init__(self, cfg: "SlimeConfig") -> None:
        self.cfg: "SlimeConfig" = cfg
        # 主窗口在构造后立即 bind；set_busy_target 等帧外回调需要经它写 ctx
        self.ctx: "Optional[SlimeBall]" = None
        # 演示 / 漫游控制器（互斥，由本宿主仲裁）
        self.demo: Demo = Demo(cfg)
        self.wander: WanderController = WanderController(cfg)

    def bind(self, ctx: "SlimeBall") -> None:
        """绑定主窗口（组合根在 _init_modules 构造后立即调用一次）。"""
        self.ctx = ctx

    # ---------- 一帧行为链统一编排（严格对齐原 slime_ball._tick 顺序，勿调换） ----------

    def update(self, ctx: "SlimeBall", dt: float, gpos: "QPoint") -> None:
        """推进一帧状态机→控制器→膜/眼/弹簧→尾迹/涟漪/穿膜→环境粒子→忙碌波。

        顺序与原主窗口 _tick 逐行对齐（任何调换都可能改变积分结果）：
          状态机 → 表单关闭收尾 → demo → wander → 核心 brain → 脚本 brain →
          膜目标 → 眼睛基准 → 弹簧平滑 → 眼睛钳制 → 尾迹 → 涟漪 → 穿膜检测 →
          环境粒子 → 表情收口 → 忙碌波。
        粒子积分 particles.update 仍留主窗口（Layer0），在本方法返回后调用；
        它与忙碌波读写互不相交、均不消耗随机数，先后不影响结果。
        """
        # 1) 状态机分发（按当前 state；DRAG 长按/撞边迁移也在此）
        update_state(ctx, gpos)
        # 2) 表单唯一面板关闭动画收尾：必须紧跟 update_state。它会经快照还原
        #    ctx.state，若提前到状态机之前会让这一帧跑错 updater（改变结果），
        #    故经 ctx 鸭子调用保留在原 _tick 的精确位置（菜单操作仍留主窗口）。
        ctx._finish_form_close_if_done()
        # 3) 自主控制器（互斥；仅 active 时推进）
        if ctx.demo.active:
            ctx.demo.update(ctx, dt)
        if ctx.wander.active:
            ctx.wander.update(ctx, dt)
        # 4) 行为树钩子（默认无）与脚本 brain（鸭子调用，behavior 禁止 import script）
        if ctx.brain is not None:
            ctx.brain.update(ctx, dt)
        ctx.script_mgr.update_brains(ctx, dt)
        # 5) 膜目标 → 眼睛基准 → 弹簧平滑 → 眼睛最终钳制
        compute_membrane(ctx)
        update_eye_base(ctx)
        smooth_membrane_springs(ctx)
        finalize_eyes(ctx)
        # 6) 水面尾迹 → 涟漪推进 → 穿膜粒子/涟漪 → 环境粒子
        update_wake(ctx)
        update_ripples(ctx)
        check_membrane_crossing(ctx)
        emit_interaction_particles(ctx)
        # 7) 表情唯一收口（合法值兜底；D5 接入，合法值原样透传）
        finalize_expression(ctx)
        # 8) 忙碌边缘行波（相位/强度推进）
        update_busy_wave(ctx)

    # ---------- 忙碌行波目标（主窗口 set_busy 委托，不占主窗口方法名额） ----------

    def set_busy_target(self, flag: bool) -> None:
        """开关忙碌态：驱动边缘行波目标强度（True=等待中，波缓入）。"""
        assert self.ctx is not None, "BehaviorHost 未 bind 主窗口"
        self.ctx.busy_wave_target = 1.0 if flag else 0.0

    # ---------- 控制器互斥仲裁（菜单 hard_reset/close/snapshot 仍留主窗口） ----------

    def start_demo(self, ctx: "SlimeBall") -> None:
        """启动演示前先停漫游（互斥）；菜单硬关闭/快照清理由主窗口完成。"""
        ctx.wander.stop(ctx)
        ctx.demo.start(ctx)

    def stop_demo(self, ctx: "SlimeBall") -> None:
        """停止演示。"""
        ctx.demo.stop(ctx)

    def toggle_wander(self, ctx: "SlimeBall") -> None:
        """切换漫游开关；开启前先停演示（互斥），菜单关闭动画由主窗口触发。"""
        ctx.demo.stop(ctx)
        if ctx.wander.active:
            ctx.wander.stop(ctx)
        else:
            ctx.wander.start(ctx)

    def on_user_interact(self, ctx: "SlimeBall") -> None:
        """用户点击身体时中断正在运行的演示/漫游（接管原 mousePressEvent 内联逻辑）。"""
        if ctx.demo.active:
            ctx.demo.stop(ctx)
        if ctx.wander.active:
            ctx.wander.stop(ctx)
