"""Regression tests for the construction work order (P0/P1/P3)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct
import tempfile
import time
import types
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import qInstallMessageHandler, Qt
from PySide6.QtWidgets import (
    QApplication, QLabel, QListWidgetItem, QRadioButton, QVBoxLayout, QWidget,
)

from core import mod_scan, update
from core.java_requirements import java_major_bounds, java_requirement
from core.mods import ModrinthSource
from core.net import DownloadError, HttpClient, sanitize_filename
from core.patch import PatchError, apply_exe, bspatch, sha256_bytes
from core.version import VersionManager
from scl_patcher import build_exe_patch
from ui.pages.version_page import VersionPage
from ui.widgets.config_feedback import (
    reset_config_save_failure_notice, save_config_or_notify,
)


def _fake_pe(payload: bytes) -> bytes:
    head = bytearray(256)
    head[0:2] = b'MZ'
    pe = 0x80
    struct.pack_into('<I', head, 0x3C, pe)
    head[pe:pe + 4] = b'PE\0\0'
    struct.pack_into('<H', head, pe + 4, 0x8664)
    return bytes(head) + payload


class VersionScanRobustnessTests(unittest.TestCase):
    def _make_manager(self, root: Path):
        mc = root / 'mc'
        versions = mc / 'versions'
        versions.mkdir(parents=True)
        valid = versions / 'Valid-1.20.1'
        valid.mkdir()
        (valid / 'Valid-1.20.1.json').write_text(
            json.dumps({'id': 'Valid-1.20.1', 'type': 'release'}),
            encoding='utf-8',
        )
        locked = versions / 'Locked'
        locked.mkdir()
        (locked / 'Locked.json').write_text('{}', encoding='utf-8')
        return mc, versions, VersionManager(str(mc))

    def test_unreadable_single_version_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            mc, versions, manager = self._make_manager(Path(tmp))
            original_exists = Path.exists

            def fake_exists(path_self):
                if path_self.name == '.pmgl_incomplete' and path_self.parent.name == 'Locked':
                    raise PermissionError('denied')
                return original_exists(path_self)

            with patch.object(Path, 'exists', fake_exists):
                result = manager.get_installed_versions()
            ids = [item['id'] for item in result]
            self.assertIn('Valid-1.20.1', ids)
            self.assertNotIn('Locked', ids)
            self.assertIn('部分版本目录无法读取', manager.last_versions_error)

    def test_unreadable_versions_root_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            mc, versions, manager = self._make_manager(Path(tmp))
            original_iterdir = Path.iterdir

            def fake_iterdir(path_self):
                if path_self == versions:
                    raise PermissionError('denied')
                return original_iterdir(path_self)

            with patch.object(Path, 'iterdir', fake_iterdir):
                result = manager.get_installed_versions()
            self.assertEqual(result, [])
            self.assertEqual(
                manager.last_versions_error, '版本目录无法读取，请检查权限'
            )


class JarMetadataLimitTests(unittest.TestCase):
    def test_huge_fabric_mod_json_is_skipped_quickly(self):
        with tempfile.TemporaryDirectory() as tmp:
            jar = Path(tmp) / 'huge.jar'
            payload = b'{"id":"huge","padding":"' + b'0' * (9 * 1024 * 1024) + b'"}'
            with zipfile.ZipFile(jar, 'w', zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('fabric.mod.json', payload)
            started = time.monotonic()
            with zipfile.ZipFile(jar) as zf:
                meta = mod_scan._metadata_from_zip(zf)
                ids = mod_scan._read_ids_from_zip(zf)
            elapsed = time.monotonic() - started
            self.assertEqual(meta, [])
            self.assertEqual(ids, set())
            self.assertLess(elapsed, 1.0)


class FilenameTests(unittest.TestCase):
    def test_windows_reserved_and_control_chars(self):
        self.assertEqual(sanitize_filename('CON'), '_CON')
        self.assertEqual(sanitize_filename('con.jar'), '_con.jar')
        self.assertEqual(sanitize_filename('nul.txt'), '_nul.txt')
        self.assertEqual(sanitize_filename('aux .txt'), '_aux .txt')
        self.assertEqual(sanitize_filename('line\nbreak.jar'), 'line_break.jar')
        self.assertEqual(sanitize_filename('..'), 'download')
        long_name = sanitize_filename('中' * 100 + '.jar')
        self.assertLessEqual(len(long_name.encode('utf-8')), 200)
        self.assertTrue(long_name.endswith('.jar'))


class ModrinthFilterTests(unittest.TestCase):
    def test_get_files_uses_and_enforces_filters(self):
        calls = []

        def fake_get_json(url, params=None):
            calls.append(dict(params or {}))
            return [
                {'id': 'v1', 'version_number': '1', 'game_versions': ['1.20.1'],
                 'loaders': ['fabric'], 'date_published': '2026-01-01T00:00:00Z',
                 'files': [{'primary': True, 'filename': 'a.jar',
                            'url': 'https://cdn.modrinth.com/a.jar', 'size': 1,
                            'hashes': {'sha1': 'a'}}]},
                {'id': 'v2', 'version_number': '2', 'game_versions': ['1.20.1'],
                 'loaders': ['neoforge'], 'date_published': '2026-01-02T00:00:00Z',
                 'files': [{'primary': True, 'filename': 'b.jar',
                            'url': 'https://cdn.modrinth.com/b.jar', 'size': 1,
                            'hashes': {'sha1': 'b'}}]},
                {'id': 'v3', 'version_number': '3', 'game_versions': ['1.19.2'],
                 'loaders': ['fabric'], 'date_published': '2026-01-03T00:00:00Z',
                 'files': [{'primary': True, 'filename': 'c.jar',
                            'url': 'https://cdn.modrinth.com/c.jar', 'size': 1,
                            'hashes': {'sha1': 'c'}}]},
            ]

        source = object.__new__(ModrinthSource)
        source.name = 'Modrinth'
        source._preferred_target = ''
        source._get_json = fake_get_json
        project = types.SimpleNamespace(project_id='proj', slug='proj')
        files = source.get_files(project, mc_version='1.20.1', loader='fabric')
        self.assertEqual([f.file_id for f in files], ['v1'])
        self.assertIn('game_versions', calls[0])
        self.assertIn('"1.20.1"', calls[0]['game_versions'])
        self.assertIn('loaders', calls[0])
        self.assertIn('"fabric"', calls[0]['loaders'])


class NetworkErrorTests(unittest.TestCase):
    def test_download_network_error_is_friendly(self):
        import requests

        class _Session:
            headers = {}

            def get(self, *args, **kwargs):
                raise requests.ConnectionError(
                    "HTTPSConnectionPool(host='example.com', port=443): "
                    "Max retries exceeded with url: /a"
                )

            def close(self):
                pass

        client = HttpClient(timeout=1, retries=1, verify=False)
        client.session = _Session()
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(DownloadError) as ctx:
                client.download('https://example.com/a', Path(tmp) / 'a.bin')
        message = str(ctx.exception)
        self.assertNotIn('HTTPSConnectionPool', message)
        self.assertNotIn('Max retries', message)
        self.assertTrue(
            '无法连接' in message or '网络' in message or '连接' in message
        )


class JavaAndRenameTests(unittest.TestCase):
    def test_java_requirement_covers_1_21_12_and_1_22(self):
        for version in ('1.21.12', '1.22'):
            row = java_requirement(version)
            self.assertIsNotNone(row)
            self.assertEqual(row['min_major'], 21)
            self.assertEqual(row['max_major'], 25)
            self.assertEqual(
                java_major_bounds(version), (row['min_major'], row['max_major'])
            )

    def test_rename_rejects_over_200_utf8_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager = VersionManager(tmp)
            name = '中' * 70
            self.assertGreater(len(name.encode('utf-8')), 200)
            self.assertFalse(manager.rename_version('old', name))
            self.assertIn('名称过长', manager.last_rename_error)
            stub = types.SimpleNamespace(
                version_mgr=manager,
            )
            error = VersionPage._rename_version_error(stub, name, 'old')
            self.assertIn('名称过长', error)


class ConfigFeedbackTests(unittest.TestCase):
    def setUp(self):
        reset_config_save_failure_notice()
        self.addCleanup(reset_config_save_failure_notice)

    def test_save_failure_notifies_only_once(self):
        calls = []

        class _Config:
            def save(self):
                return False

        with patch(
            'ui.widgets.toast.show_toast',
            lambda text, *a, **k: calls.append(text),
        ):
            self.assertFalse(save_config_or_notify(_Config(), None))
            self.assertFalse(save_config_or_notify(_Config(), None))
        self.assertEqual(len(calls), 1)
        self.assertIn('设置保存失败', calls[0])


class PatchUpdateTests(unittest.TestCase):
    def _staged_path(self, root: Path) -> Path:
        return root / 'update' / 'Spark Craft Launcher.exe.new'

    def test_apply_exe_roundtrip_and_rejections(self):
        old = _fake_pe(os.urandom(120000))
        new = _fake_pe(b'heading' + old[300:] + b'changed' * 100)
        patch_data = build_exe_patch(old, new)
        self.assertLess(len(patch_data), len(new) * 0.3)
        self.assertEqual(bspatch(old, patch_data), new)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'app.exe'
            target.write_bytes(old)
            patch_path = root / 'app.exepatch'
            patch_path.write_bytes(patch_data)
            result = apply_exe(patch_path, target)
            self.assertEqual(Path(result['out']).name, 'app.exe.new')
            self.assertEqual(Path(result['out']).read_bytes(), new)
            # 本地 exe 被篡改 1 字节时必须拒绝且不产生输出。
            tampered = root / 'tampered.exe'
            bad = bytearray(old)
            bad[-1] ^= 0xFF
            tampered.write_bytes(bytes(bad))
            out = root / 'out.exe'
            with self.assertRaises(PatchError):
                apply_exe(patch_path, tampered, out=out)
            self.assertFalse(out.exists())
            # 截断/损坏补丁必须被拒绝。
            broken = root / 'broken.exepatch'
            broken.write_bytes(patch_data[:-3])
            with self.assertRaises(PatchError):
                apply_exe(broken, target, out=out)
            self.assertFalse(out.exists())

    def test_worker_uses_patch_only_when_version_matches(self):
        old = _fake_pe(b'old-data-' + os.urandom(60000))
        new = _fake_pe(b'new-data-' + os.urandom(5000) + old[1000:])
        patch_data = build_exe_patch(old, new)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'current.exe'
            target.write_bytes(old)
            info = {
                'tag': 'V1.11.5', 'version': '1.11.5',
                'dll_build': 13,
                'asset_name': 'Spark.Craft.Launcher.exe',
                'asset_url': 'https://example.invalid/full.exe',
                'asset_size': len(new),
                'asset_digest': 'sha256:' + hashlib.sha256(new).hexdigest(),
                'update_manifest': {
                    'latest': '1.11.5',
                    'latest_dll_build': 13,
                    'patches': [{
                        'from': '1.11.5', 'from_dll_build': int(update.EXECUTABLE_BUILD),
                        'url': 'https://example.invalid/patch.exepatch',
                        'name': 'patch.exepatch',
                        'size': len(patch_data),
                        'sha256': hashlib.sha256(patch_data).hexdigest(),
                    }],
                },
            }
            calls = []

            class _Http:
                def __init__(self, *a, **k):
                    pass

                def download(self, url, dest, **kwargs):
                    calls.append(url)
                    Path(dest).write_bytes(patch_data)
                    cb = kwargs.get('progress')
                    if cb:
                        cb(len(patch_data), len(patch_data))

                def close(self):
                    pass

            with patch.object(update, 'scl_dir', return_value=root), \
                 patch.object(update.sys, 'executable', str(target)), \
                 patch.object(update, 'HttpClient', _Http), \
                 patch.object(update, 'write_update_log'):
                worker = update.UpdateDownloadWorker(info)
                done, failed, statuses = [], [], []
                worker.done.connect(done.append)
                worker.failed.connect(failed.append)
                worker.status.connect(statuses.append)
                worker.run()
            self.assertEqual(failed, [])
            self.assertEqual(len(done), 1)
            self.assertEqual(calls, ['https://example.invalid/patch.exepatch'])
            staged = self._staged_path(root)
            self.assertEqual(Path(done[0]), staged)
            self.assertEqual(staged.read_bytes(), new)
            self.assertTrue(any('正在应用更新补丁' in x for x in statuses))
            self.assertTrue((root / 'update' / 'downloaded_update.json').is_file())

    def test_worker_falls_back_to_full_when_local_exe_modified(self):
        old = _fake_pe(b'old-' + os.urandom(40000))
        tampered = bytearray(old)
        tampered[-10] ^= 0xFF
        new = _fake_pe(b'new-' + os.urandom(40000))
        full_data = _fake_pe(b'full-asset-' + os.urandom(2000))
        patch_data = build_exe_patch(old, new)
        # full asset 与 patch header 的 new 不同也没关系：补丁先失败再走全量。
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / 'current.exe'
            target.write_bytes(bytes(tampered))
            info = {
                'tag': 'V1.11.5', 'version': '1.11.5',
                'dll_build': 13,
                'asset_name': 'Spark.Craft.Launcher.exe',
                'asset_url': 'https://example.invalid/full.exe',
                'asset_size': len(full_data),
                'asset_digest': 'sha256:' + hashlib.sha256(full_data).hexdigest(),
                'update_manifest': {
                    'latest': '1.11.5',
                    'latest_dll_build': 13,
                    'patches': [{
                        'from': '1.11.5', 'from_dll_build': int(update.EXECUTABLE_BUILD),
                        'url': 'https://example.invalid/patch.exepatch',
                        'name': 'patch.exepatch',
                        'size': len(patch_data),
                        'sha256': hashlib.sha256(patch_data).hexdigest(),
                    }],
                },
            }
            calls = []

            class _Http:
                def __init__(self, *a, **k):
                    pass

                def download(self, url, dest, **kwargs):
                    calls.append(url)
                    data = patch_data if 'patch' in url else full_data
                    Path(dest).write_bytes(data)
                    cb = kwargs.get('progress')
                    if cb:
                        cb(len(data), len(data))

                def close(self):
                    pass

            with patch.object(update, 'scl_dir', return_value=root), \
                 patch.object(update.sys, 'executable', str(target)), \
                 patch.object(update, 'HttpClient', _Http), \
                 patch.object(update, 'write_update_log'):
                worker = update.UpdateDownloadWorker(info)
                done, failed = [], []
                worker.done.connect(done.append)
                worker.failed.connect(failed.append)
                worker.run()
            self.assertEqual(failed, [])
            self.assertEqual(len(done), 1)
            self.assertIn('https://example.invalid/patch.exepatch', calls)
            self.assertIn('https://example.invalid/full.exe', calls)
            self.assertEqual(Path(done[0]).read_bytes(), full_data)
            self.assertFalse(self._staged_path(root).exists())

    def test_staged_new_file_is_accepted_by_extract_exe(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            staged = self._staged_path(root)
            staged.parent.mkdir(parents=True)
            staged.write_bytes(_fake_pe(b'staged'))
            with patch.object(update, 'scl_dir', return_value=root):
                result = update._extract_exe(staged)
            self.assertEqual(Path(result), staged)


class UiPolishTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_elided_label_preserves_full_text(self):
        from ui.pages.home_page import _ElidedLabel

        label = _ElidedLabel('x' * 160)
        label.resize(80, 24)
        self.assertEqual(label.fullText(), 'x' * 160)
        self.assertNotEqual(label.text(), 'x' * 160)
        self.assertTrue(label.text().endswith('…'))
        label.deleteLater()

    def test_side_nav_text_opacity_is_visible_after_expand(self):
        from ui.widgets.side_nav import SideNavDelegate, SideNavList

        delegate = SideNavDelegate()
        self.assertEqual(delegate.get_text_opacity(), 1.0)
        nav = SideNavList()
        nav.resize(190, 220)
        nav.set_collapsed(False)
        self.assertFalse(nav._delegate.collapsed)
        self.assertEqual(nav._delegate.get_content_opacity(), 1.0)
        self.assertEqual(nav._delegate.get_text_opacity(), 1.0)
        nav.set_collapsed(True)
        nav.set_collapsed(False)
        self.assertEqual(nav._delegate.get_content_opacity(), 1.0)
        self.assertEqual(nav._delegate.get_text_opacity(), 1.0)
        nav.deleteLater()

    def test_side_nav_only_text_fades_icons_stay_opaque(self):
        from PySide6.QtWidgets import QListWidgetItem, QStyle, QStyleOptionViewItem
        from ui.widgets.side_nav import (
            NAV_ICON_ROLE, SideNavDelegate, SideNavList,
        )

        class _FakePainter:
            def __init__(self):
                self.opacity = 1.0
                self.icon_opacities = []
                self.text_opacities = []

            def save(self):
                pass

            def restore(self):
                pass

            def setRenderHint(self, *args):
                pass

            def setOpacity(self, value):
                self.opacity = float(value)

            def setPen(self, *args):
                pass

            def setBrush(self, *args):
                pass

            def setFont(self, *args):
                pass

            def drawRoundedRect(self, *args):
                pass

            def drawLine(self, *args):
                pass

            def drawPixmap(self, *args):
                self.icon_opacities.append(self.opacity)

            def drawText(self, *args):
                self.text_opacities.append(self.opacity)

        nav = SideNavList()
        nav.addItem(QListWidgetItem('通用'))
        delegate = nav._delegate
        delegate.set_collapsed(False)
        delegate.set_content_opacity(0.25)
        option = QStyleOptionViewItem()
        option.rect = nav.visualItemRect(nav.item(0))
        option.state = option.state | QStyle.State_Enabled
        index = nav.model().index(0, 0)
        item = nav.item(0)
        item.setData(NAV_ICON_ROLE, 'home')
        painter = _FakePainter()
        delegate.paint(painter, option, index)
        self.assertEqual(painter.icon_opacities, [1.0])
        self.assertTrue(painter.text_opacities)
        self.assertTrue(all(op < 1.0 for op in painter.text_opacities))
        nav.deleteLater()

    def test_custom_widgets_emit_no_qpainter_state_warnings(self):
        from ui.widgets.side_nav import NAV_ICON_ROLE, SideNavList
        from ui.widgets.version_browser import VersionBrowserView

        messages = []

        def handler(mode, context, message):
            if 'QPainter' in message or 'Painter ended' in message:
                messages.append(message)

        previous = qInstallMessageHandler(handler)
        try:
            nav = SideNavList()
            nav.resize(180, 300)
            for _ in range(2):
                item = QListWidgetItem('通用')
                item.setData(NAV_ICON_ROLE, 'home')
                nav.addItem(item)
            nav.show()
            self.app.processEvents()
            nav.grab()
            nav.close()
            nav.deleteLater()

            holder = QWidget()
            layout = QVBoxLayout(holder)
            radio = QRadioButton('模式')
            holder.setLayout(layout)
            layout.addWidget(radio)
            holder.show()
            self.app.processEvents()
            holder.grab()
            holder.close()
            holder.deleteLater()

            browser = VersionBrowserView()
            browser.resize(420, 260)
            browser.show()
            self.app.processEvents()
            browser.grab()
            browser.close()
            browser.deleteLater()
            self.app.processEvents()
        finally:
            qInstallMessageHandler(previous)
        self.assertEqual(messages, [])


if __name__ == '__main__':
    unittest.main()
