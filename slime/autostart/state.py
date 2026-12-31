"""自启动勾选状态持久化（单文件，与脚本配置解耦）。

为什么单独一个文件（而不是塞进 ``script_configs/<id>.json`` 的 ``_meta``）：
``ScriptManager.load_script`` 每次加载会用固定的 meta 字典**整体覆盖** ``_meta``，
把自启动开关放进去会在每次重载时丢失；而自启动是「宿主级注册表」，与脚本
自己的业务配置生命周期不同。因此学 ``_allocator.json``，单独放在
``script_configs/_autostart.json``::

    {"version": 1, "enabled": {"lan_printer_fabric": true}}

写入采用临时文件 + 原子替换；文件损坏先备份 ``.bak`` 再重建，不阻断启动。
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Dict

logger = logging.getLogger(__name__)

STATE_VERSION = 1


class AutostartStateStore:
    """每个脚本一条「下次启动是否自动运行」的布尔开关。"""

    def __init__(self, path: Path) -> None:
        self.path: Path = Path(path)
        self._enabled: Dict[str, bool] = {}
        self.load()

    # ------------------------------------------------------------------
    # 读写
    # ------------------------------------------------------------------
    def load(self) -> None:
        """读取状态文件；缺失/损坏都安全回退为空表。"""
        if not self.path.exists():
            self._enabled = {}
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("根节点必须是 JSON 对象")
            raw = data.get("enabled", {})
            if not isinstance(raw, dict):
                raise ValueError("enabled 必须是 JSON 对象")
            self._enabled = {
                str(sid): flag for sid, flag in raw.items() if isinstance(sid, str) and sid and isinstance(flag, bool)
            }
        except Exception as exc:  # noqa: BLE001 - 损坏文件必须自愈，不能阻断启动
            bak = self.path.with_suffix(".json.bak")
            logger.error("自启动状态文件损坏（%s），备份到 %s 后重建", exc, bak.name)
            try:
                self.path.replace(bak)
            except OSError:
                pass
            self._enabled = {}

    def is_enabled(self, script_id: str, default: bool = False) -> bool:
        """读取某脚本的开关；没有任何记录时返回脚本声明的出厂默认值。"""
        return self._enabled.get(script_id, bool(default))

    def set_enabled(self, script_id: str, enabled: bool) -> None:
        """写入内存状态（调用 :meth:`save` 才落盘）。"""
        self._enabled[str(script_id)] = bool(enabled)

    def forget(self, script_id: str) -> None:
        """删除脚本时移除其自启勾选记录（调用 :meth:`save` 才落盘）。"""
        self._enabled.pop(str(script_id), None)

    def snapshot(self) -> Dict[str, bool]:
        """返回当前全部记录的副本（测试/诊断用）。"""
        return dict(self._enabled)

    # ------------------------------------------------------------------
    # 持久化
    # ------------------------------------------------------------------
    def save(self) -> None:
        """原子落盘；失败只记日志，不把异常抛回菜单点击链路。"""
        payload = {"version": STATE_VERSION, "enabled": dict(self._enabled)}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self.path)
        except OSError as exc:
            logger.error("自启动状态落盘失败：%s", exc)
