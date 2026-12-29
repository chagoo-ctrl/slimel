"""更新引擎：检查、下载、校验、备份、替换、回滚。

本模块不 import Qt；helper/CLI 和测试共用。core 运行时的进程控制通过 UpdateHost。
"""

from __future__ import annotations

import os
import shutil
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from .backup import BackupManager
from .downloader import download_file, with_token
from .hosts import UpdateHost
from .manifest import Component, Manifest, ManifestError, parse_manifest
from .state import UpdateStateStore, get_logger, make_run_id, now_iso, read_json
from .verifier import prepare_zip, safe_extract_zip
from .version import is_newer, parse_version, satisfies

try:  # Python 3.11+
    import tomllib
except ImportError:  # pragma: no cover
    import tomli as tomllib  # type: ignore


class UpdateError(RuntimeError):
    def __init__(self, code: str, message: str = ""):
        self.code = code
        super().__init__(message or code)


@dataclass
class Plan:
    run_id: str
    manifest: Manifest
    local_core: str
    local_scripts: dict[str, str] = field(default_factory=dict)
    core: Component | None = None
    scripts: tuple[Component, ...] = ()
    blocked: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    checked_at: str = field(default_factory=now_iso)

    @property
    def available(self) -> bool:
        return bool(self.core or self.scripts) and not self.blocked

    def to_result(self) -> dict[str, Any]:
        state = "blocked" if self.blocked else ("available" if self.available else "up_to_date")
        return {
            "schema": 1,
            "checked_at": self.checked_at,
            "state": state,
            "core": (
                {"local": self.local_core, "remote": self.core.version}
                if self.core
                else {"local": self.local_core, "remote": self.local_core}
            ),
            "scripts": [
                {"id": c.id, "local": self.local_scripts.get(c.id, ""), "remote": c.version} for c in self.scripts
            ],
            "blocked": list(self.blocked),
            "skipped": list(self.skipped),
        }


