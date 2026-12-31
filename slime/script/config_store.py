"""脚本配置存储：每个脚本一个 JSON 文件，按 local_key 存储配置值。

与核心 :class:`~slime.config.SlimeConfig` 完全解耦：

- ``pyproject.toml`` 中的 ``default`` 是脚本出厂默认值（随脚本分发，只读）；
- ``script_configs/{script_id}.json`` 是用户的个性化覆盖（运行时可写）；
- 配置值按 **local_key** 存储（不是按编号），因此即使脚本卸载重装后编号段
  被重新分配、base_id 变化，配置值依然正确对应。

文件结构::

    {
      "_meta": {"script_id": ..., "base_id": 20000, "enabled": true, ...},
      "follow_speed": 2.0,
      "arrive_ripple": false
    }

写入采用「标记脏 + 限流落盘」：脚本每帧写配置不会产生频繁磁盘 IO，
主循环定期调用 :meth:`flush`、程序退出时也应调用一次。
"""

import json
import logging
import time
from pathlib import Path

logger = logging.getLogger(__name__)

META_KEY = "_meta"
# 限流落盘最小间隔（秒）
SAVE_DEBOUNCE = 1.0


class ScriptConfigView:
    """绑定了固定 script_id 的配置视图，供脚本内部简洁访问自身配置。

    脚本无需在每次 get/set 时重复书写自己的 id::

        cfg = ctx.script_cfg.view("my_script")
        v = cfg.get("interval", 1.5)
        cfg.set("interval", 2.0)
    """

    __slots__ = ("_store", "_script_id")

    def __init__(self, store, script_id):
        self._store = store
        self._script_id = script_id

    def get(self, key, default=None):
        return self._store.get(self._script_id, key, default)

    def set(self, key, value):
        self._store.set(self._script_id, key, value)

    def all(self):
        return self._store.get_all(self._script_id)


class ScriptConfigStore:
    def __init__(self, config_dir):
        self.config_dir = Path(config_dir)
        self.config_dir.mkdir(parents=True, exist_ok=True)
        self._cache = {}  # script_id -> dict（含 _meta）
        self._dirty = set()  # 待落盘的 script_id
        self._last_flush = 0.0

    # ==================== 路径 ====================
    def _path(self, script_id):
        return self.config_dir / f"{self._safe_name(script_id)}.json"

    @staticmethod
    def _safe_name(script_id):
        """防止 script_id 含路径分隔符导致路径穿越。"""
        return "".join(c if c.isalnum() or c in "-_" else "_" for c in script_id)

    # ==================== 加载 ====================
    def load(self, script_id):
        """加载脚本配置到缓存并返回 dict。文件不存在则返回空 dict。"""
        path = self._path(script_id)
        if not path.exists():
            self._cache[script_id] = {}
            return self._cache[script_id]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("配置文件根节点必须是 JSON 对象")
            self._cache[script_id] = data
        except Exception as exc:
            # 文件损坏：备份为 .bak 后用空配置重建，不阻断脚本加载
            bak = path.with_suffix(".json.bak")
            logger.error("脚本 %s 配置文件损坏（%s），备份到 %s 后重建", script_id, exc, bak.name)
            try:
                path.replace(bak)
            except OSError:
                pass
            self._cache[script_id] = {}
        return self._cache[script_id]

    # ==================== 读写 ====================
    def get(self, script_id, key, default=None):
        """读取单个配置值；未加载时自动加载。"""
        data = self._cache.get(script_id)
        if data is None:
            data = self.load(script_id)
        return data.get(key, default)

    def set(self, script_id, key, value):
        """写入单个配置值并标记脏（限流落盘，不立即写磁盘）。"""
        data = self._cache.get(script_id)
        if data is None:
            data = self.load(script_id)
        data[key] = value
        self._dirty.add(script_id)

    def get_all(self, script_id):
        """返回脚本全部用户配置（剔除 _meta 的副本）。"""
        data = self._cache.get(script_id)
        if data is None:
            data = self.load(script_id)
        return {k: v for k, v in data.items() if k != META_KEY}

    def view(self, script_id):
        """返回绑定该 script_id 的 :class:`ScriptConfigView`。"""
        return ScriptConfigView(self, script_id)

    def set_meta(self, script_id, meta):
        data = self._cache.setdefault(script_id, {})
        data[META_KEY] = dict(meta)
        self._dirty.add(script_id)

    def get_meta(self, script_id):
        data = self._cache.get(script_id) or {}
        meta = data.get(META_KEY, {})
        return dict(meta) if isinstance(meta, dict) else {}

    # ==================== 默认值初始化 ====================
    def init_defaults(self, script_id, defaults, meta=None, save=True):
        """用出厂默认值补全缺失配置项。

        - 已存在的 key 不覆盖（保留用户设置）；
        - 脚本升级新增的 key 用 default 补全；
        - ``defaults`` 中值为 None 的项跳过（表示该配置无出厂默认）。

        返回补全后的完整配置 dict（含 _meta）。
        """
        data = self._cache.get(script_id)
        if data is None:
            data = self.load(script_id)
        changed = False
        for key, default in defaults.items():
            if key not in data and default is not None:
                data[key] = default
                changed = True
        if meta is not None:
            data[META_KEY] = dict(meta)
            changed = True
        if changed and save:
            self.save(script_id)
        return data

    # ==================== 持久化 ====================
    def save(self, script_id):
        """立即把单个脚本配置原子落盘。"""
        data = self._cache.get(script_id)
        if data is None:
            return
        path = self._path(script_id)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        self._dirty.discard(script_id)

    def flush(self, force=False):
        """落盘所有脏数据。

        参数
        ----
        force : bool
            True=忽略限流立即写（程序退出时用）；False=距上次 flush 超过
            SAVE_DEBOUNCE 才写（主循环定期调用用）。
        """
        if not self._dirty:
            return
        now = time.time()
        if not force and (now - self._last_flush) < SAVE_DEBOUNCE:
            return
        for sid in list(self._dirty):
            try:
                self.save(sid)
            except OSError as exc:
                logger.error("脚本 %s 配置落盘失败：%s", sid, exc)
        self._last_flush = now

    def unload(self, script_id):
        """卸载脚本：先落盘残留脏数据，再清缓存。

        配置文件本身保留（编号回收策略 A：保留配置，便于重装后恢复）。
        """
        if script_id in self._dirty:
            try:
                self.save(script_id)
            except OSError as exc:
                logger.error("脚本 %s 卸载落盘失败：%s", script_id, exc)
        self._cache.pop(script_id, None)
        self._dirty.discard(script_id)

    def drop(self, script_id):
        """删除脚本时**永久清除**其配置文件与缓存（不同于 unload 的保留策略）。

        先落盘/丢弃残留，再删除磁盘上的 ``<script_id>.json``；失败只记日志，
        不把异常抛回删除链路（目录删除仍可继续）。
        """
        self.unload(script_id)
        path = self._path(script_id)
        try:
            if path.exists():
                path.unlink()
        except OSError as exc:
            logger.error("脚本 %s 配置删除失败：%s", script_id, exc)
