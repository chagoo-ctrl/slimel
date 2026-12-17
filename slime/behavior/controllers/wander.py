"""漫游控制器：空闲自发飞行 + 粘墙沿边巡逻 + 动效意图。
由右键菜单「漫游」开关，在 IDLE/FLY/STICK 三态间自主循环：
    IDLE 发呆 → FLY 自由飞 → 撞墙 STICK → 沿边巡逻 → 弹离墙壁 → FLY → ...
设计（遵循 DEV.md §3 依赖层级）：
- 本模块为 Layer 2（依赖 config、states 常量、physics.clamp），
  不 import slime_ball，通过 ctx 鸭子类型访问主窗口。
- 在状态机 update_state 之后、demo/brain 之前调用（slime_ball._tick）。
- 只写状态/速度/意图字段（state/fly_vx/vy/stick_*/expression/
  wander_shape/wander_dir_*/wander_waves），不直接渲染；
  形状真相源仍是 build_body_path（shapes.py 读意图字段做变形/行波）。
- 用户点击/拖动/右键菜单时 WanderController.stop() 中断。
复用的现有"叶子"：
- states.FLY updater：阻尼、拉伸、撞边→stick_at、瞳孔顺向偏移、拖尾粒子
- states.STICK updater：squash 回弹
- boundary.constrain：圆角矩形约束，沿边巡逻用它贴边+转向
- ctx.fly_vx/vy、stick_side/nx/ny、stretch_dir、dt_scale
- physics.clamp
- shapes._teardrop_geometry：台型+超椭圆圆角（DEV §17.4），漫游后方拉平变形复用
"""
from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING
from ...states import IDLE, FLY, STICK
from ...physics import clamp

if TYPE_CHECKING:
    from ...config import SlimeConfig
    from slime_ball import SlimeBall


