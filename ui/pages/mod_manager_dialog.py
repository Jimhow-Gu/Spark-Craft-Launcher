'''版本独立 Mod 管理页面'''

from __future__ import annotations
import html
import json
import os
import re
import shutil
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional
from PySide6.QtCore import (Qt, QThread, Signal, QTimer, QUrl, QSize)
from PySide6.QtGui import (QBrush, QColor, QFont, QPainter, QPixmap, QDesktopServices)
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QListWidgetItem, QMessageBox, QFrame, QWidget, QLineEdit, QFileDialog)
from core.app_font import ui_font
from core import launch
from core import net
from core.download_manager import DownloadManager
from core.mods import download_candidates
from core.mod_scan import (
    fabric_system_ids, fabric_system_infos, has_fabric_modules,
    iter_mod_files, nested_mod_infos, scan_mod_ids,
)
from core.mod_translations import bilingual_html, bilingual_plain, chinese_only, english_only, translation_db
from core.paths import move_to_recycle_bin
from ui.widgets.animated_list import AnimatedListView
from ui.widgets.back_button import BackButton
from ui.widgets.dark_dialog import ask_dark_question
from ui.widgets.loading_overlay import LoadingOverlay
from ui.widgets.toast import show_toast
from ui.widgets.themed_text import themed_bilingual_html, themed_color

def _toml_value(text, key):
    match = re.search(f'(?m)^\\s*{re.escape(key)}\\s*=\\s*"([^"]*)"', text)
    if match:
        return match.group(1)
    return ''

def _manifest_version(zf):
    try:
        names = {name.lower(): name for name in zf.namelist()}
        manifest = names.get('meta-inf/manifest.mf')
        if not manifest:
            return ''
        info = zf.getinfo(manifest)
        if int(info.file_size or 0) > MAX_MOD_META_BYTES:
            return ''
        text = zf.read(manifest).decode('utf-8', 'replace')
        text = text.replace('\r\n ', '').replace('\n ', '')
        match = re.search('(?im)^Implementation-Version:\\s*(.+)$', text)
        if match:
            return match.group(1).strip()
        return ''
    except Exception:
        return ''

def _version_from_filename(filename):
    stem = Path(filename).name
    if stem.lower().endswith('.disabled'):
        stem = stem[:-len('.disabled')]
    if stem.lower().endswith('.jar'):
        stem = stem[:-4]
    matches = re.findall('(?<!\\d)(\\d+(?:\\.\\d+){1,3}(?:[-+][0-9A-Za-z._-]+)?)', stem)
    if matches:
        return matches[-1]
    return ''

def _clean_mod_version(version, zf, filename):
    value = str(version or '')
    if '${file.jarVersion}' in value:
        replacement = _manifest_version(zf) or _version_from_filename(filename)
        value = value.replace('${file.jarVersion}', replacement)
    if '${' in value:
        value = _manifest_version(zf) or _version_from_filename(filename)
    if not value.strip():
        value = _manifest_version(zf) or _version_from_filename(filename)
    return value.strip()

MAX_MOD_META_BYTES = 2 * 1024 * 1024
MAX_MOD_ICON_BYTES = 2 * 1024 * 1024


def _text(value, fallback=''):
    if value is None:
        return str(fallback or '')
    if isinstance(value, str):
        return value
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, dict):
        for key in ('en', 'zh', 'text', 'name', 'title'):
            if key in value:
                return _text(value.get(key), fallback)
        return str(fallback or '')
    return str(value)


def _icon_path(value):
    if isinstance(value, dict):
        for key in ('128', '64', '32', 'icon'):
            if key in value:
                return _icon_path(value.get(key))
        return ''
    if isinstance(value, (list, tuple)):
        for item in value:
            path = _icon_path(item)
            if path:
                return path
        return ''
    return str(value or '').strip()


def _extract_icon(zf, icon_name):
    name = _icon_path(icon_name).lstrip('/')
    if not name:
        return b''
    try:
        info = zf.getinfo(name)
        if int(info.file_size or 0) > MAX_MOD_ICON_BYTES:
            return b''
        return zf.read(name)
    except Exception:
        return b''


def _read_meta_json(zf, name):
    try:
        info = zf.getinfo(name)
        if int(info.file_size or 0) > MAX_MOD_META_BYTES:
            return None
        return json.loads(zf.read(name).decode('utf-8', 'replace'))
    except Exception:
        return None

def _finish_mod_info(info, filename):
    try:
        from core.mod_translations import english_only, translate_mod
        info['translated_name'] = translate_mod(
            info.get('modid', ''), info.get('name', ''), filename
        )
        fallback = Path(str(filename or '')).stem
        info['english_name'] = english_only(info.get('name', ''), fallback)
    except Exception:
        info['translated_name'] = ''
        info['english_name'] = Path(str(filename or '')).stem
    return info

