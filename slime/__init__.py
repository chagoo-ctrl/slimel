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

from __future__ import annotations

import json
import logging
from pathlib import Path

from .config import (
    SETTINGS,
    SettingSpec,
    SlimeConfig,
    get_editable_settings,
    get_setting_by_id,
    get_settings_by_category,
)

logger = logging.getLogger(__name__)

_VERSION_FALLBACK = "0.0.0"


def _read_version(path: Path | str | None = None) -> str:
    """从项目根 ``slime-version.json`` 读取版本号（AUD1-3 单一事实源）。

    文件缺失 / JSON 损坏 / 缺少 version 字段时回退 ``0.0.0`` 并记 warning，
    绝不抛出异常影响 import。
    """
    version_path = Path(path) if path is not None else Path(__file__).resolve().parent.parent / "slime-version.json"
    try:
        data = json.loads(version_path.read_text(encoding="utf-8-sig"))
        version = str(data.get("version") or "")
        if version:
            return version
        logger.warning("slime-version.json 缺少 version 字段，回退 %s", _VERSION_FALLBACK)
    except (OSError, ValueError, TypeError, AttributeError):
        logger.warning("读取 slime-version.json 失败，回退 %s", _VERSION_FALLBACK, exc_info=True)
    return _VERSION_FALLBACK


__version__ = _read_version()

__all__ = [
    "SlimeConfig",
    "SettingSpec",
    "SETTINGS",
    "get_editable_settings",
    "get_setting_by_id",
    "get_settings_by_category",
    "__version__",
]
