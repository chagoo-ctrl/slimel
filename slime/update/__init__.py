"""Slime 更新子系统：清单、日程、下载、校验、备份、安装、回滚。"""

from .manifest import Component, Manifest, parse_manifest
from .version import is_newer, parse_version, satisfies

__all__ = ["Component", "Manifest", "parse_manifest", "parse_version", "is_newer", "satisfies"]
