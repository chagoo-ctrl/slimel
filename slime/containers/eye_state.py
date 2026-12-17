"""EyeState：眼睛基准/最终位置与旋转（阶段 4.2，ctx 状态容器化第 2 簇，低风险）。

收拢 7 个 ``_eye_`` 字段：update_eye_base 独写基准 bx/by/rot，finalize_eyes
独写最终 lx/ly/rx/ry，renderer 只读最终位置绘制。SlimeBall 持有一个实例，
旧 ``ctx._eye_bx`` 等名字经类级 property 兼容，外部零改动。Layer0 纯数据。
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class EyeState:
    """眼睛状态（全部内部坐标，rot 为度）。"""

    bx: float = 0.0       # 基准中心 x（平滑后）
    by: float = 0.0       # 基准中心 y
    rot: float = 0.0      # 旋转角（度，STICK 用）
    lx: float = 0.0       # 左眼最终 x
    ly: float = 0.0       # 左眼最终 y
    rx: float = 0.0       # 右眼最终 x
    ry: float = 0.0       # 右眼最终 y

    def initialize(self, cx: float, eye_y: float, eye_dx: float) -> None:
        """初始化到「正脸」：基准在 (cx, eye_y)，左右眼各偏 eye_dx。"""
        self.bx = cx
        self.by = eye_y
        self.rot = 0.0
        self.lx = cx - eye_dx
        self.ly = eye_y
        self.rx = cx + eye_dx
        self.ry = eye_y
