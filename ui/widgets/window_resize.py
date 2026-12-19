'''无边框窗口的自由缩放边缘。

QMainWindow 使用 FramelessWindowHint 后没有系统缩放边框，这里在窗口外圈
放一层只覆盖 7px 边缘的透明热区，拖动任意边或角都能独立调整宽高。
'''

from __future__ import annotations

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QRegion
from PySide6.QtWidgets import QWidget


class WindowResizeOverlay(QWidget):
    EDGE = 7
    MIN_WIDTH = 788
    MIN_HEIGHT = 445

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._resizing = False
        self._edges = ()
        self._start_geometry = QRect()
        self._start_mouse = None
        self._interaction_started = False
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet('background: transparent;')
        self.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self.raise_()
        self._update_mask()

    def _update_mask(self):
        rect = self.rect()
        if rect.width() < self.EDGE * 3 or rect.height() < self.EDGE * 3:
            self.clearMask()
            return True
        outer = QRegion(rect)
        inner = QRegion(rect.adjusted(self.EDGE, self.EDGE, -self.EDGE, -self.EDGE))
        self.setMask(outer.subtracted(inner))
        # 某些平台不支持子控件遮罩；此时宁可放弃边缘缩放，也不能挡住整页。
        mask = self.mask()
        if mask.isEmpty() or mask.contains(rect.center()):
            self.hide()
            return False
        return True

    def _edges_at(self, pos):
        left = pos.x() <= self.EDGE
        right = pos.x() >= self.width() - self.EDGE
        top = pos.y() <= self.EDGE
        bottom = pos.y() >= self.height() - self.EDGE
        return (left, right, top, bottom)

    @staticmethod
    def _cursor_for(edges):
        left, right, top, bottom = edges
        horizontal = left or right
        vertical = top or bottom
        if horizontal and vertical:
            if (left and top) or (right and bottom):
                return Qt.SizeFDiagCursor
            return Qt.SizeBDiagCursor
        if horizontal:
            return Qt.SizeHorCursor
        if vertical:
            return Qt.SizeVerCursor
        return Qt.ArrowCursor

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        edges = self._edges_at(event.position().toPoint())
        if not any(edges):
            super().mousePressEvent(event)
            return
        self._resizing = True
        self._edges = edges
        self._start_geometry = QRect(self._window.geometry())
        self._start_mouse = event.globalPosition().toPoint()
        if not self._interaction_started:
            start = getattr(self._window, 'begin_window_interaction', None)
            if callable(start):
                try:
                    start()
                    self._interaction_started = True
                except Exception:
                    pass
        self.setCursor(self._cursor_for(edges))
        event.accept()

    def _finish_resize_interaction(self):
        if self._interaction_started:
            self._interaction_started = False
            finish = getattr(self._window, 'end_window_interaction', None)
            if callable(finish):
                try:
                    finish()
                except Exception:
                    pass

    def mouseMoveEvent(self, event):
        if self._resizing and not (event.buttons() & Qt.LeftButton):
            self._resizing = False
            self._edges = ()
            self._start_mouse = None
            self._finish_resize_interaction()
        if self._resizing and event.buttons() & Qt.LeftButton:
            self._apply_resize(event.globalPosition().toPoint())
            event.accept()
            return
        cursor = self._cursor_for(self._edges_at(event.position().toPoint()))
        self.setCursor(cursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self._resizing and event.button() == Qt.LeftButton:
            self._resizing = False
            self._edges = ()
            self._start_geometry = QRect()
            self._start_mouse = None
            self._finish_resize_interaction()
            self.setCursor(self._cursor_for(self._edges_at(event.position().toPoint())))
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _screen_limits(self):
        screen = self._window.screen()
        if screen is None:
            return None
        try:
            available = screen.availableGeometry()
        except Exception:
            return None
        if available.width() < self.MIN_WIDTH or available.height() < self.MIN_HEIGHT:
            return None
        return available

    def _apply_resize(self, global_pos):
        if self._start_mouse is None:
            return
        geometry = self._start_geometry
        if geometry.width() <= 0 or geometry.height() <= 0:
            return
        dx = global_pos.x() - self._start_mouse.x()
        dy = global_pos.y() - self._start_mouse.y()
        left, right, top, bottom = self._edges

        width = geometry.width()
        height = geometry.height()
        if right:
            width += dx
        elif left:
            width -= dx
        if bottom:
            height += dy
        elif top:
            height -= dy

        width = max(self.MIN_WIDTH, width)
        height = max(self.MIN_HEIGHT, height)
        available = self._screen_limits()
        if available is not None:
            width = min(width, max(self.MIN_WIDTH, available.width()))
            height = min(height, max(self.MIN_HEIGHT, available.height()))

        x = geometry.x()
        y = geometry.y()
        if left:
            x = geometry.x() + geometry.width() - width
        if top:
            y = geometry.y() + geometry.height() - height
        if available is not None:
            x = max(available.left(), min(x, available.right() - width + 1))
            y = max(available.top(), min(y, available.bottom() - height + 1))
        self._window.setGeometry(x, y, width, height)

    def update_geometry(self):
        self.setGeometry(self._window.rect())
        self.raise_()
        if not self._update_mask():
            return
        if not self.isVisible():
            self.show()
