"""behavior.controllers：自主控制器（Layer2）。

    demo.py    脚本化演示控制器 Demo（含演示序列 SEQUENCE）
    wander.py  空闲漫游控制器 WanderController

二者互斥（由 BehaviorHost 统一仲裁）；只写意图/状态字段，不直接渲染。
"""

from __future__ import annotations

from .demo import SEQUENCE, Demo
from .wander import WanderController

__all__ = ["Demo", "SEQUENCE", "WanderController"]
