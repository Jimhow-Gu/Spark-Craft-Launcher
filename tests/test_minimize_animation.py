"""Minimize animation geometry and fallback tests."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QRect
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ui.widgets.minimize_animation import (
    MinimizeAnimator,
    MinimizeOverlay,
    minimize_animation_rects,
)


class MinimizeAnimationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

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
