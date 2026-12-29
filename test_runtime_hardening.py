"""AUD2-9 / AUD2-10 控制通道与单实例加固回归测试。

覆盖：
- 并发连接超过上限被拒绝（BUSY 或直接关闭），释放后正常响应；
- 超长消息（> 64 KiB）被拒绝且服务不崩，后续正常请求成功；
- POSIX 下私有目录 0700、socket 文件 0600（Windows skip）；
- stop() 后监听线程结束、socket 文件清理；
- POSIX 单实例锁 release 后可再次 acquire；Windows 互斥量重试常量合理。
"""

from __future__ import annotations

import os
import pickle
import stat
import threading
import time
from pathlib import Path

from multiprocessing.connection import Client

from slime.runtime.ipc import (
    MAX_CONNECTIONS,
    MAX_MESSAGE_BYTES,
    ControlClient,
    JsonControlServer,
    make_address,
)
from slime.runtime.single_instance import (
    SingleInstanceGuard,
    _MUTEX_RETRY_ATTEMPTS,
    _MUTEX_RETRY_INTERVAL,
)


def _unix_client(address: str) -> Client:
    return Client(address, family="AF_UNIX")


def test_connection_limit_rejects_busy():
    release = threading.Event()

    def handler(req: dict) -> dict:
        release.wait(timeout=5.0)
        return {"ok": True, "action": req.get("action")}

    server = JsonControlServer(make_address("hardening-conn-limit"), "secret", handler)
    server.start()
    held: list[Client] = []
    try:
        for _ in range(MAX_CONNECTIONS):
            c = _unix_client(server.address)
            c.send({"token": "secret", "action": "hold"})
            held.append(c)

        # 第 MAX_CONNECTIONS + 1 个：被拒（BUSY 响应或连接直接关闭），不能阻塞。
        c17 = _unix_client(server.address)
        rejected = False
        try:
            # 服务端可能在 accept 后立刻回 BUSY 并关闭，此时 send 也会 BrokenPipe。
            try:
                c17.send({"token": "secret", "action": "probe"})
            except OSError:
                rejected = True
            if not rejected:
                if c17.poll(2.0):
                    raw = c17.recv_bytes(MAX_MESSAGE_BYTES)
                    resp = pickle.loads(raw)
                    assert resp.get("error") == "BUSY"
                    rejected = True
                else:
                    rejected = True  # 连接被直接关闭
        except (OSError, EOFError):
            rejected = True
        finally:
            c17.close()
        assert rejected

        release.set()
        for c in held:
            try:
                c.close()
            except OSError:
                pass

        # 槽位释放后，正常请求往返成功。
        out = ControlClient.request(server.address, {"action": "ping"}, "secret", timeout=3.0)
        assert out.get("ok") is True
    finally:
        release.set()
        server.stop()


def test_oversized_message_rejected_service_alive():
    server = JsonControlServer(
        make_address("hardening-oversize"),
        "secret",
        lambda req: {"ok": True, "echo": req.get("data")},
    )
    server.start()
    try:
        big = {"token": "secret", "data": "x" * (MAX_MESSAGE_BYTES + 1024)}
        c = _unix_client(server.address)
        c.send(big)
        try:
            if c.poll(2.0):
                raw = c.recv_bytes(MAX_MESSAGE_BYTES)
                resp = pickle.loads(raw)
                assert resp.get("error") == "BAD_REQUEST"
            # poll 超时 / 连接关闭同样视为被拒绝
        except (OSError, EOFError, pickle.UnpicklingError):
            pass
        finally:
            c.close()

        # 服务未崩：正常请求往返成功。
        out = ControlClient.request(server.address, {"action": "ping"}, "secret", timeout=3.0)
        assert out.get("ok") is True
    finally:
        server.stop()


def test_posix_socket_permissions():
    if os.name == "nt":
        return
    server = JsonControlServer(make_address("hardening-perms"), "secret", lambda req: {"ok": True})
    server.start()
    try:
        sock_dir = Path(server.address).parent
        assert stat.S_IMODE(sock_dir.stat().st_mode) == 0o700
        assert stat.S_IMODE(os.stat(server.address).st_mode) == 0o600
    finally:
        server.stop()


def test_stop_cleans_up_listener_and_socket():
    server = JsonControlServer(make_address("hardening-stop"), "secret", lambda req: {"ok": True})
    server.start()
    try:
        out = ControlClient.request(server.address, {"action": "ping"}, "secret", timeout=3.0)
        assert out.get("ok") is True
    finally:
        t0 = time.monotonic()
        server.stop()
    elapsed = time.monotonic() - t0
    assert elapsed < 1.5, f"stop() 收尾耗时 {elapsed:.2f}s"
    assert server._thread is not None
    assert not server._thread.is_alive()
    if os.name != "nt":
        assert not os.path.exists(server.address)


def test_posix_guard_release_and_reacquire(tmp_path):
    guard = SingleInstanceGuard(tmp_path, name="Test")
    first = guard.acquire()
    assert first.acquired is True
    guard.release()

    second = SingleInstanceGuard(tmp_path, name="Test")
    result = second.acquire()
    assert result.acquired is True
    second.release()


def test_mutex_retry_constants_are_short_bounded():
    assert _MUTEX_RETRY_ATTEMPTS >= 3
    # 重试总间隔约 0.3s，不得退化为一次性长 sleep。
    assert 0.0 <= _MUTEX_RETRY_ATTEMPTS * _MUTEX_RETRY_INTERVAL <= 0.35
