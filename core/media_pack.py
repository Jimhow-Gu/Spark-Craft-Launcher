"""可选 FFmpeg 解码组件。

组件只负责把 Qt 的 FFmpeg 多媒体插件和运行库放到
``SCL/components/media-ffmpeg/<version>/``，并通过 ``active.json`` 标记当前
生效的版本。启动器在导入 PySide6 之前读取该文件，把插件和 DLL 目录注入
Qt；任何校验失败都会退回系统 Media Foundation，不影响启动。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor, as_completed

COMPONENT_ID = 'media-ffmpeg'
ACTIVE_FILE = 'active.json'
MANIFEST_ENV = 'SCL_MEDIA_PACK_MANIFEST'
MANIFEST_CONFIG_KEY = 'media_pack_manifest_urls'
PLUGIN_RELATIVE = Path('plugins') / 'multimedia' / 'ffmpegmediaplugin.dll'
CODEC_PREFIXES = ('avcodec-', 'avformat-', 'avutil-', 'swscale-', 'swresample-')
logger = logging.getLogger('MediaPack')

# 默认清单放在本项目 Release 中；与更新附件共用加速线路，运行时测速选最快。
from core.download_routes import asset_candidates as _release_asset_candidates

# 优先读取最新 Release 的清单；旧版 V1.11.4 地址保留为历史兜底，
# 避免清理旧 Release 或升级 Qt 后组件入口直接失效。
_MEDIA_PACK_MANIFEST_URLS = (
    'https://github.com/Jimhow-Gu/Spark-Craft-Launcher/'
    'releases/latest/download/media-ffmpeg.json',
    'https://github.com/Jimhow-Gu/Spark-Craft-Launcher/'
    'releases/download/V1.11.4/media-ffmpeg.json',
)
DEFAULT_MANIFEST_URLS: tuple[str, ...] = tuple(dict.fromkeys(
    url
    for manifest_url in _MEDIA_PACK_MANIFEST_URLS
    for url, _headers in _release_asset_candidates(manifest_url)
))
_RELEASE_ASSET_RE = re.compile(
    r'^https://github\.com/Jimhow-Gu/Spark-Craft-Launcher/'
    r'releases/download/[^/]+/([^/?#]+)$'
)


class MediaPackError(Exception):
    """媒体组件清单、下载或安装失败。"""


def is_windows_11() -> bool:
    """Windows 11 的 WMF 已覆盖常用格式，不再显示可选 FFmpeg 组件。"""

    if sys.platform != 'win32':
        return False
    try:
        return int(sys.getwindowsversion().build) >= 22000
    except Exception:
        return False


def needs_media_pack() -> bool:
    """只有 Windows 10（或更老 Windows）才需要显示组件入口。"""

    return sys.platform == 'win32' and not is_windows_11()


def _scl_dir() -> Path:
    from core.paths import scl_dir
    return scl_dir()


def media_pack_dir(base_dir: str | Path | None = None) -> Path:
    """返回 ``SCL/components/media-ffmpeg`` 目录。"""

    if base_dir is not None:
        return Path(base_dir)
    return _scl_dir() / 'components' / COMPONENT_ID


def apply_runtime_environment(pack_root: str | Path) -> tuple[str, str]:
    '''把组件插件目录加入 QT_PLUGIN_PATH，把运行库目录加入 PATH。

    必须在导入 PySide6 之前调用；返回 (plugins_dir, bin_dir) 供调用方
    继续调用 os.add_dll_directory。保留已有 Qt 插件搜索路径，并把组件
    目录放到最前面，确保下载的 ffmpegmediaplugin.dll 被优先发现。
    '''

    root = Path(pack_root)
    plugin_dir = str(root / 'plugins')
    bin_dir = str(root / 'bin')

    def same_path(left: str, right: str) -> bool:
        return os.path.normcase(os.path.abspath(left)) == os.path.normcase(
            os.path.abspath(right)
        )

    plugin_parts = [
        part for part in os.environ.get('QT_PLUGIN_PATH', '').split(os.pathsep)
        if part
    ]
    plugin_parts = [p for p in plugin_parts if not same_path(p, plugin_dir)]
    plugin_parts.insert(0, plugin_dir)
    os.environ['QT_PLUGIN_PATH'] = os.pathsep.join(plugin_parts)

    path_parts = [
        part for part in os.environ.get('PATH', '').split(os.pathsep)
        if part
    ]
    path_parts = [p for p in path_parts if not same_path(p, bin_dir)]
    path_parts.insert(0, bin_dir)
    os.environ['PATH'] = os.pathsep.join(path_parts)
    return plugin_dir, bin_dir


def apply_qt_library_path(pack_root: str | Path) -> bool:
    '''在 QApplication 创建后把组件插件目录置于 Qt 搜索路径首位。

    某些打包环境里的 qt.conf 会固定默认插件目录；即使环境变量已被
    读取，这里仍显式写入 QCoreApplication 搜索路径，避免插件不可见。
    '''

    try:
        from PySide6.QtCore import QCoreApplication
        plugin_dir = str((Path(pack_root) / 'plugins').resolve())
        if not os.path.isdir(plugin_dir):
            return False
        paths = list(QCoreApplication.libraryPaths() or [])
        wanted = os.path.normcase(os.path.abspath(plugin_dir))
        rest = [
            path for path in paths
            if os.path.normcase(os.path.abspath(str(path))) != wanted
        ]
        ordered = [plugin_dir] + rest
        if paths != ordered:
            QCoreApplication.setLibraryPaths(ordered)
        return True
    except Exception:
        return False


def active_file(base_dir: str | Path | None = None) -> Path:
    return media_pack_dir(base_dir) / ACTIVE_FILE


def _split_urls(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith('['):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    raw = [str(item) for item in parsed]
                else:
                    raw = re.split(r'[\s,;]+', text)
            except ValueError:
                raw = re.split(r'[\s,;]+', text)
        else:
            raw = re.split(r'[\s,;]+', text)
    elif isinstance(value, (list, tuple, set)):
        raw = []
        for item in value:
            raw.extend(_split_urls(item))
    else:
        raw = []
    result = []
    for item in raw:
        url = str(item or '').strip()
        if url and url not in result:
            result.append(url)
    return result


def manifest_urls(extra: Iterable[str] | None = None) -> list[str]:
    """读取组件清单地址：环境变量优先，其次配置项，再追加载入参数。"""

    urls: list[str] = []
    env_urls = _split_urls(os.environ.get(MANIFEST_ENV, ''))
    urls.extend(env_urls)
    try:
        from core.config import ConfigManager
        configured = ConfigManager().get(MANIFEST_CONFIG_KEY, [])
    except Exception:
        configured = []
    for url in _split_urls(configured):
        if url not in urls:
            urls.append(url)
    for url in _split_urls(extra):
        if url not in urls:
            urls.append(url)
    for url in DEFAULT_MANIFEST_URLS:
        if url not in urls:
            urls.append(url)
    # 只接受 HTTP(S)，避免 file:// 或脚本地址混入清单。
    return [
        url for url in urls
        if url.startswith(('https://', 'http://'))
    ]


def _validate_relative(path: str) -> Path:
    text = str(path or '').replace('\\', '/').strip()
    if not text or text.startswith('/') or re.match(r'^[A-Za-z]:', text):
        raise MediaPackError(f'非法组件路径: {path}')
    if '\x00' in text or ':' in text:
        raise MediaPackError(f'非法组件路径: {path}')
    pure = Path(text)
    if any(part in ('', '.', '..') for part in pure.parts):
        raise MediaPackError(f'非法组件路径: {path}')
    return pure


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _plugin_path(root: Path) -> Path | None:
    for candidate in (
        root / PLUGIN_RELATIVE,
        root / 'PySide6' / PLUGIN_RELATIVE,
        root / 'plugins' / 'multimedia' / 'ffmpegmediaplugin.dll',
    ):
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return candidate
        except OSError:
            continue
    return None


def _codec_dir(root: Path) -> Path | None:
    # Qt 6.11 的 FFmpeg 插件运行时依赖全部五个运行库；只检查其中两个
    # 会把不完整组件误判为“已安装”，启动后插件仍无法加载。
    for candidate in (root / 'bin', root / 'PySide6' / 'bin', root, root / 'PySide6'):
        if not candidate.is_dir():
            continue
        try:
            names = [
                path.name.lower()
                for path in candidate.iterdir()
                if path.is_file() and path.suffix.lower() == '.dll'
            ]
        except OSError:
            continue
        if all(
            any(name.startswith(prefix) for name in names)
            for prefix in CODEC_PREFIXES
        ):
            return candidate
    return None


def validate_pack_root(root: str | Path) -> bool:
    """检查媒体组件目录是否包含插件和完整 FFmpeg 编解码运行库。"""

    try:
        path = Path(root)
    except Exception:
        return False
    if not path.is_dir():
        return False
    if _plugin_path(path) is None:
        return False
    codec_dir = _codec_dir(path)
    if codec_dir is None:
        return False
    for prefix in CODEC_PREFIXES:
        if not any(codec_dir.glob(prefix + '*.dll')):
            return False
    return True


def _clear_background_failures() -> None:
    try:
        from core.background import clear_background_video_failures
        clear_background_video_failures()
    except Exception:
        pass


def _read_active(base: Path) -> dict:
    path = base / ACTIVE_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _candidate_from_active(base: Path, data: dict) -> Path | None:
    raw = data.get('root') or data.get('path') or data.get('dir')
    version = data.get('version')
    if raw is None and version is not None:
        raw = str(version)
    if raw is None:
        return base
    text = str(raw or '').strip()
    if not text:
        return None
    value = Path(text)
    candidate = value if value.is_absolute() else base / value
    try:
        candidate = candidate.resolve()
        base_resolved = base.resolve()
        candidate.relative_to(base_resolved)
    except (OSError, ValueError):
        return None
    return candidate


def active_root(base_dir: str | Path | None = None) -> Path | None:
    """返回当前 active.json 指向且通过校验的组件根目录。"""

    base = media_pack_dir(base_dir)
    data = _read_active(base)
    if not data:
        return None
    candidate = _candidate_from_active(base, data)
    if candidate is None or not validate_pack_root(candidate):
        return None
    return candidate


def media_pack_root(base_dir: str | Path | None = None) -> Path | None:
    return active_root(base_dir)


def active_manifest(base_dir: str | Path | None = None) -> dict:
    base = media_pack_dir(base_dir)
    return _read_active(base)


def active_version(base_dir: str | Path | None = None) -> str:
    data = active_manifest(base_dir)
    root = active_root(base_dir)
    if root is not None and root.name:
        return str(data.get('version') or root.name)
    return str(data.get('version') or '')


def is_active(base_dir: str | Path | None = None) -> bool:
    return active_root(base_dir) is not None


def activate_pack(
    root: str | Path,
    *,
    version: str = '',
    base_dir: str | Path | None = None,
) -> Path:
    """把已校验的组件目录写入 active.json。"""

    base = media_pack_dir(base_dir)
    path = Path(root).resolve()
    if not validate_pack_root(path):
        raise MediaPackError(f'组件目录无效: {path}')
    try:
        relative = path.relative_to(base.resolve())
    except ValueError as exc:
        raise MediaPackError('组件目录必须位于 media-ffmpeg 目录内') from exc
    data = {
        'version': str(version or path.name),
        'root': relative.as_posix(),
        'activated_at': int(time.time()),
    }
    base.mkdir(parents=True, exist_ok=True)
    active = base / ACTIVE_FILE
    temp = base / (ACTIVE_FILE + '.tmp')
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.replace(temp, active)
    _clear_background_failures()
    return path


def deactivate_pack(base_dir: str | Path | None = None) -> None:
    try:
        (media_pack_dir(base_dir) / ACTIVE_FILE).unlink()
    except OSError:
        pass
    _clear_background_failures()


def remove_media_pack(base_dir: str | Path | None = None) -> None:
    """移除 active 标记和媒体组件目录，不影响其他组件。"""

    base = media_pack_dir(base_dir)
    deactivate_pack(base_dir)
    if base.exists():
        shutil.rmtree(base, ignore_errors=True)


def _normalize_manifest(data: dict) -> dict:
    if not isinstance(data, dict):
        raise MediaPackError('组件清单必须是 JSON 对象')
    result = dict(data)
    result.setdefault('schema', 1)
    result.setdefault('id', COMPONENT_ID)
    result.setdefault('version', '1.0.0')
    result.setdefault('app_build', '')
    result.setdefault('qt_version', '')
    result.setdefault('arch', '')
    files = result.get('files')
    if isinstance(files, list):
        if 'total_size' not in result:
            try:
                result['total_size'] = sum(int(item.get('size', 0)) for item in files)
            except Exception as exc:
                raise MediaPackError('files 中 size 无效') from exc
    archive = result.get('archive')
    if archive is None and (result.get('url') or result.get('urls')):
        urls = result.get('urls')
        if not urls:
            urls = [result.get('url')]
        archive = {
            'name': str(result.get('name') or 'media-ffmpeg.zip'),
            'size': result.get('size', 0),
            'sha256': result.get('sha256', ''),
            'urls': list(urls),
        }
        result['archive'] = archive
    if isinstance(archive, dict):
        archive = dict(archive)
        if not archive.get('name') and archive.get('url'):
            archive['name'] = Path(urlparse(str(archive['url'])).path).name or 'media-ffmpeg.zip'
        urls = list(archive.get('urls') or [])
        originals = [archive.get('asset_url'), *urls]
        for original in originals:
            match = _RELEASE_ASSET_RE.match(str(original or '').strip())
            if not match:
                continue
            latest_url = (
                'https://github.com/Jimhow-Gu/Spark-Craft-Launcher/'
                f'releases/latest/download/{match.group(1)}'
            )
            if latest_url not in urls:
                urls.append(latest_url)
        archive['urls'] = urls
        result['archive'] = archive
    return result


def manifest_from_dict(data: dict):
    from core.components import ComponentManifest
    return ComponentManifest.from_dict(_normalize_manifest(data))


def _fetch_manifest_one(url: str, timeout: float) -> dict:
    http = None
    started = time.monotonic()
    try:
        from core.net import HttpClient
        limit = max(5.0, min(float(timeout), 15.0))
        http = HttpClient(timeout=limit, retries=1)
        resp = http.get(
            url,
            headers={'Accept': 'application/json'},
            timeout=(3.0, max(4.0, min(limit, 8.0))),
        )
        content = bytes(resp.content or b'')
        elapsed = max(0.001, time.monotonic() - started)
        if len(content) > 2 * 1024 * 1024:
            raise MediaPackError('媒体组件清单过大')
        data = json.loads(content.decode('utf-8'))
        if not isinstance(data, dict):
            raise MediaPackError('清单不是 JSON 对象')
        manifest_from_dict(data)
        return {
            'url': url,
            'score': len(content) / elapsed,
            'bytes': len(content),
            'elapsed': elapsed,
            'data': _normalize_manifest(data),
        }
    except Exception as exc:
        return {'url': url, 'score': 0.0, 'error': str(exc)}
    finally:
        if http is not None:
            try:
                http.close()
            except Exception:
                pass


def fetch_manifest(
    urls: Iterable[str] | None = None,
    *,
    timeout: float = 15.0,
) -> dict:
    """并发测速所有清单源，返回最快且验证通过的清单。

    参考更新附件的测速逻辑；清单是小 JSON，不能用 SourceRanker 的
    256KB 最小样本规则，所以这里按完整清单响应耗时计算速度。
    """

    if isinstance(urls, str):
        candidates = manifest_urls([urls])
    else:
        candidates = list(urls or manifest_urls())
    if not candidates:
        raise MediaPackError(
            '未配置媒体组件清单地址，请设置 media_pack_manifest_urls 或 SCL_MEDIA_PACK_MANIFEST'
        )
    if len(candidates) == 1:
        result = _fetch_manifest_one(candidates[0], timeout)
        if result.get('score'):
            return result['data']
        raise MediaPackError(f"无法获取媒体组件清单: {result.get('error', '')}")
    results = []
    workers = max(1, min(4, len(candidates)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_fetch_manifest_one, url, timeout) for url in candidates]
        for future in as_completed(futures):
            try:
                results.append(future.result())
            except Exception as exc:
                results.append({'url': '', 'score': 0.0, 'error': str(exc)})
    valid = [item for item in results if item.get('score', 0) > 0]
    if valid:
        best = max(valid, key=lambda item: item.get('score', 0.0))
        logger.info(
            '媒体组件清单测速: %s (%.1f KB/s)',
            best.get('url', ''),
            best.get('score', 0.0) / 1024.0,
        )
        return best['data']
    last_error = next((item.get('error') for item in results if item.get('error')), '')
    raise MediaPackError(f'无法获取媒体组件清单: {last_error}')


def install_media_pack(
    manifest: dict | None = None,
    *,
    base_dir: str | Path | None = None,
    progress: Callable[[int, int], None] | None = None,
    cancel: Callable[[], bool] | None = None,
    force: bool = False,
    urls: Iterable[str] | None = None,
    ranker=None,
) -> Path:
    """下载、校验、安装组件并激活；返回安装后的根目录。"""

    if manifest is None:
        manifest = fetch_manifest(urls)
    elif isinstance(manifest, str):
        if manifest.startswith(('http://', 'https://')):
            manifest = fetch_manifest([manifest])
        else:
            manifest = json.loads(Path(manifest).read_text(encoding='utf-8'))
    elif isinstance(manifest, Path):
        manifest = json.loads(manifest.read_text(encoding='utf-8'))
    from core.components import ComponentManager, ComponentManifest
    pack_dir = media_pack_dir(base_dir)
    components_dir = pack_dir.parent
    component_manifest = (
        manifest if isinstance(manifest, ComponentManifest)
        else ComponentManifest.from_dict(_normalize_manifest(manifest))
    )
    manager = ComponentManager(components_dir, ranker=ranker)
    manager.install(
        component_manifest,
        progress=progress,
        cancel=cancel,
        force=force,
        check_compat=False,
    )
    root = manager.root_for(component_manifest)
    activate_pack(root, version=component_manifest.version, base_dir=base_dir)
    return root


def media_pack_status(base_dir: str | Path | None = None) -> dict:
    root = active_root(base_dir)
    data = active_manifest(base_dir)
    return {
        'active': root is not None,
        'root': str(root) if root is not None else '',
        'version': str(data.get('version') or (root.name if root else '')),
        'manifest_urls': manifest_urls(),
    }


class MediaPackManager:
    """面向 UI/测试的轻量封装。"""

    def __init__(self, base_dir: str | Path | None = None, *, ranker=None):
        self.base_dir = base_dir
        self.ranker = ranker

    @property
    def pack_dir(self) -> Path:
        return media_pack_dir(self.base_dir)

    def active_root(self) -> Path | None:
        return active_root(self.base_dir)

    def status(self) -> dict:
        return media_pack_status(self.base_dir)

    def manifest_urls(self, extra=None) -> list[str]:
        return manifest_urls(extra)

    def fetch_manifest(self, urls=None, timeout=15.0) -> dict:
        return fetch_manifest(urls, timeout=timeout)

    def install(self, manifest=None, *, progress=None, cancel=None, force=False, urls=None) -> Path:
        return install_media_pack(
            manifest,
            base_dir=self.base_dir,
            progress=progress,
            cancel=cancel,
            force=force,
            urls=urls,
            ranker=self.ranker,
        )

    def deactivate(self) -> None:
        deactivate_pack(self.base_dir)

    def remove(self) -> None:
        remove_media_pack(self.base_dir)


# Backwards-friendly aliases used by callers/tests.
get_active_root = active_root
get_active_manifest = active_manifest
get_manifest_urls = manifest_urls
install_pack = install_media_pack
uninstall_pack = remove_media_pack
active_media_pack_root = active_root
get_active_pack = active_root
get_active_pack_root = active_root
load_active = active_root
load_active_manifest = active_manifest
install_from_manifest = install_media_pack
validate_root = validate_pack_root
MediaPack = MediaPackManager
MediaPackInstaller = MediaPackManager
MEDIA_PACK_ID = COMPONENT_ID
PACK_ID = COMPONENT_ID
download_and_install = install_media_pack
download_manifest = fetch_manifest
get_status = media_pack_status
is_installed = is_active
remove = remove_media_pack
deactivate = deactivate_pack
status = media_pack_status


__all__ = [
    'ACTIVE_FILE', 'COMPONENT_ID', 'MANIFEST_CONFIG_KEY', 'MANIFEST_ENV',
    'MediaPackError', 'MediaPackManager', 'MediaPack', 'activate_pack',
    'apply_qt_library_path', 'apply_runtime_environment',
    'active_file', 'active_manifest',
    'active_root', 'active_version', 'deactivate_pack', 'fetch_manifest',
    'get_active_root', 'get_active_manifest', 'get_manifest_urls',
    'install_media_pack', 'install_pack', 'is_active', 'is_windows_11',
    'manifest_from_dict', 'needs_media_pack',
    'manifest_urls', 'media_pack_dir', 'media_pack_root', 'media_pack_status',
    'remove_media_pack', 'uninstall_pack', 'validate_pack_root',
]
