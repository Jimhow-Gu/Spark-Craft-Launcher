"""从 GitHub 获取披风中文译名；失败时由调用方回退到 MC 原始英文名。

远程文件位于仓库的 ``data/cape_translations.json``，支持按披风 UUID
前 16 位或英文 alias 两种方式匹配。文件不可达、解析失败或缺少某项时
不会使用本地写死的旧译名，而是保留 Minecraft 返回的英文 alias。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from core.net import HttpClient

logger = logging.getLogger('CapeTranslations')

REPO = 'Jimhow-Gu/Spark-Craft-Launcher'
CAPE_TRANSLATIONS_URL = (
    f'https://raw.githubusercontent.com/{REPO}/main/data/cape_translations.json'
)
# 依次尝试加速镜像、jsDelivr 和 GitHub 原始地址；全部失败视为获取失败。
CAPE_TRANSLATION_URLS = (
    'https://gh-proxy.com/' + CAPE_TRANSLATIONS_URL,
    f'https://cdn.jsdelivr.net/gh/{REPO}@main/data/cape_translations.json',
    CAPE_TRANSLATIONS_URL,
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


def fetch_cape_translations(timeout=3.0, urls=None) -> CapeTranslations:
    """从 GitHub 获取译名；任何网络/解析失败都返回空翻译（调用方用英文名）。"""

    candidates = tuple(urls or CAPE_TRANSLATION_URLS)
    if not candidates:
        return CapeTranslations()
    client = HttpClient(timeout=max(1.0, float(timeout)), retries=1)
    try:
        for url in candidates:
            try:
                payload = client.get_json(url, timeout=max(1.0, float(timeout)))
                parsed = parse_cape_translations(payload)
                if parsed:
                    return parsed
                logger.debug('披风翻译文件为空: %s', url)
            except Exception as exc:
                logger.debug('获取披风翻译失败 %s: %s', url, exc)
    finally:
        try:
            client.close()
        except Exception:
            pass
    return CapeTranslations()


__all__ = [
    'CAPE_TRANSLATIONS_URL', 'CAPE_TRANSLATION_URLS', 'CapeTranslations',
    'fetch_cape_translations', 'normalize_cape_uuid',
    'parse_cape_translations',
]
