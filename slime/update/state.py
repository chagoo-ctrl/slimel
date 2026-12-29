"""更新状态、结果与原子 JSON 读写。"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def make_run_id() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]


def atomic_write_json(path: str | Path, data: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        try:
            if os.path.exists(tmp):
                os.unlink(tmp)
        except OSError:
            pass


def read_json(path: str | Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def core_version(root: str | Path, fallback: str = "0.0.0") -> str:
    """读取安装根目录 ``slime-version.json`` 的版本号；缺失 / 损坏时回退。

    DEP-1：作为 core 版本号的单一运行时事实源（UA 头、日志等据此动态取值，
    不再在源码里硬编码版本号）。
    """
    data = read_json(Path(root) / "slime-version.json", {}) or {}
    return str(data.get("version") or fallback)


class UpdateStateStore:
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.state_path = self.root / "update-state.json"
        self.result_path = self.root / "update-result.json"
        self.journal_path = self.root / "update-state.journal"

    def load(self) -> dict[str, Any]:
        return read_json(self.state_path, {}) or {}

    def begin(self, run_id: str, target_version: str, components: list[str]) -> dict[str, Any]:
        data = {
            "schema": 1,
            "state": "installing",
            "run_id": run_id,
            "started_at": now_iso(),
            "updated_at": now_iso(),
            "target_version": target_version,
            "components": components,
            "step": "starting",
            "error": None,
        }
        atomic_write_json(self.state_path, data)
        return data

    def step(self, state: str, step: str, error: str | None = None) -> dict[str, Any]:
        data = self.load()
        data.update({"state": state, "step": step, "updated_at": now_iso(), "error": error})
        atomic_write_json(self.state_path, data)
        return data

    def journal(self, step: str, **fields: Any) -> None:
        data = {"step": step, "at": now_iso(), **fields}
        atomic_write_json(self.journal_path, data)

    def clear_journal(self) -> None:
        try:
            self.journal_path.unlink()
        except FileNotFoundError:
            pass

    def write_result(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.result_path, data)

    def read_result(self) -> dict[str, Any]:
        return read_json(self.result_path, {}) or {}


def get_logger(root: str | Path) -> logging.Logger:
    logger = logging.getLogger("slimel.update")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    path = Path(root) / "update.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logger.addHandler(handler)
    logger.propagate = False
    return logger
