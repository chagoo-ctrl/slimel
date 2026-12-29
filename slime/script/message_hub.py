"""脚本本地消息总线（Local Message Hub）。

一个随主程序生命周期存在的**单例式**本地 HTTP 服务，用来接收外部程序
（典型场景：浏览器扩展采集 Cookie 后回传）发给各个脚本的消息，并按
``脚本 id + 通道名`` 路由到对应脚本的接收回调 ``on_message``。

为什么需要它
------------
旧方案是每个需要外部输入的脚本各起一个 HTTP 服务 + 各自管理端口/进程，
重复且难以统一治理。本模块把「收消息」收敛到主程序一处：

    浏览器扩展 ──POST http://127.0.0.1:<port>/msg/<script_id>/<channel>──▶ MessageHub
                                                                          │ 路由
                                                                          ▼
                                          脚本模块 on_message(ctx, channel, payload)

- 仅监听 127.0.0.1，外部网络不可达；
- token 鉴权（请求头 ``X-Report-Token``；每安装随机生成并持久化）；
- **懒启动**：第一个接收通道注册时才监听端口，最后一个注销后关闭；
- 回调在 HTTP 工作线程执行，应保持轻量（如落盘 Cookie），重活请丢去
  :class:`~slime.script.manager.ScriptManager` 的动作线程池；
- 端口被占用等启动失败只告警、不抛穿，保证不影响主程序与其他脚本。

本模块只用标准库（http.server / socketserver / threading / json）。
"""

import hmac
import json
import logging
import os
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# 默认监听参数（可在构造 MessageHub 时覆盖）
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 18923

# 单条请求体读取上限：1 MiB。超过即返回 413，不读 body、不分配大缓冲。
MAX_BODY_BYTES = 1_048_576

# CORS 来源白名单：只对这些 Origin 放行跨域（浏览器扩展/业务站点）。
# 空集合 = 不放行任何跨域 Origin（非浏览器本地客户端无 Origin 头，不受影响）。
ALLOWED_ORIGINS: frozenset = frozenset()


def load_or_create_token(path):
    """读取或生成消息总线鉴权 token（每安装随机、持久化、不进 git）。

    若 ``path`` 已存在且含合法 token 则复用，否则生成 ``secrets.token_urlsafe``
    并用同目录临时文件 + ``os.replace`` 原子写回。任何 IO 异常都降级为返回
    内存中的新 token（不阻断主程序），仅告警。
    """
    path = Path(path)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            tok = data.get("token")
            if isinstance(tok, str) and tok:
                return tok
        except (OSError, ValueError, UnicodeDecodeError):
            pass
    tok = secrets.token_urlsafe(32)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps({"token": tok}), encoding="utf-8")
        os.replace(str(tmp), str(path))
    except OSError:
        logger.warning("消息总线 token 写入 %s 失败，本次进程使用内存 token", path)
    return tok


def _resolve_token(token, token_file):
    """token 解析优先级：显式 token > 持久化文件 > 本进程随机。"""
    if token is not None:
        return token
    if token_file is not None:
        return load_or_create_token(token_file)
    return secrets.token_urlsafe(32)


class _HubHandler(BaseHTTPRequestHandler):
    """路由 POST /msg/<script_id>/<channel>，GET /health。"""

    # 由 MessageHub 在创建 server 前注入到类属性（单进程单 hub）
    hub: "Optional[MessageHub]" = None

    # ---------- 工具 ----------
    def _cors_headers(self):
        """CORS 与私有网络访问(PNA)响应头。

        只对白名单内的 Origin 回显 ``Access-Control-Allow-Origin``，不再返回
        通配 ``*``；非白名单 Origin 拿不到放行头，浏览器会拒绝跨域请求，
        阻断任意网页向 127.0.0.1 投递。非浏览器客户端（无 Origin 头）不受影响。
        """
        origin = self.headers.get("Origin") if self.headers else None
        allowed = self.hub.allowed_origins if self.hub else ALLOWED_ORIGINS
        headers = [
            ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"),
            ("Access-Control-Allow-Headers", "Content-Type, X-Report-Token"),
        ]
        if origin and origin in allowed:
            headers.append(("Access-Control-Allow-Origin", origin))
            headers.append(("Access-Control-Allow-Private-Network", "true"))
        return headers

    def _reply(self, code, msg=""):
        body = str(msg).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        for key, val in self._cors_headers():
            self.send_header(key, val)
        # 204 No Content 不带 body
        self.send_header("Content-Length", str(0 if code == 204 else len(body)))
        self.end_headers()
        if code != 204:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_OPTIONS(self):
        """CORS / 私有网络访问预检，统一放行（返回 204）。"""
        self._reply(204, "")

    def _parse_path(self):
        """/msg/<script_id>/<channel...> → (script_id, channel)，否则 None。"""
        parts = [p for p in self.path.split("?")[0].strip("/").split("/") if p]
        if len(parts) >= 3 and parts[0] == "msg":
            return parts[1], "/".join(parts[2:])
        return None

    # ---------- 路由 ----------
    def do_GET(self):
        if self.path.split("?")[0] == "/health":
            self._reply(200, "running" if self.hub and self.hub.is_running else "stopped")
        else:
            self._reply(404, "not found: 正确路径为 /msg/<script_id>/<channel>")

    def do_POST(self):
        hub = self.hub
        parsed = self._parse_path()
        if parsed is None:
            self._reply(404, "not found: 正确路径为 POST /msg/<script_id>/<channel>")
            return
        script_id, channel = parsed
        if hub is None:
            self._reply(503, "hub not ready")
            return
        # token 鉴权（hub 未设 token 时跳过，便于本地调试）
        if hub.token:
            presented = self.headers.get("X-Report-Token", "")
            if not hmac.compare_digest(presented.encode("utf-8"), hub.token.encode("utf-8")):
                self._reply(403, "invalid token: 请求头 X-Report-Token 与主程序不一致")
                return
        try:
            length = int(self.headers.get("Content-Length", 0))
        except (TypeError, ValueError):
            length = 0
        if length < 0:
            length = 0
        if length > MAX_BODY_BYTES:
            self._reply(413, f"payload 超过上限 {MAX_BODY_BYTES} 字节")
            return
        raw = self.rfile.read(min(length, MAX_BODY_BYTES)) if length > 0 else b""
        # payload：能解析 JSON 就给解析后的对象，否则给原始 UTF-8 文本
        payload = raw
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            try:
                payload = raw.decode("utf-8")  # type: ignore[assignment]  # bytes→str，统一按 Any 传递
            except Exception:
                payload = raw
        ok, info = hub.dispatch(script_id, channel, payload, dict(self.headers))
        self._reply(200 if ok else info[0], info[1] if isinstance(info, tuple) else (info or ""))

    def log_message(self, *args):
        # 静默默认访问日志，路由结果由 hub 统一记录
        pass


