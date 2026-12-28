"""Graceful fallbacks when QtMultimedia or Qt TLS is unavailable."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

from core import music
from ui.pages.news_page import NewsPage
from ui.pages.settings_page import SettingsPage


class _FakeConfig:
    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value, auto_save=True):
        self.values[key] = value


class MissingQtMultimediaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_music_player_degrades_without_qtmultimedia(self):
        old_instance = music.BackgroundMusicPlayer._instance
        try:
            music.BackgroundMusicPlayer._instance = None
            with patch.dict(sys.modules, {'PySide6.QtMultimedia': None}), \
                 patch.object(
                     music, 'ConfigManager', side_effect=lambda: _FakeConfig()
                 ), \
                 patch.object(
                     music, 'list_music_files',
                     return_value=[Path('song.mp3')],
                 ):
                player = music.BackgroundMusicPlayer.instance()
                self.assertFalse(player.is_available())
                self.assertIn('QtMultimedia', player.unavailable_reason())
                self.assertFalse(player.has_tracks())
                self.assertFalse(player.is_playing())
                self.assertEqual(player.current_name(), '')
                self.assertEqual(player.volume(), 60)
                player.set_volume(35)
                self.assertEqual(player.volume(), 35)
                self.assertFalse(player.is_muted())
                player.set_muted(True)
                self.assertTrue(player.is_muted())
                # 所有播放控制都必须是安全空操作，不能抛出未捕获异常。
                player.reload(play=True)
                player.play()
                player.pause()
                player.toggle_play()
                player.set_video_music_enabled(True)
                player.set_video_music_enabled(False)
                player.clear_playback()
                player.next_track()
                player.shutdown()
        finally:
            music.BackgroundMusicPlayer._instance = old_instance

    def test_music_player_with_real_config_defaults(self):
        old_instance = music.BackgroundMusicPlayer._instance
        try:
            music.BackgroundMusicPlayer._instance = None
            with patch.dict(sys.modules, {'PySide6.QtMultimedia': None}), \
                 patch.object(music, 'list_music_files', return_value=[]):
                player = music.BackgroundMusicPlayer()
                self.assertEqual(player.volume(), 60)
                self.assertFalse(player.is_playing())
        finally:
            music.BackgroundMusicPlayer._instance = old_instance

    def test_settings_personal_tab_does_not_crash_on_music_error(self):
        class _Stub:
            _personal_tab_loaded = False
            calls = []

            def _load_background_ui(self):
                self.calls.append('background')

            def _load_music_ui(self):
                raise ModuleNotFoundError(
                    "No module named 'PySide6.QtMultimedia'"
                )

            def _update_music_count(self):
                self.calls.append('count')

        stub = _Stub()
        SettingsPage._load_personal_tab_data(stub)
        self.assertEqual(stub.calls, ['background', 'count'])

    def test_news_page_detects_qt_tls_failure_for_http_fallback(self):
        self.assertTrue(
            NewsPage._should_use_http_fallback('TLS initialization failed')
        )
        self.assertTrue(
            NewsPage._should_use_http_fallback('SSL handshake failed')
        )
        self.assertFalse(
            NewsPage._should_use_http_fallback('Operation timed out')
        )

    def test_news_reply_tls_error_starts_http_fallback(self):
        class _Reply:
            def error(self):
                return 1

            def errorString(self):
                return 'TLS initialization failed'

            def deleteLater(self):
                pass

        page = NewsPage()
        try:
            fallback_calls = []
            error_calls = []
            page._start_news_http_fallback = (
                lambda: fallback_calls.append(True)
            )
            page._on_news_error = lambda message: error_calls.append(message)
            reply = _Reply()
            page._reply = reply
            page._on_news_reply(reply)
            self.assertEqual(fallback_calls, [True])
            self.assertEqual(error_calls, [])
        finally:
            page.shutdown()
            page.deleteLater()


if __name__ == '__main__':
    unittest.main()
