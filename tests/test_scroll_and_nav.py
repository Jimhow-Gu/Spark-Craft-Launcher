"""Smooth scrolling, startup navigation guard and activation helpers."""

from __future__ import annotations

import os
import sys
import time
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from ui.widgets.smooth_scroll import SmoothScroller


class _Wheel:
    def __init__(self, dy=-120):
        self._dy = int(dy)

    def type(self):
        return QEvent.Wheel

    def pixelDelta(self):
        return QPoint(0, 0)

    def angleDelta(self):
        return QPoint(0, self._dy)

    def modifiers(self):
        return Qt.NoModifier


class SmoothScrollerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_wheel_scroll_is_animated_and_cleans_previous_animation(self):
        area = QScrollArea()
        content = QWidget()
        content.setMinimumHeight(1600)
        area.setWidget(content)
        area.resize(320, 200)
        area.show()
        self.app.processEvents()
        scroller = SmoothScroller()
        try:
            self.assertTrue(
                scroller.eventFilter(area.viewport(), _Wheel(-120))
            )
            self.assertEqual(len(scroller._states), 1)
            state = next(iter(scroller._states.values()))
            self.assertGreater(state['target'], 0)
            self.assertIsNotNone(state['anim'])
            # 连续滚轮事件累积目标位置，只保留一个正在运行的动画对象。
            self.assertTrue(
                scroller.eventFilter(area.viewport(), _Wheel(-120))
            )
            self.assertEqual(len(scroller._states), 1)
            state = next(iter(scroller._states.values()))
            expected = state['target']
            self.assertGreater(expected, 0)
            deadline = time.monotonic() + 0.7
            while time.monotonic() < deadline and scroller._states:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertEqual(area.verticalScrollBar().value(), expected)
            self.assertEqual(scroller._states, {})
        finally:
            area.close()
            area.deleteLater()
            scroller.deleteLater()

    def test_scroll_works_over_child_widget(self):
        area = QScrollArea()
        content = QWidget()
        content.setMinimumHeight(1200)
        child = QWidget(content)
        child.setGeometry(0, 0, 100, 100)
        area.setWidget(content)
        area.resize(320, 200)
        area.show()
        self.app.processEvents()
        scroller = SmoothScroller()
        try:
            self.assertTrue(scroller.eventFilter(child, _Wheel(-120)))
        finally:
            area.close()
            area.deleteLater()
            scroller.deleteLater()


class StartupNavigationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_delayed_default_page_does_not_override_user_navigation(self):
        from ui.main_window import MainWindow
        calls = []
        fake = SimpleNamespace(
            _closing=False,
            _page_open_token=1,
            _last_page_data=(2, None),
            _select_nav=lambda *a, **k: calls.append(('select', a, k)),
            _open_page=lambda *a, **k: calls.append(('open', a, k)),
        )
        MainWindow._apply_default_nav_page(fake)
        self.assertEqual(calls, [])

        fake._page_open_token = 0
        fake._last_page_data = None
        fake_config = types.SimpleNamespace(
            get=lambda key, default=None: 'home' if key == 'default_nav_page' else default
        )
        with patch('core.config.ConfigManager', return_value=fake_config):
            MainWindow._apply_default_nav_page(fake)
        self.assertEqual(
            calls,
            [('select', (6,), {}), ('open', (6,), {})],
        )


class ActivationHelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_bring_window_to_front_restores_and_activates(self):
        from core import single_instance as si
        events = []

        class _Window:
            def __init__(self, minimized=False, visible=False):
                self.minimized = minimized
                self.visible = visible

            def isMinimized(self):
                return self.minimized

            def isVisible(self):
                return self.visible

            def show(self):
                events.append('show')
                self.visible = True

            def windowState(self):
                return Qt.WindowMinimized if self.minimized else Qt.WindowNoState

            def setWindowState(self, state):
                events.append(('state', state.value if hasattr(state, 'value') else int(state)))
                self.minimized = False

            def raise_(self):
                events.append('raise')

            def activateWindow(self):
                events.append('activate')

            def winId(self):
                return 0

        window = _Window(minimized=True, visible=True)
        si.bring_window_to_front(window)
        self.assertIn(('state', Qt.WindowNoState.value), events)
        self.assertIn('raise', events)
        self.assertIn('activate', events)
        self.assertFalse(window.minimized)

    def test_activation_sound_uses_windows_notification_beep(self):
        from core import single_instance as si
        if sys.platform != 'win32':
            self.skipTest('Windows only')
        with patch('ctypes.windll.user32.MessageBeep') as beep:
            si.play_activation_sound()
        beep.assert_called_once_with(0x00000040)


if __name__ == '__main__':
    unittest.main()
