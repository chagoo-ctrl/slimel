"""核心配置的用户覆盖落盘（0.1.34 起）。

设计
----
- 出厂默认值仍然只在 :class:`SlimeConfig` / :data:`SETTINGS` 里维护，本模块不复制
  任何默认值。
- 用户经菜单显式改过的标量项写入安装根目录的 ``user_prefs.json``；启动时按
  「白名单 + 类型 + 范围」回填，重启后保持。
- 白名单 = ``SETTINGS`` 中 ``editable=True`` 且类型为 bool/int/float 的项，外加显式
  列举取值的字符串项（``capture_mode`` / ``capture_fallback_on_unsupported``）。
  未列入白名单的键一律忽略——避免 ``radius_screen=0`` 这类能把球画崩的值落盘。
- 文件损坏、超长、类型不符、越界一律忽略该键：不抛异常、不阻断启动。
- 写盘用同目录临时文件 + ``os.replace`` 原子替换，避免半截 JSON。

位置
----
``<安装根>/user_prefs.json``，即 ``slime_ball.py`` 同级。更新器只替换 ``slime/``
与 ``slime_ball.py``，因此升级 core 不会清掉用户偏好；卸载时想彻底清理可手动删除。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from .settings_table import SETTINGS
from .spec import SettingSpec

PREFS_FILENAME = "user_prefs.json"
MAX_PREFS_BYTES = 64 * 1024

# 字符串项必须显式列举合法取值，避免把非法模式写进运行时。
_ALLOWED_STR = {
    "capture_mode": frozenset(("affinity", "opacity", "off")),
    "capture_fallback_on_unsupported": frozenset(("off", "opacity")),
}

_INVALID = object()


def prefs_path(install_root) -> Path:
    """用户偏好文件路径：安装根目录下的 ``user_prefs.json``。"""
    return Path(install_root) / PREFS_FILENAME


def _spec_for(key: str) -> "SettingSpec | None":
    for spec in SETTINGS:
        if spec.key == key:
            return spec
    return None


def _persistable(spec: "SettingSpec | None") -> bool:
    if spec is None or not spec.editable:
        return False
    if spec.vtype in ("bool", "int", "float"):
        return True
    return spec.vtype == "str" and spec.key in _ALLOWED_STR


def _coerce(spec: "SettingSpec", value: Any):
    """按 SETTINGS 的类型与范围校验；返回 _INVALID 表示丢弃该键。"""
    vtype = spec.vtype
    if vtype == "bool":
        return value if isinstance(value, bool) else _INVALID
    if vtype == "int":
        if isinstance(value, bool) or not isinstance(value, int):
            return _INVALID
        out = float(value)
    elif vtype == "float":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return _INVALID
        out = float(value)
    else:  # str：只认白名单里的固定取值
        if not isinstance(value, str) or value not in _ALLOWED_STR.get(spec.key, ()):
            return _INVALID
        return value
    if spec.vmin is not None:
        out = max(float(spec.vmin), out)
    if spec.vmax is not None:
        out = min(float(spec.vmax), out)
    return int(out) if vtype == "int" else float(out)


def load_prefs(path) -> Dict[str, Any]:
    """读取并清洗用户偏好；缺失/损坏/超长/非法项一律按空处理。"""
    try:
        p = Path(path)
        if p.stat().st_size > MAX_PREFS_BYTES:
            return {}
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    clean: Dict[str, Any] = {}
    for key, value in data.items():
        spec = _spec_for(key)
        if spec is None or not _persistable(spec):
            continue
        coerced = _coerce(spec, value)
        if coerced is _INVALID:
            continue
        clean[key] = coerced
    return clean


def apply_prefs(cfg, data: Dict[str, Any]) -> List[str]:
    """把偏好回填到 cfg；返回实际写入的键，供启动日志核对。"""
    applied: List[str] = []
    if not isinstance(data, dict):
        return applied
    for key, value in data.items():
        spec = _spec_for(key)
        if spec is None or not _persistable(spec) or not hasattr(cfg, key):
            continue
        coerced = _coerce(spec, value)
        if coerced is _INVALID:
            continue
        try:
            setattr(cfg, key, coerced)
        except Exception:  # noqa: BLE001 - 只读/描述符异常的项跳过即可
            continue
        applied.append(key)
    return applied


def toggle_bool_pref(path, key: str, current: bool) -> bool:
    """翻转布尔偏好并落盘；``path is None``（嵌入/测试模式）只翻转不写盘。"""
    value = not bool(current)
    if path is not None:
        save_pref(path, key, value)
    return value


def save_pref(path, key: str, value: Any) -> bool:
    """写入单个键（读-改-写）；键不在白名单或值非法时返回 False。"""
    spec = _spec_for(key)
    if spec is None or not _persistable(spec):
        return False
    coerced = _coerce(spec, value)
    if coerced is _INVALID:
        return False
    data = load_prefs(path)
    data[key] = coerced
    return _write(path, data)


def _write(path, data: Dict[str, Any]) -> bool:
    p = Path(path)
    tmp = None
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(
            json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        os.replace(str(tmp), str(p))
        return True
    except OSError:
        if tmp is not None:
            try:
                tmp.unlink()
            except OSError:
                pass
        return False
