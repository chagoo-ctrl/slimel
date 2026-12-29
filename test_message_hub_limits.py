"""AUD1-2 / AUD1-5 消息总线读取上限与 token 恒定时间比较回归测试。

覆盖：
- 声明超大 Content-Length → 413，不读 body、不分配大缓冲，服务仍可用；
- 非法 Content-Length（非数字 / 负值）按 0 处理，不崩；
- 达到 1 MiB 上限的请求可正常读取；
- token 正确 / 错误分别 200 / 403（compare_digest 路径）。
"""

import http.client

import pytest

from slime.script.message_hub import MAX_BODY_BYTES, MessageHub


@pytest.fixture
def running_hub():
    hub = MessageHub(host="127.0.0.1", port=0, token="test-secret")
    received = []
    hub.register("demo", ["cookie"], lambda ctx, ch, payload: received.append((ch, payload)))
    try:
        yield hub, received
    finally:
        hub.stop()


def _post(port, path, token=None, body=b""):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {"Content-Type": "text/plain; charset=utf-8"}
    if token is not None:
        headers["X-Report-Token"] = token
    conn.request("POST", path, body=body, headers=headers)
    resp = conn.getresponse()
    resp.read()
    status = resp.status
    conn.close()
    return status


def _post_forged_length(port, content_length: str, token: str) -> int:
    """手工构造请求头，可伪造 Content-Length（不随 body 长度一致、不发送 body）。"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest("POST", "/msg/demo/cookie")
    conn.putheader("X-Report-Token", token)
    conn.putheader("Content-Length", content_length)
    conn.endheaders()
    resp = conn.getresponse()
    status = resp.status
    resp.read()
    conn.close()
    return status


def test_oversize_declared_length_returns_413(running_hub):
    hub, received = running_hub
    _, port = hub.bound_address
    # 声明 10 MiB，不发送 body：必须直接 413，不读 body、不分配大缓冲。
    status = _post_forged_length(port, "10000000", "test-secret")
    assert status == 413
    assert received == []
    # 服务随后仍可正常处理请求。
    assert _post(port, "/msg/demo/cookie", token="test-secret", body=b'{"k": "v"}') == 200
    assert received == [("cookie", {"k": "v"})]


@pytest.mark.parametrize("bad_length", ["abc", "-5", "  12x"])
def test_invalid_content_length_treated_as_zero(running_hub, bad_length):
    hub, _ = running_hub
    _, port = hub.bound_address
    # 非法长度按 0 处理：不崩，正常进入路由与 dispatch。
    status = _post_forged_length(port, bad_length, "test-secret")
    assert status == 200


def test_body_exactly_at_limit_reads_ok(running_hub):
    hub, received = running_hub
    _, port = hub.bound_address
    body = b"x" * MAX_BODY_BYTES
    status = _post(port, "/msg/demo/cookie", token="test-secret", body=body)
    assert status == 200
    assert received == [("cookie", "x" * MAX_BODY_BYTES)]


def test_token_wrong_returns_403(running_hub):
    hub, received = running_hub
    _, port = hub.bound_address
    assert _post(port, "/msg/demo/cookie", token="wrong") == 403
    assert received == []


def test_token_correct_returns_200(running_hub):
    hub, received = running_hub
    _, port = hub.bound_address
    assert _post(port, "/msg/demo/cookie", token="test-secret", body=b"hello") == 200
    assert received == [("cookie", "hello")]
