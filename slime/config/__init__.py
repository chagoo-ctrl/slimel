"""集中管理所有可调参数 + 设置元数据注册表。

设计
----
- SlimeConfig 是 dataclass，持有运行时实际值，模块通过 ctx.cfg.xxx 快速访问。
- SETTINGS 是 SettingSpec 元组，为每个参数提供编号、分类、是否可自定义、
  取值范围、条件显示等元信息，供未来设置菜单直接遍历生成 UI。
- 编号规则：分类前缀 + 序号
    1xxx 窗口/渲染    2xxx 物理弹簧    3xxx 膜交互
    4xxx 状态阈值     5xxx 眼睛        6xxx 粒子/涟漪
    7xxx 辉光/玻璃    8xxx 透镜/倒影/抓屏  9xxx 菜单
    10xxx 颜色        11xxx 形状/几何  12xxx 内部固定
- editable=False 的参数为「固定参数」，不在设置菜单中暴露（改了容易崩）。
- visible_if(cfg) -> bool 可控制某参数仅在特定条件下显示（如 capture_mode!='off'
  时才显示抓帧间隔）。

阶段五（0.1.27）去巨型化：原单文件 config.py 拆为同包子模块——
color（QColor 互转）/ spec（SettingSpec）/ config（SlimeConfig）/
settings_table（CAT_* 与 SETTINGS 规格表）/ query（三个 get_* 查询）。
对外公开面 ``from slime.config import SlimeConfig, ...`` 保持不变。
"""

from .color import qcolor_from_tuple, qcolor_to_tuple
from .config import SlimeConfig
from .query import (
    get_editable_settings,
    get_setting_by_id,
    get_settings_by_category,
)
from .settings_table import (
    CAT_BEHAVIOR,
    CAT_COLOR,
    CAT_EYE,
    CAT_FORM,
    CAT_GLASS,
    CAT_INTERNAL,
    CAT_LENS,
    CAT_MEMBRANE,
    CAT_MENU,
    CAT_PARTICLE,
    CAT_PHYSICS,
    CAT_RENDER,
    CAT_SCRIPT,
    CAT_SHAPE,
    CAT_STATE,
    SETTINGS,
)
from .spec import SettingSpec

__all__ = [
    "SlimeConfig",
    "SettingSpec",
    "SETTINGS",
    "get_editable_settings",
    "get_setting_by_id",
    "get_settings_by_category",
    "qcolor_to_tuple",
    "qcolor_from_tuple",
    "CAT_RENDER",
    "CAT_PHYSICS",
    "CAT_MEMBRANE",
    "CAT_STATE",
    "CAT_EYE",
    "CAT_PARTICLE",
    "CAT_GLASS",
    "CAT_LENS",
    "CAT_MENU",
    "CAT_COLOR",
    "CAT_SHAPE",
    "CAT_INTERNAL",
    "CAT_BEHAVIOR",
    "CAT_SCRIPT",
    "CAT_FORM",
]