class UpdateEngine:
    def __init__(
        self,
        root: str | Path,
        manifest_url: str,
        *,
        token: str | None = None,
        password: str | None = None,
        host: UpdateHost | None = None,
        current_version: str = "",
        logger=None,
    ):
        self.root = Path(root)
        self.manifest_url = manifest_url
        self.token = token or os.environ.get("SLIME_DL", "")
        self.password = password or os.environ.get("SLIME_PASS", "")
        self.host = host
        self.current_version = current_version
        self.logger = logger or get_logger(self.root)
        self.state = UpdateStateStore(self.root)
        self.backups = BackupManager(self.root)
        self.updates_dir = self.root / "updates"
        self.updates_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ check
    def _local_core_version(self) -> str:
        data = read_json(self.root / "slime-version.json", {}) or {}
        return str(data.get("version") or self.current_version or "0.0.0")

    def _user_agent(self) -> str:
        """UA 随安装根目录 slime-version.json 动态取值（DEP-1，不再硬编码）。"""
        return f"Slimel-Updater/{self._local_core_version()}"

    def _local_script_version(self, script_id: str) -> str:
        path = self.root / "slime" / "script" / "scripts" / script_id / "pyproject.toml"
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8"))
            return str(
                data.get("project", {}).get("version") or data.get("tool", {}).get("slimel", {}).get("version") or ""
            )
        except (OSError, ValueError):
            return ""

    def _fetch_manifest(self, run_id: str) -> Manifest:
        url = with_token(self.manifest_url, self.token)
        req = urllib.request.Request(url, headers={"User-Agent": self._user_agent()})
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:  # noqa: S310
                raw = resp.read(1024 * 1024 + 1)
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, TimeoutError) as exc:
            raise UpdateError("NETWORK", f"清单下载失败：{exc}") from exc
        if len(raw) > 1024 * 1024:
            raise UpdateError("MANIFEST_INVALID", "清单超过 1MB")
        try:
            manifest = parse_manifest(raw)
        except ManifestError as exc:
            raise UpdateError("MANIFEST_INVALID", str(exc)) from exc
        run_dir = self.updates_dir / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "manifest.json").write_bytes(raw)
        return manifest

    def check(self) -> Plan:
        run_id = make_run_id()
        try:
            manifest = self._fetch_manifest(run_id)
            local_core = self._local_core_version()
            blocked: list[str] = []
            if manifest.min_supported:
                try:
                    if parse_version(local_core) < parse_version(manifest.min_supported):
                        blocked.append("MIN_SUPPORTED")
                except ValueError:
                    blocked.append("LOCAL_VERSION_INVALID")
            if manifest.is_revoked("core", local_core):
                blocked.append("CURRENT_VERSION_REVOKED")
            core = None
            try:
                if is_newer(manifest.core.version, local_core) and not manifest.is_revoked(
                    "core", manifest.core.version
                ):
                    core = manifest.core
            except ValueError:
                blocked.append("VERSION_INVALID")
            scripts = []
            skipped: list[str] = []
            local_scripts: dict[str, str] = {}
            for comp in manifest.scripts:
                local = self._local_script_version(comp.id)
                local_scripts[comp.id] = local
                if not local:
                    continue  # 更新不负责新装
                if manifest.is_revoked(comp.id, comp.version):
                    continue
                if comp.requires_slimel and not satisfies(local_core, comp.requires_slimel):
                    skipped.append(f"{comp.id}:REQUIRES_SLIMEL")
                    continue
                try:
                    if is_newer(comp.version, local):
                        scripts.append(comp)
                except ValueError:
                    continue
            plan = Plan(
                run_id=run_id,
                manifest=manifest,
                local_core=local_core,
                local_scripts=local_scripts,
                core=core,
                scripts=tuple(scripts),
                blocked=blocked,
                skipped=skipped,
            )
            self.state.write_result(plan.to_result())
            self.logger.info(
                "check state=%s core=%s scripts=%s blocked=%s",
                plan.to_result()["state"],
                core.version if core else "-",
                ",".join(c.id for c in scripts) or "-",
                blocked,
            )
            return plan
        except UpdateError as exc:
            self.state.write_result(
                {
                    "schema": 1,
                    "checked_at": now_iso(),
                    "state": "failed",
                    "error": exc.code,
                    "message": str(exc),
                    "blocked": [],
                }
            )
            self.logger.error("check failed code=%s message=%s", exc.code, exc)
            raise

    # ------------------------------------------------------------------ install
    @contextmanager
    def _lock(self) -> Iterator[None]:
        lock = self.updates_dir / ".lock"
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            try:
                age = time.time() - lock.stat().st_mtime
            except OSError:
                age = 0
            if age > 3600:
                lock.unlink(missing_ok=True)
            else:
                raise UpdateError("BUSY", "另一个更新正在进行")
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        try:
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            yield
        finally:
            try:
                lock.unlink()
            except FileNotFoundError:
                pass

    def install(self, plan: Plan) -> dict[str, Any]:
        if plan.blocked:
            raise UpdateError(plan.blocked[0], "更新被阻塞：" + ",".join(plan.blocked))
        if not plan.available:
            raise UpdateError("NO_UPDATE", "没有可用更新")
        with self._lock():
            run_dir = self.updates_dir / plan.run_id
            run_dir.mkdir(parents=True, exist_ok=True)
            components = ([plan.core] if plan.core else []) + list(plan.scripts)
            need = sum(c.size for c in components if c) * 3 + 50 * 1024 * 1024  # type: ignore[misc]  # 动态迭代/生成器
            if shutil.disk_usage(self.root).free < need:
                raise UpdateError("DISK_FULL", "磁盘空间不足")
            self.state.begin(plan.run_id, (plan.core or plan.scripts[0]).version, [c.id for c in components if c])
            downloaded: dict[str, tuple[Path, Path]] = {}
            try:
                self.state.step("downloading", "download")
                for comp in components:
                    assert comp is not None
                    limit = 200 * 1024 * 1024 if comp.id == "core" else 50 * 1024 * 1024
                    raw = run_dir / f"{comp.id}.download"
                    sha, size = download_file(
                        comp.url, raw, max_bytes=limit, token=self.token, timeout=20.0, ua=self._user_agent()
                    )
                    if sha.lower() != comp.sha256.lower() or size != comp.size:
                        raise UpdateError("HASH_MISMATCH", f"{comp.id} 密文校验失败")
                    zip_path = run_dir / f"{comp.id}.zip"
                    prepare_zip(comp, raw, zip_path, self.password)
                    downloaded[comp.id] = (raw, zip_path)
                self.state.step("backing_up", "backup")
                applied: list[tuple[str, Path]] = []
                try:
                    if plan.core:
                        self.state.step("applying_core", "replace core")
                        backup = self._apply_core(plan, downloaded["core"][1], run_dir)
                        applied.append(("core", backup))
                    for comp in plan.scripts:
                        self.state.step("applying_scripts", f"replace {comp.id}")
                        backup = self._apply_script(comp, downloaded[comp.id][1], run_dir)
                        applied.append((comp.id, backup))
                except Exception:
                    self._rollback(applied, plan)
                    raise
                self.state.step("success", "done")
                self.state.clear_journal()
                result = {
                    "ok": True,
                    "run_id": plan.run_id,
                    "core": plan.core.version if plan.core else None,
                    "scripts": [c.id for c in plan.scripts],
                }
                self.state.write_result({"schema": 1, "checked_at": now_iso(), "state": "success", **result})
                return result
            except Exception as exc:  # noqa: BLE001 - 任何失败都要落状态，不能停在 installing
                code = getattr(exc, "code", "UPDATE_FAILED")
                self.state.step("failed", "error", str(exc))
                self.state.write_result(
                    {"schema": 1, "checked_at": now_iso(), "state": "failed", "error": code, "message": str(exc)}
                )
                self.logger.error("install failed code=%s message=%s", code, exc)
                raise UpdateError(code, str(exc)) from exc

    def _apply_core(self, plan: Plan, zip_path: Path, run_dir: Path) -> Path:
        stage = run_dir / "stage-core"
        if stage.exists():
            shutil.rmtree(stage)
        safe_extract_zip(zip_path, stage)
        root_dir = self._single_root(stage)
        for rel in ("slime_ball.py", "slime/__init__.py", "slime-version.json"):
            if not (root_dir / rel).exists():
                raise UpdateError("PACKAGE_INVALID", f"core 包缺少 {rel}")
        # 保留用户脚本与脚本配置；更新包不得覆盖它们。
        for rel in ("script/scripts", "script/configs", "script/script_configs"):
            src = self.root / "slime" / rel
            if src.exists():
                dst = root_dir / "slime" / rel
                shutil.copytree(src, dst, dirs_exist_ok=True)
        status = self.host.status() if self.host else {}
        running = bool(status.get("core_running", False)) if self.host else False
        if running and not self.host.stop_core(20.0):  # type: ignore[union-attr]  # Qt 可选返回
            raise UpdateError("CORE_STOP_TIMEOUT", "主程序未能退出")
        try:
            backup = self.backups.backup_core(plan.local_core)
        except Exception:
            # 备份失败时 core 已经被停掉；先把旧 core 拉回来，不能让用户停在“无窗口”状态。
            if running and self.host:
                self.host.start_core()
                self.host.wait_core_ready(30.0)
            raise
        self.state.journal("core_swap", backup=str(backup))
        try:
            self._replace_dir(self.root / "slime", root_dir / "slime")
            self._replace_file(self.root / "slime_ball.py", root_dir / "slime_ball.py")
            ver = root_dir / "slime-version.json"
            if ver.exists():
                shutil.copy2(ver, self.root / "slime-version.json")
        except Exception:
            self.backups.restore_core(backup)
            if running and self.host:
                self.host.start_core()
                self.host.wait_core_ready(30.0)
            raise
        if running and self.host:
            if not self.host.start_core() or not self.host.wait_core_ready(30.0):
                self.backups.restore_core(backup)
                self.host.start_core()
                self.host.wait_core_ready(30.0)
                raise UpdateError("CORE_START_FAILED", "新版本启动失败，已回滚")
        return backup

    def _apply_script(self, comp: Component, zip_path: Path, run_dir: Path) -> Path:
        script_id = comp.id
        current = self.root / "slime" / "script" / "scripts" / script_id
        if not current.exists():
            raise UpdateError("SCRIPT_NOT_INSTALLED", f"脚本未安装：{script_id}")
        stage = run_dir / f"stage-{script_id}"
        if stage.exists():
            shutil.rmtree(stage)
        safe_extract_zip(zip_path, stage)
        root_dir = self._single_root(stage)
        if not (root_dir / "pyproject.toml").exists() or not (root_dir / "__init__.py").exists():
            raise UpdateError("PACKAGE_INVALID", f"{script_id} 包结构不完整")
        status = self.host.status() if self.host else {}
        running = bool(status.get("core_running", False)) if self.host else False
        if running and not self.host.unload_script(script_id, 15.0):  # type: ignore[union-attr]  # Qt 可选返回
            raise UpdateError("SCRIPT_UNLOAD_FAILED", f"{script_id} 卸载失败")
        old_status = status
        try:
            backup = self.backups.backup_script(script_id, self._local_script_version(script_id))
        except Exception:
            if running and self.host:
                self.host.load_script(script_id, 30.0)
            raise
        self.state.journal("script_swap", script=script_id, backup=str(backup))
        try:
            self._replace_dir(current, root_dir)
        except Exception:
            self.backups.restore_script(script_id, backup)
            if running and self.host:
                self.host.load_script(script_id, 30.0)
            raise
        if running and self.host:
            if not self.host.load_script(script_id, 30.0):
                self.backups.restore_script(script_id, backup)
                self.host.load_script(script_id, 30.0)
                raise UpdateError("SCRIPT_LOAD_FAILED", f"{script_id} 加载失败，已回滚")
            new_status = self.host.status()
            if old_status.get("node_id") and new_status.get("node_id") != old_status.get("node_id"):
                self.host.unload_script(script_id, 15.0)
                self.backups.restore_script(script_id, backup)
                self.host.load_script(script_id, 30.0)
                raise UpdateError("NODE_ID_CHANGED", "节点身份变化，已回滚")
        return backup

    def _rollback(self, applied: list[tuple[str, Path]], plan: Plan) -> None:
        for component, backup in reversed(applied):
            try:
                if component == "core":
                    status = self.host.status() if self.host else {}
                    running = bool(status.get("core_running", False)) if self.host else False
                    if running and self.host:
                        self.host.stop_core(20.0)
                    self.backups.restore_core(backup)
                    if running and self.host:
                        self.host.start_core()
                        self.host.wait_core_ready(30.0)
                else:
                    if self.host and self.host.status().get("core_running"):
                        self.host.unload_script(component, 15.0)
                    self.backups.restore_script(component, backup)
                    if self.host and self.host.status().get("core_running"):
                        self.host.load_script(component, 30.0)
                self.logger.warning("rolled back %s from %s", component, backup)
            except Exception:
                self.logger.exception("rollback failed for %s", component)
        self.state.step("rolled_back", "rollback done")

    @staticmethod
    def _single_root(stage: Path) -> Path:
        dirs = [p for p in stage.iterdir() if p.is_dir()]
        if len(dirs) == 1 and not any(p.is_file() for p in stage.iterdir()):
            return dirs[0]
        return stage

    @staticmethod
    def _replace_dir(dest: Path, src: Path) -> None:
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(src), str(dest))

    @staticmethod
    def _replace_file(dest: Path, src: Path) -> None:
        if dest.exists():
            dest.unlink()
        shutil.copy2(src, dest)
