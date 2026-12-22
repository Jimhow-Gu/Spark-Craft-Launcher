"""Regression tests for DLL download, media pack and Forge install fixes."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

import core.background as background
from core import media_pack
from core.installers import _patch_installer_offline


class ReleaseFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_forge_offline_installer_keeps_processor_chain(self):
        with tempfile.TemporaryDirectory() as tmp:
            installer = Path(tmp) / 'forge-installer.jar'
            profile = {
                'minecraft': '1.20.1',
                'processors': [
                    {'jar': 'installertools', 'args': ['--task', 'DOWNLOAD_MOJMAPS']},
                    {'jar': 'installertools', 'args': ['--task', 'MERGE_MAPPING']},
                ],
            }
            with zipfile.ZipFile(installer, 'w') as zf:
                zf.writestr(
                    'install_profile.json',
                    json.dumps(profile, ensure_ascii=False),
                )
            result = _patch_installer_offline(installer)
            self.assertEqual(result, installer)
            with zipfile.ZipFile(result) as zf:
                data = json.loads(zf.read('install_profile.json'))
            self.assertEqual(len(data['processors']), 2)

    def test_media_pack_requires_complete_ffmpeg_runtime(self):
        names = (
            'avcodec-61.dll', 'avformat-61.dll', 'avutil-59.dll',
            'swscale-8.dll', 'swresample-5.dll',
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'plugins' / 'multimedia').mkdir(parents=True)
            (root / 'bin').mkdir()
            plugin = root / 'plugins' / 'multimedia' / 'ffmpegmediaplugin.dll'
            plugin.write_bytes(b'plugin')
            for name in names:
                (root / 'bin' / name).write_bytes(b'dll')
            self.assertTrue(media_pack.validate_pack_root(root))
            (root / 'bin' / names[-1]).unlink()
            self.assertFalse(media_pack.validate_pack_root(root))

    def test_media_pack_button_shows_downloading_state(self):
        from types import SimpleNamespace
        from ui.widgets import media_pack_panel as panel_mod

        class _FakeWorker:
            def __init__(self, parent=None):
                self.status = SimpleNamespace(connect=lambda _fn: None)
                self.progress = SimpleNamespace(connect=lambda _fn: None)
                self.succeeded = SimpleNamespace(connect=lambda _fn: None)
                self.failed = SimpleNamespace(connect=lambda _fn: None)
                self.finished = SimpleNamespace(connect=lambda _fn: None)

            def start(self):
                pass

            def isRunning(self):
                return False

        with patch.object(
            panel_mod.media_pack, 'manifest_urls',
            return_value=['https://example.invalid/media.json'],
        ), patch.object(
            panel_mod.media_pack, 'active_root', return_value=None
        ):
            panel = panel_mod.MediaPackPanel()
        with patch.object(
            panel_mod.media_pack, 'manifest_urls',
            return_value=['https://example.invalid/media.json'],
        ), patch.object(
            panel_mod.media_pack, 'active_root', return_value=None
        ), patch.object(
            panel_mod, 'MediaPackInstallWorker', _FakeWorker
        ):
            panel._install()
            self.assertEqual(panel.install_btn.text(), '下载中...')
            self.assertEqual(
                panel.status_label.text(), '正在寻找高速下载路线...'
            )
            self.assertEqual(panel.progress_bar.maximum(), 0)
            self.assertFalse(panel.install_btn.isEnabled())
            panel._on_failed('offline')
            self.assertEqual(panel.install_btn.text(), '下载解码组件')
            self.assertTrue(panel.install_btn.isEnabled())
        panel.deleteLater()

    def test_media_pack_success_shows_restart_then_redownload(self):
        from types import SimpleNamespace
        from PySide6.QtWidgets import QWidget
        from ui.widgets import media_pack_panel as panel_mod

        class _FakeWorker:
            def __init__(self, parent=None):
                self.status = SimpleNamespace(connect=lambda _fn: None)
                self.progress = SimpleNamespace(connect=lambda _fn: None)
                self.succeeded = SimpleNamespace(connect=lambda _fn: None)
                self.failed = SimpleNamespace(connect=lambda _fn: None)
                self.finished = SimpleNamespace(connect=lambda _fn: None)

            def start(self):
                pass

            def isRunning(self):
                return False

        class _Window(QWidget):
            def __init__(self):
                super().__init__()
                self.restarts = 0

            def restart_launcher(self):
                self.restarts += 1

        window = _Window()
        with patch.object(
            panel_mod.media_pack, 'manifest_urls',
            return_value=['https://example.invalid/media.json'],
        ), patch.object(
            panel_mod.media_pack, 'active_root', return_value=None
        ):
            panel = panel_mod.MediaPackPanel(window)
        panel._worker = _FakeWorker()
        panel._on_success('/tmp/media-pack')
        self.assertEqual(panel.install_btn.text(), '重启')
        self.assertTrue(panel._restart_pending)
        panel._on_install_clicked()
        self.assertEqual(window.restarts, 1)
        panel._worker = None
        with patch.object(
            panel_mod.media_pack, 'manifest_urls',
            return_value=['https://example.invalid/media.json'],
        ), patch.object(
            panel_mod.media_pack, 'active_root',
            return_value=Path('/tmp/media-pack'),
        ), patch.object(
            panel_mod.media_pack, 'active_version',
            return_value='6.11.1-scl.1',
        ):
            panel.refresh_status()
        self.assertEqual(panel.install_btn.text(), '重新下载')
        self.assertNotIn('重启启动器后生效', panel.status_label.text())
        window.close()
        panel.deleteLater()
        window.deleteLater()

    def test_media_pack_worker_reports_route_search_and_forces_download(self):
        from ui.widgets.media_pack_panel import MediaPackInstallWorker
        statuses = []
        progress = []
        succeeded = []
        worker = MediaPackInstallWorker()
        worker.status.connect(statuses.append)
        worker.progress.connect(lambda done, total: progress.append((done, total)))
        worker.succeeded.connect(succeeded.append)
        with patch.object(
            media_pack, 'fetch_manifest', return_value={'id': 'media-ffmpeg'}
        ), patch.object(media_pack, 'install_media_pack') as install:
            def fake_install(manifest, *, progress=None, force=False):
                self.assertTrue(force)
                progress(128, 256)
                return Path('/tmp/media-pack')

            install.side_effect = fake_install
            worker.run()
        self.assertEqual(
            statuses,
            ['正在寻找高速下载路线...', '正在下载解码组件...'],
        )
        self.assertEqual(progress, [(128, 256)])
        self.assertTrue(succeeded)
        self.assertTrue(install.call_args.kwargs.get('force'))

    def test_media_pack_runtime_environment_prepends_plugin_and_dll_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'plugins').mkdir()
            (root / 'bin').mkdir()
            with patch.dict(
                os.environ,
                {
                    'QT_PLUGIN_PATH': 'C:\\old-plugins',
                    'PATH': 'C:\\old-bin',
                },
                clear=False,
            ):
                plugin_dir, bin_dir = media_pack.apply_runtime_environment(root)
                self.assertEqual(
                    os.environ['QT_PLUGIN_PATH'].split(os.pathsep)[0],
                    plugin_dir,
                )
                self.assertIn('C:\\old-plugins', os.environ['QT_PLUGIN_PATH'])
                self.assertEqual(
                    os.environ['PATH'].split(os.pathsep)[0], bin_dir
                )
                self.assertIn('C:\\old-bin', os.environ['PATH'])

    def test_media_pack_qt_library_path_prepends_plugins(self):
        from PySide6.QtCore import QCoreApplication
        old_paths = list(QCoreApplication.libraryPaths())
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'plugins').mkdir()
                self.assertTrue(media_pack.apply_qt_library_path(root))
                first = QCoreApplication.libraryPaths()[0]
                self.assertEqual(
                    os.path.normcase(os.path.abspath(first)),
                    os.path.normcase(os.path.abspath(str(root / 'plugins'))),
                )
        finally:
            QCoreApplication.setLibraryPaths(old_paths)

    def test_media_pack_manifest_uses_latest_and_legacy_fallback(self):
        urls = media_pack.DEFAULT_MANIFEST_URLS
        self.assertTrue(
            any('/releases/latest/download/media-ffmpeg.json' in url for url in urls)
        )
        self.assertTrue(
            any('/releases/download/V1.11.4/media-ffmpeg.json' in url for url in urls)
        )
        normalized = media_pack._normalize_manifest({
            'files': [],
            'archive': {
                'name': 'media-ffmpeg.zip',
                'size': 1,
                'sha256': '0' * 64,
                'urls': [],
                'asset_url': (
                    'https://github.com/Jimhow-Gu/Spark-Craft-Launcher/'
                    'releases/download/V1.11.4/media-ffmpeg-6.11.1-x64.zip'
                ),
            },
        })
        self.assertIn(
            'https://github.com/Jimhow-Gu/Spark-Craft-Launcher/'
            'releases/latest/download/media-ffmpeg-6.11.1-x64.zip',
            normalized['archive']['urls'],
        )

    def test_media_backend_details_reports_loaded_plugin(self):
        from ui.widgets import background_widget as bgw
        with patch.object(
            bgw, 'loaded_multimedia_plugins',
            return_value=['ffmpegmediaplugin.dll'],
        ), patch.object(
            bgw.os, 'environ',
            {'QT_MEDIA_BACKEND': 'ffmpeg'},
        ), patch(
            'core.media_pack.active_root', return_value=None
        ):
            details = bgw.BackgroundWidget._media_backend_details()
        self.assertIn('QT_MEDIA_BACKEND=ffmpeg', details)
        self.assertIn('multimedia=[\'ffmpegmediaplugin.dll\']', details)

    def test_rounded_progress_bar_has_pill_corners(self):
        from PySide6.QtGui import QColor
        from ui.widgets.media_pack_panel import RoundedProgressBar
        bar = RoundedProgressBar()
        bar.setFixedSize(200, 16)
        bar.setRange(0, 100)
        bar.setValue(50)
        bar.setTextVisible(False)
        bar.set_colors(
            QColor('#333333'), QColor('#88dddd'), QColor('#ffffff')
        )
        bar.show()
        self.app.processEvents()
        image = bar.grab().toImage()
        self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
        self.assertEqual(image.pixelColor(199, 0).alpha(), 0)
        self.assertEqual(image.pixelColor(12, 8).name(), '#88dddd')
        self.assertEqual(image.pixelColor(160, 8).name(), '#333333')
        bar.close()
        bar.deleteLater()

    def test_media_pack_change_invalidates_failed_video_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'background').mkdir()
            video = root / 'background' / 'Si.mp4'
            video.write_bytes(b'video')
            with patch.object(background, 'scl_dir', return_value=root):
                with patch(
                    'core.media_pack.active_manifest', return_value={}
                ):
                    background.mark_background_video_failed(video, '黑帧')
                self.assertTrue(background.is_background_video_failed(video))
                with patch(
                    'core.media_pack.active_manifest',
                    return_value={'version': '6.11.1-scl.1', 'root': '6.11.1-scl.1'},
                ):
                    self.assertFalse(
                        background.is_background_video_failed(video)
                    )
                    background.clear_background_video_failures()
                    self.assertEqual(background._read_failed_videos(), {})


if __name__ == '__main__':
    unittest.main()
