"""slime.behavior：行为层（Layer2）统一收编状态机编排之后的全部主动行为。

导入顺序固定（避免循环导入）：先 body，再 controllers / effects / eye /
springs / busy_wave / expression，最后 host（host 依赖前述全部模块）。

    body/         身体形变与轮廓构造（原 shapes/deform.py、shapes/path.py）
    controllers/  自主控制器 demo / wander
    effects.py    膜交互/wake/涟漪/穿膜与环境粒子（原 interaction.py）
    eye.py        眼睛基准平滑与最终钳制（原 eye.py）
    springs.py    膜/瞳孔弹簧平滑（原主窗口 _smooth_springs）
    busy_wave.py  忙碌边缘行波（原主窗口 _update_busy_wave）
    expression.py 表情唯一收口（合法值兜底）
    host.py       BehaviorHost：统一 update + 控制器互斥

加新动效/形变/控制器只改本包，不改 slime_ball.py（见 docs/BEHAVIOR_GUIDE.md）。
"""

from __future__ import annotations

# 1) body 必须最先（轮廓/形变是 eye 等的底层依赖）。具名导入而非
#    ``from . import body``，避免被静态依赖护栏解析成包自环。
from .body import (
    begin_body_path_cache,
    build_body_path,
    build_combined_body_path,
    build_teardrop_path,
    end_body_path_cache,
)
from .busy_wave import update_busy_wave

# 2) 自主控制器
from .controllers import SEQUENCE, Demo, WanderController

# 3) 每帧反馈与眼睛/弹簧/忙碌波/表情
from .effects import (
    _shape_normalized_dist,
    check_membrane_crossing,
    compute_membrane,
    emit_interaction_particles,
    update_ripples,
    update_wake,
)
from .expression import (
    DEFAULT_EXPRESSION,
    VALID_EXPRESSIONS,
    finalize_expression,
)
from .eye import finalize_eyes, update_eye_base

# 4) 编排宿主最后（依赖以上全部）
from .host import BehaviorHost
from .springs import smooth_membrane_springs

__all__ = [
    # host
    "BehaviorHost",
    # body
    "build_body_path",
    "build_teardrop_path",
    "build_combined_body_path",
    "begin_body_path_cache",
    "end_body_path_cache",
    # controllers
    "Demo",
    "WanderController",
    "SEQUENCE",
    # effects
    "_shape_normalized_dist",
    "compute_membrane",
    "update_wake",
    "update_ripples",
    "check_membrane_crossing",
    "emit_interaction_particles",
    # eye / springs / busy / expression
    "update_eye_base",
    "finalize_eyes",
    "smooth_membrane_springs",
    "update_busy_wave",
    "VALID_EXPRESSIONS",
    "DEFAULT_EXPRESSION",
    "finalize_expression",
]
