"""语义化版本：core 用 x.y.z；脚本允许 x.y（如 lan_printer_fabric 1.11）。"""

from __future__ import annotations

import re

_VER = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")
_REQ = re.compile(r"^>=\s*(\d+)\.(\d+)(?:\.(\d+))?$")


def parse_version(text: str, allow_short: bool = False) -> tuple[int, int, int]:
    m = _VER.match(str(text or "").strip())
    if not m:
        raise ValueError(f"非法版本号：{text!r}（接受 x.y 或 x.y.z）")
    major, minor, patch = m.groups()
    if patch is None and not allow_short:
        raise ValueError(f"非法版本号：{text!r}（core 只接受 x.y.z）")
    return int(major), int(minor), int(patch or 0)


def is_newer(remote: str, local: str) -> bool:
    return parse_version(remote, True) > parse_version(local, True)


def satisfies(version: str, requires: str | None) -> bool:
    if not requires:
        return True
    m = _REQ.match(str(requires).strip())
    if not m:
        raise ValueError(f"非法版本约束：{requires!r}（接受 >=x.y 或 >=x.y.z）")
    major, minor, patch = m.groups()
    floor = (int(major), int(minor), int(patch or 0))
    return parse_version(version, True) >= floor
