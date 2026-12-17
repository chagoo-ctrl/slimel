"""像素风天蓝色发光水球悬浮球 —— 模块化包。

公开接口：
    SlimeConfig          全部可调参数（尺寸/物理/颜色/阈值）
    SettingSpec          单项设置元数据（编号/范围/分类/条件显示）
    SETTINGS             全部设置元数据表
    get_editable_settings(cfg)   可自定义+可见的设置列表（设置菜单用）
    get_setting_by_id(sid)       按编号查找
    get_settings_by_category(c)  按分类查找
主窗口 SlimeBall 位于包外的 slime_ball.py（同目录）。
"""
from .config import (SlimeConfig, SettingSpec, SETTINGS,
                     get_editable_settings, get_setting_by_id,
                     get_settings_by_category)

__version__ = "0.1.34"

__all__ = ["SlimeConfig", "SettingSpec", "SETTINGS",
           "get_editable_settings", "get_setting_by_id",
           "get_settings_by_category", "__version__"]
