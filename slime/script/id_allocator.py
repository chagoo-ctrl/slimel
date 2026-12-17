"""脚本设置编号分配器：管理 20000~40000 编号池的分配与回收。

分配策略（弹性连续槽位）
------------------------
- 每个脚本分配一段**连续**编号，默认槽位 50 个；脚本内第 i 个配置项
  编号 = ``base_id + i``。
- 同一 ``script_id`` 重复加载时复用原 ``base_id``，保证编号跨重启稳定。
- 脚本声明的配置项数量超过当前槽位时，:meth:`ensure_capacity` 自动扩容：
  优先原地向高地址扩展（编号不变），无法原地扩展时整体搬迁（base_id
  变化，调用方据此重建 Spec；配置值按 key 存储，不受编号变化影响）。
  槽位只扩不缩，避免配置项减少时编号抖动。
- 卸载脚本时整段回收，归还空闲池并与相邻空闲区间合并，供新脚本复用。
- 分配状态持久化到 ``_allocator.json``；状态文件损坏时可由 manager 以
  当前活跃脚本集合调用 :meth:`rebuild` 恢复。

空闲区间用 ``[{"start": int, "end": int}, ...]`` 表示，``end`` 为闭区间端点。
"""
import json
import logging
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


class IDAllocationError(RuntimeError):
    """编号分配失败（空间不足 / 状态异常等）。"""


@dataclass
class Allocation:
    """单个脚本的编号段分配记录。"""
    base_id: int
    slot_size: int
    allocated_at: str = ""