def scan_mod_file(path):
    disabled = path.name.lower().endswith('.disabled')
    base_name = path.name
    if disabled:
        base_name = base_name[:-len('.disabled')]
    fallback = base_name[:-4] if base_name.lower().endswith('.jar') else base_name
    info = {'path': path, 'name': fallback, 'version': '', 'modid': '', 'description': '', 'loader': '', 'homepage': '', 'icon': b'', 'enabled': not disabled, 'filename': path.name}
    try:
        with zipfile.ZipFile(path) as zf:
            names = set(zf.namelist())
            if 'fabric.mod.json' in names or 'quilt.mod.json' in names:
                meta_name = 'fabric.mod.json' if 'fabric.mod.json' in names else 'quilt.mod.json'
                meta = _read_meta_json(zf, meta_name)
                meta = meta if isinstance(meta, dict) else {}
                info['loader'] = 'Fabric' if meta_name == 'fabric.mod.json' else 'Quilt'
                info['name'] = _text(meta.get('name') or meta.get('id'), fallback)
                info['version'] = _text(meta.get('version'), '')
                info['modid'] = _text(meta.get('id'), '')
                desc = meta.get('description')
                info['description'] = _text(
                    desc.get('en') if isinstance(desc, dict) else desc, ''
                )
                contact = meta.get('contact') or {}
                if isinstance(contact, dict):
                    info['homepage'] = _text(
                        contact.get('homepage') or contact.get('sources'), ''
                    )
                info['icon'] = _extract_icon(zf, meta.get('icon'))
            elif 'META-INF/neoforge.mods.toml' in names or 'META-INF/mods.toml' in names:
                meta_name = 'META-INF/neoforge.mods.toml' if 'META-INF/neoforge.mods.toml' in names else 'META-INF/mods.toml'
                try:
                    meta_info = zf.getinfo(meta_name)
                    if int(meta_info.file_size or 0) > MAX_MOD_META_BYTES:
                        raise ValueError
                    text = zf.read(meta_name).decode('utf-8', 'replace')
                except Exception:
                    text = ''
                info['loader'] = 'NeoForge' if 'neoforge' in meta_name.lower() else 'Forge'
                info['modid'] = _text(_toml_value(text, 'modId'), '')
                info['name'] = _text(
                    _toml_value(text, 'displayName') or info['modid'] or fallback,
                    fallback,
                )
                info['version'] = _text(_toml_value(text, 'version'), '')
                info['description'] = _text(_toml_value(text, 'description'), '')
                logo = _toml_value(text, 'logoFile') or _toml_value(text, 'logoBlur')
                info['icon'] = _extract_icon(zf, logo)
            elif 'mcmod.info' in names:
                data = _read_meta_json(zf, 'mcmod.info')
                if isinstance(data, list) and data:
                    data = data[0]
                if isinstance(data, dict):
                    info['loader'] = 'Forge'
                    info['name'] = _text(data.get('name'), fallback)
                    info['version'] = _text(data.get('version'), '')
                    info['modid'] = _text(data.get('modid'), '')
                    info['description'] = _text(data.get('description'), '')
                    info['homepage'] = _text(data.get('url'), '')
                    info['icon'] = _extract_icon(zf, data.get('logoFile'))
            if not info['loader']:
                if any((n.lower().startswith('fabric.mod.json') for n in names)):
                    info['loader'] = 'Fabric'
                elif any(('neoforge.mods.toml' in n.lower() for n in names)):
                    info['loader'] = 'NeoForge'
                elif any(('mods.toml' in n.lower() for n in names)):
                    info['loader'] = 'Forge'
            info['version'] = _clean_mod_version(info.get('version', ''), zf, base_name)
            return _finish_mod_info(info, path.name)
        return _finish_mod_info(info, path.name)
    except Exception:
        return _finish_mod_info(info, path.name)

class ModScanWorker(QThread):
    done = Signal(list)
    summary = Signal(int)
    progress = Signal(int)
    error = Signal(str)
    def __init__(self, mods_dir):
        super().__init__()
        self.mods_dir = Path(mods_dir)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        translation_db.ensure_loaded(wait=3)
        result = []
        try:
            files = iter_mod_files(self.mods_dir, include_disabled=True)
            if self._cancelled:
                return
            total = max(1, len(files))
            self.progress.emit(0)
            for index, path in enumerate(files):
                if self._cancelled:
                    return
                result.append(scan_mod_file(path))
                self.progress.emit(int((index + 1) * 100 / total))
            result.extend(nested_mod_infos(self.mods_dir))
            ids = scan_mod_ids(self.mods_dir)
            if has_fabric_modules(ids):
                result.extend(fabric_system_infos())
        except Exception as exc:
            if not self._cancelled:
                self.error.emit(str(exc))
            return
        if not self._cancelled:
            try:
                ids = scan_mod_ids(self.mods_dir)
                self.summary.emit(
                    len(ids | fabric_system_ids(ids))
                )
            except Exception:
                pass
            self.done.emit(result)


class ModUpdateWorker(QThread):
    '''通过 Modrinth 文件哈希检测适配当前版本的新 Mod。'''

    done = Signal(dict)
    status = Signal(str)
    def __init__(self, mods, mc_version, loader):
        super().__init__()
        self.mods = list(mods)
        self.mc_version = str(mc_version or '')
        self.loader = str(loader or '')
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def _check_one(self, info):
        if self._cancelled:
            return
        path = Path(info.get('path', ''))
        if not path.is_file():
            return
        try:
            digest = net.hash_file(path, 'sha1')
        except Exception:
            return
        if not digest:
            return
        from core.mods import ModrinthSource
        source = ModrinthSource()
        try:
            try:
                update = source.find_update(digest, self.mc_version, self.loader)
            except Exception:
                update = None
        finally:
            try:
                source.http.close()
            except Exception:
                pass
        if update:
            return (str(path), update)
        return None

    def run(self):
        results = {}
        total = len(self.mods)
        completed = 0
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(self._check_one, info) for info in self.mods]
                for future in as_completed(futures):
                    if self._cancelled:
                        break
                    completed += 1
                    self.status.emit(f'正在检查 Mod 更新 {completed}/{total}')
                    try:
                        result = future.result()
                    except Exception:
                        result = None
                    if result:
                        results[result[0]] = result[1]
        finally:
            if self._cancelled:
                self.status.emit('已取消检查 Mod 更新')
            self.done.emit(results)


