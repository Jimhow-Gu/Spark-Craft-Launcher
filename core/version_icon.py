"""版本 / 整合包图标解析。

规则：自己导入的整合包若带有整合包图标，优先显示整合包图标；只有在
整合包没有可用图标时，才回退到对应加载器图标或原版/快照图标。
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

ICON_FILES = {
    'release': 'Release.png',
    'snapshot': 'Snapshoot.png',
    'preview': 'CommandBlock.png',
    'fool': 'GoldBlock.png',
    'old': 'CobbleStone.png',
    'fabric': 'fabric.png',
    'forge': 'forge.png',
    'neoforge': 'neo_forge.png',
    'optifine': 'optifine.png',
}
LOADER_ICON_KEYS = frozenset(('fabric', 'forge', 'neoforge', 'optifine', 'quilt'))
PACK_ICON_CANDIDATES = (
    'icon.png', 'icon.jpg', 'icon.jpeg', 'icon.webp', 'icon.gif', 'icon.bmp',
    'icon.ico',
    'pack.png', 'pack.jpg', 'pack.jpeg', 'pack.webp', 'pack.gif', 'pack.bmp',
    'pack.ico',
    'pack_icon.png', 'pack_icon.jpg', 'packicon.png', 'packicon.jpg',
    'modpack.png', 'modpack.jpg', 'modpack_icon.png', 'modpack_icon.jpg',
    'logo.png', 'logo.jpg', 'logo.jpeg', 'logo.webp', 'logo.gif', 'logo.bmp',
    'thumbnail.png', 'thumbnail.jpg', 'thumbnail.webp',
    'avatar.png', 'avatar.jpg', 'favicon.ico', 'loading/logo.png',
)


@lru_cache(maxsize=512)
def _read_json_cached(path_text, mtime_ns, size):
    try:
        data = json.loads(Path(path_text).read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _read_json(path):
    path_text = str(path)
    try:
        stat = os.stat(path_text)
    except OSError:
        return {}
    return dict(_read_json_cached(path_text, stat.st_mtime_ns, stat.st_size))


def _version_dir(mc_dir, version_id):
    return Path(mc_dir) / 'versions' / str(version_id)


def _asset_path(name):
    try:
        from core.resources import asset_path
        return asset_path(name)
    except Exception:
        return Path(name)


def _safe_icon_file(version_dir, icon_name):
    text = str(icon_name or '').strip()
    if not text:
        return None
    candidate = Path(text)
    if candidate.is_absolute():
        return candidate if candidate.is_file() else None
    try:
        full = version_dir / candidate
        full.resolve().relative_to(version_dir.resolve())
    except (OSError, ValueError):
        return None
    return full if full.is_file() else None


def pack_icon_path(mc_dir, version_id):
    """返回版本目录里可用的整合包图标文件，没有则返回 None。"""

    version_dir = _version_dir(mc_dir, version_id)
    pack_meta = _read_json(version_dir / 'pmgl_pack.json')
    icon_name = str(pack_meta.get('icon') or '').strip()
    if icon_name:
        candidate = _safe_icon_file(version_dir, icon_name)
        if candidate is not None:
            return candidate
    for relative in PACK_ICON_CANDIDATES:
        path = version_dir / relative
        try:
            if path.is_file() and path.stat().st_size > 0:
                return path
        except OSError:
            continue
    return None


def _version_settings(config, version_id):
    if config is None:
        return {}
    try:
        settings = config.get('version_settings', {}) or {}
    except Exception:
        return {}
    value = settings.get(version_id, {}) if isinstance(settings, dict) else {}
    return value if isinstance(value, dict) else {}


def is_imported_pack(mc_dir, version_id, config=None):
    version_dir = _version_dir(mc_dir, version_id)
    pack_meta = _read_json(version_dir / 'pmgl_pack.json')
    if pack_meta:
        return True
    settings = _version_settings(config, version_id)
    return str(settings.get('category') or '').strip().lower() == 'modpack'


def _detect_loader(mc_dir, version_id, loader=''):
    text = str(loader or '').strip().lower()
    if text and text != 'optifine':
        return text
    version_dir = _version_dir(mc_dir, version_id)
    data = _read_json(version_dir / f'{version_id}.json')
    pack_meta = _read_json(version_dir / 'pmgl_pack.json')
    active = str(pack_meta.get('loader') or '').strip().lower()
    if not active:
        try:
            from core import version as version_core
            active = str(
                version_core.detect_version_loader(
                    version_id, data, version_dir, pack_meta
                ) or ''
            ).strip().lower()
        except Exception:
            active = ''
    if not active:
        hint = f"{data.get('inheritsFrom') or ''} {data.get('jar') or ''}".lower()
        for key in ('neoforge', 'forge', 'fabric', 'quilt', 'optifine'):
            if key in hint:
                active = key
                break
    if active == 'optifine':
        active = ''
    return active


def _asset_for_key(key, loader=''):
    value = str(key or '').strip().lower()
    if value == 'pack':
        return None
    filename = ICON_FILES.get(value)
    if not filename and value in ('quilt',):
        filename = ICON_FILES.get('fabric')
    if not filename and loader in ('quilt',):
        filename = ICON_FILES.get('fabric')
    if not filename:
        return None
    path = _asset_path(filename)
    return path if path.is_file() else None


def resolve_version_icon(mc_dir, version_id, config=None,
                         version_type='', loader=''):
    """解析版本图标路径。

    导入整合包自带图标时优先返回整合包图标（即使用户配置里遗留/默认了
    加载器图标）；没有整合包图标时再按设置项、加载器、版本类型回退。
    """

    mc_dir = Path(mc_dir)
    settings = _version_settings(config, version_id)
    icon_value = str(settings.get('icon') or 'auto').strip()
    icon_lower = icon_value.lower()

    # 明确选择的自定义图片文件优先。
    if icon_value and icon_lower not in ('auto', 'custom', 'pack'):
        candidate = Path(icon_value)
        try:
            if candidate.is_file():
                return candidate
        except OSError:
            pass

    pack_icon = pack_icon_path(mc_dir, version_id)
    imported_pack = is_imported_pack(mc_dir, version_id, config)

    # 导入整合包有自身图标时，加载器图标只能作为无图标时的回退。
    if imported_pack and pack_icon is not None:
        # 明确选择的非加载器内置图标（原版/快照等）仍尊重用户选择。
        if icon_lower in ICON_FILES and icon_lower not in LOADER_ICON_KEYS:
            chosen = _asset_for_key(icon_lower)
            if chosen is not None:
                return chosen
        return pack_icon

    # 设置项指定了明确内置图标（包括加载器图标）。
    if icon_lower in ICON_FILES:
        chosen = _asset_for_key(icon_lower)
        if chosen is not None:
            return chosen

    if pack_icon is not None:
        return pack_icon

    active_loader = _detect_loader(mc_dir, version_id, loader)
    if active_loader in ICON_FILES:
        chosen = _asset_for_key(active_loader)
        if chosen is not None:
            return chosen

    vtype = str(version_type or '').strip().lower()
    data = _read_json(_version_dir(mc_dir, version_id) / f'{version_id}.json')
    if not vtype:
        vtype = str(data.get('type') or '').strip().lower()
    kind = ''
    try:
        from core.version_classifier import classify_version
        kind = classify_version({
            'id': version_id,
            'type': vtype,
            'releaseTime': data.get('releaseTime') or '',
        })
    except Exception:
        kind = ''
    if kind in ('fool', 'old', 'preview'):
        chosen = _asset_for_key(kind)
        if chosen is not None:
            return chosen
    chosen = _asset_for_key('snapshot' if vtype == 'snapshot' else 'release')
    if chosen is not None:
        return chosen
    return None


def default_icon_value(mc_dir, version_id, config=None):
    """未设置图标时，返回设置页图标下拉框的默认选项值。"""

    mc_dir = Path(mc_dir)
    settings = _version_settings(config, version_id)
    category = str(settings.get('category') or '').strip().lower()
    if pack_icon_path(mc_dir, version_id) is not None and (
        is_imported_pack(mc_dir, version_id, config)
        or category == 'modpack'
    ):
        return 'pack'
    active_loader = _detect_loader(mc_dir, version_id)
    if active_loader in ICON_FILES:
        return active_loader
    if category == 'modpack':
        return 'release'
    version_dir = _version_dir(mc_dir, version_id)
    data = _read_json(version_dir / f'{version_id}.json')
    vtype = str(data.get('type') or 'release').strip().lower()
    try:
        from core.version_classifier import classify_version
        kind = classify_version({
            'id': version_id,
            'type': vtype,
            'releaseTime': data.get('releaseTime') or '',
        })
    except Exception:
        kind = ''
    if kind in ('fool', 'old'):
        return kind
    return 'snapshot' if vtype == 'snapshot' else 'release'


__all__ = [
    'ICON_FILES', 'LOADER_ICON_KEYS', 'PACK_ICON_CANDIDATES',
    'default_icon_value', 'is_imported_pack', 'pack_icon_path',
    'resolve_version_icon',
]
