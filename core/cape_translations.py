"""从 GitHub 获取披风中文译名；失败时由调用方回退到 MC 原始英文名。

远程文件位于仓库的 ``data/cape_translations.json``，支持按披风 UUID
前 16 位或英文 alias 两种方式匹配。文件不可达、解析失败或缺少某项时
不会使用本地写死的旧译名，而是保留 Minecraft 返回的英文 alias。
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from core.net import HttpClient

logger = logging.getLogger('CapeTranslations')

REPO = 'Jimhow-Gu/Spark-Craft-Launcher'
CAPE_TRANSLATIONS_URL = (
    f'https://raw.githubusercontent.com/{REPO}/main/data/cape_translations.json'
)
# 优先 GitHub 原始地址获取最新文件，再尝试加速镜像和 jsDelivr。
CAPE_TRANSLATION_URLS = (
    CAPE_TRANSLATIONS_URL,
    'https://gh-proxy.com/' + CAPE_TRANSLATIONS_URL,
    f'https://cdn.jsdelivr.net/gh/{REPO}@main/data/cape_translations.json',
)


def normalize_cape_uuid(cape_id: str) -> str:
    return re.sub(r'[^0-9a-f]', '', str(cape_id or '').lower())


@dataclass
class CapeTranslations:
    uuid_names: dict[str, str] = field(default_factory=dict)
    alias_names: dict[str, str] = field(default_factory=dict)

    def lookup(self, cape_id: str = '', alias: str = '') -> str:
        normalized = normalize_cape_uuid(cape_id)
        if normalized:
            prefix = normalized[:16]
            name = self.uuid_names.get(prefix)
            if not name and len(normalized) > 16:
                for key, value in self.uuid_names.items():
                    if key and key in normalized:
                        name = value
                        break
            if name:
                return str(name).strip()
        key = str(alias or '').strip().lower()
        if key:
            return str(self.alias_names.get(key, '') or '').strip()
        return ''

    def __bool__(self):
        return bool(self.uuid_names or self.alias_names)


def _clean_name(value) -> str:
    text = str(value or '').strip()
    return text if text and text.lower() not in {'none', 'null'} else ''


def parse_cape_translations(payload) -> CapeTranslations:
    """解析远程 JSON；兼容 uuid_names/alias_names 与 capes 列表格式。"""

    result = CapeTranslations()
    if not isinstance(payload, dict):
        return result

    def add_uuid(key, value):
        name = _clean_name(value)
        normalized = normalize_cape_uuid(key)
        if normalized and name:
            result.uuid_names[normalized[:16]] = name

    def add_alias(key, value):
        name = _clean_name(value)
        alias = str(key or '').strip().lower()
        if alias and name:
            result.alias_names[alias] = name

    for section in ('uuid_names', 'uuids', 'uuid', 'uuid_map'):
        mapping = payload.get(section)
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                add_uuid(key, value)

    for section in ('alias_names', 'aliases', 'alias', 'alias_map'):
        mapping = payload.get(section)
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                add_alias(key, value)

    for section in ('capes', 'items', 'list'):
        entries = payload.get(section)
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            name = _clean_name(
                item.get('name')
                or item.get('zh')
                or item.get('translation')
                or item.get('translated_name')
                or item.get('chinese')
            )
            if not name:
                continue
            cape_uuid = (
                item.get('id') or item.get('uuid') or item.get('cape_id') or ''
            )
            alias = (
                item.get('alias') or item.get('english_name') or item.get('en') or ''
            )
            if str(cape_uuid or '').strip():
                add_uuid(cape_uuid, name)
            if str(alias or '').strip():
                add_alias(alias, name)

    # 兼容直接使用“alias -> 中文名”的平铺映射。
    if not result:
        for key, value in payload.items():
            if key in {'schema', 'updated', 'version', 'name', 'description'}:
                continue
            if not isinstance(value, str):
                continue
            if re.fullmatch(r'[0-9a-fA-F-]{32,36}', str(key or '').strip()):
                add_uuid(key, value)
            else:
                add_alias(key, value)
    return result


def cape_translation_cache_path() -> Path | None:
    try:
        from core.paths import scl_dir
        return Path(scl_dir()) / 'cache' / 'cape_translations.json'
    except Exception:
        return None


def load_cached_cape_translations(cache_path=None) -> CapeTranslations:
    target = Path(cache_path) if cache_path is not None else cape_translation_cache_path()
    if target is None:
        return CapeTranslations()
    try:
        if not target.is_file():
            return CapeTranslations()
        payload = json.loads(target.read_text(encoding='utf-8'))
    except Exception as exc:
        logger.debug('读取披风翻译缓存失败 %s: %s', target, exc)
        return CapeTranslations()
    return parse_cape_translations(payload)


def save_cached_cape_translations(translations, cache_path=None) -> bool:
    if not translations:
        return False
    target = Path(cache_path) if cache_path is not None else cape_translation_cache_path()
    if target is None:
        return False
    payload = {
        'schema': 1,
        'uuid_names': dict(translations.uuid_names),
        'alias_names': dict(translations.alias_names),
    }
    tmp = target.with_name(target.name + '.tmp')
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )
        os.replace(tmp, target)
        return True
    except Exception as exc:
        logger.debug('写入披风翻译缓存失败 %s: %s', target, exc)
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        return False


def fetch_cape_translations(timeout=3.0, urls=None, cache_path=None) -> CapeTranslations:
    """每次从 GitHub 重新下载译名；全部失败时回退上一次成功缓存。"""

    candidates = tuple(urls or CAPE_TRANSLATION_URLS)
    if not candidates:
        return load_cached_cape_translations(cache_path)
    client = HttpClient(timeout=max(1.0, float(timeout)), retries=1)
    # 每次刷新都强制绕过 HTTP/CDN 缓存，确保拿到 GitHub 上的最新翻译文件。
    stamp = time.time_ns()
    headers = {
        'Cache-Control': 'no-cache, no-store, max-age=0',
        'Pragma': 'no-cache',
    }
    try:
        for url in candidates:
            try:
                separator = '&' if '?' in url else '?'
                fresh_url = f'{url}{separator}_={stamp}'
                payload = client.get_json(
                    fresh_url,
                    headers=headers,
                    timeout=max(1.0, float(timeout)),
                )
                parsed = parse_cape_translations(payload)
                if parsed:
                    save_cached_cape_translations(parsed, cache_path)
                    return parsed
                logger.debug('披风翻译文件为空: %s', url)
            except Exception as exc:
                logger.debug('获取披风翻译失败 %s: %s', url, exc)
    finally:
        try:
            client.close()
        except Exception:
            pass
    cached = load_cached_cape_translations(cache_path)
    if cached:
        logger.info('披风翻译下载失败，使用本地缓存')
        return cached
    return CapeTranslations()


__all__ = [
    'CAPE_TRANSLATIONS_URL', 'CAPE_TRANSLATION_URLS', 'CapeTranslations',
    'cape_translation_cache_path', 'fetch_cape_translations',
    'load_cached_cape_translations', 'normalize_cape_uuid',
    'parse_cape_translations', 'save_cached_cape_translations',
]
