"""Display refresh-rate limits, multi-monitor max and video playback continuity."""

from __future__ import annotations

import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QColor, QImage
from PySide6.QtWidgets import QApplication, QWidget

import ui.refresh_rate as refresh_rate
from ui.refresh_rate import (
    DisplayRefreshMonitor, RefreshRateWatcher, display_monitor,
    frame_interval_ms, highest_refresh_rate, screen_refresh_rate,
    target_refresh_rate,
)


class _FakeScreen:
    def __init__(self, hz):
        self._hz = hz

    def refreshRate(self):
        return self._hz


class RefreshRateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _reset_global_monitor_rate(self):
        monitor = display_monitor()
        monitor._rate = refresh_rate.highest_refresh_rate()
        monitor._users = 0
        monitor._poll.stop()

    def test_highest_refresh_rate_uses_max_across_all_screens(self):
        self.assertEqual(
            highest_refresh_rate([
                _FakeScreen(60.0), _FakeScreen(144.0), _FakeScreen(0.0)
            ]),
            144.0,
        )
        self.assertEqual(
            highest_refresh_rate([_FakeScreen(59.94), _FakeScreen(240.0)]),
            240.0,
        )
        self.assertEqual(highest_refresh_rate([]), 60.0)

    def test_high_refresh_rates_are_not_capped_at_120(self):
        for hz, expected in (
            (60.0, 17),
            (120.0, 8),
            (144.0, 7),
            (165.0, 6),
            (240.0, 4),
            (360.0, 3),
        ):
            with patch(
                'ui.refresh_rate.highest_refresh_rate', return_value=hz
            ):
                self.assertEqual(screen_refresh_rate(None), hz)
                self.assertEqual(target_refresh_rate(None), hz)
                self.assertEqual(frame_interval_ms(None), expected)
        with patch(
            'ui.refresh_rate.highest_refresh_rate', return_value=240.0
        ):
            self.assertEqual(target_refresh_rate(None, max_fps=30), 30.0)
            self.assertEqual(frame_interval_ms(None, max_fps=30), 33)

    def test_monitor_emits_real_time_display_changes(self):
        with patch(
            'ui.refresh_rate.highest_refresh_rate',
            side_effect=[60.0, 60.0, 144.0, 144.0, 240.0],
        ):
            monitor = DisplayRefreshMonitor()
            events = []
            monitor.rate_changed.connect(events.append)
            monitor.refresh()
            monitor.refresh()
            monitor.refresh()
            monitor.refresh()
        self.assertEqual(events, [144.0, 240.0])
        self.assertEqual(monitor.refresh_rate(), 240.0)
        monitor._poll.stop()

    def test_watcher_and_effects_follow_display_rate_changes(self):
        self._reset_global_monitor_rate()
        widget = QWidget()
        watcher = RefreshRateWatcher(widget, parent=widget)
        intervals = []
        watcher.interval_changed.connect(intervals.append)
        watcher.start()
        monitor = display_monitor()
        try:
            monitor._rate = 144.0
            monitor.rate_changed.emit(144.0)
            self.assertEqual(intervals[-1], 7)
            monitor._rate = 60.0
            monitor.rate_changed.emit(60.0)
            self.assertEqual(intervals[-1], 17)
        finally:
            watcher.stop()
            widget.deleteLater()
            self._reset_global_monitor_rate()

        from ui.widgets.snow_effect import SnowOverlay
        overlay = SnowOverlay()
        overlay.resize(320, 200)
        overlay.show()
        overlay.set_active(True)
        self.app.processEvents()
        try:
            self.assertEqual(overlay._timer.interval(), 17)
            monitor._rate = 144.0
            monitor.rate_changed.emit(144.0)
            self.assertEqual(overlay._timer.interval(), 7)
        finally:
            overlay.set_active(False)
            overlay.close()
            overlay.deleteLater()
            self._reset_global_monitor_rate()

    def test_background_video_uses_display_limit_and_keeps_playing(self):
        from ui.widgets.background_widget import BackgroundWidget

        class _Frame:
            def __init__(self, image):
                self._image = image
                self.converted = 0

            def isValid(self):
                return True

            def toImage(self):
                self.converted += 1
                return self._image.copy()

        widget = BackgroundWidget()
        widget.resize(240, 135)
        widget._video_player = object()
        widget._throttled = False
        widget._freeze_updates = False
        # 模拟正在拖动窗口：不应暂停视频帧。
        widget._window_interaction_count = 1
        widget._on_display_refresh_changed(144.0)
        self.assertAlmostEqual(
            widget._video_frame_min_interval, 1.0 / 144.0, places=5
        )
        first_image = QImage(480, 270, QImage.Format_RGB32)
        first_image.fill(QColor('#336699'))
        first = _Frame(first_image)
        widget._last_video_frame_time = 0.0
        widget._on_video_frame(first)
        self.assertEqual(first.converted, 1)
        self.assertIsNotNone(widget._video_image)

        # 同一显示器刷新周期内的高频重复帧会被跳过。
        second = _Frame(first_image)
        widget._last_video_frame_time = time.monotonic()
        widget._on_video_frame(second)
        self.assertEqual(second.converted, 0)

        # 下一帧正常到达后继续更新，交互计数不影响播放。
        third = _Frame(first_image)
        widget._last_video_frame_time = time.monotonic() - 0.02
        widget._on_video_frame(third)
        self.assertEqual(third.converted, 1)

        # 显示器刷新率变化后限制实时更新。
        widget._on_display_refresh_changed(60.0)
        self.assertAlmostEqual(
            widget._video_frame_min_interval, 1.0 / 60.0, places=5
        )
        widget.deleteLater()

    def test_window_drag_does_not_pause_video_or_effects(self):
        from ui.main_window import MainWindow

        class _Central:
            def __init__(self):
                self.pauses = []
                self.updates = 0

            def set_interaction_paused(self, value):
                self.pauses.append(bool(value))

            def update(self):
                self.updates += 1

        class _Overlay:
            def __init__(self):
                self.pauses = []

            def set_interaction_paused(self, value):
                self.pauses.append(bool(value))

        fake = SimpleNamespace(
            _window_interaction_count=0,
            central=_Central(),
            snow_overlay=_Overlay(),
            fireworks_overlay=_Overlay(),
        )
        MainWindow.begin_window_interaction(fake)
        self.assertEqual(fake._window_interaction_count, 1)
        MainWindow.end_window_interaction(fake)
        self.assertEqual(fake._window_interaction_count, 0)
        self.assertEqual(fake.central.pauses, [])
        self.assertEqual(fake.snow_overlay.pauses, [])
        self.assertEqual(fake.fireworks_overlay.pauses, [])
        self.assertEqual(fake.central.updates, 1)

    def test_title_bar_drag_timer_tracks_display_refresh_rate(self):
        from ui.widgets.title_bar import WindowTitleBar

        class _Win(QWidget):
            def showMinimized(self):
                pass

            def close(self):
                pass

        window = _Win()
        bar = WindowTitleBar(window)
        bar._on_drag_frame_interval(6)
        self.assertEqual(bar._drag_release_timer.interval(), 6)
        bar._on_drag_frame_interval(3)
        self.assertEqual(bar._drag_release_timer.interval(), 3)
        bar.deleteLater()
        window.deleteLater()


if __name__ == '__main__':
    unittest.main()
