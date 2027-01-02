'''
版本 / 下载中心页面
- 左侧竖向导航替代原来的横向标签栏
- 已安装版本、下载游戏版本
- 模组 / 整合包 / 数据包 / 资源包 / 光影包 社区资源
- 整合包本地导入
'''

import json
import os
import re
import time
import requests
import certifi
from pathlib import Path
from PySide6.QtCore import (
    QEasingCurve, QPropertyAnimation, QRect, QRectF, Qt, QSize, QThread, QTimer,
    QUrl, Signal,
)
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QIcon, QPainter, QPixmap,
)
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFileDialog, QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QProgressBar, QPushButton, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)
from ui.widgets.rounded_combo import RoundedComboBox
from ui.widgets.rounded_select import RoundedSelect
from core.app_font import ui_font
from ui.widgets.frameless_dialog import FramelessInputDialog
from core.config import ConfigManager
from core.download_manager import DownloadManager
from core.transfer_stats import SpeedTracker
from core import launch
from core.modpack import (ModpackImportWorker, inspect_modpack, sanitize_version_name, is_windows_reserved_name)
from core import version as version_core
from core.version_sources import (
    MIN_VERSION_COUNT, PISTON, V1_PATH, V2_PATH, merge_manifests,
)
from core.version_classifier import (
    CATEGORIES, CATEGORY_LABELS, GROUP_ORDER, category_counts,
    classify_version, grouped_versions,
)
from core.version_text import (
    format_release_time, parse_release_datetime, release_year,
)
from core.version_lore import fool_registry
from ui.widgets.animated_list import AnimatedListView
from ui.widgets.version_browser import VersionBrowserView
from ui.widgets.clickable_label import ClickableLabel
from core import net
from core import source_race
from core.version_files import (
    client_jar_candidates, fetch_version_document,
    server_download_candidates, server_jar_filename, version_wiki_url,
)
from core.paths import scl_dir
from ui.widgets.toast import notify_network_failure
from ui.version_meta import (
    display_name as version_display_name,
)
from core.version_icon import resolve_version_icon as version_meta_icon
from ui.widgets.loading_overlay import LoadingOverlay
from ui.widgets.smooth_progress import SmoothProgressBar
from .mod_browser_page import ModBrowserPage
from .modpack_import_page import ModpackImportPage
from .version_detail_page import VersionDetailPage

from ui.widgets.config_feedback import save_config_or_notify
def _natural_key(text: str):
    return [(0, int(p)) if p.isdigit() else (1, p.lower()) for p in re.split('(\\d+)', text)]

_DETACHED_LOADERS = set()
HttpClient = None


def _make_http_client(*args, **kwargs):
    cls = globals().get('HttpClient') or net.HttpClient
    return cls(*args, **kwargs)

class _SpeedProbeWorker(QThread):
    done = Signal(float)

    def run(self):
        urls = (
            'https://bmclapi2.bangbang93.com/maven/com/google/guava/guava/31.0.1-jre/guava-31.0.1-jre.jar',
            'https://openbmclapi.bangbang93.com/maven/com/google/guava/guava/31.0.1-jre/guava-31.0.1-jre.jar',
        )
        for url in urls:
            started = time.monotonic()
            received = 0
            try:
                response = requests.get(
                    url, headers={'Range': 'bytes=0-524287', 'User-Agent': 'PMGL-Launcher/1.1'},
                    stream=True, timeout=(4, 8), verify=certifi.where(),
                )
                response.raise_for_status()
                for chunk in response.iter_content(65536):
                    if not chunk:
                        continue
                    received += len(chunk)
                    if received >= 524288:
                        break
                response.close()
                elapsed = max(0.001, time.monotonic() - started)
                if received >= 65536:
                    self.done.emit(received / elapsed)
                    return
            except Exception:
                continue
        self.done.emit(0.0)


class VersionExportWorker(QThread):
    status = Signal(str)
    json_saved = Signal(str)
    progress = Signal(int, int)
    done = Signal(str)
    error = Signal(str)

    def __init__(self, version_id, version_url, target_root):
        super().__init__()
        self.version_id = str(version_id or '')
        self.version_url = str(version_url or '')
        safe = net.sanitize_filename(self.version_id, 'version')
        self.version_dir = Path(target_root) / safe
        self.json_path = self.version_dir / f'{safe}.json'
        self.jar_path = self.version_dir / f'{safe}.jar'
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        http = _make_http_client(timeout=20, retries=1)
        try:
            if self._cancelled:
                return
            self.status.emit(
                f'正在获取 Minecraft {self.version_id} 的版本信息...'
            )
            data = fetch_version_document(
                self.version_id, self.version_url
            )
            if self._cancelled:
                return
            self.version_dir.mkdir(parents=True, exist_ok=True)
            tmp = self.json_path.with_name(self.json_path.name + '.tmp')
            tmp.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding='utf-8',
            )
            tmp.replace(self.json_path)
            self.json_saved.emit(str(self.json_path))
            downloads = (
                data.get('downloads') if isinstance(data, dict) else {}
            ) or {}
            client = downloads.get('client') or {}
            urls = client_jar_candidates(self.version_id, downloads)
            if not urls:
                self.error.emit('该版本没有可下载的客户端 JAR')
                return
            self.status.emit('正在检测最快的下载源...')
            urls = source_race.rank_download_sources(urls)
            sha1 = str(client.get('sha1') or '')
            size = int(client.get('size') or 0)
            last_error = None
            for url in urls:
                if self._cancelled:
                    return
                official = (
                    'mojang.com' in url or 'azureedge.net' in url
                )
                label = '官方源' if official else '镜像源'
                self.status.emit(
                    f'正在通过{label}下载 {self.jar_path.name}...'
                )
                try:
                    http.download(
                        url, self.jar_path,
                        sha1=sha1 or None,
                        size=size or None,
                        progress=lambda done, total: self.progress.emit(
                            int(done or 0), int(total or 0)
                        ),
                        cancel=lambda: self._cancelled,
                        allow_slow_fallback=False,
                    )
                except net.DownloadCancelled:
                    return
                except Exception as exc:
                    last_error = exc
                    if self._cancelled:
                        return
                    continue
                if self._cancelled:
                    return
                self.done.emit(str(self.version_dir))
                return
            if not self._cancelled:
                self.error.emit(
                    f'客户端 JAR 下载失败：{last_error or "所有下载源均不可用"}'
                )
        except Exception as exc:
            if not self._cancelled:
                self.error.emit(str(exc) or type(exc).__name__)
        finally:
            try:
                http.close()
            except Exception:
                pass


class ServerDownloadWorker(QThread):
    progress = Signal(int, int)
    status = Signal(str)
    done = Signal(str)
    error = Signal(str)

    def __init__(self, version_id, version_url, dest):
        super().__init__()
        self.version_id = str(version_id or '')
        self.version_url = str(version_url or '')
        self.dest = Path(dest)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        http = _make_http_client(timeout=20, retries=1)
        try:
            self.status.emit(
                f'正在获取 Minecraft {self.version_id} 服务端信息...'
            )
            data = fetch_version_document(self.version_id, self.version_url)
            downloads = data.get('downloads') if isinstance(data, dict) else {}
            server = (downloads or {}).get('server') or {}
            urls = server_download_candidates(self.version_id, server)
            self.status.emit('正在检测最快的下载源...')
            urls = source_race.rank_download_sources(urls)
            sha1 = str(server.get('sha1') or '')
            size = int(server.get('size') or 0)
            last_error = None
            for url in urls:
                if self._cancelled:
                    return
                official = (
                    'mojang.com' in url or 'azureedge.net' in url
                )
                label = '官方源' if official else '镜像源'
                self.status.emit(
                    f'正在通过{label}下载 Minecraft {self.version_id} 服务端...'
                )
                try:
                    http.download(
                        url, self.dest,
                        sha1=sha1 or None,
                        size=size or None,
                        progress=lambda done, total: self.progress.emit(
                            int(done or 0), int(total or 0)
                        ),
                        cancel=lambda: self._cancelled,
                        allow_slow_fallback=False,
                    )
                except net.DownloadCancelled:
                    return
                except Exception as exc:
                    last_error = exc
                    if self._cancelled:
                        return
                    continue
                if self._cancelled:
                    return
                self.done.emit(str(self.dest))
                return
            if not self._cancelled:
                self.error.emit(
                    f'服务端下载失败：{last_error or "所有下载源均不可用"}'
                )
        except Exception as exc:
            if not self._cancelled:
                self.error.emit(str(exc) or type(exc).__name__)
        finally:
            try:
                http.close()
            except Exception:
                pass


class LoadVersionsWorker(QThread):
    loaded = Signal(list)
    cached = Signal(list)
    progress = Signal(int)
    status = Signal(str)
    def __init__(self, mirror_urls, version_type, prefer='official'):
        super().__init__()
        if isinstance(mirror_urls, str):
            mirror_urls = [mirror_urls]
        self.mirror_urls = [u for u in mirror_urls or [] if u]
        self.version_type = version_type
        self.prefer = (
            'bmclapi' if str(prefer or '').lower() in ('bmclapi', 'mirror')
            else 'official'
        )
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def _cache_path(self):
        suffix = 'mirror' if self.prefer == 'bmclapi' else 'official'
        return scl_dir() / 'cache' / f'version_manifest_{suffix}.json'

    def _manifest_urls(self, path):
        """按设置源生成清单地址；“仅官方源”不再偷偷请求镜像。"""

        bases = list(self.mirror_urls or [])
        urls = []
        for raw in bases:
            base = str(raw or '').strip().rstrip('/')
            if not base:
                continue
            if base.lower().endswith('.json'):
                if path == V1_PATH:
                    urls.append(base)
                continue
            urls.append(base + path)
        if any(
            'piston-meta.mojang.com' in base
            or 'launchermeta.mojang.com' in base
            for base in (str(item or '').lower() for item in bases)
        ):
            urls.insert(0, PISTON + path)
        return list(dict.fromkeys(url for url in urls if url))

    def _load_cached_manifest(self):
        try:
            data = json.loads(
                self._cache_path().read_text(encoding='utf-8', errors='replace')
            )
            if isinstance(data, dict) and data.get('versions'):
                return data
        except (OSError, ValueError):
            pass
        return None

    def _save_cached_manifest(self, data):
        try:
            path = self._cache_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix('.tmp')
            tmp.write_text(
                json.dumps(data, ensure_ascii=False),
                encoding='utf-8',
            )
            tmp.replace(path)
        except OSError:
            pass

    def _fetch_modrinth_manifest(self):
        '''官方/Piston/BMCL 均不可达时，用 Modrinth 标签生成版本清单。'''

        type_map = {
            'release': 'release',
            'snapshot': 'snapshot',
            'alpha': 'old_alpha',
            'beta': 'old_beta',
        }
        urls = (
            'https://api.modrinth.com/v2/tag/game_version',
            'https://mod.mcimirror.top/modrinth/v2/tag/game_version',
        )
        rows = None
        for url in urls:
            if self._cancelled:
                return None
            http = _make_http_client(timeout=10, retries=1)
            try:
                data = http.get_json(url, timeout=10)
                if isinstance(data, list) and data:
                    rows = data
                    break
            except Exception:
                continue
            finally:
                http.close()
        if not rows:
            return None
        versions = []
        seen = set()
        for row in rows:
            if not isinstance(row, dict):
                continue
            vid = str(row.get('version') or '').strip()
            if not vid or vid in seen:
                continue
            seen.add(vid)
            versions.append({
                'id': vid,
                'type': type_map.get(
                    str(row.get('version_type') or '').lower(),
                    'snapshot',
                ),
                'releaseTime': str(row.get('date') or ''),
                'time': str(row.get('date') or ''),
                'url': '',
            })
        if len(versions) < MIN_VERSION_COUNT:
            return None
        versions.sort(
            key=lambda item: str(item.get('releaseTime') or ''),
            reverse=True,
        )
        releases = [v for v in versions if v['type'] == 'release']
        snapshots = [
            v for v in versions
            if v['type'] in ('snapshot', 'old_alpha', 'old_beta')
        ]
        latest = {}
        if releases:
            latest['release'] = releases[0]['id']
        if snapshots:
            latest['snapshot'] = snapshots[0]['id']
        return {'latest': latest, 'versions': versions}

    def _fetch_manifest(self):
        '''并发拉取 Piston v1 + launchermeta v1 + BMCLAPI v1，合并去重；v2 仅兜底。'''

        from concurrent.futures import ThreadPoolExecutor, as_completed

        def fetch(url):
            if self._cancelled:
                return url, None
            http = _make_http_client(timeout=10, retries=1)
            try:
                data = http.get_json(str(url), timeout=10)
                if isinstance(data, dict) and data.get('versions'):
                    return url, data
            except Exception:
                try:
                    self.status.emit('版本源超时，正在切换...')
                except Exception:
                    pass
            finally:
                http.close()
            return url, None

        def fetch_group(urls):
            manifests = []
            sources = []
            pool = ThreadPoolExecutor(max_workers=max(1, min(6, len(urls))))
            try:
                futures = [pool.submit(fetch, url) for url in urls]
                for future in as_completed(futures):
                    if self._cancelled:
                        return [], []
                    try:
                        url, data = future.result()
                    except Exception:
                        continue
                    if data:
                        sources.append(url)
                        manifests.append(data)
            finally:
                pool.shutdown(wait=False, cancel_futures=True)
            return manifests, sources

        v1_urls = self._manifest_urls(V1_PATH)
        manifests, sources = fetch_group(v1_urls)
        merged = (
            merge_manifests(
                manifests, sources, min_versions=MIN_VERSION_COUNT,
                prefer=self.prefer,
            )
            if manifests else {}
        )
        if len(merged.get('versions') or []) < MIN_VERSION_COUNT:
            # 只有主源全部失败或数量异常时才尝试 v2，避免日常重复请求。
            v2_urls = self._manifest_urls(V2_PATH)
            fallback_manifests, fallback_sources = fetch_group(v2_urls)
            if fallback_manifests:
                merged = merge_manifests(
                    manifests + fallback_manifests,
                    sources + fallback_sources,
                    min_versions=MIN_VERSION_COUNT,
                    prefer=self.prefer,
                ) or merged
        if len(merged.get('versions') or []) < MIN_VERSION_COUNT:
            try:
                self.status.emit('正在切换备用版本源...')
            except Exception:
                pass
            fallback = self._fetch_modrinth_manifest()
            if fallback:
                merged = merge_manifests(
                    [fallback], ['https://api.modrinth.com'],
                    min_versions=MIN_VERSION_COUNT,
                    prefer=self.prefer,
                ) or fallback
        if merged.get('versions'):
            self._save_cached_manifest(merged)
            return merged
        return self._load_cached_manifest()

    def run(self):
        versions = []
        try:
            cached = self._load_cached_manifest()
            if cached and not self._cancelled:
                cached_versions = [
                    v for v in cached.get('versions', [])
                    if self.version_type == 'all'
                    or v.get('type') == self.version_type
                ]
                if cached_versions:
                    self.cached.emit(cached_versions)
            self.progress.emit(5)
            manifest = self._fetch_manifest()
            if self._cancelled:
                return
            if self._cancelled:
                return
            if not manifest:
                self.loaded.emit([])
                return
            self.progress.emit(70)
            for v in manifest.get('versions', []):
                if (self.version_type == 'all'
                        or v.get('type') == self.version_type):
                    versions.append(v)
            self.progress.emit(95)
            self.loaded.emit(versions)
        except Exception as e:
            print(f'[LoadVersionsWorker] 加载失败: {e}')
            self.loaded.emit([])


