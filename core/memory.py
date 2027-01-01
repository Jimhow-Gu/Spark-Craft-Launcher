'''动态内存分配：参考 PCL 的 GetRam 分阶段算法，按可用内存与 Mod 数量计算。'''

from __future__ import annotations

import ctypes
from pathlib import Path

MOD_EXTENSIONS = {'.jar', '.zip', '.litemod'}
MOD_LOADERS = {'forge', 'neoforge', 'fabric', 'quilt', 'cleanroom'}


def memory_info_gb():
    '''返回 (总物理内存 GB, 可用物理内存 GB)。

    Windows 优先直接调用 kernel32，避免首次打开设置页时同步导入 psutil
    造成约 15ms 主线程阻塞；非 Windows 或调用失败再回退 psutil。
    '''

    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ('dwLength', ctypes.c_ulong),
                ('dwMemoryLoad', ctypes.c_ulong),
                ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong),
                ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong),
                ('ullAvailVirtual', ctypes.c_ulonglong),
                ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
            ]
        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status.ullTotalPhys / 1073741824.0, status.ullAvailPhys / 1073741824.0
    except Exception:
        pass
    try:
        import psutil
        mem = psutil.virtual_memory()
        return mem.total / 1073741824.0, mem.available / 1073741824.0
    except Exception:
        pass
    return 8.0, 4.0


def count_mods(mc_dir, version_id=''):
    """按启动器实际加载目录统计 Mod，并递归计算 JiJ 嵌套模块。"""

    base = Path(mc_dir)
    version_id = str(version_id or '').strip()
    dirs = []
    isolated = None
    if version_id:
        try:
            from core.config import ConfigManager
            settings = ConfigManager().get('version_settings', {}) or {}
            entry = settings.get(version_id, {}) or {}
            isolated = bool(entry.get('isolated')) if 'isolated' in entry else None
        except Exception:
            isolated = None
    if version_id and isolated is True:
        version_dir = base / 'versions' / version_id
        dirs.extend((version_dir / 'mods', version_dir / 'game' / 'mods'))
    elif version_id and isolated is False:
        dirs.append(base / 'mods')
    else:
        if version_id:
            version_dir = base / 'versions' / version_id
            dirs.extend((version_dir / 'mods', version_dir / 'game' / 'mods'))
        dirs.append(base / 'mods')
    seen = set()
    unique_dirs = []
    for directory in dirs:
        try:
            key = str(directory.resolve()).lower()
        except OSError:
            key = str(directory).lower()
        if key in seen:
            continue
        seen.add(key)
        if directory.is_dir():
            unique_dirs.append(directory)
    if unique_dirs:
        try:
            from core.mod_scan import scan_mod_ids
            ids = set()
            for directory in unique_dirs:
                ids |= scan_mod_ids(directory)
            if ids:
                from core.mod_scan import fabric_system_ids
                return len(ids | fabric_system_ids(ids))
        except Exception:
            pass
    # 没有可读 Jar 时才用整合包清单/顶层文件数量兜底。
    counts = []
    for directory in unique_dirs:
        try:
            counts.append(sum(
                1 for path in directory.rglob('*')
                if path.is_file()
                and path.suffix.lower() in MOD_EXTENSIONS
                and not path.name.lower().endswith(('.jar.disabled', '.litemod.disabled'))
            ))
        except OSError:
            continue
    if version_id:
        manifest = base / 'versions' / version_id / 'pmgl_pack.json'
        try:
            import json as _json
            data = _json.loads(manifest.read_text(encoding='utf-8'))
            files = data.get('files') if isinstance(data, dict) else None
            if isinstance(files, list):
                manifest_count = 0
                for item in files:
                    if not isinstance(item, dict):
                        continue
                    path = str(item.get('path') or '').replace(chr(92), '/').lower()
                    if path.startswith('mods/') and Path(path).suffix in MOD_EXTENSIONS:
                        manifest_count += 1
                counts.append(manifest_count)
        except (OSError, ValueError, TypeError):
            pass
    return max(counts) if counts else 0


def safe_memory_limit_mb():
    """返回为系统保留余量后的最大可用堆内存（MB）。

    过大的 -Xmx 会让 G1 管理超大堆并挤压系统内存，表现为周期性卡顿；
    这里最多分配 20GB，并为 Windows/其他程序至少保留约 2GB。
    """

    total_gb, _available_gb = memory_info_gb()
    limit = min(20 * 1024, int(max(1.0, total_gb - 2.0) * 1024))
    return max(1024, limit)

def auto_memory_gb(available_gb, mod_count, *, modable=False, optifine=False):
    '''PCL GetRam：阶段一 100%、阶段二 70%、阶段三 40%、阶段四 15%。'''

    available = max(0.0, float(available_gb))
    mods = max(0, int(mod_count))
    if modable:
        minimum = 0.5 + mods / 150.0
        target1 = 1.5 + mods / 90.0
        target2 = 2.7 + mods / 50.0
        target3 = 4.5 + mods / 25.0
    elif optifine:
        minimum, target1, target2, target3 = 0.5, 1.5, 3.0, 5.0
    else:
        minimum, target1, target2, target3 = 0.5, 1.5, 2.5, 4.0
    give = 0.0
    for delta, ratio in (
        (target1, 1.0),
        (target2 - target1, 0.7),
        (target3 - target2, 0.4),
        (target3, 0.15),
    ):
        give += min(available * ratio, delta)
        available -= delta / ratio
        if available < 0.1:
            break
    return max(give, minimum)


def recommended_ram_mb(mc_dir, version_id='', loader='', mod_count=None):
    total_gb, available_gb = memory_info_gb()
    if mod_count is None:
        mod_count = count_mods(mc_dir, version_id)
    loader = str(loader or '').lower()
    modable = bool(version_id) and (bool(mod_count) or loader in MOD_LOADERS)
    optifine = loader == 'optifine' or (not loader and 'optifine' in str(version_id).lower())
    give_gb = auto_memory_gb(available_gb, mod_count, modable=modable, optifine=optifine)
    safe_limit_mb = safe_memory_limit_mb()
    safe_limit_gb = safe_limit_mb / 1024.0
    # 整合包按 Mod 数量给一个基于总内存的下限，避免当前可用内存偏低时
    # 只分到 5G 左右，游戏加载到一半就 OOM。-Xmx 是上限，不会立刻占满。
    if modable:
        mods = max(0, int(mod_count))
        desired_gb = max(6.0, 5.5 + mods / 40.0)
        floor_gb = max(0.5, min(desired_gb, max(0.5, total_gb - 4.0)))
        give_gb = max(give_gb, floor_gb)
    elif optifine:
        give_gb = max(give_gb, min(4.0, max(0.5, total_gb - 4.0)))
    give_gb = min(give_gb, safe_limit_gb, max(0.5, total_gb - 0.5), 20.0)
    mb = min(int(round(give_gb * 1024)), safe_limit_mb)
    return max(512, mb)


__all__ = ['auto_memory_gb', 'count_mods', 'memory_info_gb', 'recommended_ram_mb', 'safe_memory_limit_mb']