class MessageHub:
    """本地消息总线：管理端口监听与 脚本→通道→回调 路由表。"""

    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT, token=None, token_file=None, allowed_origins=None):
        self.host = host
        self.port = port
        self.allowed_origins = ALLOWED_ORIGINS if allowed_origins is None else frozenset(allowed_origins)
        self.token = _resolve_token(token, token_file)
        self._server = None
        self._lock = threading.RLock()
        # script_id -> {"channels": set, "callback": fn}
        self._routes = {}
        # 供回调使用的 ctx（由 ScriptManager 在加载时绑定）
        self._ctx = None

    @property
    def bound_address(self):
        """实际绑定地址（port=0 时用于取得系统分配的端口）。"""
        return self._server.server_address if self._server else None

    # ==================== 生命周期 ====================
    @property
    def is_running(self):
        return self._server is not None

    def bind_ctx(self, ctx):
        """绑定主窗口 ctx，回调 on_message 时作为第一个参数传入。"""
        self._ctx = ctx

    def start(self):
        """懒启动监听（幂等）。失败只告警返回 False，不抛异常。"""
        with self._lock:
            if self._server is not None:
                return True
            handler = type("_BoundHubHandler", (_HubHandler,), {"hub": self})
            try:
                server = ThreadingHTTPServer((self.host, self.port), handler)
                server.daemon_threads = True
            except OSError as exc:
                logger.error(
                    "本地消息总线监听 %s:%d 失败（%s）；脚本接收外部消息不可用，请检查端口占用",
                    self.host,
                    self.port,
                    exc,
                )
                return False
            self._server = server
            thread = threading.Thread(target=server.serve_forever, name="slimel-msg-hub", daemon=True)
            thread.start()
            logger.info("本地消息总线已启动：http://%s:%d（已注册脚本 %d 个）", self.host, self.port, len(self._routes))
            return True

    def stop(self):
        """关闭监听（幂等）。"""
        with self._lock:
            server = self._server
            self._server = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                logger.debug("消息总线关闭异常", exc_info=True)
            logger.info("本地消息总线已停止")

    # ==================== 路由表 ====================
    def register(self, script_id, channels, callback):
        """注册某脚本的接收通道。

        参数
        ----
        script_id : str
            脚本 id，对应 URL 中的段。
        channels : Iterable[str]
            该脚本接收的通道名集合（如 ``["cookie"]``）。
        callback : callable(ctx, channel, payload) -> None
            收到消息时在 HTTP 线程调用；抛异常会向发送方返回 500。
        """
        chs = {str(c).strip("/ ") for c in (channels or []) if str(c).strip()}
        with self._lock:
            self._routes[script_id] = {"channels": chs, "callback": callback}
            # 有真实通道才需要监听
            if chs:
                self.start()
            logger.debug("脚本 %s 注册接收通道 %s", script_id, sorted(chs))

    def unregister(self, script_id):
        """移除某脚本的全部通道；最后一个移除后停止监听。"""
        with self._lock:
            existed = self._routes.pop(script_id, None)
            if not existed:
                return
            logger.debug("脚本 %s 注销接收通道", script_id)
            if not self._routes:
                self.stop()

    def dispatch(self, script_id, channel, payload, headers=None):
        """把消息分发给目标脚本回调。返回 (ok, info)。"""
        with self._lock:
            route = self._routes.get(script_id)
        if route is None:
            return False, (404, f"script {script_id!r} not registered")
        if channel not in route["channels"]:
            return False, (404, f"channel {channel!r} not declared by {script_id!r}")
        try:
            route["callback"](self._ctx, channel, payload)
        except Exception as exc:
            logger.error("[script:%s] 通道 %s 处理消息异常", script_id, channel, exc_info=True)
            return False, (500, f"handler error: {type(exc).__name__}: {exc}")
        return True, (200, "ok")

    def registered_channels(self, script_id):
        """返回某脚本已注册的通道集合（副本），无则空集。"""
        with self._lock:
            route = self._routes.get(script_id)
            return set(route["channels"]) if route else set()
