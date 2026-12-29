"""极简本地控制通道：multiprocessing.connection + JSON 请求/响应。

Windows 用命名管道，POSIX 用 Unix socket。只服务本机当前用户；调用方必须带 token。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import pickle
import stat
import threading
import time
from multiprocessing.connection import Client, Listener
from pathlib import Path
from typing import Any, Callable

# 并发连接上限：超过后新连接被拒绝（BUSY），不再无限起线程。
MAX_CONNECTIONS = 16
# 单条消息（请求/响应）字节上限：超过即拒绝，不做无界反序列化。
MAX_MESSAGE_BYTES = 65536

# stop() 收尾预算（秒）：监听线程 join 上限 + 在飞连接收尾总预算。
_STOP_LISTENER_JOIN_TIMEOUT = 1.0
_STOP_CONN_BUDGET = 1.0


def _private_dir() -> Path:
    """POSIX 下当前用户私有 socket 目录（0700）。Windows 命名管道不用文件系统。"""
    base = Path(os.environ.get("TMPDIR", "/tmp"))
    uid = os.getuid() if hasattr(os, "getuid") else os.getpid()
    return base / f"slimel-{uid}"


def make_address(name: str) -> str:
    if os.name == "nt":
        return rf"\\.\pipe\{name}"
    digest = hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
    return str(_private_dir() / f"slimel-{digest}.sock")


class ControlError(RuntimeError):
    pass


def _recv_limited(conn) -> Any:
    """读取一条消息并反序列化，受 ``MAX_MESSAGE_BYTES`` 限制。

    超限或非法数据抛 ``OSError`` / ``ValueError`` 等，由调用方兜底，不崩服务。
    """
    raw = conn.recv_bytes(MAX_MESSAGE_BYTES)
    return pickle.loads(raw)


class ControlClient:
    @staticmethod
    def request(address: str, payload: dict[str, Any], token: str, timeout: float = 5.0) -> dict[str, Any]:
        try:
            with Client(address, family="AF_PIPE" if os.name == "nt" else "AF_UNIX") as conn:
                conn.send({"token": token, **payload})
                if not conn.poll(timeout):
                    raise ControlError("控制通道响应超时")
                try:
                    data = _recv_limited(conn)
                except Exception as exc:  # noqa: BLE001
                    raise ControlError(f"控制通道响应过大或损坏：{exc}") from exc
        except ControlError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ControlError(f"控制通道不可用：{exc}") from exc
        if not isinstance(data, dict):
            raise ControlError("控制通道返回格式错误")
        return data


class JsonControlServer:
    def __init__(self, address: str, token: str, handler: Callable[[dict[str, Any]], dict[str, Any]], backlog: int = 8):
        self.address = address
        self.token = token
        self.handler = handler
        self._listener: Listener | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._conn_lock = threading.Lock()
        self._active = 0
        self._conn_threads: set[threading.Thread] = set()

    # ---------- POSIX socket 权限与清理 ----------
    def _is_private_socket(self) -> bool:
        """确认 ``self.address`` 是私有目录内的 socket 文件（防止误删其它文件）。"""
        if os.name == "nt":
            return True
        try:
            path = Path(self.address)
            if not path.exists():
                return False
            if not stat.S_ISSOCK(path.lstat().st_mode):
                return False
            return path.parent.resolve() == _private_dir().resolve()
        except OSError:
            return False

    def _remove_stale_socket(self) -> None:
        if os.name == "nt":
            return
        if self._is_private_socket():
            try:
                os.unlink(self.address)
            except OSError:
                pass

    # ---------- 生命周期 ----------
    def start(self) -> None:
        if os.name != "nt":
            sock_dir = _private_dir()
            os.makedirs(sock_dir, mode=0o700, exist_ok=True)
            # makedirs 的 mode 受进程 umask 影响，显式再 chmod 一次确保 0700。
            os.chmod(sock_dir, 0o700)
            self._remove_stale_socket()
        self._listener = Listener(self.address, family="AF_PIPE" if os.name == "nt" else "AF_UNIX")
        if os.name != "nt":
            # 显式 0600，不受进程 umask 影响。
            try:
                os.chmod(self.address, 0o600)
            except OSError:
                pass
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
            if self._stop.is_set():
                # stop 唤醒 accept 产生的连接：直接关闭，不再分发。
                try:
                    conn.close()
                except OSError:
                    pass
                break
            with self._conn_lock:
                if self._active >= MAX_CONNECTIONS:
                    self._reject_busy(conn)
                    continue
                self._active += 1
            t = threading.Thread(target=self._handle_conn, args=(conn,), daemon=True)
            with self._conn_lock:
                self._conn_threads.add(t)
            t.start()

    @staticmethod
    def _reject_busy(conn) -> None:
        try:
            conn.send({"ok": False, "error": "BUSY"})
        except OSError:
            pass
        try:
            conn.close()
        except OSError:
            pass

    def _handle_conn(self, conn) -> None:
        try:
            with conn:
                if not conn.poll(5.0):
                    return
                try:
                    req = _recv_limited(conn)
                except Exception:  # noqa: BLE001  # 超限/非法数据：回 BAD_REQUEST，不崩服务
                    try:
                        conn.send({"ok": False, "error": "BAD_REQUEST"})
                    except OSError:
                        pass
                    return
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
        finally:
            with self._conn_lock:
                self._active -= 1
                self._conn_threads.discard(threading.current_thread())

    def stop(self) -> None:
        self._stop.set()
        # 先自连接一次唤醒阻塞在 accept 的监听线程（POSIX）；随后再关闭监听套接字。
        if os.name != "nt":
            try:
                with Client(self.address, family="AF_UNIX"):
                    pass
            except (OSError, EOFError):
                pass
        try:
            if self._listener is not None:
                self._listener.close()
        except OSError:
            pass
        # 监听线程：若 stop 被监听线程自身调用，不能 self.join（死锁）。
        listen_thread = self._thread
        if listen_thread is not None and threading.current_thread() is not listen_thread:
            listen_thread.join(timeout=_STOP_LISTENER_JOIN_TIMEOUT)
        # 在飞连接短暂收尾，总预算约 1s（daemon 线程，超时不阻塞退出）。
        deadline = time.monotonic() + _STOP_CONN_BUDGET
        with self._conn_lock:
            threads = list(self._conn_threads)
        for t in threads:
            remain = max(0.0, deadline - time.monotonic())
            if remain <= 0:
                break
            t.join(timeout=remain)
        self._remove_stale_socket()
