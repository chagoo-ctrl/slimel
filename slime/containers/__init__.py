"""ctx 状态容器（阶段 4，把散在 SlimeBall 上的字段按写者聚类收编）。

沿用「子模块 + __init__ re-export 兼容面」范式：外部统一从 slime.containers 导入。
"""

from .compat import LegacyFields
from .eye_state import EyeState
from .frame_cache import FrameCache
from .intent_fields import IntentFields
from .kinematic_state import KinematicState
from .membrane_state import MembraneState

__all__ = ["FrameCache", "EyeState", "MembraneState", "IntentFields", "KinematicState", "LegacyFields"]
