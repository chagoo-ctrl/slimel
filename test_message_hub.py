"""SEC-1 消息总线安全加固回归测试。

覆盖：
- token 每安装随机生成 + 持久化（不进 git）
- 显式 token 优先于持久化文件
- 缺失 / 错误 token 返回 403
- CORS 从通配 * 收紧为 Origin 白名单
"""

import http.client
import json

import pytest

from slime.script.message_hub import (
    ALLOWED_ORIGINS,
    MessageHub,
    load_or_create_token,
)


# ==================== token 持久化 ====================


def test_load_or_create_token_creates_and_reuses(tmp_path):
    path = tmp_path / "hub_token.json"
    first = load_or_create_token(path)
    assert first and len(first) >= 32
    assert path.exists()
    # 再次调用必须复用同一 token（持久化生效，非每次随机）
    assert load_or_create_token(path) == first


def test_load_or_create_token_respects_existing(tmp_path):
    path = tmp_path / "hub_token.json"
    path.write_text(json.dumps({"token": "known-secret"}), encoding="utf-8")
    assert load_or_create_token(path) == "known-secret"


def test_load_or_create_token_ignores_corrupt_file(tmp_path):
    path = tmp_path / "hub_token.json"
    path.write_text("{not json", encoding="utf-8")
    tok = load_or_create_token(path)
    assert tok and tok != "{not json"
    # 损坏文件应被新 token 覆盖
    assert load_or_create_token(path) == tok


# ==================== MessageHub token 解析 ====================


def test_messagehub_loads_token_from_file(tmp_path):
    path = tmp_path / "hub_token.json"
    path.write_text(json.dumps({"token": "file-secret"}), encoding="utf-8")
    hub = MessageHub(token_file=path)
    assert hub.token == "file-secret"


def test_messagehub_explicit_token_overrides_file(tmp_path):
    path = tmp_path / "hub_token.json"
    path.write_text(json.dumps({"token": "file-secret"}), encoding="utf-8")
    hub = MessageHub(token="explicit", token_file=path)
    assert hub.token == "explicit"


def test_messagehub_default_token_is_random_not_fixed():
    # 无持久化文件时，token 是随机生成的，不再是固定字面量
    hub = MessageHub()
    assert len(hub.token) >= 32


# ==================== HTTP 鉴权 + CORS ====================


def _post(port, path, token=None, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["X-Report-Token"] = token
    if origin is not None:
        headers["Origin"] = origin
    conn.request("POST", path, body='{"k": "v"}', headers=headers)
    resp = conn.getresponse()
    data = resp.read().decode("utf-8", "replace")
    out_headers = dict(resp.getheaders())
    conn.close()
    return resp.status, data, out_headers


@pytest.fixture
def running_hub():
    hub = MessageHub(host="127.0.0.1", port=0, token="test-secret", allowed_origins={"http://ok.example"})
    received = []
    hub.register("demo", ["cookie"], lambda ctx, ch, payload: received.append((ch, payload)))
    try:
        yield hub, received
    finally:
        hub.stop()


def test_post_requires_token(running_hub):
    hub, received = running_hub
    host, port = hub.bound_address
    status, body, _ = _post(port, "/msg/demo/cookie")
    assert status == 403
    assert received == []


def test_post_rejects_wrong_token(running_hub):
    hub, received = running_hub
    host, port = hub.bound_address
    status, body, _ = _post(port, "/msg/demo/cookie", token="wrong")
    assert status == 403
    assert received == []


def test_post_accepts_correct_token(running_hub):
    hub, received = running_hub
    host, port = hub.bound_address
    status, body, _ = _post(port, "/msg/demo/cookie", token="test-secret")
    assert status == 200
    assert received == [("cookie", {"k": "v"})]


def test_cors_blocks_non_allowlisted_origin(running_hub):
    hub, received = running_hub
    host, port = hub.bound_address
    # 正确 token 但来源不在白名单：仍应处理，但不得回显 Access-Control-Allow-Origin
    status, body, headers = _post(port, "/msg/demo/cookie", token="test-secret", origin="http://evil.example")
    assert status == 200
    assert "Access-Control-Allow-Origin" not in headers
    assert "Access-Control-Allow-Private-Network" not in headers


def test_cors_allows_allowlisted_origin(running_hub):
    hub, received = running_hub
    host, port = hub.bound_address
    status, body, headers = _post(port, "/msg/demo/cookie", token="test-secret", origin="http://ok.example")
    assert status == 200
    assert headers.get("Access-Control-Allow-Origin") == "http://ok.example"


def test_default_allowed_origins_is_empty():
    assert ALLOWED_ORIGINS == frozenset()
