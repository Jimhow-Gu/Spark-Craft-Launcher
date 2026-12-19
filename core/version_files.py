"""版本 JSON 与官方服务端文件的获取辅助。"""

from __future__ import annotations

from urllib.parse import quote

from core.config import ConfigManager
from core.downloading import (
    BMCLAPI, MOJANG_CDN, OPENBMCLAPI, client_urls,
    fetch_version_json, ordered_candidates, rewrite_mojang_url,
)
from core.net import DownloadError, HttpClient, sanitize_filename


def version_wiki_url(version_id: str) -> str:
    """返回该版本的 Minecraft Wiki 中文页面地址。"""

    value = str(version_id or '').strip()
    return 'https://zh.minecraft.wiki/w/Java版' + quote(value, safe='')


def _official_object_fallback(url: str) -> str:
    lowered = str(url or '').lower()
    if lowered.startswith('https://piston-data.mojang.com'):
        return MOJANG_CDN + url[len('https://piston-data.mojang.com'):]
    if lowered.startswith('https://launcher.mojang.com'):
        return MOJANG_CDN + url[len('https://launcher.mojang.com'):]
    return ''


def fetch_version_document(version_id: str, version_url: str = ''):
    """获取版本 JSON 字典；优先使用清单里的版本地址，失败后回退多源查找。"""

    version_id = str(version_id or '').strip()
    version_url = str(version_url or '').strip()
    if not version_id:
        raise DownloadError('版本名称为空')
    try:
        source = str(
            ConfigManager().get('file_download_source', 'auto') or 'auto'
        ).lower()
    except Exception:
        source = 'auto'
    http = HttpClient(timeout=12, retries=1)
    try:
        if version_url:
            mirrors = []
            for mirror in (BMCLAPI, OPENBMCLAPI):
                rewritten = rewrite_mojang_url(version_url, mirror)
                if rewritten and rewritten != version_url:
                    mirrors.append(rewritten)
            fallback_cdn = _official_object_fallback(version_url)
            candidates = ordered_candidates(
                [version_url, fallback_cdn], mirrors, source
            )
            for url in candidates:
                if not url:
                    continue
                try:
                    data = http.get_json(url, timeout=12)
                except Exception:
                    continue
                if isinstance(data, dict) and data.get('id'):
                    return data
            # 清单里的地址均不可用时，继续尝试完整的多源查找。
        try:
            data = fetch_version_json(version_id, http=http, timeout=12)
        except Exception as exc:
            raise DownloadError(f'获取版本 {version_id} 的 JSON 失败：{exc}') from exc
        if isinstance(data, dict) and data.get('id'):
            return data
        raise DownloadError(f'获取版本 {version_id} 的 JSON 失败：返回内容无效')
    finally:
        try:
            http.close()
        except Exception:
            pass


def client_jar_candidates(version_id: str, downloads: dict):
    """返回该版本客户端 JAR 的官方/镜像候选地址。"""

    downloads = downloads if isinstance(downloads, dict) else {}
    client = downloads.get('client') or {}
    urls = []
    try:
        urls.extend(
            str(url) for url in client_urls(str(version_id or ''), downloads)
            if url
        )
    except Exception:
        pass
    official = str(client.get('url') or '').strip()
    if official and official not in urls:
        urls.insert(0, official)
    return list(dict.fromkeys(url for url in urls if url))


def server_download_candidates(version_id: str, server_info: dict):
    """返回官方服务端 JAR 及其镜像候选地址列表。"""

    server_info = server_info if isinstance(server_info, dict) else {}
    url = str(server_info.get('url') or '').strip()
    if not url:
        raise DownloadError('该版本没有可下载的官方服务端')
    official = []
    fallback_cdn = _official_object_fallback(url)
    if fallback_cdn:
        official.append(fallback_cdn)
    official.append(url)
    mirrors = []
    for mirror in (BMCLAPI, OPENBMCLAPI):
        rewritten = rewrite_mojang_url(url, mirror)
        if rewritten and rewritten != url:
            mirrors.append(rewritten)
        mirrors.append(f'{mirror}/version/{quote(str(version_id), safe="")}/server')
    try:
        source = str(
            ConfigManager().get('file_download_source', 'auto') or 'auto'
        ).lower()
    except Exception:
        source = 'auto'
    return ordered_candidates(official, mirrors, source)


def server_jar_filename(version_id: str) -> str:
    safe = sanitize_filename(str(version_id or '').strip(), 'server')
    return f'server-{safe}.jar'


__all__ = [
    'client_jar_candidates',
    'fetch_version_document',
    'server_download_candidates',
    'server_jar_filename',
    'version_wiki_url',
]
