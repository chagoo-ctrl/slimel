"""core 侧更新服务：检查线程、菜单数据、helper 启动。"""

from __future__ import annotations

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QInputDialog, QLineEdit, QMessageBox

from .engine import Plan, UpdateEngine
from .menu import build_update_menu
from .schedule import Schedule
from .state import get_logger, read_json


class UpdateService(QObject):
    checkFinished = Signal(object)
    checkFailed = Signal(str)

    def __init__(self, host, parent: QObject | None = None):
        super().__init__(parent)
        self.host = host
        self.root = Path(__file__).resolve().parents[2]
        self.manifest_url = os.environ.get(
            "SLIME_MANIFEST_URL", "https://sagehuang.com/software/slime/update/manifest.json"
        )
        self.logger = get_logger(self.root)
        self.schedule = Schedule.load(self.root)
        self.engine = UpdateEngine(
            self.root,
            self.manifest_url,
            token=os.environ.get("SLIME_DL"),
            password=os.environ.get("SLIME_PASS"),
            current_version=getattr(host, "version", ""),
            logger=self.logger,
        )
        self._plan: Plan | None = None
        self._busy = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="slimel-check")
        self._timer = QTimer(self)
        self._timer.setInterval(60_000)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self.checkFinished.connect(self._on_check)
        self.checkFailed.connect(self._on_check_failed)
        self._load_last_result()

    # ------------------------------------------------------------- menu data
    @property
    def local_version(self) -> str:
        data = read_json(self.root / "slime-version.json", {}) or {}
        return str(data.get("version") or getattr(self.host, "version", "") or "未知")

    @property
    def lpf_version_text(self) -> str:
        mgr = getattr(self.host, "script_mgr", None)
        if mgr is None:
            return "未安装"
        inst = mgr.get_script("lan_printer_fabric")
        return str(getattr(inst, "version", "") or "未安装") if inst is not None else "未安装"

    @property
    def auto_enabled(self) -> bool:
        return bool(self.schedule.auto_enabled)

    @property
    def next_check_text(self) -> str:
        return self.schedule.next_check or "未安排"

    @property
    def available(self) -> bool:
        return bool(self._plan and self._plan.available)

    @property
    def available_text(self) -> str:
        if not self._plan:
            return "无可用更新"
        parts = []
        if self._plan.core:
            parts.append(f"主程序 {self._plan.core.version}")
        parts.extend(f"{c.id} {c.version}" for c in self._plan.scripts)
        return "、".join(parts) or "无可用更新"

    @property
    def last_result_text(self) -> str:
        data = read_json(self.root / "update-result.json", {}) or {}
        state = str(data.get("state") or "无")
        err = data.get("error")
        return f"{state}" + (f"（{err}）" if err else "")

    def build_menu(self, host=None) -> list[tuple[str, object]]:
        return build_update_menu(self)

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "local_version": self.local_version,
            "lpf_version": self.lpf_version_text,
            "available": self.available,
            "available_text": self.available_text,
            "auto_enabled": self.auto_enabled,
            "next_check": self.next_check_text,
            "last_result": self.last_result_text,
        }

    # ------------------------------------------------------------- actions
    def _ensure_token(self) -> bool:
        """确保本次进程内有下载令牌；只存内存，不落盘。"""
        if self.engine.token:
            return True
        token, ok = QInputDialog.getText(self.host, "更新凭证", "下载令牌（md5=...&expires=...）")
        if not ok or not token.strip():
            return False
        self.engine.token = token.strip()
        return True

    def check_now_ui(self):
        """菜单入口：先补令牌，再检查。"""
        if not self._ensure_token():
            return
        self.check_now()

    def check_now(self):
        # AUD2-12：_busy 只在主线程置位/清位；worker 线程绝不直接写 _busy，
        # 避免主线程与 worker 无锁并发读写造成多跑/漏跑检查。
        if self._busy:
            return
        self._busy = True
        self._pool.submit(self._check_worker)

    def _check_worker(self) -> None:
        try:
            plan = self.engine.check()
        except Exception as exc:  # noqa: BLE001
            try:
                self.checkFailed.emit(getattr(exc, "code", "CHECK_FAILED"))
            except Exception:  # noqa: BLE001 - emit 自身异常：兜底回主线程清忙
                self.logger.exception("check 失败结果回传失败")
                QTimer.singleShot(0, self, lambda: self._on_check_failed("EMIT_FAILED"))
            return
        try:
            self.checkFinished.emit(plan)
        except Exception:  # noqa: BLE001 - emit 自身异常：兜底回主线程清忙
            self.logger.exception("check 结果回传失败")
            QTimer.singleShot(0, self, lambda: self._on_check_failed("EMIT_FAILED"))

    def _on_check(self, plan: Plan) -> None:
        # 槽在主线程执行：最先清忙，保证后续检查可提交（AUD2-12）。
        self._busy = False
        self._plan = plan
        self.schedule.mark_checked(self.root)
        refresh = getattr(self.host, "_refresh_menu_keep_page", None)
        if callable(refresh):
            refresh()

    def _on_check_failed(self, code: str) -> None:
        # 槽在主线程执行：最先清忙，保证失败后可再次检查（AUD2-12）。
        self._busy = False
        self.logger.warning("check failed: %s", code)

    def install_now(self):
        if not self.available or self._plan is None:
            return
        # 凭证只保存在本次进程内；不写配置文件，也不放命令行。
        if not self._ensure_token():
            return
        if not self.engine.password:
            password, ok = QInputDialog.getText(self.host, "解压密码", "更新包解压密码", QLineEdit.EchoMode.Password)
            if not ok or not password:
                return
            self.engine.password = password
        helper = self.root / "updater" / "slimel_updater.py"
        if not helper.exists():
            self.logger.error("helper 不存在：%s", helper)
            return
        env = os.environ.copy()
        # 不在命令行暴露 token/password
        if self.engine.token:
            env["SLIME_DL"] = self.engine.token
        if self.engine.password:
            env["SLIME_PASS"] = self.engine.password
        cmd = [sys.executable, str(helper), "--install", "--manifest-url", self.manifest_url]
        kwargs: dict[str, Any] = {
            "cwd": str(self.root),
            "env": env,
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if os.name == "nt":
            kwargs["creationflags"] = 0x00000008 | 0x00000200
        else:
            kwargs["start_new_session"] = True
        try:
            subprocess.Popen(cmd, **kwargs)
            self.logger.info("helper started for %s", self.available_text)
            QMessageBox.information(
                self.host,
                "更新",
                "更新器已启动，主程序将退出并由更新器完成安装后重启。\n如果更新失败，旧版本会自动回滚。",
            )
        except OSError:
            self.logger.exception("helper 启动失败")
            QMessageBox.warning(self.host, "更新", "更新器启动失败，详见 update.log。")

    def toggle_auto(self):
        self.schedule.auto_enabled = not self.schedule.auto_enabled
        if self.schedule.auto_enabled and not self.schedule.next_check:
            self.schedule.next_check = self.schedule.compute_next(datetime.now()).isoformat(timespec="seconds")
        self.schedule.save(self.root)
        refresh = getattr(self.host, "_refresh_menu_keep_page", None)
        if callable(refresh):
            refresh()
        return True

    def _tick(self) -> None:
        try:
            if self.schedule.due():
                self.check_now()
        except Exception:
            self.logger.exception("schedule tick failed")

    def shutdown(self) -> None:
        self._timer.stop()
        self._pool.shutdown(wait=False)

    def _load_last_result(self) -> None:
        data = read_json(self.root / "update-result.json", {}) or {}
        if data.get("state") == "available":
            # 结果文件只用于展示；真正安装前会重新 check。
            self._plan = None
