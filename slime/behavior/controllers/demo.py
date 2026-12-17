"""演示控制器：按固定序列展示表情/触手/哑铃/多边形变形。
由右键菜单「演示」触发，在 IDLE 状态下自动循环播放。
用户点击/拖动时 Demo.stop() 中断并复原。
设计（遵循 DEV.md §3 依赖层级）：
- 本模块为 Layer 2（依赖 config、states、shapes 的常量/函数签名），
  不 import slime_ball，通过 ctx 鸭子类型访问主窗口。
- 只写意图字段（expression/poly_sides/poly_morph/tentacles/extra_shapes），
  不直接操作物理/渲染；形状真相源仍是 build_body_path。
- 未来 brain.py 可复用同样的意图字段，Demo 相当于一个脚本化 brain。

v0.1.10 演示序列：
  1. 眼睛表情（squeeze/hollow/normal）
  2. 单触手：等腰梯形（高3R、底2R、顶8px），顺时针一圈→逆时针一圈
  3. 双触手：一顺一逆，各一圈
  4. 三触手：相隔120°，顺时针两圈→逆时针两圈
  5. 哑铃组合：两圆（圆心距4R）+ 连接长方形（长4R、宽12px）
  6. 外切多边形逐个展示 + 连续变换（本体圆为内接圆）
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Dict

from ...states import IDLE

if TYPE_CHECKING:
    from ...config import SlimeConfig
    from slime_ball import SlimeBall

# 演示序列：(步骤类型, 参数, 持续秒数)
#   hold    : 保持当前状态（短暂停顿）
#   expr    : 切换表情（params['expr']：normal/squeeze/hollow）
#   tentacle: 伸出梯形触手，自动生长-旋转-收回
#             count: 触手数量（1/2/3）
#             spin: 'cw_ccw'（全部先顺时针后逆时针）或 'pair'（偶索引顺、奇索引逆）
#             cw_turns/ccw_turns: 顺/逆时针圈数（cw_ccw 模式）
#             turns: 每触手圈数（pair 模式）
#   dumbbell: 两圆+长方形哑铃组合，自动生长-保持-收回
#   poly    : 多边形变形（sides=边数），自动变入-保持-变出
#   poly_to : 连续多边形切换（经圆形过渡到下一个形状）
#
# 触手梯形几何（v0.1.10）：高=3R，底宽=2R（底部中点在圆心），顶宽=8屏幕像素。
# 旋转速度：一圈 3 秒。
_GROW_T = 0.5   # 触手生长时间（秒）
_RETRACT_T = 0.5  # 触手收回时间（秒）

SEQUENCE = [
    # —— 眼睛表情 ——
    ('expr',     {'expr': 'squeeze'},       0.35),
    ('hold',     {},                        0.30),
    ('expr',     {'expr': 'hollow'},        1.00),
    ('expr',     {'expr': 'normal'},        0.40),
    ('expr',     {'expr': 'squeeze'},       0.35),
    ('hold',     {},                        0.15),
    ('expr',     {'expr': 'hollow'},        0.80),
    ('expr',     {'expr': 'squeeze'},       0.35),
    ('hold',     {},                        0.15),
    ('expr',     {'expr': 'normal'},        0.50),
    # —— 单触手：顺时针一圈 → 逆时针一圈（各3秒）——
    ('tentacle', {'count': 1, 'spin': 'cw_ccw',
                  'cw_turns': 1.0, 'ccw_turns': 1.0,
                  'grow_ratio': 0.5/7, 'retract_ratio': 0.5/7}, 7.00),
    ('hold',     {},                        0.50),
    # —— 双触手：一顺一逆，各一圈（3秒）——
    ('tentacle', {'count': 2, 'spin': 'pair', 'turns': 1.0,
                  'grow_ratio': 0.5/4, 'retract_ratio': 0.5/4}, 4.00),
    ('hold',     {},                        0.50),
    # —— 三触手：相隔120°，顺时针两圈 → 逆时针两圈（各6秒）——
    ('tentacle', {'count': 3, 'spin': 'cw_ccw',
                  'cw_turns': 2.0, 'ccw_turns': 2.0,
                  'grow_ratio': 0.5/13, 'retract_ratio': 0.5/13}, 13.00),
    ('hold',     {},                        0.50),
    # —— 哑铃组合：两圆（圆心距4R）+ 长方形（长4R、宽12屏幕像素）——
    ('dumbbell', {},                        4.00),
    ('hold',     {},                        0.50),
    # —— 外切多边形逐个展示（本体圆为内接圆）——
    ('poly',     {'sides': 3},              2.50),
    ('poly',     {'sides': 4},              2.50),
    ('poly',     {'sides': 5},              2.50),
    ('poly',     {'sides': 6},              2.50),
    # —— 外切多边形连续变换 ——
    ('poly_to',  {'sides': 3},              1.50),
    ('poly_to',  {'sides': 4},              1.50),
    ('poly_to',  {'sides': 5},              1.50),
    ('poly_to',  {'sides': 6},              1.50),
    ('poly_to',  {'sides': 0},              1.00),
    ('hold',     {},                        0.60),
]


class Demo:
    """脚本化演示控制器。每帧调 update(ctx, dt)。"""

    def __init__(self, cfg: "SlimeConfig") -> None:
        self.cfg = cfg
        self.active = False
        self._step = 0
        self._t = 0.0

    # ---------- 启停 ----------
    def start(self, ctx: "SlimeBall") -> None:
        self.active = True
        self._step = 0
        self._t = 0.0
        self._reset_fields(ctx)
        self._enter_frozen(ctx)

    def stop(self, ctx: "SlimeBall") -> None:
        self.active = False
        self._reset_fields(ctx)

    @staticmethod
    def _reset_fields(ctx: "SlimeBall") -> None:
        # 直连意图容器复位形状意图（阶段 4.4/5.1）
        ctx.intent.reset_shape_intent()

    @staticmethod
    def _enter_frozen(ctx: "SlimeBall") -> None:
        """进入演示冻结态（仅在 start 时调用一次，P3-9）。
        设置 state=IDLE 并清零所有速度/位置，避免物理干扰。
        每帧只调 _reset_velocities，不再强制覆盖 state，
        避免覆盖脚本 brain 等其他途径产生的状态迁移。"""
        ctx.state = IDLE
        ctx.dragging = False
        ctx.reset_kinematics()

    @staticmethod
    def _reset_velocities(ctx: "SlimeBall") -> None:
        """每帧保持物理静止（不碰 state）：统一委托主体 reset_kinematics，
        demo 只写意图字段，不再逐字段越界改物理（P-5）。"""
        ctx.reset_kinematics()

    # ---------- 每帧更新 ----------
    def update(self, ctx: "SlimeBall", dt: float) -> None:
        if not self.active:
            return
        self._reset_velocities(ctx)
        kind, params, dur = SEQUENCE[self._step]
        p = self._t / dur if dur > 0 else 1.0
        handler = getattr(self, f'_step_{kind}', None)
        if handler:
            handler(ctx, params, p)
        self._t += dt
        if self._t >= dur:
            self._step += 1
            self._t = 0.0
            if self._step >= len(SEQUENCE):
                self._step = 0
                self._reset_fields(ctx)

    # ---------- 各步骤类型 ----------
    @staticmethod
    def _step_hold(ctx: "SlimeBall", params: Dict[str, Any], p: float) -> None:
        pass

    @staticmethod
    def _step_expr(ctx: "SlimeBall", params: Dict[str, Any], p: float) -> None:
        ctx.expression = params.get('expr', 'normal')

    @staticmethod
    def _step_tentacle(ctx: "SlimeBall", params: Dict[str, Any], p: float) -> None:
        """梯形触手：生长 → 旋转 → 收回。

        梯形几何：高=3R（tip_dist=3R），底宽=2R（base_hw=R, base_r=0），
        顶宽=8屏幕像素（tip_hw=4/S 内部像素半宽）。底部中点在圆心。
        """
        count = params.get('count', 1)
        spin = params.get('spin', 'cw_ccw')
        grow_ratio = params.get('grow_ratio', 0.1)
        retract_ratio = params.get('retract_ratio', 0.1)

        # ---- growth 曲线 + 旋转进度 ----
        if p < grow_ratio:
            growth = p / grow_ratio
            rot_p = 0.0
        elif p > 1.0 - retract_ratio:
            growth = 1.0 - (p - (1.0 - retract_ratio)) / retract_ratio
            rot_p = 1.0
        else:
            growth = 1.0
            rot_p = (p - grow_ratio) / (1.0 - grow_ratio - retract_ratio)

        # ---- 旋转角度偏移 ----
        if spin == 'pair':
            pair_turns = params.get('turns', 1.0)
            cw_turns = ccw_turns = 0.0
        else:  # cw_ccw
            cw_turns = params.get('cw_turns', 1.0)
            ccw_turns = params.get('ccw_turns', 0.0)
            pair_turns = 0.0

        S = ctx.S
        R = ctx.R
        tip_hw = 4.0 / S          # 8屏幕像素全宽 → 半宽4屏幕像素 → 4/S内部像素
        tip_dist = 3.0 * R        # 梯形高=3R
        base_hw = R               # 底宽=2R → 半宽R
        base_r = 0.0              # 底部中点在圆心

        tcs = []
        for i in range(count):
            if spin == 'pair':
                direction = 1.0 if i % 2 == 0 else -1.0
                angle_off = direction * 2.0 * math.pi * pair_turns * rot_p
            else:
                total = cw_turns + ccw_turns
                if total > 0:
                    cw_frac = cw_turns / total
                    if rot_p < cw_frac:
                        frac = rot_p / cw_frac if cw_frac > 0 else 0.0
                        angle_off = 2.0 * math.pi * cw_turns * frac
                    else:
                        ccw_frac = 1.0 - cw_frac
                        frac = ((rot_p - cw_frac) / ccw_frac
                                if ccw_frac > 0 else 0.0)
                        angle_off = (2.0 * math.pi * cw_turns
                                     - 2.0 * math.pi * ccw_turns * frac)
                else:
                    angle_off = 0.0
            # 各触手均匀分布，从正上方(-π/2)开始
            base_angle = -math.pi / 2 + i * (2.0 * math.pi / count) + angle_off
            tcs.append({
                'base_angle': base_angle,
                'tip_dist': tip_dist,
                'tip_hw': tip_hw,
                'growth': growth,
                'base_r': base_r,
                'base_hw': base_hw,
            })
        ctx.tentacles = tcs

    @staticmethod
    def _step_dumbbell(ctx: "SlimeBall", params: Dict[str, Any], p: float) -> None:
        """哑铃组合：本体圆 + 距本体4R处一个等圆 + 连接长方形（长4R、宽R）。

        长方形两条宽（短边）的中点分别与两个圆心重合。
        生长阶段附加圆从本体圆心向右扩展至4R，长方形同步伸长；
        收回阶段反向缩回。与本体做布尔并集。
        """
        if p < 0.25:
            g = p / 0.25
        elif p > 0.75:
            g = 1.0 - (p - 0.75) / 0.25
        else:
            g = 1.0

        cx, cy, R = ctx.cx, ctx.cy, ctx.R
        offset = 4.0 * R * g          # 附加圆心距本体圆心=4R（2倍直径）
        r = R * g                     # 附加圆半径随生长增大
        rect_cx = cx + offset * 0.5   # 长方形中心在两圆心中点
        hw = offset * 0.5             # 长方形半长=2R（全长4R）
        hh = R * 0.5 * g              # 长方形半宽=R/2（全宽R）

        ctx.extra_shapes = [
            {'type': 'circle', 'cx': cx + offset, 'cy': cy, 'r': r},
            {'type': 'rect', 'cx': rect_cx, 'cy': cy,
             'hw': hw, 'hh': hh, 'angle': 0.0},
        ]

    @staticmethod
    def _step_poly(ctx: "SlimeBall", params: Dict[str, Any], p: float) -> None:
        sides = params.get('sides', 0)
        # 前 20% 变入，中 50% 保持，后 30% 变出
        if p < 0.20:
            morph = p / 0.20
        elif p > 0.70:
            morph = 1.0 - (p - 0.70) / 0.30
        else:
            morph = 1.0
        ctx.poly_sides = sides
        ctx.poly_morph = morph

    @staticmethod
    def _step_poly_to(ctx: "SlimeBall", params: Dict[str, Any], p: float) -> None:
        sides = params.get('sides', 0)
        # 前 25% 变出到圆，25% 处换形状，25%-50% 变入，后 50% 保持
        if p < 0.25:
            morph = 1.0 - p / 0.25
            ctx.poly_morph = morph
        elif p < 0.50:
            if ctx.poly_sides != sides:
                ctx.poly_sides = sides
            morph = (p - 0.25) / 0.25
            ctx.poly_morph = morph
        else:
            ctx.poly_sides = sides
            ctx.poly_morph = 1.0 if sides > 0 else 0.0
