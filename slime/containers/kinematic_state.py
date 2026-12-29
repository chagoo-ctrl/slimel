"""KinematicState：运动学/状态机字段（阶段 4.5，第 5 簇，风险最高，最后做）。

收拢状态机状态、水滴质心 b/尖端 a 及其速度、飞行/下坠、挤压拉伸、粘墙法向、
拖拽计时、平滑鼠标速度等。这是 P-3 的共享写簇：state/squash/squash_v/
stretch_amt/stick_side/stick_nx/stick_ny 由 states·menu·wander·demo 多方写入，
因此全部经 LegacyFields 的 property 暴露旧名，写者代码零改动、行为不变。
SlimeBall 持有一个实例。Layer0 纯数据（Qt 类型仅注解引用）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Dict, Optional

if TYPE_CHECKING:
    from PySide6.QtCore import QPoint


@dataclass
class KinematicState:
    """状态机 + 质心/尖端 + 飞行/下坠/挤压/粘滞的运动学状态。"""

    # —— 状态机 / 菜单快照 / 交互计时 ——
    state: str = "idle"
    prev_state: str = "idle"
    menu_snapshot: Dict[str, object] = field(default_factory=dict)
    press_time: float = 0.0
    dragging: bool = False
    drag_offset: "Optional[QPoint]" = None
    stick_grace: bool = False
    engine_time: float = 0.0
    # —— 水滴质心 b / 尖端 a 及其速度（内部坐标）——
    bx: float = 0.0
    by: float = 0.0
    bx_v: float = 0.0
    by_v: float = 0.0
    ax: float = 0.0
    ay: float = 0.0
    ax_v: float = 0.0
    ay_v: float = 0.0
    # —— 飞行 / 下坠 ——
    fly_vx: float = 0.0
    fly_vy: float = 0.0
    fall_vy: float = 0.0
    fall_ground_y: float = 0.0
    fall_screen_width: int = 0
    # —— 挤压 / 拉伸 ——
    stretch_amt: float = 0.0
    stretch_dir: float = 0.0
    squash: float = 0.0
    squash_v: float = 0.0
    # —— 粘墙法向 ——
    stick_side: Optional[str] = None
    stick_nx: float = 0.0
    stick_ny: float = 0.0
    # —— 平滑鼠标速度（上一帧全局位置采样在 input_router.MouseVelocityTracker）——
    mouse_vx: float = 0.0
    mouse_vy: float = 0.0

    def initialize(self, cx: float, qpoint) -> None:
        """初始化到静止 IDLE：质心/尖端落在球心，拖拽偏移就位。"""
        self.state = self.prev_state = "idle"
        self.menu_snapshot = {}
        self.press_time = 0.0
        self.dragging = False
        self.drag_offset = qpoint()
        self.stick_grace = False
        self.bx = self.by = self.ax = self.ay = float(cx)
        self.bx_v = self.by_v = self.ax_v = self.ay_v = 0.0
        self.fly_vx = self.fly_vy = self.fall_vy = 0.0
        self.fall_ground_y = self.fall_screen_width = 0
        self.stretch_amt = self.stretch_dir = 0.0
        self.squash = self.squash_v = 0.0
        self.stick_side = None
        self.stick_nx = self.stick_ny = 0.0
        self.mouse_vx = self.mouse_vy = 0.0
