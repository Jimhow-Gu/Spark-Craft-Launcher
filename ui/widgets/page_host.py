"""页面异常壳：外部页面失败回退内置，内置仍失败显示 ErrorCard。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from core import hotload

try:
    from PySide6.QtWidgets import QApplication as _QApp
    from ui.widgets.tab_animation import install_tab_animations as _install_tabs
    if _QApp.instance() is not None:
        _install_tabs(_QApp.instance())
except Exception:
    pass


class ErrorCard(QWidget):
    retry_requested = Signal()

    def __init__(self, message='此页面加载失败，已回退内置版本', parent=None):
        super().__init__(parent)
        self.setProperty('_theme_ignore', True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(14)
        layout.addStretch(1)
        title = QLabel(str(message or '此页面加载失败，已回退内置版本'))
        title.setAlignment(Qt.AlignCenter)
        title.setWordWrap(True)
        title.setStyleSheet(
            'color:#f0b35a; font-size:15px; font-weight:900; background:transparent;'
        )
        layout.addWidget(title)
        self.retry_btn = QPushButton('重试')
        self.retry_btn.setCursor(Qt.PointingHandCursor)
        self.retry_btn.setFixedSize(120, 36)
        self.retry_btn.setStyleSheet(
            'QPushButton { background:#88DDDD; color:#122828; border:none;'
            ' border-radius:8px; font-weight:900; }'
            'QPushButton:hover { background:#78CACA; }'
        )
        hotload.wire(self.retry_btn, 'clicked', lambda *_a: self.retry_requested.emit())
        layout.addWidget(self.retry_btn, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        self.title_label = title


class PageHost(QWidget):
    """包装页面构建；页面抛异常时显示可重试 ErrorCard。"""

    def __init__(self, mod_spec, ctx=None, parent=None, builder=None):
        super().__init__(parent)
        try:
            from PySide6.QtWidgets import QApplication as _QApp
            if _QApp.instance() is not None:
                _install_tabs(_QApp.instance())
        except Exception:
            pass
        self.setStyleSheet('background:transparent;')
        self._spec = mod_spec
        self._ctx = ctx if isinstance(ctx, dict) else {}
        self._builder = builder or hotload.build
        self._inner = None
        self._error = ''
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)
        self.load()

    def load(self):
        old = self._inner
        if old is not None:
            try:
                self._layout.removeWidget(old)
                old.hide()
                old.deleteLater()
            except Exception:
                pass
            self._inner = None
        try:
            widget = self._builder(self._spec, self._ctx)
            if widget is None:
                raise RuntimeError('页面构建返回空')
            self._error = ''
        except Exception as exc:
            self._error = str(exc or exc.__class__.__name__)
            widget = ErrorCard('此页面加载失败，已回退内置版本', self)
            try:
                widget.setToolTip(self._error)
            except Exception:
                pass
            try:
                hotload.wire(widget, 'retry_requested', self.retry)
            except Exception:
                pass
        self._inner = widget
        self._layout.addWidget(widget)
        return widget

    def retry(self):
        return self.load()

    def page(self):
        return self._inner

    def __getattr__(self, name):
        inner = self.__dict__.get('_inner')
        if inner is not None and not str(name).startswith('__'):
            return getattr(inner, name)
        raise AttributeError(name)


__all__ = ['ErrorCard', 'PageHost']
