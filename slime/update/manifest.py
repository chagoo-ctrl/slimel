"""更新清单模型与解析。"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from .version import parse_version, satisfies

_SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")
_ALLOWED_HOSTS = {"sagehuang.com", "www.sagehuang.com"}


class ManifestError(ValueError):
    pass


def _need(data: dict[str, Any], key: str) -> Any:
    if key not in data:
        raise ManifestError(f"缺少字段：{key}")
    return data[key]


def _check_url(url: str) -> None:
    u = urlparse(str(url or ""))
    if u.scheme != "https" or not u.netloc:
        raise ManifestError(f"更新地址必须是 https：{url!r}")
    if u.hostname not in _ALLOWED_HOSTS:
        raise ManifestError(f"更新地址主机不在允许列表：{u.hostname!r}")


def _check_sha(value: str, field_name: str) -> None:
    if not _SHA256.match(str(value or "")):
        raise ManifestError(f"{field_name} 必须是 64 位十六进制")


@dataclass(frozen=True)
class Component:
    id: str
    version: str
    url: str
    sha256: str
    size: int
    signature: str | None = None
    requires_slimel: str | None = None
    restart: str = "core"
    notes: str = ""
    plain_sha256: str = ""
    plain_size: int = 0
    encrypted: bool = False
    package_format: str = "zip"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Component":
        cid = str(_need(data, "id"))
        if not cid:
            raise ManifestError("component.id 不能为空")
        version = str(_need(data, "version"))
        parse_version(version, allow_short=(cid != "core"))
        url = str(_need(data, "url"))
        _check_url(url)
        sha = str(_need(data, "sha256"))
        _check_sha(sha, "sha256")
        size = int(_need(data, "size"))
        if size < 0:
            raise ManifestError("size 不能为负")
        plain_sha = str(data.get("plain_sha256") or "")
        if plain_sha:
            _check_sha(plain_sha, "plain_sha256")
        plain_size = int(data.get("plain_size") or 0)
        encrypted = bool(data.get("encrypted", False))
        package_format = str(data.get("package_format") or ("aes-gcm-v1" if encrypted else "zip"))
        if package_format not in ("zip", "aes-gcm-v1"):
            raise ManifestError(f"不支持的 package_format：{package_format}")
        if encrypted and package_format != "aes-gcm-v1":
            raise ManifestError("encrypted=true 时 package_format 必须是 aes-gcm-v1")
        requires = data.get("requires_slimel")
        if requires:
            satisfies(version, str(requires))  # 只校验格式
        restart = str(data.get("restart") or ("reload" if cid != "core" else "core"))
        if restart not in ("core", "reload", "none"):
            raise ManifestError(f"非法 restart：{restart!r}")
        return cls(
            id=cid,
            version=version,
            url=url,
            sha256=sha.lower(),
            size=size,
            signature=data.get("signature"),
            requires_slimel=requires,
            restart=restart,
            notes=str(data.get("notes") or ""),
            plain_sha256=plain_sha.lower(),
            plain_size=plain_size,
            encrypted=encrypted,
            package_format=package_format,
        )


@dataclass(frozen=True)
class Manifest:
    schema: int
    channel: str
    generated_at: str
    core: Component
    scripts: tuple[Component, ...] = field(default_factory=tuple)
    min_supported: str | None = None
    revoked: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    key_id: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Manifest":
        schema = int(_need(data, "schema"))
        if schema != 1:
            raise ManifestError(f"不支持的清单 schema：{schema}")
        core = Component.from_dict(dict(_need(data, "core")))
        if core.id != "core":
            raise ManifestError("core.id 必须是 'core'")
        scripts_raw = data.get("scripts") or []
        if not isinstance(scripts_raw, list):
            raise ManifestError("scripts 必须是数组")
        scripts = tuple(Component.from_dict(dict(x)) for x in scripts_raw)
        if any(x.id == "core" for x in scripts):
            raise ManifestError("scripts 中不能出现 core")
        revoked = tuple(data.get("revoked") or ())
        if not all(isinstance(x, dict) and x.get("id") and x.get("version") for x in revoked):
            raise ManifestError("revoked 元素必须包含 id/version")
        return cls(
            schema=schema,
            channel=str(data.get("channel") or "stable"),
            generated_at=str(data.get("generated_at") or ""),
            core=core,
            scripts=scripts,
            min_supported=data.get("min_supported"),
            revoked=revoked,
            key_id=data.get("key_id"),
        )

    def is_revoked(self, component_id: str, version: str) -> bool:
        return any(str(x.get("id")) == component_id and str(x.get("version")) == version for x in self.revoked)


def parse_manifest(data: bytes | str | dict[str, Any]) -> Manifest:
    if isinstance(data, dict):
        obj = data
    else:
        if isinstance(data, bytes):
            data = data.decode("utf-8-sig")
        try:
            obj = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ManifestError(f"清单 JSON 解析失败：{exc}") from exc
    if not isinstance(obj, dict):
        raise ManifestError("清单根节点必须是对象")
    return Manifest.from_dict(obj)
