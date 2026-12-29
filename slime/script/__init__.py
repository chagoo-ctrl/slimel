"""slimel 脚本系统（模块化脚本总成）。
通过本包可以把外部 Python 脚本以「目录包 + pyproject.toml」的形式注册到
悬浮球程序中，由 :class:`ScriptManager` 统一加载、调用与管理：
- ``tool`` 型：右键菜单点击触发一次 ``run(ctx)``；
- ``brain`` 型：启用后每帧调用 ``update(ctx, dt)``，与内置 demo/wander
  控制器同构，通过写意图字段（expression 等）影响悬浮球。

子模块
------
- :mod:`manager`       脚本总调度（加载/卸载/调用/熔断/菜单数据）
- :mod:`config_store`  每脚本一个 JSON 的配置读写与持久化
- :mod:`id_allocator`  20000~40000 设置编号段的分配、扩容与回收
- :mod:`registry`      独立于核心 SETTINGS 的 SCRIPT_SETTINGS 注册表
- :mod:`autostart_decl` 自启动声明解析（随主程序启动，见 SCRIPT_GUIDE §12）

脚本放在 ``slime/script/scripts/`` 下，运行期配置与编号状态放在
``slime/script/script_configs/`` 下。脚本编写规范见 SCRIPT_GUIDE.md。
"""

from .config_store import META_KEY, ScriptConfigStore
from .id_allocator import Allocation, IDAllocationError, SettingIDAllocator
from .installer import PipInstaller, pip_requirement
from .manager import (
    BRAIN_FAIL_THRESHOLD,
    DANGER_PERMISSIONS,
    TYPE_BRAIN,
    TYPE_TOOL,
    ScriptInstance,
    ScriptLoadError,
    ScriptManager,
)
from .message_hub import MessageHub
from .registry import (
    CAT_SCRIPT,
    SCRIPT_SETTINGS,
    VALID_VTYPES,
    clear_script_settings,
    get_declared_defaults,
    get_script_setting_by_id,
    get_script_settings_by_script,
    register_script_settings,
    validate_settings_decl,
)
from .registry import clear_all as clear_script_registry

__all__ = [
    # 总调度
    "ScriptManager",
    "ScriptInstance",
    "ScriptLoadError",
    "TYPE_TOOL",
    "TYPE_BRAIN",
    "BRAIN_FAIL_THRESHOLD",
    "DANGER_PERMISSIONS",
    # 配置存储
    "ScriptConfigStore",
    "META_KEY",
    # 编号分配
    "SettingIDAllocator",
    "IDAllocationError",
    "Allocation",
    # 本地消息总线
    "MessageHub",
    # 缺依赖自动安装
    "PipInstaller",
    "pip_requirement",
    # 注册表
    "SCRIPT_SETTINGS",
    "CAT_SCRIPT",
    "VALID_VTYPES",
    "register_script_settings",
    "clear_script_settings",
    "validate_settings_decl",
    "get_script_setting_by_id",
    "get_script_settings_by_script",
    "get_declared_defaults",
    "clear_script_registry",
]
