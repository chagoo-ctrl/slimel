"""IntentFields：意图字段（阶段 4.4，第 4 簇，中风险，demo/wander/brain 写）。

收拢「控制器写意图、形状/渲染读表现」的字段：表情 expression、多边形
poly_*、触手 tentacles、附加形状 extra_shapes、自主移动 desired_vx/vy、漫游
动效 wander_*、忙碌行波 busy_wave_*。形状真相源仍是 build_body_path，控制器
不直接碰物理。SlimeBall 持有一个实例，旧 ``ctx.expression`` 等名字经
LegacyFields mixin 的 property 兼容，外部零改动。Layer0 纯数据。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass
class IntentFields:
    """控制器 → 形状/渲染 的意图集合（初值即静止/常态）。"""

    expression: str = "normal"
    desired_vx: float = 0.0
    desired_vy: float = 0.0
    poly_sides: int = 0          # 0=圆，3/4/5/6=多边形
    poly_morph: float = 0.0      # 0=圆，1=多边形
    tentacles: List[Dict[str, Any]] = field(default_factory=list)
    extra_shapes: List[Dict[str, Any]] = field(default_factory=list)
    wander_shape: float = 0.0    # 台型变形量 0~1（平滑后）
    wander_dir_x: float = 0.0    # 前进方向单位向量 x
    wander_dir_y: float = 0.0    # 前进方向单位向量 y
    wander_waves: List[float] = field(default_factory=list)
    busy_wave_target: float = 0.0    # 目标强度 0/1（是否等待）
    busy_wave_strength: float = 0.0  # 平滑后强度（缓入缓出）
    busy_wave_phase: float = 0.0     # 行波相位（弧度）

    def reset_shape_intent(self) -> None:
        """复位形状类意图（demo.stop / 表单确认后回到常态圆身）。"""
        self.expression = "normal"
        self.poly_sides = 0
        self.poly_morph = 0.0
        self.tentacles = []
        self.extra_shapes = []
