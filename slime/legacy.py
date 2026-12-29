"""统一兼容门面（Layer2）：历史顶层模块路径的唯一 re-export 入口。

历次重构把实现迁到内聚子包后，曾为每个旧路径各留一个薄门面文件
（menu.py / renderer.py / demo.py / wander.py / interaction.py / eye.py）。
本文件把这些兼容 re-export **合并为唯一门面**，避免散落的冗余壳文件。

- 项目**内部代码请直接从真身模块导入**，不要依赖本门面；
- 本门面只服务于外部 / 历史代码的旧路径兼容（例如
  ``from slime.renderer import SlimeRenderer`` 可改写为
  ``from slime.legacy import SlimeRenderer``）。

真身对照：
    SlimeMenu                 -> slime.ui.menu.view
    SlimeRenderer             -> slime.render.compositor
    EXPR_*/EYE_SQUEEZE_TILT_DEG -> slime.render.layers.face
    shape_gradient            -> slime.render.gradient
    estimate_edge_curvature   -> slime.render.edge_curvature
    Demo / SEQUENCE           -> slime.behavior.controllers.demo
    WanderController          -> slime.behavior.controllers.wander
    膜交互/wake/涟漪/粒子      -> slime.behavior.effects
    眼睛基准/钳制             -> slime.behavior.eye

本模块只许 re-export（文档串 / __future__ / import / __all__），禁止任何
可执行逻辑回流（架构护栏 test_legacy_module_is_reexport_facade 看守）。
"""

from __future__ import annotations

# 自主控制器（原 slime/demo.py、slime/wander.py 门面）
from .behavior.controllers.demo import SEQUENCE, Demo
from .behavior.controllers.wander import WanderController

# 膜交互（原 slime/interaction.py 门面）
from .behavior.effects import (
    _shape_normalized_dist,
    check_membrane_crossing,
    compute_membrane,
    emit_interaction_particles,
    update_ripples,
    update_wake,
)

# 眼睛（原 slime/eye.py 门面）
from .behavior.eye import (
    _clamp_point_in_path,
    _eye_target_for_state,
    finalize_eyes,
    update_eye_base,
)

# 渲染（原 slime/renderer.py 门面）
from .render.compositor import SlimeRenderer
from .render.edge_curvature import estimate_edge_curvature
from .render.gradient import shape_gradient
from .render.layers.face import (
    EXPR_HOLLOW,
    EXPR_NORMAL,
    EXPR_SQUEEZE,
    EYE_SQUEEZE_TILT_DEG,
)

# 菜单（原 slime/menu.py 门面）
from .ui.menu.view import SlimeMenu

__all__ = [
    # menu
    "SlimeMenu",
    # renderer
    "SlimeRenderer",
    "EXPR_NORMAL",
    "EXPR_SQUEEZE",
    "EXPR_HOLLOW",
    "EYE_SQUEEZE_TILT_DEG",
    "shape_gradient",
    "estimate_edge_curvature",
    # controllers
    "Demo",
    "SEQUENCE",
    "WanderController",
    # effects（原 interaction）
    "_shape_normalized_dist",
    "compute_membrane",
    "update_wake",
    "update_ripples",
    "check_membrane_crossing",
    "emit_interaction_particles",
    # eye
    "_eye_target_for_state",
    "update_eye_base",
    "finalize_eyes",
    "_clamp_point_in_path",
]
