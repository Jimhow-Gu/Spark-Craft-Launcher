'''透明背景的烟花加载动画。'''

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QMovie, QPainter
from PySide6.QtWidgets import QWidget

try:
    from core.resources import asset_path as _asset_path
    _LOADING_GIF = _asset_path('Loading_small.gif')
except Exception:
    _LOADING_GIF = Path()


class FireworksLoader(QWidget):
    '''按物理像素缩放的烟花加载动画，避免发糊。'''

    def __init__(self, size=56, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._movie = None
        self._window = None
        if _LOADING_GIF.is_file():
            self._movie = QMovie(str(_LOADING_GIF), parent=self)
            self._movie.setCacheMode(QMovie.CacheAll)
            self._movie.frameChanged.connect(self.update)
            self._movie.start()
            self._movie.jumpToFrame(6)

    def _watch_window(self):
        try:
            window = self.window()
        except (RuntimeError, AttributeError):
            return
        if window is self._window:
            return
        old = self._window
        if old is not None:
            try:
                old.removeEventFilter(self)
            except (RuntimeError, AttributeError):
                pass
        self._window = window
        if window is not None:
            window.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is getattr(self, '_window', None) and event.type() == QEvent.WindowStateChange:
            try:
                minimized = obj.isMinimized()
            except (RuntimeError, AttributeError):
                minimized = False
            if minimized:
                self.stop()
            elif self.isVisible() and self._movie is not None:
                self._movie.start()
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._watch_window()
        if self._movie is not None and self._movie.state() != QMovie.Running:
            self._movie.start()
            self._movie.jumpToFrame(6)

    def hideEvent(self, event):
        self.stop()
        super().hideEvent(event)

    def stop(self):
        if self._movie is not None:
            self._movie.stop()

    def paintEvent(self, _event):
        if self._movie is None:
            return
        pixmap = self._movie.currentPixmap()
        if pixmap.isNull():
            return
        try:
            dpr = max(1.0, float(self.devicePixelRatioF()))
        except Exception:
            dpr = 1.0
        target = QSize(
            max(1, int(round(self.width() * dpr))),
            max(1, int(round(self.height() * dpr))),
        )
        scaled = pixmap.scaled(target, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        scaled.setDevicePixelRatio(dpr)
        painter = QPainter(self)
        x = (self.width() - scaled.width() / dpr) / 2
        y = (self.height() - scaled.height() / dpr) / 2
        painter.drawPixmap(int(round(x)), int(round(y)), scaled)
        painter.end()