class SettingIDAllocator:
    MIN_ID = 20000
    MAX_ID = 40000
    DEFAULT_SLOT = 50

    def __init__(self, state_file, min_id=None, max_id=None, default_slot=None):
        self.state_file = Path(state_file)
        # 允许构造时覆盖范围（测试用），否则用类默认
        if min_id is not None:
            self.MIN_ID = min_id
        if max_id is not None:
            self.MAX_ID = max_id
        if default_slot is not None:
            self.DEFAULT_SLOT = default_slot
        self.allocations = {}    # script_id -> Allocation
        self.free_ranges = []    # [{"start": int, "end": int}]
        self._load()

    # ==================== 分配 ====================
    def allocate(self, script_id, slot_size=None):
        """为脚本分配编号段，返回 base_id。

        - 已分配过同一 script_id：复用原 base_id（槽位需求变化时沿用原槽位并告警）。
        - 空闲区间从低地址优先分配（first-fit），保证编号尽量紧凑。
        - 空间不足抛 :class:`IDAllocationError`。
        """
        if slot_size is None:
            slot_size = self.DEFAULT_SLOT
        if slot_size <= 0:
            raise IDAllocationError(f"槽位大小必须为正数，收到 {slot_size}")

        existing = self.allocations.get(script_id)
        if existing is not None:
            if existing.slot_size != slot_size:
                logger.warning(
                    "[script:%s] 声明槽位 %d 与已分配槽位 %d 不一致，沿用已分配槽位",
                    script_id, slot_size, existing.slot_size)
            return existing.base_id

        for idx, fr in enumerate(self.free_ranges):
            avail = fr["end"] - fr["start"] + 1
            if avail >= slot_size:
                base_id = fr["start"]
                if avail == slot_size:
                    self.free_ranges.pop(idx)
                else:
                    fr["start"] += slot_size
                self.allocations[script_id] = Allocation(
                    base_id=base_id, slot_size=slot_size,
                    allocated_at=datetime.now().isoformat(timespec="seconds"))
                self._save()
                logger.debug("分配编号段 %d~%d 给 %s",
                             base_id, base_id + slot_size - 1, script_id)
                return base_id

        raise IDAllocationError(
            f"编号池空间不足，无法为脚本 {script_id!r} 分配 {slot_size} 个编号；"
            f"当前空闲区间：{self.free_ranges}")

    def ensure_capacity(self, script_id, needed_size):
        """保证脚本拥有至少 ``needed_size`` 个连续槽位。

        返回 ``(base_id, relocated)``：
        - 从未分配：等价于 :meth:`allocate`，``relocated=False``；
        - 已分配且现有槽位 **不少于** 需求：原样沿用（槽位只扩不缩，
          避免脚本减少配置项时编号抖动），``relocated=False``；
        - 已分配但槽位不足：优先**原地向高地址扩展**（紧邻空闲段覆盖
          缺口即可，编号不变）；原地失败则回收旧段后 first-fit 重新
          分配，此时 ``base_id`` 可能变化、``relocated=True``，调用方
          需按新 base_id 重建 SettingSpec（配置值按 key 存储，不受影响）。

        空间整体不足时抛 :class:`IDAllocationError`。
        """
        if needed_size is None:
            needed_size = self.DEFAULT_SLOT
        if needed_size <= 0:
            raise IDAllocationError(
                f"槽位大小必须为正数，收到 {needed_size}")
        existing = self.allocations.get(script_id)
        if existing is None:
            return self.allocate(script_id, needed_size), False
        old_base, old_size = existing.base_id, existing.slot_size
        if needed_size <= old_size:
            # 只扩不缩：需求收缩时沿用原槽位
            if needed_size != old_size:
                logger.debug(
                    "[script:%s] 需求槽位 %d 小于已分配 %d，沿用原槽位",
                    script_id, needed_size, old_size)
            return old_base, False
        if self._expand_in_place(script_id, old_base, old_size, needed_size):
            return old_base, False
        # 原地扩展失败：回收旧段后整体搬迁（可能分回原段，此时视为未搬迁）
        logger.warning("[script:%s] 槽位 %d 不足、后方无连续空间，"
                       "尝试整体搬迁到可容纳 %d 槽的位置",
                       script_id, old_size, needed_size)
        self.reclaim(script_id)
        new_base = self.allocate(script_id, needed_size)
        return new_base, new_base != old_base

    def _expand_in_place(self, script_id, base_id, old_size, new_size):
        """尝试原地向高地址把槽位从 old_size 扩到 new_size，成功返回 True。"""
        want_start = base_id + old_size
        want_end = base_id + new_size - 1
        if (base_id < self.MIN_ID or want_end > self.MAX_ID
                or want_start > want_end):
            return False
        for idx, fr in enumerate(self.free_ranges):
            if fr["start"] <= want_start and fr["end"] >= want_end:
                # 缺口 [want_start, want_end] 完整落在该空闲段内，切分剩余
                leftovers = []
                if fr["start"] < want_start:
                    leftovers.append(
                        {"start": fr["start"], "end": want_start - 1})
                if want_end < fr["end"]:
                    leftovers.append(
                        {"start": want_end + 1, "end": fr["end"]})
                self.free_ranges[idx:idx + 1] = leftovers
                self.allocations[script_id] = Allocation(
                    base_id=base_id, slot_size=new_size,
                    allocated_at=datetime.now().isoformat(timespec="seconds"))
                self._save()
                logger.info("[script:%s] 槽位原地扩展 %d→%d（编号 %d~%d 不变）",
                            script_id, old_size, new_size, base_id,
                            base_id + new_size - 1)
                return True
        return False

    def _force_allocate_at(self, script_id, base_id, slot_size):
        """在指定 base_id 处挖空分配（rebuild 保留原编号用）。

        目标区间必须完整落在某个空闲区间内；否则回退到普通 first-fit 分配。
        """
        end = base_id + slot_size - 1
        if base_id < self.MIN_ID or end > self.MAX_ID or base_id > end:
            return self.allocate(script_id, slot_size)

        new_free = []
        hit = False
        for fr in self.free_ranges:
            if not hit and fr["start"] <= base_id and end <= fr["end"]:
                # 目标段落在该空闲区间内，切成左右两段
                if fr["start"] < base_id:
                    new_free.append({"start": fr["start"], "end": base_id - 1})
                if end < fr["end"]:
                    new_free.append({"start": end + 1, "end": fr["end"]})
                hit = True
            else:
                new_free.append(fr)
        if not hit:
            return self.allocate(script_id, slot_size)

        self.free_ranges = new_free
        self.allocations[script_id] = Allocation(
            base_id=base_id, slot_size=slot_size,
            allocated_at=datetime.now().isoformat(timespec="seconds"))
        return base_id

    # ==================== 回收 ====================
    def reclaim(self, script_id):
        """回收脚本编号段，归还空闲池并合并相邻区间。脚本不存在时静默返回。"""
        alloc = self.allocations.pop(script_id, None)
        if alloc is None:
            return
        start, end = alloc.base_id, alloc.base_id + alloc.slot_size - 1
        self.free_ranges.append({"start": start, "end": end})
        self._merge_free_ranges()
        self._save()
        logger.info("脚本 %s 编号段 %d~%d 已回收", script_id, start, end)

    def _merge_free_ranges(self):
        """合并相邻/重叠的空闲区间，保持紧凑有序。"""
        if not self.free_ranges:
            return
        self.free_ranges.sort(key=lambda r: r["start"])
        merged = [dict(self.free_ranges[0])]
        for fr in self.free_ranges[1:]:
            last = merged[-1]
            if fr["start"] <= last["end"] + 1:
                last["end"] = max(last["end"], fr["end"])
            else:
                merged.append(dict(fr))
        self.free_ranges = merged

    # ==================== 查询 ====================
    def get_base_id(self, script_id):
        alloc = self.allocations.get(script_id)
        return alloc.base_id if alloc else None

    def is_allocated(self, script_id):
        return script_id in self.allocations

    def get_allocation(self, script_id):
        return self.allocations.get(script_id)

    def remaining_slots(self):
        """按默认槽位估算还能容纳多少个脚本。"""
        total_free = sum(r["end"] - r["start"] + 1 for r in self.free_ranges)
        return total_free // self.DEFAULT_SLOT

    # ==================== 校验 / 重建 ====================
    def validate(self):
        """校验分配状态，返回错误信息列表（空列表表示正常）。"""
        errors = []
        for sid, alloc in self.allocations.items():
            end = alloc.base_id + alloc.slot_size - 1
            if alloc.base_id < self.MIN_ID or end > self.MAX_ID:
                errors.append(f"{sid} 编号段 {alloc.base_id}~{end} 越界")
        intervals = sorted(
            ((a.base_id, a.base_id + a.slot_size - 1, sid)
             for sid, a in self.allocations.items()),
            key=lambda x: x[0])
        for i in range(1, len(intervals)):
            prev_end = intervals[i - 1][1]
            cur_start = intervals[i][0]
            if cur_start <= prev_end:
                errors.append(
                    f"编号段重叠：{intervals[i - 1][2]} 与 {intervals[i][2]}")
        return errors

    def rebuild(self, active_script_ids, slot_sizes=None):
        """以当前活跃脚本集合为准重建分配表。

        - 活跃脚本尽量保留原 base_id（按原编号顺序在指定位置挖空恢复）；
        - 不在活跃集合中的旧分配一律回收；
        - 旧记录中没有的全新脚本走普通 first-fit 分配。

        参数
        ----
        active_script_ids : Iterable[str]
            当前实际加载成功的脚本 id 集合。
        slot_sizes : dict|None
            ``{script_id: 实际需要槽位}``（应按合法配置项数量计算），
            新脚本与扩容脚本都以此为准；缺省用旧记录槽位或 DEFAULT_SLOT。
            原位置容纳不下扩容段时自动回退 first-fit 搬迁。
        """
        slot_sizes = slot_sizes or {}
        old = dict(self.allocations)
        self.allocations = {}
        self.free_ranges = [{"start": self.MIN_ID, "end": self.MAX_ID}]

        # 第一轮：旧记录中存在的活跃脚本，按原 base_id 恢复
        retained = [sid for sid in active_script_ids if sid in old]
        retained.sort(key=lambda sid: old[sid].base_id)
        for sid in retained:
            size = slot_sizes.get(sid, old[sid].slot_size)
            self._force_allocate_at(sid, old[sid].base_id, size)

        # 第二轮：旧记录中没有的全新脚本，顺序分配
        for sid in active_script_ids:
            if sid not in self.allocations:
                self.allocate(sid, slot_sizes.get(sid, self.DEFAULT_SLOT))

        self._merge_free_ranges()
        self._save()
        logger.info("编号分配表已按 %d 个活跃脚本重建", len(self.allocations))
        return self.allocations

    # ==================== 持久化 ====================
    def _load(self):
        if not self.state_file.exists():
            self.free_ranges = [{"start": self.MIN_ID, "end": self.MAX_ID}]
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
            rng = data.get("range", {})
            self.MIN_ID = int(rng.get("min", self.MIN_ID))
            self.MAX_ID = int(rng.get("max", self.MAX_ID))
            self.allocations = {
                sid: Allocation(**info)
                for sid, info in data.get("allocations", {}).items()
            }
            free = data.get("free_ranges")
            if free:
                self.free_ranges = [
                    {"start": int(r["start"]), "end": int(r["end"])}
                    for r in free
                ]
                self._merge_free_ranges()
            else:
                self.free_ranges = [{"start": self.MIN_ID, "end": self.MAX_ID}]

            errors = self.validate()
            if errors:
                logger.error("编号分配状态校验失败：%s；重置为全空闲，"
                             "等待 manager 以活跃脚本重建", errors)
                self.allocations = {}
                self.free_ranges = [{"start": self.MIN_ID, "end": self.MAX_ID}]
        except Exception as exc:
            logger.error("编号分配状态文件读取失败（%s），重置为全空闲", exc)
            self.allocations = {}
            self.free_ranges = [{"start": self.MIN_ID, "end": self.MAX_ID}]

    def _save(self):
        """原子写入：先写 .tmp 再 replace，避免写一半进程退出导致状态损坏。"""
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "range": {"min": self.MIN_ID, "max": self.MAX_ID},
            "default_slot_size": self.DEFAULT_SLOT,
            "allocations": {
                sid: asdict(alloc) for sid, alloc in self.allocations.items()
            },
            "free_ranges": self.free_ranges,
        }
        tmp = self.state_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        tmp.replace(self.state_file)
