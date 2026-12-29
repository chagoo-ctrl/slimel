"""备份/恢复 core 与脚本目录。"""

from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .state import atomic_write_json, read_json


class BackupError(RuntimeError):
    pass


class BackupManager:
    def __init__(self, root: str | Path, keep_core: int = 5, keep_scripts: int = 10):
        self.root = Path(root)
        self.backup_root = self.root / "backup"
        self.index_path = self.backup_root / "index.json"
        self.keep_core = keep_core
        self.keep_scripts = keep_scripts

    def _stamp(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    def _index(self) -> dict[str, Any]:
        return read_json(self.index_path, {"schema": 1, "items": []}) or {"schema": 1, "items": []}

    def _save_index(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.index_path, data)

    def backup_core(self, version: str) -> Path:
        src = self.root / "slime"
        ball = self.root / "slime_ball.py"
        ver = self.root / "slime-version.json"
        if not src.exists() or not ball.exists():
            raise BackupError("core 目录不完整，拒绝备份")
        dest = self.backup_root / f"core-{version}-{self._stamp()}"
        n = 2
        while dest.exists():
            dest = self.backup_root / f"core-{version}-{self._stamp()}-{n}"
            n += 1
        dest.mkdir(parents=True, exist_ok=False)
        shutil.copytree(src, dest / "slime", symlinks=False)
        shutil.copy2(ball, dest / "slime_ball.py")
        if ver.exists():
            shutil.copy2(ver, dest / "slime-version.json")
        idx = self._index()
        idx["items"].append(
            {
                "component": "core",
                "version": version,
                "path": str(dest),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._save_index(idx)
        self._prune("core", self.keep_core)
        return dest

    def backup_script(self, script_id: str, version: str) -> Path:
        src = self.root / "slime" / "script" / "scripts" / script_id
        if not src.exists():
            raise BackupError(f"脚本目录不存在：{script_id}")
        dest = self.backup_root / f"scripts-{script_id}-{version}-{self._stamp()}"
        n = 2
        while dest.exists():
            dest = self.backup_root / f"scripts-{script_id}-{version}-{self._stamp()}-{n}"
            n += 1
        dest.mkdir(parents=True, exist_ok=False)
        shutil.copytree(src, dest / script_id, symlinks=False)
        idx = self._index()
        idx["items"].append(
            {
                "component": script_id,
                "version": version,
                "path": str(dest),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self._save_index(idx)
        self._prune("script", self.keep_scripts)
        return dest

    def _prune(self, kind: str, keep: int) -> None:
        items = [x for x in self._index().get("items", []) if self._kind(x) == kind]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        for item in items[keep:]:
            path = Path(item.get("path", ""))
            try:
                if path.is_dir():
                    shutil.rmtree(path)
            except OSError:
                pass

    @staticmethod
    def _kind(item: dict[str, Any]) -> str:
        return "core" if item.get("component") == "core" else "script"

    def restore_core(self, backup_dir: str | Path) -> None:
        backup_dir = Path(backup_dir)
        src = backup_dir / "slime"
        if not src.exists():
            raise BackupError("备份缺少 slime/")
        cur = self.root / "slime"
        if cur.exists():
            shutil.rmtree(cur)
        shutil.copytree(src, cur, symlinks=False)
        for name in ("slime_ball.py", "slime-version.json"):
            b = backup_dir / name
            if b.exists():
                shutil.copy2(b, self.root / name)

    def restore_script(self, script_id: str, backup_dir: str | Path) -> None:
        backup_dir = Path(backup_dir)
        src = backup_dir / script_id
        if not src.exists():
            raise BackupError("备份缺少脚本目录")
        dest = self.root / "slime" / "script" / "scripts" / script_id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, symlinks=False)

    def latest(self, component: str) -> Path | None:
        items = [x for x in self._index().get("items", []) if x.get("component") == component]
        items.sort(key=lambda x: x.get("created_at", ""), reverse=True)
        if not items:
            return None
        p = Path(items[0]["path"])
        return p if p.exists() else None
