"""纯几何包（Layer1）：只提供无状态几何工具，不依赖 behavior 行为层。

子模块：
    geometry.py  纯几何工具（切线/圆角/多边形/水滴几何/射线求交）
    boolean.py   布尔并集引擎 + 形状原语（prim_*）+ 去重

历史上本包还包含 deform.py（形变）与 path.py（轮廓构建/帧缓存），D1 起它们
迁入 Layer2 的 slime.behavior.body（形变依赖 ctx 状态，属行为层）。
Layer1 不得反向依赖 Layer2，故此处不再 re-export 形变/轮廓入口；
需要 build_body_path / _deform_* 请改从 slime.behavior.body 导入。
"""

from .boolean import (
    _build_extra_paths,
    _dedup_points,
    _union_paths,
    prim_circle_path,
    prim_rect_path,
    prim_tentacle_path,
)
from .geometry import (
    _corner_blend_points,
    _interp_angle,
    _outer_tangent,
    _polygon_area,
    _polygon_edge_radii,
    _ray_segment_t,
    _regular_polygon_vertices,
    _rounded_rect_edge,
    _teardrop_geometry,
    _wander_cap_edge,
    smooth_polygon,
)

__all__ = [
    # 公开 API
    "smooth_polygon",
    "prim_tentacle_path",
    "prim_circle_path",
    "prim_rect_path",
    # geometry 内部函数
    "_outer_tangent",
    "_corner_blend_points",
    "_regular_polygon_vertices",
    "_polygon_edge_radii",
    "_interp_angle",
    "_teardrop_geometry",
    "_rounded_rect_edge",
    "_ray_segment_t",
    "_wander_cap_edge",
    "_polygon_area",
    # boolean
    "_dedup_points",
    "_build_extra_paths",
    "_union_paths",
]
