"""从 GitHub 获取披风中文译名；失败时由调用方回退到 MC 原始英文名。

翻译文件直接使用“披风英文名 -> 中文名”的映射，不再依赖披风 UUID/id。
只在启动器启动后下载一次（更新启动器期间暂停，取消更新后继续）；
刷新/切换披风仅读取本地缓存，不重复联网下载。
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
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

_startup_lock = threading.Lock()
_startup_thread = None
_startup_started = False
_startup_pause_event = threading.Event()
_startup_pause_event.set()


def normalize_cape_uuid(cape_id: str) -> str:
    return re.sub(r'[^0-9a-f]', '', str(cape_id or '').lower())


def _normalize_alias(alias: str) -> str:
    return ' '.join(str(alias or '').strip().lower().split())


@dataclass
class CapeTranslations:
    uuid_names: dict[str, str] = field(default_factory=dict)
    alias_names: dict[str, str] = field(default_factory=dict)
    name_names: dict[str, str] = field(default_factory=dict)

    def lookup(self, cape_id: str = '', alias: str = '') -> str:
        # 直接按披风英文名匹配，不再用 UUID/id 确认。
        key = _normalize_alias(alias)
        if not key:
            return ''
        name = self.name_names.get(key) or self.alias_names.get(key)
        if name:
            return str(name).strip()
        return ''

    def __bool__(self):
        return bool(self.name_names or self.alias_names or self.uuid_names)


def _clean_name(value) -> str:
    text = str(value or '').strip()
    return text if text and text.lower() not in {'none', 'null'} else ''


def parse_cape_translations(payload) -> CapeTranslations:
    """解析翻译 JSON；支持英文名映射、names/alias_names 与旧 capes 格式。"""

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
        alias = _normalize_alias(key)
        if alias and name:
            result.name_names[alias] = name
            result.alias_names[alias] = name

    for section in ('names', 'translations', 'english_names', 'name_map'):
        mapping = payload.get(section)
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                add_alias(key, value)

    for section in ('alias_names', 'aliases', 'alias', 'alias_map'):
        mapping = payload.get(section)
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                add_alias(key, value)

    for section in ('uuid_names', 'uuids', 'uuid', 'uuid_map'):
        mapping = payload.get(section)
        if isinstance(mapping, dict):
            for key, value in mapping.items():
                add_uuid(key, value)

    for section in ('capes', 'items', 'list'):
        entries = payload.get(section)
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            name = _clean_name(
                item.get('zh')
                or item.get('translation')
                or item.get('translated_name')
                or item.get('chinese')
                or item.get('name')
            )
            if not name:
                continue
            alias = (
                item.get('alias')
                or item.get('english_name')
                or item.get('en')
                or item.get('name_en')
                or ''
            )
            cape_uuid = (
                item.get('id') or item.get('uuid') or item.get('cape_id') or ''
            )
            if str(alias or '').strip():
                add_alias(alias, name)
            if str(cape_uuid or '').strip():
                add_uuid(cape_uuid, name)

    # 支持顶层直接使用“英文名 -> 中文名”的平铺映射。
    skip_keys = {
        'schema', 'updated', 'version', 'name', 'description', 'names',
        'translations', 'english_names', 'name_map', 'alias_names',
        'aliases', 'alias', 'alias_map', 'uuid_names', 'uuids',
        'uuid', 'uuid_map', 'capes', 'items', 'list',
    }
    for key, value in payload.items():
        if key in skip_keys:
            continue
        if not isinstance(value, str):
            continue
        text_key = str(key or '').strip()
        if not text_key:
            continue
        if re.fullmatch(r'[0-9a-fA-F-]{32,36}', text_key):
            add_uuid(text_key, value)
        else:
            add_alias(text_key, value)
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
    aliases = {}
    for key, value in getattr(translations, 'name_names', {}).items():
        aliases[str(key)] = value
    for key, value in getattr(translations, 'alias_names', {}).items():
        aliases.setdefault(str(key), value)
    payload = {
        'schema': 2,
        'updated': time.strftime('%Y-%m-%d'),
        'alias_names': aliases,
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


def _wait_if_paused(pause_event):
    if pause_event is None:
        return
    while not pause_event.is_set():
        time.sleep(0.05)


def fetch_cape_translations(timeout=3.0, urls=None, cache_path=None,
                            pause_event=None) -> CapeTranslations:
    """下载一次披风译名；启动更新期间可通过 pause_event 暂停。"""

    candidates = tuple(urls or CAPE_TRANSLATION_URLS)
    if not candidates:
        return load_cached_cape_translations(cache_path)
    _wait_if_paused(pause_event)
    client = HttpClient(timeout=max(1.0, float(timeout)), retries=1)
    stamp = time.time_ns()
    headers = {
        'Cache-Control': 'no-cache, no-store, max-age=0',
        'Pragma': 'no-cache',
    }
    try:
        for url in candidates:
            _wait_if_paused(pause_event)
            try:
                separator = '&' if '?' in url else '?'
                fresh_url = f'{url}{separator}_={stamp}'
                payload = client.get_json(
                    fresh_url,
                    headers=headers,
                    timeout=max(1.0, float(timeout)),
                )
                _wait_if_paused(pause_event)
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


def start_startup_cape_translation_download(cache_path=None, timeout=3.0, urls=None):
    """启动器启动后仅在后端下载一次披风翻译文件；不会随刷新重复下载。"""

    global _startup_thread, _startup_started
    with _startup_lock:
        if _startup_started:
            return False
        _startup_started = True

    def _run():
        try:
            result = fetch_cape_translations(
                timeout=timeout,
                urls=urls,
                cache_path=cache_path,
                pause_event=_startup_pause_event,
            )
            if result:
                logger.info('披风翻译文件已更新')
        except Exception as exc:
            logger.debug('启动时下载披风翻译失败: %s', exc)

    thread = threading.Thread(
        target=_run, name='SCL-CapeTranslations', daemon=True
    )
    _startup_thread = thread
    thread.start()
    return True


def start_startup_download(*args, **kwargs):
    return start_startup_cape_translation_download(*args, **kwargs)


def pause_startup_download():
    _startup_pause_event.clear()


def resume_startup_download():
    _startup_pause_event.set()


def pause_cape_translation_download():
    pause_startup_download()


def resume_cape_translation_download():
    resume_startup_download()


def is_cape_translation_download_paused() -> bool:
    return not _startup_pause_event.is_set()


def wait_startup_download(timeout=None):
    thread = _startup_thread
    if thread is not None:
        thread.join(timeout=timeout)
        return not thread.is_alive()
    return True


def reset_startup_download_state():
    global _startup_thread, _startup_started
    with _startup_lock:
        _startup_started = False
        _startup_thread = None
    _startup_pause_event.set()


__all__ = [
    'CAPE_TRANSLATIONS_URL', 'CAPE_TRANSLATION_URLS', 'CapeTranslations',
    'cape_translation_cache_path', 'fetch_cape_translations',
    'load_cached_cape_translations', 'normalize_cape_uuid',
    'parse_cape_translations', 'save_cached_cape_translations',
    'start_startup_cape_translation_download', 'start_startup_download',
    'pause_startup_download', 'resume_startup_download',
    'pause_cape_translation_download', 'resume_cape_translation_download',
    'is_cape_translation_download_paused', 'wait_startup_download',
    'reset_startup_download_state',
]
