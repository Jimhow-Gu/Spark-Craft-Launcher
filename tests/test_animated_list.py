"""Shared animated list component tests."""

from __future__ import annotations

import os
import unittest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QWidget

from ui.widgets.animated_list import (
    AnimatedListContainer, AnimatedListView, AnimatedPopupCombo,
)


class AnimatedListTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_list_has_framed_rounded_style(self):
        widget = AnimatedListView()
        style = widget.styleSheet()
        self.assertIn('border-radius: 12px', style)
        self.assertIn('QListWidget::item:selected', style)
        widget.deleteLater()

    def test_container_expand_collapse_without_animation(self):
        content = QWidget()
        content.setMinimumHeight(100)
        container = AnimatedListContainer(content)
        container.show()
        container.set_expanded(False, animate=False)
        self.assertFalse(container.is_expanded())
        self.assertFalse(content.isVisible())
        container.set_expanded(True, animate=False)
        self.assertTrue(container.is_expanded())
        self.assertTrue(content.isVisible())
        container.close()
        container.deleteLater()

    def test_popup_combo_subclasses_rounded_combo(self):
        combo = AnimatedPopupCombo()
        combo.addItems(['A', 'B'])
        self.assertEqual(combo.count(), 2)
        combo.deleteLater()

    def test_fit_to_contents_removes_scroll_clipping(self):
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QListWidgetItem
        listing = AnimatedListView()
        listing.resize(400, 400)
        for index in range(3):
            item = QListWidgetItem()
            item.setSizeHint(QSize(100, 42))
            listing.addItem(item)
        listing.show()
        self.app.processEvents()
        listing.doItemsLayout()
        self.app.processEvents()
        expected = listing.content_height()
        listing.fit_to_contents()
        self.app.processEvents()
        listing.doItemsLayout()
        self.app.processEvents()
        self.assertEqual(listing.height(), expected)
        self.assertEqual(listing.verticalScrollBar().maximum(), 0)
        listing.close()
        listing.deleteLater()


if __name__ == '__main__':
    unittest.main()
