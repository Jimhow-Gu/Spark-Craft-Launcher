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
            self.assertFalse(panel.install_btn.isEnabled())
            panel._on_failed('offline')
            self.assertEqual(panel.install_btn.text(), '下载解码组件')
            self.assertTrue(panel.install_btn.isEnabled())
        panel.deleteLater()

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
