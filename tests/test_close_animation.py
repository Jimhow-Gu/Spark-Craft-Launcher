"""Close-window animation and closeEvent flow tests."""

from __future__ import annotations

import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QRect, QRectF
from PySide6.QtGui import QCloseEvent, QColor, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

import ui.widgets.close_animation as close_mod
from ui.widgets.close_animation import (
    CloseWindowAnimator,
    END_SCALE,
    close_animation_frame,
)


class CloseAnimationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _pump_until(self, condition, timeout=0.3):
        end = time.time() + timeout
        while time.time() < end:
            self.app.processEvents()
            if condition():
                return True
            time.sleep(0.005)
        return bool(condition())

    def test_close_animation_frame_scales_toward_center_and_fades(self):
        start = QRect(100, 80, 800, 500)
        full_rect, full_opacity = close_animation_frame(start, 0.0)
        mid_rect, mid_opacity = close_animation_frame(start, 0.5)
        end_rect, end_opacity = close_animation_frame(start, 1.0)
        self.assertAlmostEqual(full_opacity, 1.0)
        self.assertAlmostEqual(mid_opacity, 0.5)
        self.assertAlmostEqual(end_opacity, 0.0)
        self.assertAlmostEqual(mid_rect.center().x(), QRectF(start).center().x(), places=4)
        self.assertAlmostEqual(mid_rect.center().y(), QRectF(start).center().y(), places=4)
        self.assertLess(mid_rect.width(), start.width())
        self.assertLess(mid_rect.height(), start.height())
        self.assertAlmostEqual(end_rect.width(), start.width() * END_SCALE, places=3)
        self.assertAlmostEqual(end_rect.height(), start.height() * END_SCALE, places=3)

    def test_overlay_painted_before_window_hidden_and_finalize(self):
        events = []

        class _FakeOverlay:
            def __init__(self, pixmap, start_rect):
                self._opacity = 1.0
                self._painted = True

            def set_frame(self, rect, opacity):
                self._opacity = opacity

            def show(self):
                events.append('show')

            def raise_(self):
                events.append('raise')

            def repaint(self):
                events.append('repaint')

            def update(self):
                pass

            def hide(self):
                events.append('hide')

            def close(self):
                pass

            def deleteLater(self):
                pass

        class _Window(QWidget):
            def hide(self):
                events.append('window-hide')
                super().hide()

        window = _Window()
        window.resize(260, 170)
        window.show()
        self.app.processEvents()
        animator = CloseWindowAnimator(window)
        with patch.object(
            CloseWindowAnimator, '_disabled', staticmethod(lambda: False)
        ), patch.object(close_mod, 'MinimizeOverlay', _FakeOverlay):
            started = animator.start(lambda: events.append('finalize'))
            self.assertTrue(started)
            self.assertTrue(animator.is_active())
            self.assertTrue(self._pump_until(lambda: 'window-hide' in events))
            self.assertLess(events.index('repaint'), events.index('window-hide'))
            self.assertFalse(window.isVisible())
            self.assertNotIn('finalize', events)

            # 动画结束：先撤掉覆盖层，再执行退出清理回调。
            animator._finish()
            self.assertFalse(animator.is_active())
            self.assertLess(events.index('hide'), events.index('finalize'))
            self.assertEqual(events.count('finalize'), 1)
        window.deleteLater()

    def test_cancel_restores_window_and_close_disabled_offscreen(self):
        window = QWidget()
        window.resize(220, 140)
        window.show()
        self.app.processEvents()
        animator = CloseWindowAnimator(window)
        called = []
        self.assertFalse(animator.start(lambda: called.append(True)))
        self.assertEqual(called, [])

        class _FakeOverlay:
            def __init__(self, pixmap, start_rect):
                self._painted = True

            def set_frame(self, rect, opacity):
                pass

            def show(self):
                pass

            def raise_(self):
                pass

            def repaint(self):
                pass

            def update(self):
                pass

            def hide(self):
                pass

            def close(self):
                pass

            def deleteLater(self):
                pass

        with patch.object(
            CloseWindowAnimator, '_disabled', staticmethod(lambda: False)
        ), patch.object(close_mod, 'MinimizeOverlay', _FakeOverlay):
            self.assertTrue(animator.start(lambda: called.append(True)))
            self.assertTrue(self._pump_until(lambda: not window.isVisible()))
            self.assertFalse(window.isVisible())
            animator.cancel()
            self.assertTrue(window.isVisible())
            self.assertAlmostEqual(window.windowOpacity(), 1.0)
            self.assertEqual(called, [])
        window.close()
        window.deleteLater()

    def test_close_waits_for_overlay_first_paint(self):
        events = []
        overlays = []

        class _FakeOverlay:
            def __init__(self, pixmap, start_rect):
                self._painted = False
                overlays.append(self)

            def set_frame(self, rect, opacity):
                pass

            def show(self):
                pass

            def raise_(self):
                pass

            def repaint(self):
                pass

            def update(self):
                pass

            def hide(self):
                pass

            def close(self):
                pass

            def deleteLater(self):
                pass

        class _Window(QWidget):
            def hide(self):
                events.append('window-hide')
                super().hide()

        window = _Window()
        window.resize(260, 170)
        window.show()
        self.app.processEvents()
        animator = CloseWindowAnimator(window)
        with patch.object(
            CloseWindowAnimator, '_disabled', staticmethod(lambda: False)
        ), patch.object(close_mod, 'MinimizeOverlay', _FakeOverlay):
            started = animator.start(lambda: events.append('finalize'))
            self.assertTrue(started)
            # 首帧绘制前不能隐藏真实窗口，否则点击瞬间会闪一下桌面。
            self._pump_until(lambda: False, timeout=0.03)
            self.assertTrue(window.isVisible())
            self.assertNotIn('window-hide', events)
            overlays[0]._painted = True
            self.assertTrue(self._pump_until(lambda: 'window-hide' in events))
            self.assertFalse(window.isVisible())
            animator.cancel()
            self.assertTrue(window.isVisible())
            self.assertNotIn('finalize', events)
        window.close()
        window.deleteLater()


class CloseEventFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    class _FakeWindow(QWidget):
        def __init__(self):
            super().__init__()
            self._closing = False
            self._restore_animation_pending = False
            self._close_animator = None
            self.game_settings_page = SimpleNamespace(
                has_active_repair=lambda: False
            )
            self.events = []

        def _cancel_minimize_animation(self, keep_hidden=False):
            self.events.append(('cancel-minimize', keep_hidden))

        def _finalize_close(self):
            self.events.append('finalize')

    def test_close_event_runs_animation_then_finalize(self):
        from ui.main_window import MainWindow

        window = self._FakeWindow()
        window.resize(300, 200)
        event = QCloseEvent()
        captured = {}

        class _FakeAnimator:
            def __init__(self, target):
                self.target = target

            def start(self, callback):
                captured['callback'] = callback
                window.events.append('start-close-animation')
                return True

        with patch('core.config.ConfigManager') as config_cls, patch(
            'ui.pages.game_settings_page.has_active_repairs', return_value=False
        ), patch(
            'ui.widgets.close_animation.CloseWindowAnimator', _FakeAnimator
        ):
            config_cls.return_value.get.return_value = 0
            MainWindow.closeEvent(window, event)
        self.assertTrue(window._closing)
        self.assertFalse(event.isAccepted())
        self.assertIn('start-close-animation', window.events)
        self.assertNotIn('finalize', window.events)
        self.assertIs(captured['callback'].__self__, window)
        self.assertEqual(
            captured['callback'].__func__,
            type(window)._finalize_close,
        )
        captured['callback']()
        self.assertIn('finalize', window.events)
        window.deleteLater()

    def test_close_event_falls_back_when_animation_unavailable(self):
        from ui.main_window import MainWindow

        window = self._FakeWindow()
        window.resize(300, 200)
        event = QCloseEvent()

        class _FakeAnimator:
            def __init__(self, target):
                pass

            def start(self, callback):
                return False

        with patch('core.config.ConfigManager') as config_cls, patch(
            'ui.pages.game_settings_page.has_active_repairs', return_value=False
        ), patch(
            'ui.widgets.close_animation.CloseWindowAnimator', _FakeAnimator
        ):
            config_cls.return_value.get.return_value = 0
            MainWindow.closeEvent(window, event)
        self.assertTrue(window._closing)
        self.assertEqual(window.events[-1], 'finalize')
        window.deleteLater()

    def test_second_close_is_ignored_while_closing(self):
        from ui.main_window import MainWindow

        window = self._FakeWindow()
        window._closing = True
        window.resize(300, 200)
        event = QCloseEvent()
        MainWindow.closeEvent(window, event)
        self.assertFalse(event.isAccepted())
        self.assertEqual(window.events, [])
        window.deleteLater()


if __name__ == '__main__':
    unittest.main()
