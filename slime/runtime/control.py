"""Qt 主线程控制服务：线程收请求，主线程执行脚本卸载/加载。"""
from __future__ import annotations

import queue
import threading
import uuid
from typing import Any, Callable

from PySide6.QtCore import QObject, QTimer

from .ipc import JsonControlServer, make_address


class ControlServer(QObject):
    def __init__(self, root_name: str, handler: Callable[[dict[str, Any]], dict[str, Any]],
                 parent: QObject | None = None):
        super().__init__(parent)
        self.token = uuid.uuid4().hex
        self.address = make_address(f"slimel-{root_name}-{uuid.uuid4().hex[:8]}")
        self._handler = handler
        self._queue: "queue.Queue[tuple[dict[str, Any], list[Any], threading.Event]]" = queue.Queue()
        self._server: JsonControlServer | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._drain)
        self._timer.start()

    def start(self) -> None:
        self._server = JsonControlServer(self.address, self.token, self._enqueue)
        self._server.start()

    def _enqueue(self, req: dict[str, Any]) -> dict[str, Any]:
        holder: list[Any] = [None]
        event = threading.Event()
        self._queue.put((req, holder, event))
        if not event.wait(20.0):
            return {"ok": False, "error": "TIMEOUT"}
        return holder[0] or {"ok": False, "error": "EMPTY"}

    def _drain(self) -> None:
        while True:
            try:
                req, holder, event = self._queue.get_nowait()
            except queue.Empty:
                return
            try:
                holder[0] = self._handler(req)
            except Exception as exc:  # noqa: BLE001
                holder[0] = {"ok": False, "error": type(exc).__name__, "message": str(exc)}
            finally:
                event.set()

    def stop(self) -> None:
        self._timer.stop()
        if self._server is not None:
            self._server.stop()
            self._server = None
