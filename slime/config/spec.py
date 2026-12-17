"""设置项元数据规格 SettingSpec（config 子包，阶段五自原 config.py 拆出）。

SlimeConfig 仅作为 visible_if 回调的前向类型注解；本模块顶部启用
``from __future__ import annotations``，注解延迟为字符串、运行时不求值，
故 spec 不导入 config.config，子包内无环。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional


# ---------- 设置元数据 ----------
@dataclass(frozen=True)
class SettingSpec:
    id: int                       # 唯一编号
    key: str                      # SlimeConfig 字段名
    label: str                    # 设置菜单显示名
    category: str                 # 分类
    editable: bool = True         # False=固定参数，不在菜单暴露
    vtype: str = "float"          # float / int / color / str / bool
    vmin: Optional[float] = None
    vmax: Optional[float] = None
    step: Optional[float] = None
    visible_if: Optional[Callable[["SlimeConfig"], bool]] = None
    desc: str = ""
