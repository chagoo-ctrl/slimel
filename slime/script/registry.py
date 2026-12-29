"""脚本设置注册表：独立于核心 ``config.SETTINGS`` 的 ``SCRIPT_SETTINGS`` 列表。
设计
----
- 核心设置（1xxx~13xxx）在 ``config.py`` 的 ``SETTINGS`` 中静态声明；
  脚本设置（20000~40000）在脚本加载时动态注册到本模块的 ``SCRIPT_SETTINGS``，
  两者完全隔离，互不污染。
- 每个脚本在加载时，把 ``pyproject.toml`` 中 ``[tool.slimel.script.settings]``
  声明的配置项构造为 :class:`~slime.config.SettingSpec`，按分配到的 ``base_id``
  顺序编号（``setting_id = base_id + item_index``），注册到此处。
- 脚本卸载时调用 :func:`clear_script_settings` 整段移除。
- Spec 的 ``key`` 字段使用 ``"script_id.local_key"`` 命名空间格式，保证跨脚本全局唯一；
  配置值本身（见 ``config_store.py``）仍按 local_key 存储，编号变化不影响配置值。
注意：:class:`SettingSpec` 没有 default 字段，出厂默认值由本模块额外维护
（``_DEFAULTS``），供 :class:`~slime.script.config_store.ScriptConfigStore`
首次初始化配置文件时使用。

声明校验（:func:`validate_settings_decl`）在注册前执行，非法项跳过且不占编号：
- 配置项必须是 TOML 表；
- local_key 必须是非空字符串且不含 ``.``（点是命名空间分隔符）；
- vtype 必须属于 :data:`VALID_VTYPES`，缺省按 ``float``。
manager 用同一函数计算合法项数量，据此决定编号槽位需求。
"""

import logging

from ..config import SettingSpec

logger = logging.getLogger(__name__)
# 脚本设置统一分类名（设置菜单按分类聚合时使用）
CAT_SCRIPT = "脚本"
# 合法的配置值类型（与核心 config.SettingSpec.vtype 对齐）
VALID_VTYPES = ("float", "int", "bool", "str", "color", "tuple")
# 所有脚本的 SettingSpec 汇总（独立于核心 config.SETTINGS）
SCRIPT_SETTINGS: list = []
# script_id -> [SettingSpec, ...]，便于按脚本查询/整段清除
_BY_SCRIPT: dict = {}
# script_id -> {local_key: default_value}，出厂默认值
_DEFAULTS: dict = {}


def validate_settings_decl(script_id, settings_decl, log_warnings=True):
    """校验 settings 原始声明，返回**合法项**的保序列表 ``[(local_key, decl), ...]``。

    非法项只告警、跳过（不占编号、不进默认值表），避免单个坏配置项拖垮
    整个脚本加载。``log_warnings=False`` 时只校验不打日志（供 manager
    预扫描计算槽位，避免与随后的注册重复告警）。
    """
    if not isinstance(settings_decl, dict):
        if log_warnings:
            logger.warning("[script:%s] settings 段不是表，按无配置项处理", script_id)
        return []
    valid_items = []
    for local_key, decl in settings_decl.items():
        # local_key 校验：非空字符串、不含点号（点是 script_id.local_key 分隔符）
        if not isinstance(local_key, str) or not local_key or "." in local_key:
            if log_warnings:
                logger.warning(
                    "[script:%s] 配置项键名 %r 非法（需为非空且不含 '.' 的字符串），跳过", script_id, local_key
                )
            continue
        if not isinstance(decl, dict):
            if log_warnings:
                logger.warning("[script:%s] 配置项 %r 声明不是表，跳过", script_id, local_key)
            continue
        vtype = decl.get("vtype", "float")
        if vtype not in VALID_VTYPES:
            if log_warnings:
                logger.warning(
                    "[script:%s] 配置项 %r 的 vtype=%r 非法（合法值 %s），跳过",
                    script_id,
                    local_key,
                    vtype,
                    VALID_VTYPES,
                )
            continue
        valid_items.append((local_key, decl))
    return valid_items


def register_script_settings(script_id, base_id, settings_decl):
    """解析 settings 声明，构造 SettingSpec 并注册。
    参数
    ----
    script_id : str
        脚本唯一标识。
    base_id : int
        该脚本编号段起始值（由 SettingIDAllocator 分配）。
    settings_decl : dict
        ``[tool.slimel.script.settings]`` 解析后的 dict，形如::
            {"follow_speed": {"label": "跟随速度", "vtype": "float",
                              "vmin": 0.1, "vmax": 5.0, "default": 1.0}}
        dict 的迭代顺序即配置项序号（Python 3.7+ dict 保序，TOML 表保序）。
    返回
    ----
    list[SettingSpec]
        该脚本注册的 Spec 列表（仅含合法项，按声明顺序编号）。
    """
    specs = []
    defaults = {}
    # 非法项在此被剔除，只有合法项占编号
    for item_index, (local_key, decl) in enumerate(validate_settings_decl(script_id, settings_decl)):
        setting_id = base_id + item_index
        spec = SettingSpec(
            id=setting_id,
            key=f"{script_id}.{local_key}",
            label=str(decl.get("label", local_key)),
            category=CAT_SCRIPT,
            editable=bool(decl.get("editable", True)),
            vtype=decl.get("vtype", "float"),
            vmin=decl.get("vmin"),
            vmax=decl.get("vmax"),
            step=decl.get("step"),
            visible_if=None,
            desc=str(decl.get("desc", "")),
        )
        specs.append(spec)
        # 仅当声明显式给出 default 时才记录（None 也是合法默认值，用 in 判断）
        if "default" in decl:
            defaults[local_key] = decl["default"]
    # 重复加载场景：先清掉旧注册再追加
    clear_script_settings(script_id)
    SCRIPT_SETTINGS.extend(specs)
    _BY_SCRIPT[script_id] = specs
    _DEFAULTS[script_id] = defaults
    logger.debug(
        "[script:%s] 注册 %d 个设置项，编号 %d~%d", script_id, len(specs), base_id, base_id + max(0, len(specs) - 1)
    )
    return specs


def clear_script_settings(script_id):
    """卸载脚本时从 SCRIPT_SETTINGS 中移除其全部 Spec 及默认值。"""
    old = _BY_SCRIPT.pop(script_id, None)
    _DEFAULTS.pop(script_id, None)
    if old:
        old_ids = {s.id for s in old}
        # 原地修改全局列表，保持外部引用有效
        SCRIPT_SETTINGS[:] = [s for s in SCRIPT_SETTINGS if s.id not in old_ids]


def get_script_setting_by_id(setting_id):
    """按编号查找脚本 SettingSpec，找不到返回 None。"""
    for spec in SCRIPT_SETTINGS:
        if spec.id == setting_id:
            return spec
    return None


def get_script_settings_by_script(script_id):
    """返回某脚本的全部 Spec 列表（副本）。"""
    return list(_BY_SCRIPT.get(script_id, ()))


def get_declared_defaults(script_id):
    """返回某脚本的出厂默认值 dict（副本）。"""
    return dict(_DEFAULTS.get(script_id, {}))


def clear_all():
    """清空全部脚本设置（主要用于测试 / reload_all）。"""
    SCRIPT_SETTINGS.clear()
    _BY_SCRIPT.clear()
    _DEFAULTS.clear()