class VersionValidationWorker(QThread):
    done = Signal(dict)
    def __init__(self, mc_dir, version_ids):
        super().__init__()
        self.mc_dir = mc_dir
        self.version_ids = list(version_ids)

    def run(self):
        result = {}
        try:
            manager = version_core.VersionManager(self.mc_dir)
            for vid in self.version_ids:
                try:
                    result[vid] = manager.validate_version(vid)
                except Exception as exc:
                    result[vid] = {'version_id': vid, 'valid': False, 'fatal': True, 'issues': [str(exc)]}
                    continue
        finally:
            self.done.emit(result)


class _CapsuleIndicator(QWidget):
    """自绘胶囊底块，完全不依赖 QSS 的 border-radius。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect())
        radius = min(rect.width(), rect.height()) / 2.0
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#90D9D9'))
        painter.drawRoundedRect(rect, radius, radius)


class _CapsuleTabButton(QPushButton):
    """胶囊切换按钮：文字/悬停底块均自绘，避免全局按钮样式画方。"""

    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setAttribute(Qt.WA_Hover, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setFont(ui_font(13))
        self.setStyleSheet(
            'QPushButton { background:transparent; border:none; padding:0; }'
        )
        self.toggled.connect(self.update)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.TextAntialiasing, True)
        checked = self.isChecked()
        hovered = self.underMouse()
        if hovered and not checked:
            rect = QRectF(self.rect())
            radius = rect.height() / 2.0
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(
                144, 217, 217, 48 if self.isDown() else 30
            ))
            painter.drawRoundedRect(rect, radius, radius)
        if checked:
            color = QColor('#122828')
        elif hovered:
            color = QColor(245, 252, 252)
        else:
            color = QColor(255, 255, 255, 158)
        painter.setPen(color)
        painter.setFont(self.font())
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())


class VersionPage(QWidget):
    version_installed = Signal(str)
    version_selected = Signal(str)
    request_switch_page = Signal(int)
    game_dir_changed = Signal(str)
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('VersionPage')
        self.config = ConfigManager()
        self.launch_mgr = launch.LaunchManager()
        self.version_mgr = version_core.VersionManager()
        self._install_worker = None
        self._current_install_worker = None
        self._delete_worker = None
        self._current_detail_page = None
        self._current_detail_version_id = None
        self._detail_page_indexes = []
        self._load_worker = None
        self._loading = False
        self._load_gen = 0
        self._available_filter = 'all'
        self._available_versions = []
        self._available_icon_cache = {}
        self._modpack_worker = None
        self._modpack_dialog = None
        self._modpack_page = None
        self._modpack_mode = 'new'
        self._current_modpack_path = ''
        self._download_task_id = ''
        self._install_jobs = {}
        self._install_queue = []
        self._install_probe = None
        self._install_seq = 0
        self._modpack_task_id = ''
        self._modpack_floor = 0.0
        self._nicknames = self.config.get('version_nicknames', {})
        self._refreshing_dirs = False
        self._validation_worker = None
        self._validation = {}
        self._version_items = {}
        self._pending_available_refresh = False
        self._pending_post_install_refresh = False
        self._pending_installed_version = ''
        self._pending_modpack_version = ''
        self._available_retry_count = 0
        self._utility_workers = set()
        self._server_downloads = {}
        self._save_downloads = {}
        if not self.config.get('file_download_source'):
            self.config.set('file_download_source', 'auto')
        if not self.config.get('version_list_source'):
            self.config.set('version_list_source', 'auto')
        save_config_or_notify(self.config, self)
        self._sections = {}
        self._browsers = {}
        self._browser_specs = {
            'mod': 'mod', 'modpack': 'modpack', 'datapack': 'datapack',
            'resourcepack': 'resourcepack', 'shader': 'shader',
        }
        self._init_ui()
        fool_registry.updated.connect(self._on_lore_updated)
        fool_registry.start()
        self._refresh_game_dir_combo()
        QTimer.singleShot(50, self._load_installed_versions)

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.stack = QStackedWidget()
        self.stack.setStyleSheet('background: transparent;')
        root.addWidget(self.stack)
        self.installed_page = self._build_installed_page()
        self.available_page = self._build_available_page()
        pages = [('installed', self.installed_page), ('available', self.available_page)]
        # 社区资源页体积较大且启动时不需要，先放占位页，首次进入时再创建。
        for key in self._browser_specs:
            placeholder = QWidget()
            placeholder.setStyleSheet('background: transparent;')
            pages.append((key, placeholder))
        for key, widget in pages:
            self._sections[key] = self.stack.addWidget(widget)
        self._show_section('available')

    def _ensure_browser(self, key):
        browser = self._browsers.get(key)
        if browser is not None:
            return browser
        spec = self._browser_specs.get(key)
        if spec is None:
            return None
        from core import hotload
        browser = hotload.build(
            hotload.PAGES['mod_browser'],
            {'project_type': spec, 'parent': self},
        )
        hotload.wire(browser, 'import_pack_requested', self._start_modpack_import)
        hotload.wire(browser, 'download_game_requested', self._switch_to_version_page)
        index = self._sections.get(key, self.stack.count())
        self.stack.insertWidget(index, browser)
        old = self.stack.widget(index + 1)
        if old is not None:
            self.stack.removeWidget(old)
            old.deleteLater()
        self._browsers[key] = browser
        self._sections[key] = self.stack.indexOf(browser)
        return browser

    @property
    def mod_browser(self):
        return self._ensure_browser('mod')

    @property
    def modpack_browser(self):
        return self._ensure_browser('modpack')

    @property
    def datapack_browser(self):
        return self._ensure_browser('datapack')

    @property
    def resourcepack_browser(self):
        return self._ensure_browser('resourcepack')

    @property
    def shader_browser(self):
        return self._ensure_browser('shader')

    def _select_section(self, key):
        self._show_section(key)

    def _show_section(self, key):
        if key in self._browser_specs:
            browser = self._ensure_browser(key)
            if browser is None:
                return
            self.stack.setCurrentWidget(browser)
            browser.activate()
            return
        index = self._sections.get(key)
        if index is None:
            return
        self.stack.setCurrentIndex(index)
        if key == 'installed':
            current = self.config.get('selected_game_dir', '') or self.config.get_mc_dir() or ''
            if current and Path(current).is_dir():
                self.version_mgr = version_core.VersionManager(current)
            self._refresh_game_dir_combo()
            self._load_installed_versions()
            return
        if key == 'available':
            if (
                not self._available_versions
                and self.available_browser.is_empty()
                and self.isVisible()
            ):
                self._load_available_versions_async()
            return

    def switch_to_available_tab(self):
        self._select_section('available')

    def show_section(self, key):
        self._select_section(key)

    def refresh(self):
        self._load_installed_versions()
        self._load_available_versions_async()

    def _build_installed_page(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(30, 24, 30, 24)
        layout.setSpacing(12)
        title = QLabel('已安装版本')
        title.setFont(ui_font(20, QFont.DemiBold))
        title.setStyleSheet('color:#f0f0f0;')
        header = QHBoxLayout()
        header.addWidget(title)
        header.addStretch(1)
        self.game_dir_combo = RoundedComboBox()
        self.game_dir_combo.setMinimumWidth(260)
        self.game_dir_combo.setMaximumWidth(430)
        self.game_dir_combo.setToolTip('选择游戏文件夹，切换后自动加载其中的 MC 版本')
        self.game_dir_combo.setStyleSheet('\n            QComboBox { background:rgba(255,255,255,0.06); color:#f0f0f0;\n                        border:1px solid rgba(255,255,255,0.12); border-radius:7px;\n                        padding:5px 10px; }\n            QComboBox:hover { border-color:rgba(255,255,255,0.25); }\n            \n        ')
        self.game_dir_combo.currentIndexChanged.connect(self._on_game_dir_changed)
        self.game_dir_combo.setContextMenuPolicy(Qt.CustomContextMenu)
        self.game_dir_combo.customContextMenuRequested.connect(self._show_game_dir_menu)
        header.addWidget(self.game_dir_combo)
        self.add_game_dir_btn = QPushButton('+')
        self.add_game_dir_btn.setFocusPolicy(Qt.NoFocus)
        self.add_game_dir_btn.setToolTip('添加游戏文件夹')
        self.add_game_dir_btn.setFixedSize(34, 32)
        self.add_game_dir_btn.setStyleSheet('QPushButton { background:#3a3a3a; color:white; border:none; border-radius:6px; padding:0; font-size:18px; font-weight:900; } QPushButton:hover { background:#4a4a4a; }')
        self.add_game_dir_btn.clicked.connect(self._on_add_game_dir)
        header.addWidget(self.add_game_dir_btn)
        self.remove_game_dir_btn = QPushButton('✕')
        self.remove_game_dir_btn.setToolTip('从已保存列表中移除（不会删除文件夹）')
        self.remove_game_dir_btn.setFixedWidth(32)
        self.remove_game_dir_btn.setStyleSheet('\n            QPushButton { background:transparent; color:#ff8888; border:1px solid rgba(255,120,120,0.55);\n                          border-radius:6px; padding:5px 8px; }\n            QPushButton:hover { background:rgba(255,80,80,0.18); }\n        ')
        self.remove_game_dir_btn.clicked.connect(self._on_remove_game_dir)
        header.addWidget(self.remove_game_dir_btn)
        layout.addLayout(header)
        hint = QLabel('双击版本可将其设为当前启动版本；也可重命名、删除或打开版本文件夹。游戏文件损坏请到「游戏设置 → 游戏修复」处理。')
        hint.setStyleSheet('color: rgba(255,255,255,0.5); font-size: 12px;')
        layout.addWidget(hint)
        self.installed_list = AnimatedListView()
        self.installed_list.setIconSize(QSize(20, 20))
        self.installed_list.setTextElideMode(Qt.ElideRight)
        self.installed_list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.installed_list.itemSelectionChanged.connect(self._on_installed_selection_changed)
        self.installed_list.itemClicked.connect(self._on_installed_clicked)
        self.installed_list.itemDoubleClicked.connect(self._on_installed_double_clicked)
        layout.addWidget(self.installed_list, 1)
        btn_row = QHBoxLayout()
        self.rename_btn = QPushButton('重命名')
        self.rename_btn.setEnabled(False)
        self.rename_btn.clicked.connect(self._on_rename_version)
        self.rename_btn.setStyleSheet(self._secondary_btn_style())
        self.delete_btn = QPushButton('删除')
        self.delete_btn.setEnabled(False)
        self.delete_btn.clicked.connect(self._on_delete_version)
        self.delete_btn.setStyleSheet('\n            QPushButton { background:#6c2a2a; color:white; border:none;\n                          border-radius:6px; padding:6px 16px; }\n            QPushButton:hover { background:#8a3a3a; }\n            QPushButton:disabled { background:#2a2a2a; color:#666; }\n        ')
        self.open_folder_btn = QPushButton('打开版本文件夹')
        self.open_folder_btn.setEnabled(False)
        self.open_folder_btn.clicked.connect(self._on_open_version_folder)
        self.open_folder_btn.setStyleSheet(self._secondary_btn_style())
        self.cleanup_residual_btn = QPushButton('清理残留')
        self.cleanup_residual_btn.setToolTip('清理删除失败后没有版本 JSON 的残留目录')
        self.cleanup_residual_btn.clicked.connect(self._on_cleanup_residual_versions)
        self.cleanup_residual_btn.setStyleSheet(self._secondary_btn_style())
        btn_row.addStretch(1)
        btn_row.addWidget(self.cleanup_residual_btn)
        btn_row.addWidget(self.open_folder_btn)
        btn_row.addWidget(self.rename_btn)
        btn_row.addWidget(self.delete_btn)
        layout.addLayout(btn_row)
        return widget

    def _secondary_btn_style(self):
        return '\n            QPushButton { background:#3a3a3a; color:white; border:none;\n                          border-radius:6px; padding:6px 16px; }\n            QPushButton:hover { background:#4a4a4a; }\n            QPushButton:disabled { background:#2a2a2a; color:#666; }\n        '

    @staticmethod
    def _dir_key(path: str) -> str:
        return os.path.normcase(os.path.normpath(str(path)))

    def _saved_game_dirs(self):
        dirs = self.config.get('game_dirs', []) or []
        selected = self.config.get('selected_game_dir', '') or self.config.get_mc_dir() or ''
        result = []
        seen = set()
        for item in ([selected] if selected else []) + list(dirs):
            if not item:
                continue
            path = Path(item)
            if not path.is_dir():
                continue
            key = self._dir_key(str(path))
            if key in seen:
                continue
            seen.add(key)
            result.append(str(path))
        return result

    def sync_game_dir(self):
        '''全局设置里切换游戏目录后，让版本列表与本页选择保持一致。'''

        try:
            path = self.config.get_mc_dir()
        except Exception:
            return
        self.version_mgr = version_core.VersionManager(path)
        self._refresh_game_dir_combo(path)
        try:
            self._load_installed_versions()
        except Exception:
            pass

    def _refresh_game_dir_combo(self, select_path: str=''):
        self._refreshing_dirs = True
        self.game_dir_combo.blockSignals(True)
        self.game_dir_combo.clear()
        dirs = self._saved_game_dirs()
        for path in dirs:
            self.game_dir_combo.addItem(path, path)
        if not dirs:
            self.game_dir_combo.addItem('未选择游戏文件夹', '')
        desired = select_path or self.config.get('selected_game_dir', '') or self.config.get_mc_dir() or ''
        index = self.game_dir_combo.findData(desired)
        self.game_dir_combo.setCurrentIndex(index if index >= 0 else 0)
        self.game_dir_combo.blockSignals(False)
        self._refreshing_dirs = False

    def _show_game_dir_menu(self, pos):
        from PySide6.QtWidgets import QMenu
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        path = str(self.game_dir_combo.currentData() or '')
        if not path:
            path = str(self.config.get_mc_dir() or '')
        menu = QMenu(self)
        open_action = menu.addAction('打开文件夹位置')
        open_action.setEnabled(bool(path) and Path(path).is_dir())
        menu.addSeparator()
        add_action = menu.addAction('添加目录')
        remove_action = menu.addAction('移除目录')
        remove_action.setEnabled(bool(self.game_dir_combo.currentData()))
        chosen = menu.exec(self.game_dir_combo.mapToGlobal(pos))
        if chosen is open_action and path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        elif chosen is add_action:
            self._on_add_game_dir()
        elif chosen is remove_action:
            self._on_remove_game_dir()

    def _on_game_dir_changed(self, index):
        if self._refreshing_dirs:
            return
        path = self.game_dir_combo.itemData(index) or ''
        if not path or not Path(path).is_dir():
            return
        if self._dir_key(path) == self._dir_key(self.version_mgr.mc_dir or ''):
            return
        self._apply_game_dir(path)

    def _apply_game_dir(self, path: str):
        self.config.set('selected_game_dir', path, auto_save=False)
        self.config.set('mc_dir', path, auto_save=False)
        save_config_or_notify(self.config, self)
        self.version_mgr = version_core.VersionManager(path)
        self._refresh_game_dir_combo(path)
        self._load_installed_versions()
        self.game_dir_changed.emit(path)

    def _on_add_game_dir(self):
        path = QFileDialog.getExistingDirectory(self, '选择游戏文件夹（.minecraft）')
        if not path:
            return
        path = str(Path(path))
        dirs = list(self.config.get('game_dirs', []) or [])
        if not any((self._dir_key(d) == self._dir_key(path) for d in dirs)):
            dirs.append(path)
            self.config.set('game_dirs', dirs)
        self._apply_game_dir(path)

    def _on_remove_game_dir(self):
        path = self.game_dir_combo.currentData() or ''
        if not path:
            return
        dirs = list(self.config.get('game_dirs', []) or [])
        if len(dirs) <= 1:
            QMessageBox.information(self, '无法移除', '至少需要保留一个游戏文件夹。\n这里只会从列表移除，不会删除任何文件。')
            return
        key = self._dir_key(path)
        remaining = [d for d in dirs if self._dir_key(d) != key]
        self.config.set('game_dirs', remaining)
        current = self.config.get('selected_game_dir', '') or self.config.get_mc_dir() or ''
        if self._dir_key(current) == key:
            next_dir = next((d for d in remaining if Path(d).is_dir()), '')
            if not next_dir:
                self.config.set('game_dirs', dirs)
                QMessageBox.information(self, '无法移除', '其余已保存的游戏文件夹不存在，无法切换。\n请先添加一个有效的游戏文件夹。')
                return
            self._apply_game_dir(next_dir)
            return
        self._refresh_game_dir_combo()
        self._load_installed_versions()
        self.game_dir_changed.emit(self.config.get('selected_game_dir', '') or '')

    _LOADER_ICON_FILES = {'forge': 'forge.png', 'fabric': 'fabric.png', 'neoforge': 'neo_forge.png', 'optifine': 'optifine.png'}
    def _version_icon(
        self, version_type: str, loader: str = '', version_id: str = '',
        category: str = '',
    ) -> QIcon:
        if version_id:
            try:
                meta_icon = version_meta_icon(
                    self.version_mgr.mc_dir, version_id, self.config,
                    version_type=version_type, loader=loader,
                )
            except Exception:
                meta_icon = None
            if meta_icon is not None and Path(meta_icon).is_file():
                return QIcon(str(meta_icon))
            version_dir = Path(self.version_mgr.mc_dir) / 'versions' / version_id
            for relative in (
                'icon.png', 'icon.jpg', 'icon.jpeg', 'icon.webp',
                'pack.png', 'pack.jpg', 'pack.jpeg',
                'logo.png', 'logo.jpg', 'logo.jpeg',
                'thumbnail.png', 'thumbnail.jpg', 'loading/logo.png',
            ):
                icon_path = version_dir / relative
                if not icon_path.is_file():
                    continue
                if QPixmap(str(icon_path)).isNull():
                    continue
                return QIcon(str(icon_path))
        filename = self._LOADER_ICON_FILES.get(str(loader or '').lower())
        if not filename:
            category = str(category or '').lower()
            if category in ('fool', 'old', 'preview'):
                filename = {
                    'fool': 'GoldBlock.png',
                    'old': 'CobbleStone.png',
                    'preview': 'CommandBlock.png',
                }[category]
            else:
                filename = (
                    'Release.png'
                    if str(version_type).lower() == 'release'
                    else 'Snapshoot.png'
                )
        from core.resources import asset_path
        path = asset_path(filename)
        if path.is_file():
            return QIcon(str(path))
        return QIcon()

    def _make_installed_item(self, version_id: str, version_type: str, loader: str):
        from core.version_classifier import classify_version
        display_name = version_display_name(self.config, version_id)
        text = f'{display_name}  [{version_id}]' if display_name and display_name != version_id else version_id
        item = QListWidgetItem(text)
        item.setSizeHint(QSize(0, 38))
        item.setTextAlignment(Qt.AlignVCenter | Qt.AlignLeft)
        item.setIcon(self._version_icon(
            version_type, loader, version_id,
            classify_version({'id': version_id, 'type': version_type}),
        ))
        item.setData(Qt.UserRole, version_id)
        item.setData(Qt.UserRole + 1, text)
        item.setToolTip(text)
        return item

    @staticmethod
    def _empty_installed_item():
        item = QListWidgetItem('暂无已安装版本')
        item.setFlags(Qt.NoItemFlags)
        item.setForeground(QColor(128, 128, 128))
        return item

    def _insert_installed_item(self, item, version_id: str):
        for index in range(self.installed_list.count() - 1, -1, -1):
            if not self.installed_list.item(index).data(Qt.UserRole):
                self.installed_list.takeItem(index)
        key = _natural_key(version_id)
        insert_at = self.installed_list.count()
        for index in range(self.installed_list.count()):
            other_id = str(self.installed_list.item(index).data(Qt.UserRole) or '')
            if other_id and key > _natural_key(other_id):
                insert_at = index
                break
        self.installed_list.insertItem(insert_at, item)
        self._version_items[version_id] = item
        self.installed_list.setCurrentItem(item)

    def _remove_installed_item(self, version_id: str):
        item = self._version_items.pop(version_id, None)
        if item is None:
            for index in range(self.installed_list.count()):
                candidate = self.installed_list.item(index)
                if candidate.data(Qt.UserRole) == version_id:
                    item = candidate
                    break
        row = self.installed_list.row(item) if item is not None else -1
        if item is not None:
            self.installed_list.takeItem(row)
        self._validation.pop(version_id, None)
        if self.installed_list.count() == 0:
            self.installed_list.addItem(self._empty_installed_item())
        else:
            self.installed_list.setCurrentRow(min(max(row, 0), self.installed_list.count() - 1))
        self._on_installed_selection_changed()

    def _refresh_renamed_item(self, old_id: str, new_id: str):
        old_item = self._version_items.pop(old_id, None)
        if old_item is not None:
            self.installed_list.takeItem(self.installed_list.row(old_item))
        self._validation.pop(old_id, None)
        self._nicknames = self.config.get('version_nicknames', {}) or {}
        version_dir = Path(self.version_mgr.mc_dir) / 'versions' / new_id
        data = {}
        try:
            data = json.loads((version_dir / f'{new_id}.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        version_type = str(data.get('type') or 'release')
        loader = version_core.detect_version_loader(new_id, data, version_dir)
        item = self._make_installed_item(new_id, version_type, loader)
        self._insert_installed_item(item, new_id)
        self._start_validation([new_id])

    def _load_installed_versions(self):
        try:
            versions = self.version_mgr.get_installed_versions(strict=True)
        except Exception as exc:
            scan_error = str(
                getattr(self.version_mgr, 'last_versions_error', '') or ''
            )
            if scan_error:
                self._installed_load_retries = 0
                self._installed_load_retry_pending = False
                self.installed_list.setUpdatesEnabled(False)
                self.installed_list.clear()
                item = QListWidgetItem(f'⚠ {scan_error}')
                item.setFlags(Qt.NoItemFlags)
                self.installed_list.addItem(item)
                self._validation = {}
                self._version_items = {}
                self.installed_list.setUpdatesEnabled(True)
                self._on_installed_selection_changed()
                return
            # 安装刚结束时文件系统/杀毒软件可能短暂占用目录；不要立刻把
            # “加载失败”盖到列表上，稍后自动重试。
            retries = int(getattr(self, '_installed_load_retries', 0))
            if retries < 3:
                self._installed_load_retries = retries + 1
                if not getattr(self, '_installed_load_retry_pending', False):
                    self._installed_load_retry_pending = True
                    QTimer.singleShot(500, self._retry_load_installed)
                return
            self._installed_load_retries = 0
            self._installed_load_retry_pending = False
            if self.installed_list.count() == 0:
                self.installed_list.addItem('加载失败！点击重试')
                self._on_installed_selection_changed()
            return
        self._installed_load_retries = 0
        self._installed_load_retry_pending = False
        versions.sort(
            key=lambda v: _natural_key(str(v.get('id', ''))),
            reverse=True,
        )
        self.installed_list.setUpdatesEnabled(False)
        self.installed_list.clear()
        self._validation = {}
        self._version_items = {}
        self._nicknames = self.config.get('version_nicknames', {})
        try:
            for v in versions:
                vid = v.get('id', 'unknown')
                vtype = v.get('type', '')
                item = self._make_installed_item(
                    vid, vtype, str(v.get('loader') or '')
                )
                self.installed_list.addItem(item)
                self._version_items[vid] = item
            if not versions:
                scan_error = str(
                    getattr(self.version_mgr, 'last_versions_error', '') or ''
                )
                if scan_error:
                    error_item = QListWidgetItem(f'⚠ {scan_error}')
                    error_item.setFlags(Qt.NoItemFlags)
                    self.installed_list.addItem(error_item)
                else:
                    self.installed_list.addItem(self._empty_installed_item())
            else:
                self.installed_list.setCurrentRow(0)
                self._start_validation(list(self._version_items))
        except Exception:
            if self.installed_list.count() == 0:
                self.installed_list.addItem('加载失败！点击重试')
        self.installed_list.setUpdatesEnabled(True)
        self._on_installed_selection_changed()
        try:
            self.installed_list.fade_in()
        except RuntimeError:
            pass

    def _retry_load_installed(self):
        self._installed_load_retry_pending = False
        self._load_installed_versions()

    def _start_validation(self, version_ids):
        old = self._validation_worker
        if old is not None and old.isRunning():
            try:
                old.terminate()
                old.wait(300)
            except RuntimeError:
                pass
        self._validation_worker = VersionValidationWorker(self.version_mgr.mc_dir, version_ids)
        self._validation_worker.done.connect(self._on_validation_done)
        self._validation_worker.finished.connect(self._on_validation_finished)
        self._validation_worker.start()

    def _on_validation_finished(self):
        worker = self.sender()
        if self._validation_worker is worker:
            self._validation_worker = None
        if worker is not None:
            worker.deleteLater()

    def _on_validation_done(self, result: dict):
        self._validation.update(result or {})
        for vid, info in self._validation.items():
            item = self._version_items.get(vid)
            if item is None:
                continue
            base_text = str(item.data(Qt.UserRole + 1) or item.data(Qt.UserRole) or vid)
            item.setText(base_text)
            item.setData(Qt.ForegroundRole, None)
            item.setToolTip('')
            issues = info.get('issues') or []
            if not issues:
                continue
            item.setForeground(QColor('#ff6b6b'))
            if info.get('fatal'):
                item.setText(base_text + '    [错误：不可启动]')
            else:
                item.setText(base_text + '    [需修复]')
            item.setToolTip('；'.join(issues))

    def _on_installed_clicked(self, item):
        if item is None:
            return
        if str(item.text() or '').startswith('加载失败'):
            self._load_installed_versions()

    def _on_installed_selection_changed(self):
        item = self.installed_list.currentItem()
        ok = bool(item and item.data(Qt.UserRole))
        self.rename_btn.setEnabled(ok)
        self.delete_btn.setEnabled(ok)
        self.open_folder_btn.setEnabled(ok)

    def _on_installed_double_clicked(self, item):
        version_id = item.data(Qt.UserRole)
        if not version_id:
            return
        info = self._validation.get(version_id)
        if info and info.get('fatal'):
            QMessageBox.warning(self, '版本损坏', f'版本「{version_id}」存在无法自动修复的错误：\n' + '\n'.join(info.get('issues') or ['未知错误']) + '\n\n该版本只能显示，不能选择或启动。请删除后重新安装。')
            return
        self.config.set('selected_version', version_id)
        save_config_or_notify(self.config, self)
        self.version_selected.emit(version_id)

    def _on_open_version_folder(self):
        item = self.installed_list.currentItem()
        if item and item.data(Qt.UserRole):
            self._open_version_folder_for(item.data(Qt.UserRole))

    def _open_version_folder_for(self, version_id):
        path = Path(self.config.get_mc_dir()) / 'versions' / version_id
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def _rename_version_error(self, name: str, current_id: str) -> str:
        '''重命名前的完整校验，包括与任意现有文件夹重名。'''

        name = (name or '').strip()
        if not name:
            return '名称不能为空！'
        if '*' in name:
            return "名称不能包含 '*' 字符！"
        if re.search('[<>:"/\\\\|?*\\x00-\\x1f]', name):
            return '名称不能包含 < > : " / \\ | ? * 等字符！'
        if name.endswith((' ', '.')):
            return '名称不能以空格或点结尾！'
        if len(name.encode('utf-8')) > 200:
            return '名称过长（UTF-8 编码不能超过 200 字节）！'
        if is_windows_reserved_name(name):
            return '该名称为系统保留名称，请更换！'
        if name.casefold() == str(current_id).casefold():
            return '新名称与当前版本名称相同！'
        versions_dir = Path(self.version_mgr.mc_dir) / 'versions'
        try:
            entries = list(versions_dir.iterdir())
        except OSError:
            entries = []
        for item in entries:
            if item.name.casefold() == name.casefold():
                return '不可与现有文件夹重名！'
        return ''

    def _version_running(self, version_id):
        try:
            window = self.window()
            return bool(
                window is not None
                and hasattr(window, 'is_version_running')
                and window.is_version_running(version_id)
            )
        except RuntimeError:
            return False

    def _on_rename_version(self):
        current = self.installed_list.currentItem()
        if not current:
            return
        version_id = current.data(Qt.UserRole)
        if not version_id:
            return
        if self._version_running(version_id):
            QMessageBox.warning(self, '无法重命名', '该版本的游戏正在运行，请先关闭游戏后再重命名。')
            return
        rename_dialog = FramelessInputDialog(self, '重命名版本', f'请输入新的版本名称（当前：{version_id}）\n名称不能与 versions 目录中任何现有文件夹重名：', version_id, validator=(lambda value: self._rename_version_error(value, version_id)))
        if rename_dialog.exec() != QDialog.Accepted:
            return
        new_name = rename_dialog.value.strip()
        if new_name == version_id:
            return
        if not self.version_mgr.rename_version(
            version_id, new_name, running_check=self._version_running
        ):
            reason = (
                getattr(self.version_mgr, 'last_rename_error', '')
                or '无法重命名版本，请检查权限或目录状态'
            )
            QMessageBox.critical(self, '重命名失败', reason)
            return
        self._refresh_renamed_item(version_id, new_name)
        self.version_installed.emit(new_name)
        QMessageBox.information(self, '成功', f'版本已重命名为：{new_name}')

    def _on_delete_version(self):
        current = self.installed_list.currentItem()
        if not current:
            return
        version_id = current.data(Qt.UserRole)
        if not version_id:
            return
        if self._version_running(version_id):
            QMessageBox.warning(self, '无法删除', '该版本的游戏正在运行，请先关闭游戏后再删除。')
            return
        if self._delete_worker is not None and self._delete_worker.isRunning():
            return
        reply = QMessageBox.question(self, '确认删除', f'确定要删除版本 {version_id} 及其所有文件吗？\n此操作不可撤销！', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        version_dir = Path(self.config.get_mc_dir()) / 'versions' / version_id
        self.delete_btn.setEnabled(False)
        self.delete_btn.setText('删除中...')
        worker = version_core.VersionDeleteWorker(
            version_id, version_dir, self,
            running_check=(lambda: self._version_running(version_id)),
        )
        self._delete_worker = worker
        worker.done.connect(self._on_version_delete_done)
        worker.failed.connect(self._on_version_delete_failed)
        worker.finished.connect((lambda w=worker: self._on_version_delete_finished(w)))
        worker.start()

    def _on_version_delete_done(self, version_id):
        version_core.cleanup_deleted_version(self.config, version_id)
        self.delete_btn.setText('删除')
        self._remove_installed_item(version_id)
        self.version_installed.emit(version_id)
        QMessageBox.information(self, '成功', f'版本 {version_id} 已删除')

    def _on_version_delete_failed(self, version_id, error):
        self.delete_btn.setText('删除')
        self.delete_btn.setEnabled(self.installed_list.currentItem() is not None)
        try:
            version_dir = Path(self.config.get_mc_dir()) / 'versions' / version_id
            partial = version_dir.exists()
        except Exception:
            partial = False
        if partial:
            QMessageBox.critical(
                self,
                '删除未完成',
                f'版本 {version_id} 只删除了部分文件，当前目录可能已不完整。\n\n'
                f'原因：{error}\n\n'
                '请关闭正在运行的游戏后再次点击“删除”清理残留目录。',
            )
        else:
            QMessageBox.critical(
                self,
                '删除失败',
                f'无法删除版本 {version_id}：{error}\n\n'
                '如果游戏正在运行，请先退出游戏后重试。',
            )

    def _on_cleanup_residual_versions(self):
        try:
            paths = self.version_mgr.get_residual_version_dirs()
        except Exception as exc:
            QMessageBox.critical(self, '清理残留失败', str(exc))
            return
        if not paths:
            QMessageBox.information(self, '清理残留', '没有发现残留版本目录。')
            return
        names = chr(10).join(f'- {path.name}' for path in paths[:12])
        if len(paths) > 12:
            names += f'{chr(10)}... 以及另外 {len(paths) - 12} 个目录'
        reply = QMessageBox.question(
            self,
            '确认清理残留',
            f'发现 {len(paths)} 个没有完整版本信息的残留目录：{chr(10)}{chr(10)}{names}'
            f'{chr(10)}{chr(10)}这些目录无法正常启动，清理后不可恢复。确定继续吗？',
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
        self.cleanup_residual_btn.setEnabled(False)
        self.cleanup_residual_btn.setText('清理中...')
        worker = version_core.VersionResidualCleanupWorker(paths, self)
        self._cleanup_residual_worker = worker
        worker.done.connect(self._on_residual_cleanup_done)
        worker.finished.connect(lambda w=worker: w.deleteLater())
        worker.start()

    def _on_residual_cleanup_done(self, removed, failed):
        self.cleanup_residual_btn.setEnabled(True)
        self.cleanup_residual_btn.setText('清理残留')
        self._cleanup_residual_worker = None
        self._load_installed_versions()
        if failed:
            QMessageBox.warning(
                self, '清理残留',
                f'已清理 {removed} 个目录，仍有 {failed} 个目录被占用，请关闭游戏后重试。',
            )
        else:
            QMessageBox.information(self, '清理残留', f'已清理 {removed} 个残留目录。')

    def _on_version_delete_finished(self, worker):
        if self._delete_worker is worker:
            self._delete_worker = None
        worker.deleteLater()

    def _build_available_page(self):
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(30, 24, 30, 24)
        layout.setSpacing(12)
        header_row = QHBoxLayout()
        title = QLabel('下载游戏版本')
        title.setFont(ui_font(20, QFont.DemiBold))
        title.setStyleSheet('color: palette(text);')
        header_row.addWidget(title)
        header_row.addStretch(1)
        layout.addLayout(header_row)

        # 原来顶部胶囊筛选行的位置改成分类下拉选择器。
        filter_row = QHBoxLayout()
        category_label = QLabel('版本类别')
        category_label.setStyleSheet(
            'color:#A8C8C8; font-size:12.5px; font-weight:500;'
        )
        filter_row.addWidget(category_label, 0, Qt.AlignVCenter)
        self.available_category_combo = RoundedSelect()
        for key, label in CATEGORIES:
            self.available_category_combo.addItem(label, key)
        self.available_category_combo.setCurrentIndex(0)
        self.available_category_combo.setFixedHeight(34)
        self.available_category_combo.setMinimumWidth(168)
        self.available_category_combo.currentIndexChanged.connect(
            self._on_category_combo_changed
        )
        filter_row.addWidget(self.available_category_combo)
        filter_row.addStretch(1)
        refresh_btn = QPushButton('刷新')
        refresh_btn.clicked.connect(self._load_available_versions_async)
        refresh_btn.setFixedHeight(30)
        refresh_btn.setStyleSheet(
            'QPushButton { background:rgba(136,221,221,0.14); color:palette(text);'
            ' border:1px solid rgba(136,221,221,0.55); border-radius:7px;'
            ' padding:0 16px; }'
            'QPushButton:hover { background:rgba(136,221,221,0.24); }'
        )
        filter_row.addWidget(
            refresh_btn, 0, Qt.AlignRight | Qt.AlignVCenter
        )
        layout.addLayout(filter_row)

        right = QVBoxLayout()
        right.setSpacing(8)
        self.available_error_label = ClickableLabel('')
        self.available_error_label.setWordWrap(True)
        self.available_error_label.setStyleSheet(
            'color:#ff8a8a; font-size:12px; padding:2px 4px;'
        )
        self.available_error_label.clicked.connect(
            self._retry_available_versions
        )
        self.available_error_label.hide()
        right.addWidget(self.available_error_label)
        self.available_browser = VersionBrowserView()
        self.available_browser.version_activated.connect(
            self.show_detail_page
        )
        self.available_browser.version_save_requested.connect(
            self._save_version_as
        )
        self.available_browser.version_changelog_requested.connect(
            self._open_version_changelog
        )
        self.available_browser.version_server_requested.connect(
            self._download_server_jar
        )
        right.addWidget(self.available_browser, 1)
        self.available_loading = LoadingOverlay(
            self.available_browser.viewport()
        )
        self.available_loading.attach_to(self.available_browser.viewport())
        self.available_loading.retry_requested.connect(
            self._retry_available_versions
        )
        layout.addLayout(right, 1)

        progress_group = QGroupBox()
        progress_group.setStyleSheet('\n            QGroupBox {\n                background: rgba(30,41,41,0.84);\n                border: 1px solid rgba(255,255,255,0.22);\n                border-radius: 8px;\n                padding-top: 8px;\n            }\n        ')
        progress_layout = QVBoxLayout(progress_group)
        progress_layout.setContentsMargins(12, 12, 12, 12)
        self.download_status_label = QLabel('就绪')
        self.download_status_label.setStyleSheet('color: rgba(255,255,255,0.6); font-size: 13px;')
        progress_layout.addWidget(self.download_status_label)
        self.download_progress_bar = SmoothProgressBar()
        self.download_progress_bar.setRange(0, 100)
        self.download_progress_bar.reset_value()
        self.download_progress_bar.hide()
        self.download_progress_bar.setStyleSheet('\n            QProgressBar { background:#333; border-radius:6px; height:12px; }\n            QProgressBar::chunk { background:#88DDDD; border-radius:6px; }\n        ')
        progress_layout.addWidget(self.download_progress_bar)
        self.cancel_download_btn = QPushButton('取消下载')
        self.cancel_download_btn.hide()
        self.cancel_download_btn.clicked.connect(self._on_cancel_download)
        self.cancel_download_btn.setStyleSheet('\n            QPushButton { background:#6c2a2a; color:white; border:none;\n                          border-radius:4px; padding:4px 8px; }\n            QPushButton:hover { background:#8a3a3a; }\n        ')
        progress_layout.addWidget(self.cancel_download_btn)
        layout.addWidget(progress_group)
        return widget

    def _combo_style(self):
        return '\n            QComboBox {\n                background: rgba(255,255,255,0.05);\n                border: 1px solid rgba(255,255,255,0.1);\n                border-radius: 6px; color:#f0f0f0; padding:4px 8px;\n            }\n            QComboBox::drop-down { border:none; }\n            \n        '

    def _install_busy(self) -> bool:
        for job in list(self._install_jobs.values()):
            worker = job.get('worker')
            try:
                if worker is not None and worker.isRunning() and not getattr(worker, '_cancelled', False):
                    return True
            except RuntimeError:
                continue
        worker = self._modpack_worker
        try:
            if worker is not None and worker.isRunning():
                return True
        except RuntimeError:
            pass
        return False

    def _suspend_available_refresh(self):
        '''安装/导入开始后停止正在进行的版本清单请求，完成后再刷新。'''

        self._pending_available_refresh = True
        self._load_gen += 1
        old = self._load_worker
        if old is not None:
            try:
                if old.isRunning():
                    old.cancel()
                    old.setParent(None)
                    _DETACHED_LOADERS.add(old)
                    old.finished.connect((lambda w=old: _DETACHED_LOADERS.discard(w)))
                    old.finished.connect(old.deleteLater)
            except RuntimeError:
                pass
            self._load_worker = None
        self._loading = False

    def _on_category_combo_changed(self, index):
        combo = getattr(self, 'available_category_combo', None)
        key = combo.itemData(index) if combo is not None else 'all'
        key = str(key or 'all')
        if key not in CATEGORY_LABELS:
            key = 'all'
        if key == getattr(self, '_available_filter', 'all'):
            return
        self._available_filter = key
        self._render_available_versions(self._available_versions)

    def _set_available_filter(self, key):
        key = str(key or 'all')
        if key not in CATEGORY_LABELS:
            key = 'all'
        combo = getattr(self, 'available_category_combo', None)
        if combo is not None:
            index = combo.findData(key)
            if index >= 0:
                combo.blockSignals(True)
                combo.setCurrentIndex(index)
                combo.blockSignals(False)
        self._available_filter = key
        self._render_available_versions(self._available_versions)

    def _load_available_versions_async(self, silent=False):
        if self._install_busy():
            self._pending_available_refresh = True
            return
        # 分类切换只在本地重排；网络请求始终获取完整版本清单。
        vtype = 'all'
        if (
            self._load_worker is not None
            and (self._loading or self._load_worker.isRunning())
            and vtype == getattr(self, '_load_filter', None)
        ):
            return
        self._available_silent = bool(silent)
        self._cached_versions_shown = False
        self._available_load_failed = False
        try:
            self.available_error_label.hide()
        except (AttributeError, RuntimeError):
            pass
        self._load_gen += 1
        gen = self._load_gen
        old = self._load_worker
        if old is not None and old.isRunning():
            try:
                old.cancel()
                old.setParent(None)
                _DETACHED_LOADERS.add(old)
                old.finished.connect((lambda w=old: _DETACHED_LOADERS.discard(w)))
                old.finished.connect(old.deleteLater)
            except RuntimeError:
                pass
        self._load_worker = None
        self._loading = False
        if not silent:
            self.available_browser.clear()
            self.available_loading.start('正在加载版本列表', 0)
        mirror_urls = self.config.get_version_mirrors() or ['https://launchermeta.mojang.com', 'https://bmclapi2.bangbang93.com', 'https://openbmclapi.bangbang93.com']
        source = str(
            self.config.get('version_list_source', 'auto') or 'auto'
        ).lower()
        prefer = 'bmclapi' if source == 'bmclapi' else 'official'
        self._load_filter = vtype
        self._loading = True
        self._load_worker = LoadVersionsWorker(
            mirror_urls, 'all', prefer=prefer
        )
        self._load_worker.progress.connect(self.available_loading.set_progress)
        self._load_worker.cached.connect((lambda versions, g=gen: self._on_cached_versions(versions, g)))
        self._load_worker.status.connect(self._on_version_load_status)
        self._load_worker.loaded.connect((lambda versions, g=gen: self._on_versions_loaded(versions, g)))
        self._load_worker.start()

    def _available_row_info(
        self, version, category,
        latest_release_id='', latest_preview_id='',
    ):
        version_id = str(version.get('id') or '')
        date_text = format_release_time(version)
        if latest_release_id and version_id == latest_release_id:
            return f'最新正式版，发布于 {date_text}'
        if latest_preview_id and version_id == latest_preview_id:
            return f'最新预览版，发布于 {date_text}'
        if category == 'fool':
            lore = fool_registry.lore_text(version, date_text)
            if lore:
                return lore
            year = release_year(version)
            return f'{year} | 愚人节版本' if year else '愚人节版本'
        return date_text

    def _available_icon(self, version, category):
        version_type = str(version.get('type') or '')
        key = (version_type.lower(), str(category or '').lower())
        icon = self._available_icon_cache.get(key)
        if icon is None:
            # 在线版本列表只需要类型图标；不要为每一项读取已安装版本目录，
            # 否则展开正式版/快照版时会同步扫描上百个路径，造成卡顿。
            icon = self._version_icon(
                version_type, category=category
            )
            self._available_icon_cache[key] = icon
        return icon

    def _on_lore_updated(self):
        if self._available_versions:
            self._render_available_versions(
                self._available_versions, preserve_scroll=True
            )

    def _release_load_worker(self, worker):
        '''保留 QThread 引用到真正 finished，避免槽内 deleteLater 销毁运行中线程。'''

        if worker is None:
            return
        try:
            if worker.isFinished():
                worker.deleteLater()
                return
            _DETACHED_LOADERS.add(worker)
            worker.finished.connect(
                (lambda w=worker: (
                    _DETACHED_LOADERS.discard(w), w.deleteLater()
                ))
            )
        except RuntimeError:
            pass

    def _on_cached_versions(self, versions, generation=None):
        if generation is not None and generation != self._load_gen:
            return
        if not versions:
            return
        self._cached_versions_shown = True
        try:
            self.available_error_label.hide()
        except (AttributeError, RuntimeError):
            pass
        self._render_available_versions(versions)
        try:
            self.available_loading.stop()
        except RuntimeError:
            pass

    def _on_version_load_status(self, text):
        try:
            self.available_loading.set_text(str(text))
        except (AttributeError, RuntimeError):
            pass

    def _on_versions_loaded(self, versions, generation=None):
        if generation is not None and generation != self._load_gen:
            return
        silent = bool(getattr(self, '_available_silent', False))
        self._available_silent = False
        self._loading = False
        worker = self._load_worker
        self._load_worker = None
        if worker is not None:
            self._release_load_worker(worker)
        if not versions:
            if getattr(self, '_cached_versions_shown', False):
                self.available_loading.stop()
                try:
                    self.available_error_label.setText(
                        '加载失败！当前显示缓存内容，点击重试'
                    )
                    self.available_error_label.show()
                except (AttributeError, RuntimeError):
                    pass
                return
            if silent:
                self.available_loading.stop()
            elif self._available_retry_count < 1:
                # 网络抖动导致清单偶发加载失败时自动重试一次，避免用户刚点下载
                # 就看到“加载失败”，再点一次又成功。
                self._available_retry_count += 1
                self.available_loading.set_progress(5)
                QTimer.singleShot(800, self._load_available_versions_async)
                return
            else:
                self._available_retry_count = 0
                offline = not net.network_available()
                reason = (
                    '未连接到互联网，无法获取版本列表'
                    if offline else '获取版本列表失败，请检查网络连接'
                )
                self.available_loading.fail(reason)
            return
        self._available_retry_count = 0
        self._available_load_failed = False
        try:
            self.available_error_label.hide()
        except (AttributeError, RuntimeError):
            pass
        self._render_available_versions(versions)
        if not silent:
            self.available_loading.stop()

    def _render_available_versions(self, versions, preserve_scroll=False):
        source = list(versions or [])
        self._available_versions = source
        if not source:
            self.available_browser.clear()
            return

        groups = grouped_versions(source)

        def _version_order(version):
            return (
                str(
                    version.get('releaseTime')
                    or version.get('time')
                    or ''
                ),
                _natural_key(str(version.get('id') or '')),
            )

        for items in groups.values():
            items.sort(key=_version_order, reverse=True)

        latest_release = groups['release'][0] if groups['release'] else None
        preview_pool = groups['preview'] or groups['snapshot']
        latest_preview = preview_pool[0] if preview_pool else None
        if latest_release is not None and latest_preview is not None:
            release_date = parse_release_datetime(latest_release)
            preview_date = parse_release_datetime(latest_preview)
            if (
                release_date is not None
                and preview_date is not None
                and preview_date <= release_date
            ):
                latest_preview = None

        latest_items = []
        latest_release_id = ''
        latest_preview_id = ''
        if latest_release is not None:
            latest_release_id = str(latest_release.get('id') or '')
            latest_items.append((latest_release, 'release'))
        if latest_preview is not None:
            latest_preview_id = str(latest_preview.get('id') or '')
            latest_items.append(
                (latest_preview, classify_version(latest_preview))
            )

        filter_key = getattr(self, '_available_filter', 'all')
        if filter_key not in CATEGORY_LABELS:
            filter_key = 'all'

        def row_info(version, category):
            return self._available_row_info(
                version, category, latest_release_id, latest_preview_id
            )

        if filter_key == 'all':
            remaining = {key: list(items) for key, items in groups.items()}
            if latest_release_id:
                remaining['release'] = [
                    item for item in remaining['release']
                    if str(item.get('id') or '') != latest_release_id
                ]
            if latest_preview_id:
                for key in ('preview', 'snapshot'):
                    remaining[key] = [
                        item for item in remaining[key]
                        if str(item.get('id') or '') != latest_preview_id
                    ]
            sections = []
            for key in GROUP_ORDER:
                items = [
                    (version, key) for version in remaining.get(key, [])
                ]
                if items:
                    sections.append((key, CATEGORY_LABELS[key], items))
            self.available_browser.set_data(
                latest_items=latest_items,
                sections=sections,
                row_info=row_info,
                icon_provider=self._available_icon,
                all_mode=True,
                preserve_scroll=preserve_scroll,
            )
        else:
            flat_items = [
                (version, filter_key)
                for version in groups.get(filter_key, [])
            ]
            self.available_browser.set_data(
                flat_items=flat_items,
                row_info=row_info,
                icon_provider=self._available_icon,
                all_mode=False,
                preserve_scroll=preserve_scroll,
            )
        try:
            self.available_browser.fade_in()
        except RuntimeError:
            pass

    def _retry_available_versions(self):
        self._available_retry_count = 0
        self._available_load_failed = False
        try:
            self.available_error_label.hide()
        except (AttributeError, RuntimeError):
            pass
        self._load_available_versions_async()

    def _version_entry(self, version_id):
        version_id = str(version_id or '').strip()
        for version in getattr(self, '_available_versions', []) or []:
            if str(version.get('id') or '') == version_id:
                return version
        return {}

    def _track_utility_worker(self, worker):
        self._utility_workers.add(worker)

        def cleanup(w=worker):
            self._utility_workers.discard(w)
            try:
                w.deleteLater()
            except RuntimeError:
                pass

        worker.finished.connect(cleanup)
        worker.start()

    def _save_version_as(self, version_id):
        version_id = str(version_id or '').strip()
        if not version_id:
            return
        entry = self._version_entry(version_id)
        try:
            mc_dir = Path(self.config.get_mc_dir())
        except Exception:
            mc_dir = Path.home()
        last_dir = str(self.config.get('version_json_save_dir', '') or '')
        start_dir = Path(last_dir) if last_dir and Path(last_dir).is_dir() else (
            mc_dir if mc_dir.is_dir() else Path.home()
        )
        folder = QFileDialog.getExistingDirectory(
            self, '选择另存为文件夹', str(start_dir)
        )
        if not folder:
            return
        target_root = Path(folder)
        if not target_root.is_dir():
            QMessageBox.warning(self, '另存为', '选择的文件夹不存在')
            return
        try:
            self.config.set('version_json_save_dir', str(target_root))
        except Exception:
            pass
        safe_id = net.sanitize_filename(version_id, 'version')
        task_id = (
            f'save-{version_id}-{int(time.time() * 1000)}-'
            f'{time.monotonic_ns()}'
        )
        worker = VersionExportWorker(
            version_id, str(entry.get('url') or ''), target_root
        )
        manager = DownloadManager.instance()
        manager.start_task(
            task_id, f'另存为 {version_id}',
            steps=[
                {
                    'text': f'保存 {safe_id}.json',
                    'state': 'active', 'percent': 0.0,
                },
                {
                    'text': f'下载 {safe_id}.jar',
                    'state': 'pending', 'percent': 0.0,
                },
            ],
            cancel_callback=worker.cancel,
        )
        status_text = f'正在获取 Minecraft {version_id} 的版本信息...'
        manager.update_task(task_id, percent=0.0, status=status_text)
        manager.update_step(task_id, 0, state='active', percent=0.0)
        context = {
            'task_id': task_id,
            'version_id': version_id,
            'version_dir': str(worker.version_dir),
            'worker': worker,
            'last_time': time.monotonic(),
            'last_done': 0,
            'last_total': 0,
            'speed_text': '',
            'status_text': status_text,
            'phase': 'json',
            'terminal': False,
        }
        self._save_downloads[worker] = context
        self._utility_workers.add(worker)
        worker.status.connect(
            (lambda text, w=worker: self._on_save_status(w, text))
        )
        worker.json_saved.connect(
            (lambda path, w=worker: self._on_save_json_done(w, path))
        )
        worker.progress.connect(
            (lambda done, total, w=worker:
             self._on_save_progress(w, done, total))
        )
        worker.done.connect(
            (lambda path, w=worker: self._on_save_done(w, path))
        )
        worker.error.connect(
            (lambda message, w=worker: self._on_save_error(w, message))
        )
        worker.finished.connect(
            (lambda w=worker: self._on_save_finished(w))
        )
        worker.start()

    def _on_save_status(self, worker, text):
        context = self._save_downloads.get(worker)
        if (
            context is None or context.get('terminal')
            or getattr(worker, '_cancelled', False)
        ):
            return
        text = str(text or '')
        context['status_text'] = text
        DownloadManager.instance().update_task(
            context['task_id'], status=text
        )

    def _on_save_json_done(self, worker, path):
        context = self._save_downloads.get(worker)
        if (
            context is None or context.get('terminal')
            or getattr(worker, '_cancelled', False)
        ):
            return
        context['phase'] = 'jar'
        manager = DownloadManager.instance()
        manager.update_step(
            context['task_id'], 0, state='done', percent=100.0
        )
        manager.update_step(
            context['task_id'], 1, state='active', percent=0.0
        )
        manager.update_task(
            context['task_id'], percent=5.0,
            status=f'正在下载 {Path(path).stem}.jar...',
        )

    def _on_save_progress(self, worker, done, total):
        context = self._save_downloads.get(worker)
        if (
            context is None or context.get('terminal')
            or getattr(worker, '_cancelled', False)
        ):
            return
        done = max(0, int(done or 0))
        total = max(0, int(total or 0))
        if total > 0:
            context['last_total'] = total
        elif context.get('last_total'):
            total = int(context['last_total'])
        jar_percent = (
            min(100.0, done * 100.0 / total) if total > 0 else 0.0
        )
        now = time.monotonic()
        elapsed = now - float(context.get('last_time') or now)
        if elapsed >= 0.35:
            moved = done - int(context.get('last_done') or 0)
            if moved > 0:
                speed = moved / elapsed
                context['speed_text'] = self._format_download_speed(speed)
            context['last_time'] = now
            context['last_done'] = done
        manager = DownloadManager.instance()
        overall = min(99.5, 5.0 + jar_percent * 0.95)
        manager.update_task(
            context['task_id'],
            percent=overall,
            speed=context.get('speed_text') or '—',
            status=context.get('status_text') or (
                f'正在下载 {context["version_id"]}.jar...'
            ),
        )
        manager.update_step(
            context['task_id'], 1,
            state='active', percent=jar_percent,
        )

    def _on_save_done(self, worker, folder):
        context = self._save_downloads.get(worker)
        if context is None or context.get('terminal'):
            return
        if getattr(worker, '_cancelled', False):
            context['terminal'] = True
            DownloadManager.instance().finish_task(
                context['task_id'], False, '已取消'
            )
            return
        context['terminal'] = True
        folder = str(folder)
        DownloadManager.instance().finish_task(
            context['task_id'], True, f'已另存为到 {folder}'
        )
        try:
            from ui.widgets.toast import show_toast
            show_toast(f'已另存为到 {folder}', 'success', self, 4200)
        except Exception:
            pass

    def _on_save_error(self, worker, message):
        context = self._save_downloads.get(worker)
        if context is None or context.get('terminal'):
            return
        if getattr(worker, '_cancelled', False):
            context['terminal'] = True
            return
        context['terminal'] = True
        message = str(message or '另存为失败')
        DownloadManager.instance().finish_task(
            context['task_id'], False, message
        )
        QMessageBox.warning(self, '另存为失败', message)

    def _on_save_finished(self, worker):
        context = self._save_downloads.pop(worker, None)
        self._utility_workers.discard(worker)
        if context is not None and not context.get('terminal'):
            DownloadManager.instance().finish_task(
                context['task_id'], False, '另存为已取消'
            )
            context['terminal'] = True
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    def _open_version_changelog(self, version_id):
        version_id = str(version_id or '').strip()
        if not version_id:
            return
        QDesktopServices.openUrl(QUrl(version_wiki_url(version_id)))

    def _download_server_jar(self, version_id):
        version_id = str(version_id or '').strip()
        if not version_id:
            return
        entry = self._version_entry(version_id)
        try:
            mc_dir = Path(self.config.get_mc_dir())
        except Exception:
            mc_dir = Path.home()
        last_dir = str(self.config.get('version_server_last_dir', '') or '')
        start_dir = Path(last_dir) if last_dir and Path(last_dir).is_dir() else (
            mc_dir if mc_dir.is_dir() else Path.home()
        )
        folder = QFileDialog.getExistingDirectory(
            self, '选择保存服务端的文件夹', str(start_dir)
        )
        if not folder:
            return
        dest_dir = Path(folder)
        if not dest_dir.is_dir():
            QMessageBox.warning(self, '下载服务端', '选择的文件夹不存在')
            return
        try:
            self.config.set('version_server_last_dir', str(dest_dir))
        except Exception:
            pass
        dest = net.unique_path(dest_dir, server_jar_filename(version_id))
        task_id = (
            f'server-{version_id}-{int(time.time() * 1000)}-'
            f'{time.monotonic_ns()}'
        )
        worker = ServerDownloadWorker(
            version_id, str(entry.get('url') or ''), dest
        )
        manager = DownloadManager.instance()
        title = f'下载 Minecraft {version_id} 服务端'
        manager.start_task(
            task_id, title,
            steps=[{
                'text': f'下载 {dest.name}', 'state': 'active',
                'percent': 0.0,
            }],
            cancel_callback=worker.cancel,
        )
        manager.update_task(
            task_id, percent=0.0,
            status=f'正在获取 Minecraft {version_id} 服务端信息...',
        )
        manager.update_step(task_id, 0, state='active', percent=0.0)
        context = {
            'task_id': task_id,
            'version_id': version_id,
            'dest': str(dest),
            'worker': worker,
            'last_time': time.monotonic(),
            'last_done': 0,
            'last_total': 0,
            'speed_text': '',
            'status_text': f'正在获取 Minecraft {version_id} 服务端信息...',
            'terminal': False,
        }
        self._server_downloads[worker] = context
        self._utility_workers.add(worker)
        worker.status.connect(
            (lambda text, w=worker: self._on_server_status(w, text))
        )
        worker.progress.connect(
            (lambda done, total, w=worker:
             self._on_server_progress(w, done, total))
        )
        worker.done.connect(
            (lambda path, w=worker: self._on_server_done(w, path))
        )
        worker.error.connect(
            (lambda message, w=worker: self._on_server_error(w, message))
        )
        worker.finished.connect(
            (lambda w=worker: self._on_server_finished(w))
        )
        worker.start()

    def _on_server_status(self, worker, text):
        context = self._server_downloads.get(worker)
        if (
            context is None or context.get('terminal')
            or getattr(worker, '_cancelled', False)
        ):
            return
        text = str(text or '')
        context['status_text'] = text
        DownloadManager.instance().update_task(
            context['task_id'], status=text
        )

    def _on_server_progress(self, worker, done, total):
        context = self._server_downloads.get(worker)
        if (
            context is None or context.get('terminal')
            or getattr(worker, '_cancelled', False)
        ):
            return
        done = max(0, int(done or 0))
        total = max(0, int(total or 0))
        if total > 0:
            context['last_total'] = total
        elif context.get('last_total'):
            total = int(context['last_total'])
        percent = (
            min(100.0, done * 100.0 / total) if total > 0 else 0.0
        )
        now = time.monotonic()
        elapsed = now - float(context.get('last_time') or now)
        if elapsed >= 0.35:
            moved = done - int(context.get('last_done') or 0)
            if moved > 0:
                speed = moved / elapsed
                context['speed_text'] = self._format_download_speed(speed)
            context['last_time'] = now
            context['last_done'] = done
        manager = DownloadManager.instance()
        manager.update_task(
            context['task_id'],
            percent=percent,
            speed=context.get('speed_text') or '—',
            status=context.get('status_text') or (
                f'正在下载 Minecraft {context["version_id"]} 服务端...'
            ),
        )
        manager.update_step(
            context['task_id'], 0,
            state='active', percent=percent,
        )

    @staticmethod
    def _format_download_speed(value):
        try:
            speed = float(value or 0.0)
        except (TypeError, ValueError):
            speed = 0.0
        if speed >= 1024 * 1024 * 1024:
            return f'{speed / 1024 / 1024 / 1024:.2f} GB/s'
        if speed >= 1024 * 1024:
            return f'{speed / 1024 / 1024:.2f} MB/s'
        if speed >= 1024:
            return f'{speed / 1024:.1f} KB/s'
        return f'{speed:.0f} B/s'

    def _on_server_done(self, worker, path):
        context = self._server_downloads.get(worker)
        if context is None or context.get('terminal'):
            return
        if getattr(worker, '_cancelled', False):
            context['terminal'] = True
            DownloadManager.instance().finish_task(
                context['task_id'], False, '已取消'
            )
            return
        context['terminal'] = True
        path = str(path)
        DownloadManager.instance().finish_task(
            context['task_id'], True, f'服务端已保存到 {path}'
        )
        try:
            from ui.widgets.toast import show_toast
            show_toast(f'服务端已保存到 {path}', 'success', self, 4200)
        except Exception:
            pass

    def _on_server_error(self, worker, message):
        context = self._server_downloads.get(worker)
        if context is None or context.get('terminal'):
            return
        if getattr(worker, '_cancelled', False):
            context['terminal'] = True
            return
        context['terminal'] = True
        message = str(message or '服务端下载失败')
        DownloadManager.instance().finish_task(
            context['task_id'], False, message
        )
        QMessageBox.warning(self, '下载服务端失败', message)

    def _on_server_finished(self, worker):
        context = self._server_downloads.pop(worker, None)
        self._utility_workers.discard(worker)
        if context is not None and not context.get('terminal'):
            DownloadManager.instance().finish_task(
                context['task_id'], False, '服务端下载已取消'
            )
            context['terminal'] = True
        try:
            worker.deleteLater()
        except RuntimeError:
            pass

    def show_detail_page(self, version_id):
        self._current_detail_version_id = version_id
        main_window = self.window()
        stack = getattr(main_window, 'page_stack', None)
        if stack is None:
            parent = self.parent()
            while parent and not hasattr(parent, 'page_stack'):
                parent = parent.parent()
            stack = getattr(parent, 'page_stack', None)
        if stack is None:
            QMessageBox.warning(self, '错误', '无法找到页面堆叠，请检查')
            return
        from core import hotload
        detail_page = hotload.build(
            hotload.PAGES['version_detail'],
            {'version_id': version_id, 'parent': self},
        )
        self._current_detail_page = detail_page
        hotload.wire(
            detail_page, 'back_requested',
            lambda: self._close_detail_page(detail_page, stack, switch_to_version=True),
        )
        hotload.wire(detail_page, 'download_requested', self._on_download_requested)
        idx = stack.addWidget(detail_page)
        self._detail_page_indexes.append(idx)
        stack.setCurrentIndex(idx)

    def open_detail_page(self, version_id):
        self.show_detail_page(version_id)

    def _close_detail_page(self, detail_page, stack, switch_to_version=True):
        was_current = stack.currentWidget() is detail_page
        try:
            detail_page.shutdown()
        except Exception:
            pass
        idx = stack.indexOf(detail_page)
        if idx >= 0:
            stack.removeWidget(detail_page)
            detail_page.deleteLater()
            if idx in self._detail_page_indexes:
                self._detail_page_indexes.remove(idx)
        self._current_detail_page = None
        # 详情页是当前页面时，移除后 QStackedWidget 可能自动切回主页；
        # 无论是否显式要求返回，都必须恢复下载页并同步侧边栏选中项。
        if switch_to_version or was_current:
            self._switch_to_version_page()

    def _switch_to_version_page(self):
        self._select_section('available')
        main_window = self.window()
        if main_window and hasattr(main_window, 'show_download_section'):
            main_window.show_download_section('available')
        elif main_window and hasattr(main_window, 'nav_list'):
            main_window.nav_list.setCurrentRow(1)
        if main_window:
            if hasattr(main_window, 'page_stack'):
                stack = main_window.page_stack
                for i in range(stack.count()):
                    if stack.widget(i) is self:
                        stack.setCurrentIndex(i)
                        break

    def _on_download_requested(self, version_name, selections):
        if self._current_detail_page:
            main_window = self.window()
            stack = getattr(main_window, 'page_stack', None)
            if stack:
                self._close_detail_page(self._current_detail_page, stack, switch_to_version=False)
        self._select_section('available')
        version_id = self._current_detail_version_id
        if not version_id:
            QMessageBox.warning(self, '错误', '无法获取版本ID')
            return
        self._suspend_available_refresh()
        mc_dir = self.config.get_mc_dir()
        mirror_url = self.config.get_mirror_url() or 'https://bmclapi2.bangbang93.com'
        loader_name = ''
        for key, label in (
            ('fabric', 'Fabric'), ('forge', 'Forge'),
            ('neoforge', 'NeoForge'),
        ):
            if selections.get(key):
                loader_name = label
                break
        steps = [
            '下载原版 JSON 文件', '下载原版支持库文件',
            '下载原版资源文件',
        ]
        phase_steps = {'json': 0, 'libs': 1, 'assets': 2}
        if loader_name:
            phase_steps['loader_file'] = len(steps)
            steps.append(f'下载 {loader_name} 主文件')
            phase_steps['loader_install'] = len(steps)
            steps.append(f'安装 {loader_name}')
            # 加载器安装器会先补全游戏依赖，再处理 OptiFine/OptiFabric；
            # 步骤顺序与 worker 的实际 phase 顺序保持一致。
            phase_steps['game'] = len(steps)
            steps.append('安装游戏')
            phase_steps['game_libs'] = len(steps)
            steps.append('下载游戏支持库文件')
            if selections.get('optifine'):
                phase_steps['optifine_file'] = len(steps)
                steps.append('下载 OptiFine')
                phase_steps['optifine_install'] = len(steps)
                steps.append('安装 OptiFine')
            if (
                selections.get('optifabric')
                and selections.get('fabric')
                and selections.get('optifine')
            ):
                phase_steps['optifabric'] = len(steps)
                steps.append('安装 OptiFabric')
        else:
            if selections.get('optifine'):
                phase_steps['optifine_file'] = len(steps)
                steps.append('下载 OptiFine')
                phase_steps['optifine_install'] = len(steps)
                steps.append('安装 OptiFine')
            phase_steps['game'] = len(steps)
            steps.append('安装游戏')
            phase_steps['game_libs'] = len(steps)
            steps.append('下载游戏支持库文件')
        has_fabric_api = bool(
            selections.get('fabric_api') and selections.get('fabric')
        )
        if has_fabric_api:
            phase_steps['fabric_api'] = len(steps)
            steps.append('下载 Fabric API')
        self._install_seq += 1
        task_id = f'install-{version_id}-{int(time.time() * 1000)}-{self._install_seq}'
        job = {
            'id': task_id, 'task_id': task_id, 'version_id': version_id,
            'mc_dir': mc_dir, 'version_name': version_name, 'selections': selections,
            'mirror': mirror_url, 'steps': steps, 'phase_steps': phase_steps,
            'step_percent': {}, 'worker': None,
        }
        active = self._active_install_jobs()
        if len(active) >= 3:
            self._offer_install_queue(job, '最多同时进行 3 个下载任务，继续添加会进入队列。', poor=False)
            return
        if active:
            self._probe_then_start(job)
            return
        self._start_install_job(job)

    def _active_install_jobs(self):
        return [job for job in self._install_jobs.values() if job.get('worker') is not None]

    def _offer_install_queue(self, job, text, poor=True):
        from ui.widgets.dark_dialog import DarkQuestionDialog
        if poor:
            text += '\n\n当前网络不佳，强行下载会拖慢整体下载速度。'
        dialog = DarkQuestionDialog(
            self, '下载任务', text,
            actions=[('取消', 'cancel', False), ('加入队列', 'queue', True)],
        )
        dialog.exec()
        if dialog.choice == 'queue':
            self._install_queue.append(job)
            self.download_status_label.setText(f'{job["version_name"]} 已加入下载队列')
            return True
        self.download_status_label.setText('已取消本次下载')
        return False

    def _probe_then_start(self, job):
        if self._install_probe is not None and self._install_probe.isRunning():
            self._install_queue.append(job)
            self.download_status_label.setText(f'{job["version_name"]} 已加入下载队列')
            return
        self.download_status_label.setText('正在检测网络速度...')
        probe = _SpeedProbeWorker()
        self._install_probe = probe
        probe.done.connect((lambda speed, j=job: self._on_install_probe_done(j, speed)))
        probe.finished.connect((lambda p=probe: self._clear_install_probe(p)))
        probe.start()

    def _clear_install_probe(self, probe):
        if self._install_probe is probe:
            self._install_probe = None
        probe.deleteLater()

    def _on_install_probe_done(self, job, speed):
        if job in self._install_queue:
            return
        if speed >= 800 * 1024:
            self._start_install_job(job)
            return
        self._offer_install_queue(job, '检测到当前网络速度较慢。', poor=True)

    def _start_install_job(self, job):
        if job.get('worker') is not None:
            return
        if len(self._active_install_jobs()) >= 3:
            self._install_queue.append(job)
            self.download_status_label.setText(f'{job["version_name"]} 已加入下载队列')
            return
        task_id = job['task_id']
        self._download_task_id = task_id
        self._download_phase_steps = dict(job['phase_steps'])
        self._download_step_percent = {}
        job['speed_tracker'] = SpeedTracker()
        self.download_status_label.setText(f'正在准备安装 {job["version_name"]} ...')
        self.download_progress_bar.show()
        self.download_progress_bar.reset_value()
        self.cancel_download_btn.show()
        self.cancel_download_btn.setEnabled(True)
        DownloadManager.instance().start_task(task_id, f'{job["version_name"]} 安装', steps=job['steps'], cancel_callback=(lambda: None))
        DownloadManager.instance().update_step(task_id, 0, state='active')
        worker = version_core.FullInstallWorker(job['version_id'], job['mc_dir'], job['version_name'], job['selections'], job['mirror'])
        job['worker'] = worker
        self._install_jobs[job['id']] = job
        self._current_install_worker = worker
        DownloadManager.instance().set_cancel_callback(task_id, worker.cancel)
        worker.status_updated.connect((lambda text, j=job: self._job_status(j, text)))
        worker.progress_updated.connect((lambda value, j=job: self._job_progress(j, value)))
        worker.stats_updated.connect((lambda done, total, j=job: self._job_stats(j, done, total)))
        worker.phase_updated.connect((lambda key, value, j=job: self._job_phase(j, key, value)))
        worker.finished_success.connect((lambda name, j=job: self._job_success(j, name)))
        worker.finished_error.connect((lambda message, j=job: self._job_error(j, message)))
        worker.finished.connect((lambda w=worker, j=job: self._job_finished(j, w)))
        worker.start()
        self._job_status(job, '正在准备安装...')

    def _job_is_latest(self, job):
        return job.get('worker') is self._current_install_worker

    def _job_status(self, job, text):
        if job.get('task_id'):
            DownloadManager.instance().update_task(job['task_id'], status=text)
        if self._job_is_latest(job):
            self.download_status_label.setText(text)

    def _job_phase(self, job, key, percent):
        manager = DownloadManager.instance()
        index = job.get('phase_steps', {}).get(str(key))
        if index is None:
            return
        task = manager.task(job['task_id'])
        if not task:
            return
        steps = task.get('steps', [])
        if index < 0 or index >= len(steps):
            return
        try:
            value = max(0.0, min(100.0, float(percent)))
        except (TypeError, ValueError):
            return
        previous = job['step_percent'].get(index, 0.0)
        value = max(previous, value)
        job['step_percent'][index] = value
        state = 'done' if value >= 99.9 else 'active'
        if steps[index].get('state') == 'done' and state != 'done':
            state, value = 'done', 100.0
        manager.update_step(job['task_id'], index, percent=value, state=state)

    def _job_progress(self, job, progress):
        if job.get('task_id'):
            DownloadManager.instance().update_task(job['task_id'], percent=float(progress))
        if self._job_is_latest(job):
            self.download_progress_bar.set_animated_value(progress)

    def _job_stats(self, job, done, total):
        task_id = job.get('task_id')
        if not task_id:
            return
        tracker = job.get('speed_tracker')
        if tracker is None:
            tracker = SpeedTracker()
            job['speed_tracker'] = tracker
        speed_text = tracker.update(done)
        updates = {'speed': speed_text or '计算中...'}
        remaining = tracker.remaining_text(done, total)
        if remaining:
            updates['remaining'] = remaining
        DownloadManager.instance().update_task(task_id, **updates)

    def _job_success(self, job, version_name):
        if job.get('task_id'):
            DownloadManager.instance().finish_task(job['task_id'], True, f'{version_name} 安装完成')
        self._pending_post_install_refresh = True
        self._pending_installed_version = version_name
        from ui.widgets.toast import show_toast
        if self._job_is_latest(job):
            self.download_progress_bar.hide()
            self.cancel_download_btn.hide()
            self.download_status_label.setText('安装完成！')
            from ui.widgets.dark_dialog import DarkQuestionDialog
            dialog = DarkQuestionDialog(self.window(), '安装成功', f'版本：{version_name} 安装成功！', buttons=QMessageBox.Ok, icon_text='✓', icon_color='#2e9e5b')
            dialog.exec()
        else:
            show_toast(f'{version_name} 安装成功', 'success', self)

    def _job_error(self, job, error_msg):
        if job.get('task_id'):
            DownloadManager.instance().finish_task(job['task_id'], False, error_msg)
        self._pending_post_install_refresh = True
        from ui.widgets.toast import show_toast
        if not self._job_is_latest(job):
            show_toast(f'{job["version_name"]} 安装失败', 'error', self)
            return
        self.download_progress_bar.hide()
        self.cancel_download_btn.hide()
        if '取消' in error_msg:
            self.download_status_label.setText('安装已取消，未完成的版本不会出现在已安装列表中')
            return
        self.download_status_label.setText('安装失败: ' + error_msg)
        if net.is_network_error_text(error_msg) or not net.network_available():
            self.download_status_label.setText('未连接到互联网')
            notify_network_failure(self, '下载文件')
            return
        QMessageBox.critical(self, '安装失败', error_msg)

    def _job_finished(self, job, worker):
        self._install_jobs.pop(job.get('id'), None)
        try:
            worker.deleteLater()
        except RuntimeError:
            pass
        if self._current_install_worker is worker:
            self._current_install_worker = None
        if self._pending_post_install_refresh:
            self._pending_post_install_refresh = False
            self._pending_available_refresh = False
            self._load_installed_versions()
            self._load_available_versions_async(silent=True)
        elif self._pending_available_refresh:
            self._pending_available_refresh = False
            self._load_available_versions_async(silent=True)
        name = self._pending_installed_version
        self._pending_installed_version = ''
        if name:
            self.version_installed.emit(name)
        if self._install_queue and len(self._active_install_jobs()) < 3:
            next_job = self._install_queue.pop(0)
            self._start_install_job(next_job)

    def _on_install_status(self, status):
        self.download_status_label.setText(status)
        if self._download_task_id:
            DownloadManager.instance().update_task(self._download_task_id, status=status)

    def _on_install_phase(self, key, percent):
        '''某个具体步骤（JSON/依赖库/资源/加载器等）的实时进度。'''

        manager = DownloadManager.instance()
        index = getattr(self, '_download_phase_steps', {}).get(str(key))
        if index is None or not self._download_task_id:
            return
        task = manager.task(self._download_task_id)
        if not task:
            return
        steps = task.get('steps', [])
        if index < 0 or index >= len(steps):
            return
        try:
            value = max(0.0, min(100.0, float(percent)))
        except (TypeError, ValueError):
            return
        previous = self._download_step_percent.get(index, 0.0)
        value = max(previous, value)
        self._download_step_percent[index] = value
        state = 'done' if value >= 99.9 else 'active'
        if steps[index].get('state') == 'done' and state != 'done':
            state = 'done'
            value = 100.0
        manager.update_step(self._download_task_id, index, percent=value, state=state)

    def _on_install_progress(self, progress):
        self.download_progress_bar.set_animated_value(progress)
        if self._download_task_id:
            manager = DownloadManager.instance()
            manager.update_task(self._download_task_id, percent=float(progress))

    def _on_install_success(self, version_name):
        if self._download_task_id:
            DownloadManager.instance().finish_task(self._download_task_id, True, f'{version_name} 安装完成')
        # 安装完成后不再自动切换选中版本，由用户手动选择
        save_config_or_notify(self.config, self)
        self.download_progress_bar.hide()
        self.cancel_download_btn.hide()
        self.download_status_label.setText('安装完成！')
        from ui.widgets.dark_dialog import DarkQuestionDialog
        dialog = DarkQuestionDialog(self.window(), '安装成功', f'版本：{version_name} 安装成功！', buttons=QMessageBox.Ok, icon_text='✓', icon_color='#2e9e5b')
        dialog.exec()
        self._pending_post_install_refresh = True
        self._pending_installed_version = version_name

    def _on_install_error(self, error_msg):
        if self._download_task_id:
            DownloadManager.instance().finish_task(self._download_task_id, False, error_msg)
        self.download_progress_bar.hide()
        self.cancel_download_btn.hide()
        self._pending_post_install_refresh = True
        if '取消' in error_msg:
            self.download_status_label.setText('安装已取消，未完成的版本不会出现在已安装列表中')
            return
        self.download_status_label.setText('安装失败: ' + error_msg)
        if net.is_network_error_text(error_msg) or not net.network_available():
            self.download_status_label.setText('未连接到互联网')
            notify_network_failure(self, '下载文件')
            return
        QMessageBox.critical(self, '安装失败', error_msg)

    def _on_install_thread_finished(self):
        worker = self._current_install_worker
        if worker is not None:
            worker.deleteLater()
            self._current_install_worker = None
        if self._pending_post_install_refresh:
            self._pending_post_install_refresh = False
            self._pending_available_refresh = False
            self._load_installed_versions()
            self._load_available_versions_async(silent=True)
        elif self._pending_available_refresh:
            self._pending_available_refresh = False
            self._load_available_versions_async(silent=True)
        version_name = self._pending_installed_version
        self._pending_installed_version = ''
        self.version_installed.emit(version_name or '')

    def _on_cancel_download(self):
        if self._current_install_worker and self._current_install_worker.isRunning():
            self._current_install_worker.cancel()
            self.cancel_download_btn.setEnabled(False)
            self.download_status_label.setText('正在取消...')
            return
        self.download_status_label.setText('没有正在进行的安装')
        if self._current_install_worker:
            self._current_install_worker.deleteLater()
            self._current_install_worker = None

    def _choose_local_modpack(self):
        path, _ = QFileDialog.getOpenFileName(self, '选择整合包', '', 'Minecraft 整合包 (*.mrpack *.zip);;所有文件 (*.*)')
        if path:
            self._start_modpack_import(path, '')

    def _unique_modpack_name(self, base: str) -> str:
        from core.version import INCOMPLETE_MARKER
        versions_dir = Path(self.config.get_mc_dir()) / 'versions'
        base = sanitize_version_name(base) or '整合包'
        # 同名版本不自动生成 (2)；由开始导入时判断为修复/合并现有实例。
        return base

    def _start_modpack_import(
        self, path, suggested_name='', icon_url='',
    ):
        if self._modpack_worker and self._modpack_worker.isRunning():
            QMessageBox.warning(self, '请稍候', '已有整合包正在导入，请等待完成')
            return
        try:
            info = inspect_modpack(path)
        except Exception as exc:
            QMessageBox.critical(self, '无法识别整合包', str(exc))
            return
        # 包元数据名称优先于资源中心项目名；用户仍可在导入页手动修改。
        default = self._unique_modpack_name(
            info.name or Path(path).stem or suggested_name
        )
        if self._modpack_page is not None:
            self.stack.removeWidget(self._modpack_page)
            self._modpack_page.deleteLater()
        try:
            installed = self.version_mgr.get_installed_versions(strict=False)
        except Exception:
            installed = []
        from core import hotload
        page = hotload.build(
            hotload.PAGES['modpack_import'],
            {
                'info': info, 'path': path, 'default_name': default,
                'parent': self, 'installed_versions': installed,
                'icon_url': icon_url,
            },
        )
        hotload.wire(page, 'back_requested', self._close_modpack_import_page)
        hotload.wire(page, 'start_requested', self._begin_modpack_import)
        self._modpack_page = page
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)

    def _begin_modpack_import(self, mode, value):
        page = self._modpack_page
        if page is None:
            return
        if self._modpack_worker and self._modpack_worker.isRunning():
            page.show_error('已有整合包正在导入，请稍候')
            return
        mode = 'existing' if str(mode).lower() == 'existing' else 'new'
        existing_version = ''
        if mode == 'existing':
            existing_version = str(value or '').strip()
            if not existing_version:
                page.show_error('请选择要安装到的现有实例')
                return
            target = (
                Path(self.config.get_mc_dir()) / 'versions' / existing_version
            )
            from core.version import INCOMPLETE_MARKER
            if (
                not target.is_dir()
                or not (target / f'{existing_version}.json').is_file()
            ):
                page.show_error(f'目标版本「{existing_version}」不存在')
                return
            if (target / INCOMPLETE_MARKER).exists():
                page.show_error(f'目标版本「{existing_version}」尚未安装完成')
                return
            name = existing_version
        else:
            name = sanitize_version_name(value)
            if not name:
                page.show_error('版本名称不能为空')
                return
            target = Path(self.config.get_mc_dir()) / 'versions' / name
            from core.version import INCOMPLETE_MARKER
            if target.exists() and not (target / INCOMPLETE_MARKER).exists():
                # 同名有效实例按“修复/合并现有实例”处理，不生成 (2)。
                existing_version = name
                mode = 'existing'
        self._modpack_mode = mode
        self._suspend_available_refresh()
        page.set_running(True)
        page.set_status(
            '正在准备安装到现有实例...'
            if mode == 'existing' else '正在准备导入整合包...'
        )
        self._current_modpack_path = str(page.path)
        import time as _time
        self._modpack_task_id = f'modpack-{int(_time.time() * 1000)}'
        self._modpack_floor = 3.0
        steps = (
            ['解析整合包', '检查现有实例', '下载并安装整合包文件', '写入版本配置']
            if mode == 'existing'
            else ['解析整合包', '安装依赖', '下载并安装整合包文件', '写入版本配置']
        )
        task_title = (
            f'{name} 整合包安装' if mode == 'existing'
            else f'{name} 整合包导入'
        )
        DownloadManager.instance().start_task(
            self._modpack_task_id, task_title, steps=steps,
            cancel_callback=(lambda: None),
        )
        DownloadManager.instance().update_step(self._modpack_task_id, 0, state='active')
        DownloadManager.instance().update_task(self._modpack_task_id, percent=3.0)
        worker = ModpackImportWorker(
            str(page.path), self.config.get_mc_dir(), name, self,
            existing_version=existing_version,
            icon_url=getattr(page, 'icon_url', ''),
        )
        self._modpack_worker = worker
        DownloadManager.instance().set_cancel_callback(self._modpack_task_id, worker.cancel)
        worker.status_updated.connect(self._on_modpack_status)
        worker.progress_updated.connect(self._on_modpack_progress)
        worker.stats_updated.connect(self._on_modpack_stats)
        worker.log_message.connect((lambda s: print(f'[整合包] {s}')))
        worker.finished_ok.connect(self._on_modpack_ok)
        worker.finished_error.connect(self._on_modpack_error)
        worker.finished.connect(self._on_modpack_thread_finished)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _open_modpack_download_manager(self):
        self._show_section('modpack')
        window = self.window()
        show_manager = getattr(window, 'show_download_manager_page', None)
        if callable(show_manager):
            show_manager()

    def _close_modpack_import_page(self):
        worker = self._modpack_worker
        if worker and worker.isRunning():
            worker.cancel()
        # 关闭页面时同时从下载管理移除任务，避免取消后进度条/任务卡在列表里。
        if self._modpack_task_id:
            try:
                DownloadManager.instance().cancel_task(self._modpack_task_id)
            except Exception:
                pass
            self._modpack_task_id = ''
        # 保留 worker 引用直到 finished 信号触发：
        # 否则取消后立刻再导入会与旧任务并发写同一个版本目录，导致未响应/崩溃
        page = self._modpack_page
        self._modpack_page = None
        if page is not None:
            self.stack.removeWidget(page)
            page.deleteLater()
        self._show_section('modpack')

    def _on_modpack_status(self, text):
        if self._modpack_page is not None:
            self._modpack_page.set_status(text)
        if not self._modpack_task_id:
            return
        manager = DownloadManager.instance()
        task = manager.task(self._modpack_task_id)
        if not task:
            return
        lowered = str(text or '')
        now = time.monotonic()
        important = any(
            key in lowered
            for key in ('导入完成', '失败', '错误', '取消', '解析', '下载整合包内容')
        )
        if not important and now - getattr(self, '_modpack_status_time', 0.0) < 0.15:
            return
        self._modpack_status_time = now
        floor = self._modpack_floor
        if any((key in lowered for key in ('解析', '准备', '读取'))):
            floor = max(floor, 5.0)
        elif any((key in lowered for key in ('补全', '依赖', '安装', '预下载', '加载器'))):
            floor = max(floor, 15.0)
        elif any((key in lowered for key in ('下载整合包', '下载内容', '下载文件'))):
            floor = max(floor, 55.0)
        elif '写入' in lowered or '配置' in lowered:
            floor = max(floor, 90.0)
        self._modpack_floor = floor
        current = max(float(task.get('percent', 0)), floor)
        self._update_modpack_steps(manager, task, current)
        manager.update_task(self._modpack_task_id, status=text, percent=current)

    def _update_modpack_steps(self, manager, task, percent):
        steps = [dict(step) for step in task.get('steps', [])]
        ranges = [(0, 15), (15, 55), (55, 94), (94, 100)]
        for index, step in enumerate(steps):
            if index >= len(ranges):
                continue
            start, end = ranges[index]
            if percent >= end:
                step['percent'] = 100.0
                step['state'] = 'done'
            elif percent <= start:
                step['percent'] = 0.0
                step['state'] = 'pending'
            else:
                step['percent'] = round((percent - start) * 100 / max(1, end - start), 1)
                step['state'] = 'active'
        if not any((step.get('state') == 'active' for step in steps)):
            for step in steps:
                if step.get('state') == 'pending':
                    step['state'] = 'active'
                    break
        manager.update_task(self._modpack_task_id, steps=steps)

    def _on_modpack_progress(self, value):
        if self._modpack_page is not None:
            self._modpack_page.set_progress(value)
        if not self._modpack_task_id:
            return
        manager = DownloadManager.instance()
        task = manager.task(self._modpack_task_id)
        if not task:
            return
        effective = max(float(value), self._modpack_floor)
        self._update_modpack_steps(manager, task, effective)
        manager.update_task(self._modpack_task_id, percent=effective)

    def _on_modpack_stats(self, speed: str, remaining: str):
        if not self._modpack_task_id:
            return
        DownloadManager.instance().update_task(self._modpack_task_id, speed=speed, remaining=remaining)

    def _on_modpack_ok(self, version_id):
        if self._modpack_task_id:
            DownloadManager.instance().finish_task(self._modpack_task_id, True, '整合包导入完成')
            self._modpack_task_id = ''
        # 整合包导入完成后不再自动切换选中版本，由用户手动选择
        settings = self.config.get('version_settings', {}) or {}
        entry = settings.get(version_id, {}) or {}
        entry['isolated'] = True
        settings[version_id] = entry
        self.config.set('version_settings', settings)
        save_config_or_notify(self.config, self)
        if self._modpack_page is not None:
            self._modpack_page.show_success(
                version_id, getattr(self, '_modpack_mode', 'new')
            )
        self._pending_modpack_version = version_id
        QTimer.singleShot(
            450, lambda v=version_id: self._return_after_modpack_success(v)
        )
        try:
            p = Path(self._current_modpack_path)
            if p.exists() and 'temp_install' in p.parts:
                p.unlink(missing_ok=True)
        except OSError:
            pass
        self._current_modpack_path = ''

    def _return_after_modpack_success(self, version_id=''):
        version_id = str(version_id or '')
        if not version_id:
            return
        self._show_section('installed')
        item = self._version_items.get(version_id)
        if item is not None:
            self.installed_list.setCurrentItem(item)
            self._on_installed_selection_changed()

    def _on_modpack_thread_finished(self):
        worker = self.sender()
        if self._modpack_worker is worker:
            self._modpack_worker = None
        version_id = self._pending_modpack_version
        self._pending_modpack_version = ''
        self._modpack_mode = 'new'
        self._load_installed_versions()
        self.version_installed.emit(version_id or '')
        if self._pending_available_refresh:
            self._pending_available_refresh = False
            self._load_available_versions_async(silent=True)

    def _on_modpack_error(self, message):
        if self._modpack_task_id:
            DownloadManager.instance().finish_task(self._modpack_task_id, False, message or '导入失败')
            self._modpack_task_id = ''
        network_problem = bool(message) and (net.is_network_error_text(message) or not net.network_available())
        page = self._modpack_page
        if page is not None and page.isVisible():
            page.show_error('因为网络问题导致下载文件失败！' if network_problem else message)
            if network_problem:
                notify_network_failure(self, '下载文件')
                return
            return
        if message and '取消' not in message:
            if network_problem:
                notify_network_failure(self, '下载文件')
                return
            QMessageBox.critical(self, '导入失败', message)

    def has_active_tasks(self) -> bool:
        workers = [job.get('worker') for job in list(self._install_jobs.values())]
        workers.append(self._current_install_worker)
        workers.append(self._modpack_worker)
        for worker in workers:
            try:
                if worker is not None and worker.isRunning() and not getattr(worker, '_cancelled', False):
                    return True
            except RuntimeError:
                continue
        for worker in list(self._server_downloads):
            try:
                if (
                    worker.isRunning()
                    and not getattr(worker, '_cancelled', False)
                ):
                    return True
            except RuntimeError:
                continue
        for worker in list(self._save_downloads):
            try:
                if (
                    worker.isRunning()
                    and not getattr(worker, '_cancelled', False)
                ):
                    return True
            except RuntimeError:
                continue
        for browser in list(self._browsers.values()):
            try:
                if browser.has_active_downloads():
                    return True
            except Exception:
                continue
        return False

    def shutdown(self):
        try:
            if self._current_detail_page is not None:
                self._current_detail_page.shutdown()
        except Exception:
            pass
        for browser in list(self._browsers.values()):
            try:
                browser.shutdown()
            except Exception:
                continue
        if self._modpack_worker and self._modpack_worker.isRunning():
            try:
                self._modpack_worker.cancel()
                if not self._modpack_worker.wait(600):
                    self._modpack_worker.terminate()
                    self._modpack_worker.wait(150)
            except RuntimeError:
                pass
        if self._load_worker and self._load_worker.isRunning():
            try:
                self._load_worker.cancel()
                if not self._load_worker.wait(300):
                    self._load_worker.terminate()
                    self._load_worker.wait(100)
            except RuntimeError:
                pass
        validation_worker = self._validation_worker
        if validation_worker and validation_worker.isRunning():
            try:
                validation_worker.terminate()
                validation_worker.wait(200)
            except RuntimeError:
                pass
            self._validation_worker = None
        for worker in list(_DETACHED_LOADERS):
            try:
                if worker.isRunning() and not worker.wait(200):
                    worker.terminate()
                    worker.wait(100)
            except RuntimeError:
                continue
        _DETACHED_LOADERS.clear()
        workers = [job.get('worker') for job in list(self._install_jobs.values())]
        workers.append(self._current_install_worker)
        for worker in workers:
            if worker is None:
                continue
            try:
                if not worker.isRunning():
                    continue
                worker.cancel()
                if not worker.wait(400):
                    worker.terminate()
                    worker.wait(100)
            except RuntimeError:
                continue
        probe = self._install_probe
        if probe is not None and probe.isRunning():
            try:
                probe.terminate()
                probe.wait(100)
            except RuntimeError:
                pass
        self._install_probe = None

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)




def build(ctx=None):
    parent = ctx.get('parent') if isinstance(ctx, dict) else ctx
    return VersionPage(parent)
