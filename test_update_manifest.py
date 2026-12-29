"""更新清单/版本纯逻辑测试。"""

from __future__ import annotations

import json

from slime.update.manifest import ManifestError, parse_manifest
from slime.update.version import is_newer, parse_version, satisfies


def _manifest(**over):
    core = {
        "id": "core",
        "version": "0.1.33",
        "url": "https://sagehuang.com/software/slime/slime_versions/slime-0.1.33.zip.enc",
        "sha256": "a" * 64,
        "size": 100,
        "plain_sha256": "b" * 64,
        "plain_size": 200,
        "encrypted": True,
        "package_format": "aes-gcm-v1",
        "requires_slimel": ">=0.1.28",
        "restart": "core",
    }
    core.update(over.pop("core", {}))
    data = {"schema": 1, "channel": "stable", "generated_at": "2026-12-10T00:00:00+08:00", "core": core, "scripts": []}
    data.update(over)
    return data


def main() -> int:
    failures = []

    def check(name, ok, detail=""):
        print(("  [PASS] " if ok else "  [FAIL] ") + name + (f"：{detail}" if detail and not ok else ""))
        if not ok:
            failures.append(name)

    check("版本三元组", parse_version("0.1.33") == (0, 1, 33))
    check("0.1.9 < 0.1.32", not is_newer("0.1.9", "0.1.32"))
    check("0.1.33 > 0.1.32", is_newer("0.1.33", "0.1.32"))
    check(">= 约束", satisfies("0.1.33", ">=0.1.28") and not satisfies("0.1.27", ">=0.1.28"))
    try:
        parse_version("0.1")
        check("拒绝两段版本", False)
    except ValueError:
        check("拒绝两段版本", True)

    m = parse_manifest(json.dumps(_manifest()).encode())
    check("清单 core", m.core.id == "core" and m.core.version == "0.1.33")
    check("密文/明文字段", m.core.encrypted and m.core.plain_sha256 == "b" * 64)
    check("未撤销", not m.is_revoked("core", "0.1.33"))

    try:
        parse_manifest(json.dumps(_manifest(core={"url": "http://sagehuang.com/x"})).encode())
        check("拒绝 http", False)
    except ManifestError:
        check("拒绝 http", True)
    try:
        parse_manifest(json.dumps(_manifest(core={"sha256": "x"})).encode())
        check("拒绝坏 sha", False)
    except ManifestError:
        check("拒绝坏 sha", True)
    try:
        parse_manifest(json.dumps(_manifest(schema=2)).encode())
        check("拒绝未知 schema", False)
    except ManifestError:
        check("拒绝未知 schema", True)

    m2 = parse_manifest(json.dumps(_manifest(revoked=[{"id": "core", "version": "0.1.31", "reason": "bad"}])).encode())
    check("撤销表", m2.is_revoked("core", "0.1.31") and not m2.is_revoked("core", "0.1.33"))

    print("\n===== 更新清单测试：%d 通过 / %d 失败 =====" % (12 - len(failures), len(failures)))
    assert not failures, failures
    return 0


def test_test_update_manifest():
    main()