class ModUpdateDownloadWorker(QThread):
    '''下载并替换检测到的新版本 Mod。'''

    status = Signal(str)
    progress = Signal(int)
    done = Signal(int, list)
    def __init__(self, items, mods_dir):
        super().__init__()
        self.items = list(items)
        self.mods_dir = Path(mods_dir)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    @staticmethod
    def _download_urls(url):
        return download_candidates(url)

    def run(self):
        # 单个文件超时过长会让用户误以为卡死；30 秒无数据就切换下一个源。
        http = net.HttpClient(timeout=30, retries=1)
        updated = 0
        errors = []
        total_items = max(1, len(self.items))
        self.progress.emit(0)
        try:
            for index, info in enumerate(self.items):
                if self._cancelled:
                    break
                latest = info.get('latest_file') or {}
                url = str(latest.get('url') or '')
                if not url:
                    self.progress.emit(int((index + 1) * 100 / total_items))
                    continue
                old_path = Path(info.get('path', ''))
                filename = Path(str(latest.get('filename') or old_path.name)).name
                disabled = old_path.name.lower().endswith('.disabled')
                if disabled and filename.lower().endswith('.jar'):
                    filename += '.disabled'
                dest = self.mods_dir / filename
                self.status.emit(
                    f'正在更新 {index + 1}/{total_items}：'
                    f'{info.get("name") or old_path.name}'
                )

                last_progress = [0.0]
                def on_download(done_bytes, total_bytes, idx=index):
                    fraction = float(done_bytes) / float(total_bytes) if total_bytes else 0.0
                    now = time.monotonic()
                    if (total_bytes and done_bytes >= total_bytes) or now - last_progress[0] >= 0.1:
                        last_progress[0] = now
                        self.progress.emit(
                            int((idx + max(0.0, min(1.0, fraction))) * 100 / total_items)
                        )

                ok = False
                last_error = ''
                for candidate in self._download_urls(url):
                    if self._cancelled:
                        break
                    try:
                        http.download(
                            candidate, dest,
                            sha1=latest.get('sha1') or None,
                            sha512=latest.get('sha512') or None,
                            size=latest.get('size') or None,
                            progress=on_download,
                            cancel=(lambda: self._cancelled),
                            allow_slow_fallback=False,
                        )
                        ok = True
                        break
                    except Exception as exc:
                        last_error = str(exc)
                        continue
                if not ok:
                    if self._cancelled:
                        break
                    errors.append(f'{info.get("name") or old_path.name}: {last_error}')
                    self.progress.emit(int((index + 1) * 100 / total_items))
                    continue
                if old_path != dest and old_path.exists():
                    try:
                        old_path.unlink()
                    except OSError:
                        pass
                updated += 1
                self.progress.emit(int((index + 1) * 100 / total_items))
        finally:
            try:
                http.close()
            except Exception:
                pass
            self.done.emit(updated, errors)


class ModRowWidget(QWidget):
    def __init__(self, info, parent=None):
        super().__init__(parent)
        self.info = info
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(10)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(48, 48)
        self.icon_label.setAlignment(Qt.AlignCenter)
        self.icon_label.setStyleSheet('background: rgba(255,255,255,0.05); border-radius: 7px;')
        self.icon_label.setPixmap(self._make_icon())
        layout.addWidget(self.icon_label)
        text = QVBoxLayout()
        text.setSpacing(2)
        title = QLabel()
        title.setTextFormat(Qt.RichText)
        self._title_primary = info.get('translated_name') or chinese_only(info.get('name') or '', '')
        self._title_secondary = info.get('english_name') or english_only(info.get('name') or info.get('filename'), '')
        self.title_label = title
        self._refresh_title()
        title.setStyleSheet('background:transparent;')
        title.setWordWrap(True)
        title.setToolTip(
            f'{bilingual_plain(self._title_primary, self._title_secondary)}\n'
            f'{info.get("filename", "")}\n{info.get("description", "")}'
        )
        text.addWidget(title)
        tags = info.get('loader') or 'Mod'
        if info.get('system'):
            tags = f'系统模块 · {tags}'
        elif info.get('nested'):
            tags = f'Jar-in-Jar · {tags}'
        desc = info.get('description') or ''
        detail = f'[{tags}]  {info.get("filename", "")}'
        if info.get('nested') or info.get('system'):
            detail += '    （只读，不能单独禁用/删除）'
        if desc:
            detail += f'：{desc[:160]}'
        if info.get('update_available'):
            detail += f'    |    可更新至 {info.get("latest_version", "")}'
        detail_label = QLabel(detail)
        detail_label.setStyleSheet('color:rgba(255,255,255,0.48); font-size:11px;')
        detail_label.setWordWrap(True)
        detail_label.setToolTip(detail)
        text.addWidget(detail_label)
        layout.addLayout(text, 1)
        if not info.get('enabled', True):
            self.setStyleSheet('background: rgba(255,255,255,0.02);')
            title.setStyleSheet('color:rgba(255,255,255,0.55); font-size:13px; font-weight:900;')
            return
        self.setStyleSheet('background: transparent;')

    def _refresh_title(self):
        version = str(self.info.get('version') or '')
        text = themed_bilingual_html(
            self._title_primary, self._title_secondary, 13, 11
        )
        if version:
            text += (
                f'<span style="font-size:11px;color:{themed_color(True)};">'
                f'    {html.escape(version)}</span>'
            )
        self.title_label.setText(text)

    def set_light(self, light):
        self._refresh_title()

    def _make_icon(self):
        enabled = bool(self.info.get('enabled', True))
        cached = self.info.get('_icon_pixmap')
        if (
            cached is not None
            and not cached.isNull()
            and self.info.get('_icon_pixmap_enabled') == enabled
        ):
            return cached
        size = 48
        pix = QPixmap(size, size)
        pix.fill(Qt.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        raw = self.info.get('icon') or b''
        source = QPixmap()
        if raw:
            source.loadFromData(raw)
        if source.isNull():
            display_name = str(self.info.get('name') or '?')
            color = QColor.fromHsv(abs(hash(display_name)) % 360, 130, 150)
            painter.setBrush(color)
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(0, 0, size, size, 7, 7)
            painter.setPen(QColor('#ffffff'))
            painter.setFont(ui_font(18, QFont.Bold))
            letter = display_name[:1].upper()
            painter.drawText(pix.rect(), Qt.AlignCenter, letter)
        else:
            scaled = source.scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = (size - scaled.width()) // 2
            y = (size - scaled.height()) // 2
            painter.drawPixmap(x, y, scaled)
        if not self.info.get('enabled', True):
            cx, cy, r = size - 10, size - 10, 9
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor('#d32f2f'))
            painter.drawEllipse(cx - r, cy - r, r * 2, r * 2)
            painter.setPen(QColor('#ffffff'))
            painter.setBrush(Qt.NoBrush)
            painter.setFont(ui_font(12, QFont.Bold))
            painter.drawText(cx - r, cy - r, r * 2, r * 2, Qt.AlignCenter, '−')
        painter.end()
        self.info['_icon_pixmap'] = pix
        self.info['_icon_pixmap_enabled'] = enabled
        return pix


