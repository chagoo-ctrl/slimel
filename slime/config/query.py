"""SETTINGS 查询接口（config 子包，阶段五自原 config.py 拆出）。

get_editable_settings / get_setting_by_id / get_settings_by_category；
签名中的 SlimeConfig / SettingSpec 为前向字符串注解，运行时只需 SETTINGS。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, List, Optional

from .settings_table import SETTINGS

if TYPE_CHECKING:
    from .config import SlimeConfig
    from .spec import SettingSpec


# ---------- 设置菜单查询接口 ----------
def get_editable_settings(cfg: "SlimeConfig") -> List["SettingSpec"]:
    """返回所有 editable=True 且 visible_if 通过的 SettingSpec 列表，供设置菜单遍历。"""
    result = []
    for spec in SETTINGS:
        if not spec.editable:
            continue
        if spec.visible_if is not None and not spec.visible_if(cfg):
            continue
        result.append(spec)
    return result


def get_setting_by_id(sid: int) -> Optional["SettingSpec"]:
    """按编号查找 SettingSpec。"""
    for spec in SETTINGS:
        if spec.id == sid:
            return spec
    return None


def get_settings_by_category(cat: str) -> List["SettingSpec"]:
    """按分类返回 SettingSpec 列表。"""
    return [s for s in SETTINGS if s.category == cat]
