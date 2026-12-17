"""极简本地控制通道：multiprocessing.connection + JSON 请求/响应。

Windows 用命名管道，POSIX 用 Unix socket。只服务本机当前用户；调用方必须带 token。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import socket
import threading
from multiprocessing.connection import Client, Listener
from pathlib import Path
from typing import Any, Callable


def make_address(name: str) -> str:
    if os.name == "nt":
        return rf"\\.\pipe\{name}"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
    return str(Path(os.environ.get("TMPDIR", "/tmp")) / f"slimel-{digest}.sock")


class ControlError(RuntimeError):
    pass


class ControlClient:
    @staticmethod
    def request(address: str, payload: dict[str, Any], token: str,
                timeout: float = 5.0) -> dict[str, Any]:
        try:
            with Client(address, family="AF_PIPE" if os.name == "nt" else "AF_UNIX") as conn:
                conn.send({"token": token, **payload})
                if not conn.poll(timeout):
                    raise ControlError("控制通道响应超时")
                data = conn.recv()
        except ControlError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ControlError(f"控制通道不可用：{exc}") from exc
        if not isinstance(data, dict):
            raise ControlError("控制通道返回格式错误")
        return data


class JsonControlServer:
    def __init__(self, address: str, token: str,
                 handler: Callable[[dict[str, Any]], dict[str, Any]],
                 backlog: int = 8):
        self.address = address
        self.token = token
        self.handler = handler
        self._listener: Listener | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        if os.name != "nt":
            try:
                os.unlink(self.address)
            except FileNotFoundError:
                pass
        self._listener = Listener(self.address, family="AF_PIPE" if os.name == "nt" else "AF_UNIX")
        self._thread = threading.Thread(target=self._serve, name="slimel-control", daemon=True)
        self._thread.start()

    def _serve(self) -> None:
        assert self._listener is not None
        while not self._stop.is_set():
            try:
                conn = self._listener.accept()
            except (OSError, EOFError):
                if self._stop.is_set():
                    break
                continue
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn) -> None:
        try:
            with conn:
                if not conn.poll(5.0):
                    return
                req = conn.recv()
                if not isinstance(req, dict):
                    conn.send({"ok": False, "error": "BAD_REQUEST"})
                    return
                token = str(req.pop("token", ""))
                if not hmac.compare_digest(token, self.token):
                    conn.send({"ok": False, "error": "AUTH_FAILED"})
                    return
                try:
                    resp = self.handler(req)
                except Exception as exc:  # noqa: BLE001
                    resp = {"ok": False, "error": type(exc).__name__, "message": str(exc)}
                conn.send(resp if isinstance(resp, dict) else {"ok": True, "data": resp})
        except (BrokenPipeError, EOFError, OSError):
            pass

    def stop(self) -> None:
        self._stop.set()
        try:
            if self._listener is not None:
                self._listener.close()
        except OSError:
            pass
        if os.name != "nt":
            try:
                os.unlink(self.address)
            except FileNotFoundError:
                pass