class ModManagerPage(QWidget):
    back_requested = Signal()
    def __init__(self, version_id, parent=None, mods_dir=None, embedded=False):
        super().__init__(parent)
        self.version_id = version_id
        self._embedded = bool(embedded)
        self.launch_mgr = launch.LaunchManager()
        self.mods_dir = Path(mods_dir) if mods_dir else self.launch_mgr.get_mods_dir(version_id)
        self._all_mods = []
        self._total_mod_count = 0
        self._filter = 'all'
        self._scan_worker = None
        settings = self.launch_mgr.get_version_settings(version_id) or {}
        disabled = settings.get('disable_mod_update')
        if disabled is None or disabled == '':
            disabled = self.launch_mgr.config.get('disable_mod_update', False)
        self._mod_update_disabled = bool(disabled)
        self._update_worker = None
        self._update_download_worker = None
        self._update_task_id = ''
        self.setMinimumSize(640, 480)
        self.setAcceptDrops(True)
        self.setStyleSheet('background:transparent; color:#f0f0f0;')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0 if self._embedded else 18, 24 if self._embedded else 14, 0 if self._embedded else 18, 10 if self._embedded else 14)
        layout.setSpacing(8)
        if not self._embedded:
            top_bar = QHBoxLayout()
            back_btn = BackButton()
            back_btn.clicked.connect((lambda: self.back_requested.emit()))
            page_title = QLabel(f'Mod 管理 - {version_id}')
            page_title.setFont(ui_font(18, QFont.DemiBold))
            page_title.setStyleSheet('color:#f0f0f0;')
            top_bar.addWidget(back_btn)
            top_bar.addWidget(page_title)
            top_bar.addStretch(1)
            layout.addLayout(top_bar)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText('搜索 Mod 名称 / 描述 / 标签')
        self.search_input.setMinimumHeight(34)
        self.search_input.setAcceptDrops(False)
        self.search_input.setStyleSheet('\n            QLineEdit { background:rgba(255,255,255,0.06); border:1px solid rgba(255,255,255,0.12);\n                        border-radius:7px; color:#f0f0f0; padding:5px 10px; }\n        ')
        self.search_input.textChanged.connect((lambda _t: self._populate()))
        layout.addWidget(self.search_input)
        header = QHBoxLayout()
        open_btn = QPushButton('打开文件夹')
        open_btn.setStyleSheet(self._btn_style())
        open_btn.clicked.connect(self._open_folder)
        install_btn = QPushButton('从文件安装')
        install_btn.setStyleSheet(self._btn_style())
        install_btn.clicked.connect(self._install_from_file)
        download_btn = QPushButton('下载新 Mod')
        download_btn.setStyleSheet(self._btn_style())
        download_btn.clicked.connect(self._open_mod_download)
        select_all_btn = QPushButton('全选')
        select_all_btn.setStyleSheet(self._btn_style())
        select_all_btn.clicked.connect(self.list_select_all)
        refresh_btn = QPushButton('刷新')
        refresh_btn.setStyleSheet(self._btn_style())
        refresh_btn.clicked.connect(self.refresh)
        header.addWidget(open_btn)
        header.addWidget(install_btn)
        header.addWidget(download_btn)
        header.addWidget(select_all_btn)
        header.addStretch(1)
        header.addWidget(refresh_btn)
        layout.addLayout(header)
        self.path_label = QLabel(str(self.mods_dir))
        self.path_label.setStyleSheet('color:rgba(255,255,255,0.45); font-size:11px;')
        self.path_label.setWordWrap(True)
        layout.addWidget(self.path_label)
        tab_row = QHBoxLayout()
        self.all_tab = QPushButton('全部 (0)')
        self.update_tab = QPushButton('可更新 (0)')
        self.disabled_tab = QPushButton('已禁用 (0)')
        for btn in self.all_tab, self.update_tab, self.disabled_tab:
            btn.setCheckable(True)
            btn.setStyleSheet('\n                QPushButton { background:transparent; color:rgba(255,255,255,0.6);\n                              border:none; padding:7px 15px; font-size:13px; }\n                QPushButton:checked { color:white; border-bottom:2px solid #88DDDD; }\n            ')
        self.all_tab.setChecked(True)
        self.all_tab.clicked.connect((lambda: self._set_filter('all')))
        self.update_tab.clicked.connect((lambda: self._set_filter('update')))
        self.disabled_tab.clicked.connect((lambda: self._set_filter('disabled')))
        if self._mod_update_disabled:
            self.update_tab.setEnabled(False)
            self.update_tab.setToolTip('当前版本已开启「禁止更新Mod」')
        tab_row.addWidget(self.all_tab)
        tab_row.addWidget(self.update_tab)
        tab_row.addWidget(self.disabled_tab)
        tab_row.addStretch(1)
        layout.addLayout(tab_row)
        self.list = AnimatedListView()
        self.list.setSelectionMode(QListWidget.MultiSelection)
        self.list.setAcceptDrops(False)
        self.list.viewport().setAcceptDrops(False)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.itemSelectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.list, 1)
        self.loading_overlay = LoadingOverlay(self.list.viewport())
        self.loading_overlay.attach_to(self.list.viewport())
        self.loading_overlay.retry_requested.connect(self.refresh)
        self.status_label = QLabel('正在扫描 Mod...')
        self.status_label.setStyleSheet('color:rgba(255,255,255,0.5); font-size:12px;')
        layout.addWidget(self.status_label)
        self.action_bar = QFrame()
        self.action_bar.setStyleSheet('QFrame { background:rgba(30,41,41,0.84); border:1px solid rgba(255,255,255,0.16); border-radius:8px; }')
        bar = QHBoxLayout(self.action_bar)
        bar.setContentsMargins(12, 8, 12, 8)
        self.selected_label = QLabel('已选择 0 个文件')
        self.selected_label.setStyleSheet('color:#ddd; font-size:12px;')
        bar.addWidget(self.selected_label)
        bar.addStretch(1)
        self.update_btn = QPushButton('更新')
        self.enable_btn = QPushButton('启用')
        self.disable_btn = QPushButton('禁用')
        self.delete_btn = QPushButton('删除')
        self.clear_btn = QPushButton('取消选择')
        for btn in self.update_btn, self.enable_btn, self.disable_btn, self.delete_btn, self.clear_btn:
            btn.setStyleSheet(self._btn_style())
        self.update_btn.clicked.connect(self._update_selected)
        if self._mod_update_disabled:
            self.update_btn.setEnabled(False)
            self.update_btn.setToolTip('当前版本已开启「禁止更新Mod」')
        self.enable_btn.clicked.connect((lambda: self._set_enabled(True)))
        self.disable_btn.clicked.connect((lambda: self._set_enabled(False)))
        self.delete_btn.clicked.connect(self._delete_selected)
        self.clear_btn.clicked.connect(self.list.clearSelection)
        bar.addWidget(self.update_btn)
        bar.addWidget(self.enable_btn)
        bar.addWidget(self.disable_btn)
        bar.addWidget(self.delete_btn)
        bar.addWidget(self.clear_btn)
        self.action_bar.hide()
        layout.addWidget(self.action_bar)
        self.refresh()

    def _btn_style(self):
        return 'QPushButton { background:#3a3a3a; color:white; border:none; border-radius:5px; padding:5px 12px; } QPushButton:hover { background:#4a4a4a; } QPushButton:disabled { background:#2a2a2a; color:#666; }'

    @staticmethod
    def _is_mod_filename(filename):
        name = str(filename or '').lower()
        # 与 PCL CE 一致：按最后一个扩展名识别 jar/litemod/disabled/old。
        return name.endswith(('.jar', '.litemod', '.disabled', '.old'))

    @staticmethod
    def _enabled_mod_name(filename):
        # PCL CE 拖入 .disabled/.old 时会先恢复为可加载的 jar。
        name = Path(str(filename or '')).name.replace('.disabled', '').replace('.old', '')
        if '.' not in name:
            name += '.jar'
        return name or 'mod.jar'

    @staticmethod
    def _drop_file_paths(mime):
        if not mime.hasUrls():
            return []
        result = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file():
                result.append(path)
        return result

    def dragEnterEvent(self, event):
        paths = self._drop_file_paths(event.mimeData())
        if any(self._is_mod_filename(path.name) for path in paths):
            event.acceptProposedAction()
            return
        event.ignore()

    def dragMoveEvent(self, event):
        paths = self._drop_file_paths(event.mimeData())
        if any(self._is_mod_filename(path.name) for path in paths):
            event.acceptProposedAction()
            return
        event.ignore()

    def dropEvent(self, event):
        paths = [
            path for path in self._drop_file_paths(event.mimeData())
            if self._is_mod_filename(path.name)
        ]
        if not paths:
            event.ignore()
            return
        self._install_mod_files(paths)
        event.acceptProposedAction()

    def _open_folder(self):
        self.mods_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.mods_dir)))

    def _install_from_file(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, '选择 Mod 文件', '',
            'Minecraft Mod (*.jar *.litemod *.disabled *.old);;所有文件 (*.*)',
        )
        if files:
            self._install_mod_files(files)

    def _install_mod_files(self, files):
        self.mods_dir.mkdir(parents=True, exist_ok=True)
        errors = []
        copied = 0
        skipped = 0
        plans = []
        conflicts = []
        for file_path in files:
            src = Path(file_path)
            if not src.is_file() or not self._is_mod_filename(src.name):
                errors.append(f'{src.name}: 不是有效的 Mod 文件')
                continue
            dest = self.mods_dir / self._enabled_mod_name(src.name)
            plans.append((src, dest))
            if dest.exists() and src.resolve() != dest.resolve():
                conflicts.append(dest.name)
        if conflicts:
            preview = chr(10).join(f'- {name}' for name in conflicts[:10])
            if len(conflicts) > 10:
                preview += f'{chr(10)}... 以及另外 {len(conflicts) - 10} 个'
            reply = QMessageBox.question(
                self,
                '覆盖同名 Mod',
                f'发现 {len(conflicts)} 个同名 Mod：{chr(10)}{chr(10)}{preview}'
                f'{chr(10)}{chr(10)}覆盖前会把旧文件备份为 .bak-时间戳。是否继续？',
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                conflicts = []
                plans = [pair for pair in plans if not pair[1].exists()]
        for src, dest in plans:
            try:
                if dest.exists() and src.resolve() == dest.resolve():
                    skipped += 1
                    continue
                if dest.exists():
                    stamp = time.strftime('%Y%m%d-%H%M%S')
                    backup = dest.with_name(
                        f'{dest.name}.bak-{stamp}-{uuid.uuid4().hex[:6]}'
                    )
                    shutil.copy2(dest, backup)
                temp = dest.with_name(f'.{dest.name}.{uuid.uuid4().hex}.new')
                try:
                    shutil.copy2(src, temp)
                    os.replace(temp, dest)
                finally:
                    try:
                        temp.unlink(missing_ok=True)
                    except OSError:
                        pass
                copied += 1
            except OSError as exc:
                errors.append(f'{src.name}: {exc}')
        if errors:
            self._notify(chr(10).join(errors[:8]), 'error', '部分安装失败')
        if copied:
            self.status_label.setText(f'已安装 {copied} 个 Mod')
            show_toast(f'已复制 {copied} 个 Mod 到 mods 文件夹', 'success', self, 3000)
        elif skipped:
            self.status_label.setText('文件已经在 mods 文件夹中')
        if copied or skipped:
            self.refresh()

    def _open_mod_download(self):
        window = self.window()
        if hasattr(window, 'show_download_section'):
            window.show_download_section('mod')
            self.back_requested.emit()
            return
        self._notify('请到下载中心 → 模组页面下载。', 'info', '下载新 Mod')

    def list_select_all(self):
        self.list.selectAll()

    def refresh(self):
        self._cancel_populate()
        self.list.clear()
        self.action_bar.hide()
        self.status_label.setText('')
        self.loading_overlay.start('正在扫描 Mod', 0)
        try:
            if self._scan_worker and self._scan_worker.isRunning():
                return
        except RuntimeError:
            self._scan_worker = None
        worker = ModScanWorker(self.mods_dir)
        worker.done.connect(self._on_scanned)
        worker.summary.connect(self._on_mod_summary)
        worker.progress.connect(self.loading_overlay.set_progress)
        worker.error.connect(self._on_scan_error)
        worker.finished.connect((lambda w=worker: self._on_scan_finished(w)))
        self._scan_worker = worker
        worker.start()

    def _on_scan_error(self, message):
        if not self.loading_overlay.is_loading():
            return
        reason = str(message or '').strip() or '扫描 Mod 文件失败'
        self.loading_overlay.fail(reason)
        self.status_label.setText('')

    def _on_scan_finished(self, worker):
        if self._scan_worker is worker:
            self._scan_worker = None
        worker.deleteLater()

    def shutdown(self):
        self._cancel_populate()
        try:
            self.loading_overlay.stop()
        except RuntimeError:
            pass
        for attr in ('_scan_worker', '_update_worker', '_update_download_worker'):
            worker = getattr(self, attr, None)
            if worker is None:
                continue
            try:
                if worker.isRunning():
                    worker.cancel()
                    worker.wait(3000)
            except RuntimeError:
                pass
            setattr(self, attr, None)

    def _on_mod_summary(self, total):
        self._total_mod_count = max(0, int(total or 0))
        self.all_tab.setText(f'全部 ({self._total_mod_count or len(self._all_mods)})')
        if self._filter == 'all':
            self.status_label.setText(
                f'共 {self._total_mod_count or len(self._all_mods)} 个 Mod'
                f'（{len(self._all_mods)} 个文件，含 Jar-in-Jar）'
            )

    def _on_scanned(self, mods):
        self.loading_overlay.finish()
        self._all_mods = mods
        for info in self._all_mods:
            info['update_available'] = False
            info.pop('latest_file', None)
            info.pop('latest_version', None)
        total = self._total_mod_count or len(mods)
        self.all_tab.setText(f'全部 ({total})')
        self.update_tab.setText('可更新 (0)')
        disabled_count = sum((1 for m in mods if not m.get('enabled', True)))
        self.disabled_tab.setText(f'已禁用 ({disabled_count})')
        self.status_label.setText(
            f'共 {total} 个 Mod（{len(mods)} 个文件）：{self.mods_dir}'
        )
        self._populate()
        if self._mod_update_disabled:
            self.status_label.setText('当前版本已开启「禁止更新Mod」')
            return
        self._start_update_check()

    def _version_context(self):
        '''解析当前实例对应的原版版本号与加载器。'''

        from core.version import detect_version_loader
        mc_dir = Path(self.launch_mgr.config.get_mc_dir())
        versions_dir = mc_dir / 'versions'
        version_dir = versions_dir / self.version_id
        data = {}
        try:
            data = json.loads((version_dir / f'{self.version_id}.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        loader = detect_version_loader(self.version_id, data, version_dir)
        mc_version = self.version_id
        current_data = data
        seen = set()
        for _ in range(10):
            if not isinstance(current_data, dict):
                break
            parent = str(current_data.get('inheritsFrom') or '')
            if not parent or parent in seen:
                break
            seen.add(parent)
            parent_dir = versions_dir / parent
            try:
                parent_data = json.loads((parent_dir / f'{parent}.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                parent_data = {}
            if not loader:
                loader = detect_version_loader(parent, parent_data, parent_dir)
            mc_version = parent
            current_data = parent_data
        if loader == 'optifine':
            loader = ''
        lower = mc_version.lower()
        if any((key in lower for key in ('forge', 'fabric', 'neoforge', 'quilt', 'optifine'))):
            match = re.match('^(\\d+\\.\\d+(?:\\.\\d+)?)', mc_version)
            if match:
                mc_version = match.group(1)
        return mc_version, loader

    def _start_update_check(self):
        worker = self._update_worker
        if worker is not None and worker.isRunning():
            worker.cancel()
        mc_version, loader = self._version_context()
        self.status_label.setText('正在检查 Mod 更新...')
        worker = ModUpdateWorker(
            [m for m in self._all_mods if not m.get('nested')],
            mc_version, loader,
        )
        worker.status.connect(self.status_label.setText)
        worker.done.connect((lambda results, w=worker: self._on_updates_checked(results, w)))
        worker.finished.connect((lambda w=worker: self._on_update_check_finished(w)))
        self._update_worker = worker
        worker.start()

    def _on_update_check_finished(self, worker):
        if self._update_worker is worker:
            self._update_worker = None
        worker.deleteLater()

    def _on_updates_checked(self, results, worker=None):
        if worker is not None and self._update_worker is not None and worker is not self._update_worker:
            return
        for info in self._all_mods:
            update = results.get(str(info.get('path', '')))
            latest = (update or {}).get('latest') or {}
            if latest:
                info['update_available'] = True
                info['latest_file'] = latest
                info['latest_version'] = latest.get('version') or ''
            else:
                info['update_available'] = False
        update_count = sum((1 for m in self._all_mods if m.get('update_available')))
        self.update_tab.setText(f'可更新 ({update_count})')
        if update_count:
            self.status_label.setText(f'检测到 {update_count} 个 Mod 有适配当前版本的新版本')
        else:
            self.status_label.setText('未检测到适配当前版本的新版本')
        self._populate()

    def _set_filter(self, kind):
        self._filter = kind
        self.all_tab.setChecked(kind == 'all')
        self.update_tab.setChecked(kind == 'update')
        self.disabled_tab.setChecked(kind == 'disabled')
        self._populate(preserve_selection=False)

    def _ensure_populate_state(self):
        if getattr(self, '_populate_timer', None) is None:
            self._populate_token = getattr(self, '_populate_token', 0)
            self._populate_mods = []
            self._populate_index = 0
            self._populate_selected_paths = set()
            self._populate_scroll_pos = 0
            self._populate_total_for_status = 0
            self._populate_timer = QTimer(self)
            self._populate_timer.setSingleShot(True)
            self._populate_timer.setInterval(0)
            self._populate_timer.timeout.connect(self._populate_next_slice)

    def _cancel_populate(self):
        self._populate_token = getattr(self, '_populate_token', 0) + 1
        timer = getattr(self, '_populate_timer', None)
        if timer is not None:
            try:
                timer.stop()
            except RuntimeError:
                pass
        self._populate_mods = []
        self._populate_index = 0

    def _populate(self, preserve_selection=True):
        self._ensure_populate_state()
        self._cancel_populate()
        token = self._populate_token
        selected_paths = set()
        if preserve_selection:
            selected_paths = {str(info.get('path')) for info in self._selected()}
        scroll_pos = self.list.verticalScrollBar().value()
        mods = self._all_mods
        filter_kind = self._filter
        if filter_kind == 'update':
            mods = [m for m in mods if m.get('update_available')]
        elif filter_kind == 'disabled':
            mods = [m for m in mods if not m.get('enabled', True)]
        query = self.search_input.text().strip().lower() if hasattr(self, 'search_input') else ''
        if query:
            mods = [
                m for m in mods
                if query in str(m.get('name', '')).lower()
                or query in str(m.get('translated_name', '')).lower()
                or query in str(m.get('english_name', '')).lower()
                or query in str(m.get('filename', '')).lower()
                or query in str(m.get('description', '')).lower()
                or query in str(m.get('modid', '')).lower()
            ]
        self.list.blockSignals(True)
        try:
            self.list.clear()
        finally:
            self.list.blockSignals(False)
        if not mods:
            empty_text = {'update': '没有可更新的 Mod', 'disabled': '没有已禁用的 Mod'}.get(filter_kind, '没有匹配的 Mod')
            item = QListWidgetItem(empty_text)
            item.setFlags(Qt.NoItemFlags)
            self.list.addItem(item)
            self.status_label.setText(
                '未检测到可更新 Mod' if filter_kind == 'update'
                else '没有已禁用的 Mod' if filter_kind == 'disabled'
                else f'共 0 个 Mod：{self.mods_dir}'
            )
            self._on_selection_changed()
            try:
                self.list.fade_in()
            except RuntimeError:
                pass
            return
        self._populate_mods = list(mods)
        self._populate_index = 0
        self._populate_selected_paths = selected_paths
        self._populate_scroll_pos = scroll_pos
        self._populate_total_for_status = self._total_mod_count or len(mods)
        # 首屏先同步填一小批，避免空白；其余行按事件循环分片填充，
        # 防止几百个 Mod 一次性 setItemWidget 阻塞主线程。
        self._populate_slice(token, first=True)

    def _populate_slice(self, token, first=False):
        if token != getattr(self, '_populate_token', -1):
            return
        mods = self._populate_mods
        total = len(mods)
        index = self._populate_index
        deadline = time.perf_counter() + (0.004 if first else 0.006)
        max_batch = 1 if first else 6
        count = 0
        self.list.blockSignals(True)
        try:
            while index < total and count < max_batch:
                if count >= 1 and time.perf_counter() >= deadline:
                    break
                info = mods[index]
                index += 1
                count += 1
                item = QListWidgetItem()
                item.setData(Qt.UserRole, info)
                item.setSizeHint(QSize(0, 66))
                self.list.addItem(item)
                try:
                    widget = ModRowWidget(info, self.list)
                    self.list.setItemWidget(item, widget)
                except Exception:
                    item.setText(
                        f'元数据损坏：{info.get("filename") or info.get("name") or "未知 Mod"}'
                    )
                    item.setForeground(QBrush(QColor('#ff9c9c')))
                if (
                    not info.get('nested')
                    and str(info.get('path')) in self._populate_selected_paths
                ):
                    item.setSelected(True)
        finally:
            self.list.blockSignals(False)
        self._populate_index = index
        if index < total:
            try:
                self._populate_timer.start()
            except (AttributeError, RuntimeError):
                pass
        else:
            self._finish_populate(token)

    def _populate_next_slice(self):
        token = getattr(self, '_populate_token', -1)
        try:
            self._populate_slice(token, first=False)
        except RuntimeError:
            return

    def _finish_populate(self, token):
        if token != getattr(self, '_populate_token', -1):
            return
        mods = self._populate_mods
        total = self._populate_total_for_status
        self.status_label.setText(
            f'共 {total} 个 Mod（{len(mods)} 个文件）：{self.mods_dir}'
        )
        try:
            self.list.verticalScrollBar().setValue(self._populate_scroll_pos)
        except (AttributeError, RuntimeError):
            pass
        self._on_selection_changed()
        try:
            self.list.fade_in()
        except RuntimeError:
            pass

    def _selected(self):
        result = []
        for item in self.list.selectedItems():
            info = item.data(Qt.UserRole)
            if info:
                result.append(info)
        return result

    def _on_selection_changed(self):
        selected = self._selected()
        operable = [m for m in selected if not m.get('nested')]
        count = len(selected)
        self.selected_label.setText(
            f'已选择 {count} 个 Mod'
            + (f'（{len(operable)} 个可操作文件）' if len(operable) != count else '')
        )
        self.action_bar.setVisible(count > 0)
        self.enable_btn.setEnabled(any((not m.get('enabled') for m in operable)))
        self.disable_btn.setEnabled(any((m.get('enabled') for m in operable)))
        self.update_btn.setEnabled(
            bool(operable) and not self._mod_update_disabled
            and any((m.get('update_available') for m in operable))
        )
        self.delete_btn.setEnabled(bool(operable))

    def _set_enabled(self, enabled):
        selected = [m for m in self._selected() if not m.get('nested')]
        changed = 0
        errors = []
        for info in selected:
            path = info['path']
            if info.get('enabled') == enabled:
                continue
            try:
                if enabled:
                    name = path.name
                    if name.lower().endswith('.disabled'):
                        new_path = path.with_name(name[:-len('.disabled')])
                else:
                    new_path = path.with_name(path.name + '.disabled')
                if new_path.exists():
                    errors.append(f'{new_path.name} 已存在')
                else:
                    path.rename(new_path)
                    changed += 1
                continue
            except OSError as exc:
                errors.append(f'{path.name}: {exc}')
                continue
        if errors:
            self._notify(chr(10).join(errors[:8]), 'error', '部分操作失败')
        if changed:
            self.status_label.setText(f'已{"启用" if enabled else "禁用"} {changed} 个 Mod')
        self.refresh()

    def _delete_selected(self):
        selected = [m for m in self._selected() if not m.get('nested')]
        if not selected:
            return
        reply = ask_dark_question(self, '删除 Mod', f'确定将选中的 {len(selected)} 个 Mod 文件移到回收站吗？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        errors = []
        for info in selected:
            try:
                move_to_recycle_bin(info['path'])
            except OSError as exc:
                errors.append(f'{info["filename"]}: {exc}')
                continue
        if errors:
            self._notify(chr(10).join(errors[:8]), 'error', '部分 Mod 未能移到回收站')
        self.refresh()

    def _notify(self, text, level='info', title=''):
        payload = str(text or '')
        if title:
            payload = f'{title}\n{payload}'
        if show_toast(payload, level, self):
            return
        from ui.widgets.dark_dialog import DarkMessageDialog
        DarkMessageDialog(self, title or '提示', str(text or ''), level).exec()

    def _update_selected(self):
        if self._mod_update_disabled:
            self._notify('当前版本已开启「禁止更新Mod」。如需更新，请在游戏设置的「高级选项」中取消勾选。', 'info', '更新已禁用')
            return
        selected = [m for m in self._selected() if not m.get('nested')]
        if not selected:
            return
        updatable = [info for info in selected if info.get('update_available') if info.get('latest_file')]
        if not updatable:
            self._notify('所选 Mod 没有检测到适配当前游戏版本的新版本。', 'warning', '暂无更新')
            return
        worker = self._update_download_worker
        if worker is not None and worker.isRunning():
            self._notify('正在更新 Mod，请等待完成。', 'info', '请稍候')
            return
        self.update_btn.setEnabled(False)
        self.status_label.setText(f'正在更新 {len(updatable)} 个 Mod...')
        worker = ModUpdateDownloadWorker(updatable, self.mods_dir)
        task_id = f'mod-update-{id(self)}-{int(time.time() * 1000)}'
        self._update_task_id = task_id
        manager = DownloadManager.instance()
        manager.start_task(
            task_id,
            f'更新 {len(updatable)} 个 Mod',
            steps=['下载并替换 Mod'],
            cancel_callback=worker.cancel,
        )
        manager.update_step(task_id, 0, state='active', percent=0)
        manager.update_task(task_id, status='准备更新...')
        worker.status.connect(
            (lambda text, tid=task_id:
             DownloadManager.instance().update_task(tid, status=text))
        )
        worker.progress.connect(
            (lambda value, tid=task_id: self._on_mod_update_progress(tid, value))
        )
        worker.done.connect(
            (lambda updated, errors, tid=task_id, w=worker:
             self._on_mod_update_done(tid, w, updated, errors))
        )
        worker.finished.connect((lambda w=worker: self._on_mod_update_finished(w)))
        self._update_download_worker = worker
        worker.start()
        window = self.window()
        if hasattr(window, 'show_download_manager_page'):
            window.show_download_manager_page()

    def _on_mod_update_progress(self, task_id, value):
        try:
            percent = max(0.0, min(100.0, float(value)))
        except (TypeError, ValueError):
            return
        manager = DownloadManager.instance()
        manager.update_task(task_id, percent=percent)
        manager.update_step(task_id, 0, state='active', percent=percent)

    def _on_mod_update_done(self, task_id, worker, updated, errors):
        manager = DownloadManager.instance()
        cancelled = bool(getattr(worker, '_cancelled', False))
        if cancelled:
            manager.finish_task(task_id, False, '已取消')
            self.status_label.setText('已取消更新 Mod')
        elif errors:
            manager.finish_task(
                task_id, False,
                f'已更新 {updated} 个，{len(errors)} 个失败',
            )
            self.status_label.setText(f'已更新 {updated} 个 Mod，{len(errors)} 个失败')
            self._notify(chr(10).join(errors[:6]), 'error', '部分 Mod 更新失败')
        else:
            manager.finish_task(task_id, True, f'已更新 {updated} 个 Mod')
            if updated:
                self.status_label.setText(f'已更新 {updated} 个 Mod')
            else:
                self.status_label.setText('没有可更新的 Mod 文件')
        if self._update_task_id == task_id:
            self._update_task_id = ''
        self.refresh()

    def _on_mod_update_finished(self, worker):
        if self._update_download_worker is worker:
            self._update_download_worker = None
        worker.deleteLater()




def build(ctx=None):
    ctx = ctx if isinstance(ctx, dict) else {}
    return ModManagerPage(
        ctx.get('version_id', ''), ctx.get('parent'),
        mods_dir=ctx.get('mods_dir'), embedded=bool(ctx.get('embedded', False)),
    )