class WanderController:
    """脚本化漫游 AI。每帧调 update(ctx, dt)。"""

    def __init__(self, cfg: "SlimeConfig") -> None:
        self.cfg = cfg
        self.active = False
        self._idle_t = 0.0       # IDLE 发呆剩余秒数
        self._stick_t = 0.0      # STICK 巡逻剩余秒数
        self._target_angle = 0.0 # FLY 目标航向（弧度）
        self._heading_timer = 0.0  # 距下次换航向的秒数
        self._cruise_dir = 1     # 沿边方向：+1=顺时针，-1=逆时针
        self._stick_pause_t = 0.0  # 撞墙后停顿剩余秒数（等挤压回弹）
        self._prev_wstate = None   # 上一帧状态（检测 FLY→STICK 过渡）
        # 动效平滑状态
        self._dir_x = 0.0        # 平滑后前进方向
        self._dir_y = 0.0
        self._shape = 0.0        # 平滑后变形量 0~1
        self._wave_t = 0.0       # 距下一个波发射的秒数

    # ---------- 启停 ----------
    def start(self, ctx: "SlimeBall") -> None:
        self.active = True
        self._target_angle = random.uniform(0, math.tau)
        self._heading_timer = 0.0
        self._cruise_dir = random.choice((1, -1))
        self._reset_idle_timer()
        self._stick_t = 0.0
        self._dir_x = math.cos(self._target_angle)
        self._dir_y = math.sin(self._target_angle)
        self._shape = 0.0
        self._wave_t = 0.0
        self._stick_pause_t = 0.0
        self._prev_wstate = None
        ctx.wander_waves = []

    def stop(self, ctx: "SlimeBall") -> None:
        self.active = False
        # 意图字段清零，形状立即恢复圆形
        ctx.wander_shape = 0.0
        ctx.wander_dir_x = 0.0
        ctx.wander_dir_y = 0.0
        ctx.wander_waves = []

    def _reset_idle_timer(self) -> None:
        c = self.cfg
        self._idle_t = random.uniform(c.wander_idle_min, c.wander_idle_max)

    def _reset_stick_timer(self) -> None:
        c = self.cfg
        self._stick_t = random.uniform(c.wander_stick_min, c.wander_stick_max)

    # ---------- 每帧更新 ----------
    def update(self, ctx: "SlimeBall", dt: float) -> None:
        if not self.active:
            return
        # FLY→STICK 撞墙瞬间：触发停顿，冻结 squash 为撞击压扁量。
        # states._update_stick 的弹簧会快速回弹到 stick_squash_target(0.12)，
        # 这里在撞墙瞬间重设 squash=stick_impact_squash，并在停顿期间每帧
        # 覆盖冻结，使粘滞压扁效果在停顿期间保持明显（DEV §17.7.3）。
        if self._prev_wstate == FLY and ctx.state == STICK:
            self._stick_pause_t = self.cfg.wander_stick_pause
            self._stick_t = 0.0  # 巡逻计时在停顿结束后才开始
            ctx.squash = ctx.cfg.stick_impact_squash
            ctx.squash_v = 0.0
        self._prev_wstate = ctx.state
        # 仅在 IDLE/FLY/STICK 下自主行动；DRAG/HANG/MENU/RELEASE/FALL
        # 表示用户正在交互或过渡中，漫游不干预。
        moving = False
        if ctx.state == IDLE:
            self._update_idle(ctx, dt)
        elif ctx.state == FLY:
            moving = self._update_fly(ctx, dt)
        elif ctx.state == STICK:
            moving = self._update_stick(ctx, dt)
        # 动效意图：方向平滑、变形量平滑、行波推进
        self._update_effects(ctx, dt, moving)

    # ---------- IDLE：发呆后随机方向起飞 ----------
    def _update_idle(self, ctx: "SlimeBall", dt: float) -> None:
        self._idle_t -= dt
        if self._idle_t <= 0.0:
            self._launch(ctx)

    def _launch(self, ctx: "SlimeBall") -> None:
        """从 IDLE 进入 FLY，随机方向、巡航速度。"""
        ang = random.uniform(0, math.tau)
        spd = self.cfg.wander_fly_speed
        ctx.fly_vx = math.cos(ang) * spd
        ctx.fly_vy = math.sin(ang) * spd
        ctx.stretch_amt = 0.0
        ctx.state = FLY
        self._target_angle = ang
        self._heading_timer = random.uniform(0.5, 2.0)

    # ---------- FLY：定时换航向 + 平滑转向 + 巡航速度维持 ----------
    def _update_fly(self, ctx: "SlimeBall", dt: float) -> None:
        cfg = self.cfg
        ds = ctx.dt_scale
        vx, vy = ctx.fly_vx, ctx.fly_vy
        spd = math.hypot(vx, vy)

        # 定时选择新的目标航向：在当前航向基础上随机偏转，
        # 产生偶尔拐弯的直飞路径，保证能撞到屏幕边缘（而非原地绕圈）。
        self._heading_timer -= dt
        if self._heading_timer <= 0.0:
            self._heading_timer = random.uniform(0.8, 2.5)
            cur_ang = math.atan2(vy, vx) if spd > 0.5 else self._target_angle
            max_turn = cfg.wander_steer_drift
            self._target_angle = cur_ang + random.uniform(-max_turn, max_turn)

        if spd > cfg.wander_fly_min_speed:
            # 当前航向沿最短弧向目标航向旋转（每帧最多转 wander_fly_steer）
            cur_ang = math.atan2(vy, vx)
            diff = self._target_angle - cur_ang
            while diff > math.pi:
                diff -= math.tau
            while diff < -math.pi:
                diff += math.tau
            turn = max(-cfg.wander_fly_steer * ds,
                       min(cfg.wander_fly_steer * ds, diff))
            new_ang = cur_ang + turn
            ctx.fly_vx = math.cos(new_ang) * spd
            ctx.fly_vy = math.sin(new_ang) * spd
            # 巡航速度维持：把速率拉回 wander_fly_speed，抵消阻尼衰减
            new_spd = spd + (cfg.wander_fly_speed - spd) * min(1.0, cfg.wander_cruise_lerp * ds)
            scale = new_spd / spd
            ctx.fly_vx *= scale
            ctx.fly_vy *= scale
            return True
        else:
            # 速度过低（撞墙后/异常）：随机方向重新加速
            ang = random.uniform(0, math.tau)
            ctx.fly_vx = math.cos(ang) * cfg.wander_fly_speed
            ctx.fly_vy = math.sin(ang) * cfg.wander_fly_speed
            self._target_angle = ang
            return True

    # ---------- STICK：撞墙停顿 → 沿边巡逻 + 计时脱离 ----------
    def _update_stick(self, ctx: "SlimeBall", dt: float) -> None:
        cfg = self.cfg
        ds = ctx.dt_scale
        # 撞墙停顿：不移动、不计时，冻结 squash 为撞击压扁量（保持粘滞形状）。
        # states._update_stick 每帧会把 squash 弹簧回弹到 stick_squash_target，
        # 这里在停顿期间每帧覆盖为 stick_impact_squash，实现冻结效果。
        if self._stick_pause_t > 0.0:
            self._stick_pause_t -= dt
            ctx.squash = ctx.cfg.stick_impact_squash
            ctx.squash_v = 0.0
            return True
        # 停顿结束后首次巡逻：重置计时 + 随机方向
        if self._stick_t <= 0.0:
            self._reset_stick_timer()
            # 每次贴墙随机选巡逻方向
            self._cruise_dir = random.choice((1, -1))
        # 沿边缘切线移动：切线 = 法线旋转 90°
        # cruise_dir=+1：左边向上→顶边向右→右边向下→底边向左（顺时针）
        nx, ny = ctx.stick_nx, ctx.stick_ny
        tx = -ny * self._cruise_dir
        ty = nx * self._cruise_dir
        S = ctx.S
        step = cfg.wander_cruise_speed * ds  # 屏幕像素/帧
        # 球心屏幕坐标沿切线移动
        cx_s = ctx.x() + ctx.cx * S + tx * step
        cy_s = ctx.y() + ctx.cy * S + ty * step
        # 用圆角矩形约束贴边：直边滑动、圆角自然转向
        hit = ctx.boundary.constrain(cx_s, cy_s)
        if hit is not None:
            ctx.move(int(hit.x - ctx.cx * S), int(hit.y - ctx.cy * S))
            # 边/角变了就更新法线和方向（squash 方向、瞳孔方向、切线随之更新）
            if hit.side != ctx.stick_side:
                ctx.stick_side = hit.side
                ctx.stick_nx = hit.nx
                ctx.stick_ny = hit.ny
        else:
            # constrain 返回 None 说明球心跑到了屏幕内部（理论上不该发生，
            # 因为 STICK 时球心贴在边界上，沿切线移动仍在边界上）。
            # 安全兜底：直接弹离墙壁进入 FLY。
            self._detach(ctx)
            return True
        # 倒计时到，脱离墙壁
        self._stick_t -= dt
        if self._stick_t <= 0.0:
            self._detach(ctx)
        return True

    def _detach(self, ctx: "SlimeBall") -> None:
        """从墙壁弹向空中：向内法线 + 切线分量，进入 FLY。"""
        cfg = self.cfg
        nx, ny = ctx.stick_nx, ctx.stick_ny
        # 切线（与巡逻方向一致，保持动量感）
        tx = -ny * self._cruise_dir
        ty = nx * self._cruise_dir
        spd = self.cfg.wander_launch_speed
        # 向内法线 + 切向分量，保证离开墙面又不至于垂直弹回
        ctx.fly_vx = (-nx * cfg.wander_detach_normal + tx * cfg.wander_detach_tangent) * spd
        ctx.fly_vy = (-ny * cfg.wander_detach_normal + ty * cfg.wander_detach_tangent) * spd
        ctx.squash = 0.0
        ctx.squash_v = 0.0
        ctx.stretch_amt = 0.0
        ctx.state = FLY
        self._stick_t = 0.0
        self._stick_pause_t = 0.0
        self._target_angle = math.atan2(ctx.fly_vy, ctx.fly_vx)
        self._heading_timer = random.uniform(0.5, 2.0)

    # ---------- 动效：方向/变形/行波 ----------
    def _update_effects(self, ctx: "SlimeBall", dt: float, moving: bool) -> None:
        cfg = self.cfg

        # --- 前进方向 ---
        # FLY 用速度方向；STICK 用切线方向；IDLE 保持上一次方向
        if ctx.state == FLY:
            vx, vy = ctx.fly_vx, ctx.fly_vy
            spd = math.hypot(vx, vy)
            if spd > 0.5:
                tx_dir, ty_dir = vx / spd, vy / spd
            else:
                tx_dir, ty_dir = self._dir_x, self._dir_y
        elif ctx.state == STICK:
            nx, ny = ctx.stick_nx, ctx.stick_ny
            tx_dir = -ny * self._cruise_dir
            ty_dir = nx * self._cruise_dir
        else:
            tx_dir, ty_dir = self._dir_x, self._dir_y

        # 方向指数平滑（帧率无关）
        if tx_dir != 0.0 or ty_dir != 0.0:
            d = clamp(cfg.wander_shape_smooth * 12.0 * ctx.dt_scale, 0.0, 1.0)
            self._dir_x += (tx_dir - self._dir_x) * d
            self._dir_y += (ty_dir - self._dir_y) * d
            n = math.hypot(self._dir_x, self._dir_y)
            if n > 1e-6:
                self._dir_x /= n
                self._dir_y /= n

        # --- 变形量：移动时平滑上升，停止时平滑下降 ---
        target_shape = cfg.wander_shape_amount if moving else 0.0
        ds = clamp(cfg.wander_shape_smooth * ctx.dt_scale * 6.0, 0.0, 1.0)
        self._shape += (target_shape - self._shape) * ds

        # --- 行波：从前方发射，沿两侧边缘传播到后方消失 ---
        waves = ctx.wander_waves
        if moving and cfg.wander_wave_amp > 0.1 and cfg.wander_wave_speed > 0.1:
            self._wave_t -= dt
            if self._wave_t <= 0.0:
                self._wave_t = cfg.wander_wave_interval
                waves.append(0.0)
        # 推进相位：phase 0=前方 1=后方（π 弧度），到 1 移除
        speed = cfg.wander_wave_speed
        advance = speed * dt / math.pi
        ctx.wander_waves = [p + advance for p in waves if p + advance < 1.0]

        # --- 写意图字段 ---
        ctx.wander_shape = self._shape
        ctx.wander_dir_x = self._dir_x
        ctx.wander_dir_y = self._dir_y
