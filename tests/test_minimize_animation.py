"""Minimize animation geometry and fallback tests."""

from __future__ import annotations

import os
import time
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

import ui.widgets.minimize_animation as animation_mod
from ui.widgets.minimize_animation import (
    MinimizeAnimator,
    MinimizeOverlay,
    minimize_animation_rects,
)


class MinimizeAnimationTests(unittest.TestCase):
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

    def test_targets_taskbar_edge_for_each_dock_side(self):
        start = QRect(100, 100, 1000, 600)
        screen = QRect(0, 0, 1920, 1080)
        cases = (
            ('bottom', QRect(0, 0, 1920, 1040), 1060.0, 600.0),
            ('top', QRect(0, 40, 1920, 1040), 20.0, 600.0),
            ('left', QRect(60, 0, 1860, 1080), 400.0, 30.0, True),
            ('right', QRect(0, 0, 1860, 1080), 400.0, 1890.0, True),
        )
        for item in cases:
            name, avail, expected_y, expected_x = item[:4]
            horizontal = len(item) > 4
            _start, end, target = minimize_animation_rects(
                start, screen, avail
            )
            self.assertLess(end.width(), start.width(), name)
            self.assertLess(end.height(), start.height(), name)
            if horizontal:
                self.assertAlmostEqual(target.x(), expected_x, places=1)
                self.assertAlmostEqual(target.y(), expected_y, places=1)
            else:
                self.assertAlmostEqual(target.x(), expected_x, places=1)
                self.assertAlmostEqual(target.y(), expected_y, places=1)

    def test_overlay_updates_geometry_and_opacity(self):
        pixmap = QPixmap(120, 80)
        pixmap.fill(QColor('#88dddd'))
        overlay = MinimizeOverlay(pixmap, QRect(50, 60, 120, 80))
        overlay.set_frame(QRect(80, 120, 60, 40), 0.5)
        self.assertEqual(
            (overlay.x(), overlay.y(), overlay.width(), overlay.height()),
            (80, 120, 60, 40),
        )
        self.assertAlmostEqual(overlay._opacity, 0.5)
        overlay.close()
        overlay.deleteLater()

    def test_overlay_is_painted_before_window_transition(self):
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
            def setWindowOpacity(self, opacity):
                events.append(('opacity', round(float(opacity), 1)))
                super().setWindowOpacity(opacity)

        window = _Window()
        window.resize(240, 160)
        window.show()
        self.app.processEvents()
        animator = MinimizeAnimator(window)
        with patch.object(
            MinimizeAnimator, '_disabled', staticmethod(lambda: False)
        ), patch.object(animation_mod, 'MinimizeOverlay', _FakeOverlay):
            started = animator.start(lambda: events.append('minimize'))
            self.assertTrue(started)
            self.assertTrue(self._pump_until(lambda: 'minimize' in events))
            self.assertLess(events.index('repaint'), events.index('minimize'))
            animator.cancel()

            events.clear()
            started = animator.start_restore()
            self.assertTrue(started)
            self.assertLess(events.index('repaint'), events.index(('opacity', 0.0)))
            animator.cancel()
            self.assertIn(('opacity', 1.0), events)
            self.assertFalse(animator.is_active())
        window.close()
        window.deleteLater()

    def test_minimize_stays_transparent_for_taskbar_restore(self):
        events = []

        class _FakeOverlay:
            def __init__(self, pixmap, start_rect):
                self._opacity = 1.0
                self._painted = True

            def set_frame(self, rect, opacity):
                self._opacity = opacity

            def show(self):
                pass

            def raise_(self):
                pass

            def repaint(self):
                events.append('repaint')

            def update(self):
                pass

            def hide(self):
                pass

            def close(self):
                pass

            def deleteLater(self):
                pass

        class _Window(QWidget):
            def __init__(self):
                super().__init__()
                self.minimized = False

            def isMinimized(self):
                return self.minimized

            def setWindowOpacity(self, opacity):
                events.append(('opacity', round(float(opacity), 1)))
                super().setWindowOpacity(opacity)

        window = _Window()
        window.resize(240, 160)
        window.show()
        self.app.processEvents()
        animator = MinimizeAnimator(window)

        def do_minimize():
            events.append('minimize')
            window.minimized = True

        with patch.object(
            MinimizeAnimator, '_disabled', staticmethod(lambda: False)
        ), patch.object(animation_mod, 'MinimizeOverlay', _FakeOverlay):
            started = animator.start(do_minimize)
            self.assertTrue(started)
            self.assertTrue(self._pump_until(lambda: 'minimize' in events))
            # 先画覆盖层，再把真实窗口隐藏为透明，最后才真正最小化。
            self.assertLess(events.index('repaint'), events.index(('opacity', 0.0)))
            self.assertLess(events.index(('opacity', 0.0)), events.index('minimize'))
            animator.cancel()
            # 最小化期间保持透明，任务栏恢复时不会先闪出不透明窗口。
            self.assertFalse(animator.is_active())
            self.assertNotIn(('opacity', 1.0), events)

            events.clear()
            window.minimized = False
            started = animator.start_restore()
            self.assertTrue(started)
            self.assertLess(events.index('repaint'), events.index(('opacity', 0.0)))
            animator._finish()
            self.assertIn(('opacity', 1.0), events)
            self.assertFalse(animator.is_active())
        window.close()
        window.deleteLater()

    def test_minimize_waits_for_overlay_first_paint(self):
        events = []
        overlays = []

        class _FakeOverlay:
            def __init__(self, pixmap, start_rect):
                self._opacity = 1.0
                self._painted = False
                overlays.append(self)

            def set_frame(self, rect, opacity):
                self._opacity = opacity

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
            def setWindowOpacity(self, opacity):
                events.append(('opacity', round(float(opacity), 1)))
                super().setWindowOpacity(opacity)

        window = _Window()
        window.resize(240, 160)
        window.show()
        self.app.processEvents()
        animator = MinimizeAnimator(window)
        with patch.object(
            MinimizeAnimator, '_disabled', staticmethod(lambda: False)
        ), patch.object(animation_mod, 'MinimizeOverlay', _FakeOverlay):
            started = animator.start(lambda: events.append('minimize'))
            self.assertTrue(started)
            # 覆盖层还没真正绘制时，不能提前隐藏/最小化主窗口。
            self._pump_until(lambda: False, timeout=0.03)
            self.assertNotIn('minimize', events)
            self.assertNotIn(('opacity', 0.0), events)
            overlays[0]._painted = True
            self.assertTrue(self._pump_until(lambda: 'minimize' in events))
            self.assertIn(('opacity', 0.0), events)
            animator.cancel()
        window.close()
        window.deleteLater()

    def test_animator_degrades_on_offscreen_platform(self):
        window = QWidget()
        window.resize(200, 120)
        window.show()
        self.app.processEvents()
        called = []
        animator = MinimizeAnimator(window)
        started = animator.start(lambda: called.append(True))
        self.assertFalse(started)
        self.assertFalse(animator.start_restore())
        self.assertEqual(called, [])
        window.close()
        window.deleteLater()


if __name__ == '__main__':
    unittest.main()
