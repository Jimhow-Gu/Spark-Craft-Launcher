"""所有 QTabWidget / QTabBar 的页签切换过渡动画。

自动为应用内所有页签控件挂载：
- 页签栏切换时对新/旧页签外观做快速交叉淡入淡出；
- 没有自带页面淡入逻辑的 QTabWidget（如 PCL 主页 TabControl）额外做内容淡入。
"""
from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPropertyAnimation, QRect, Qt,
    QVariantAnimation,
)
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QApplication, QGraphicsOpacityEffect, QLabel, QTabBar, QTabWidget,
    QWidget,
)

_BAR_FADE_MS = 140
_PAGE_FADE_MS = 160
_FILTER = None


def _fade_page(tab_widget, index):
    try:
        widget = tab_widget.widget(index)
    except RuntimeError:
        return
    if widget is None:
        return
    try:
        if not widget.isVisible() or widget.graphicsEffect() is not None:
            return
    except RuntimeError:
        return
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b'opacity', tab_widget)
    anim.setDuration(_PAGE_FADE_MS)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.OutCubic)

    def finish():
        if getattr(tab_widget, '_scl_page_effect', None) is not effect:
            return
        tab_widget._scl_page_anim = None
        tab_widget._scl_page_effect = None
        try:
            if widget.graphicsEffect() is effect:
                widget.setGraphicsEffect(None)
        except RuntimeError:
            pass

    anim.finished.connect(finish)
    tab_widget._scl_page_anim = anim
    tab_widget._scl_page_effect = effect
    anim.start()


def _stop_page_fade(tab_widget):
    anim = getattr(tab_widget, '_scl_page_anim', None)
    effect = getattr(tab_widget, '_scl_page_effect', None)
    tab_widget._scl_page_anim = None
    tab_widget._scl_page_effect = None
    if anim is not None:
        try:
            anim.stop()
            anim.deleteLater()
        except RuntimeError:
            pass
    if effect is not None:
        try:
            owner = effect.parent()
            if owner is not None and owner.graphicsEffect() is effect:
                owner.setGraphicsEffect(None)
        except RuntimeError:
            pass


def _parent_manages_tab_fade(tab_widget):
    widget = tab_widget
    for _ in range(6):
        try:
            widget = widget.parentWidget()
        except RuntimeError:
            return False
        if widget is None:
            return False
        for attr in (
            '_fade_settings_tab', '_fade_in_tab',
            '_animate_settings_tab_switch', '_animate_tab_switch',
        ):
            if callable(getattr(widget, attr, None)):
                return True
    return False


def _attach_tab_widget(tab_widget):
    try:
        if tab_widget.property('_scl_tab_anim_widget'):
            return
        tab_widget.setProperty('_scl_tab_anim_widget', True)
    except RuntimeError:
        return
    if not _parent_manages_tab_fade(tab_widget):
        def on_changed(index):
            _stop_page_fade(tab_widget)
            _fade_page(tab_widget, index)
        try:
            tab_widget.currentChanged.connect(on_changed)
        except (RuntimeError, TypeError):
            pass
    try:
        _attach_tab_bar(tab_widget.tabBar())
    except RuntimeError:
        pass


def _bar_overlay(bar, pixmap, start_opacity, end_opacity, delete_after=True):
    if pixmap is None or pixmap.isNull():
        return
    try:
        overlay = QLabel(bar)
    except RuntimeError:
        return
    overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
    overlay.setAttribute(Qt.WA_NoSystemBackground, True)
    overlay.setAttribute(Qt.WA_TranslucentBackground, True)
    overlay.setStyleSheet('background: transparent; border: none;')
    overlay.setPixmap(pixmap)
    overlay.setGeometry(QRect(bar.rect()))
    effect = QGraphicsOpacityEffect(overlay)
    effect.setOpacity(float(start_opacity))
    overlay.setGraphicsEffect(effect)
    overlay.show()
    overlay.raise_()
    anim = QVariantAnimation(overlay)
    anim.setDuration(_BAR_FADE_MS)
    anim.setStartValue(float(start_opacity))
    anim.setEndValue(float(end_opacity))
    anim.setEasingCurve(QEasingCurve.OutCubic)
    anim.valueChanged.connect(
        lambda value: effect.setOpacity(
            max(0.0, min(1.0, float(value)))
        )
    )

    def finish():
        try:
            overlay.hide()
            overlay.deleteLater()
        except RuntimeError:
            pass

    anim.finished.connect(finish)
    try:
        bar._scl_bar_overlay_anim = anim
    except Exception:
        pass
    anim.start()


def _attach_tab_bar(bar):
    try:
        if bar is None or bar.property('_scl_tab_anim_bar'):
            return
        bar.setProperty('_scl_tab_anim_bar', True)
    except RuntimeError:
        return

    def remember_old(_index=None, target=bar):
        try:
            pix = target.grab()
            target._scl_old_bar_pixmap = (
                pix if pix is not None and not pix.isNull() else None
            )
        except RuntimeError:
            target._scl_old_bar_pixmap = None

    def on_current_changed(index, target=bar):
        old_pix = getattr(target, '_scl_old_bar_pixmap', None)
        target._scl_old_bar_pixmap = None
        if old_pix is not None and not old_pix.isNull():
            _bar_overlay(target, old_pix, 1.0, 0.0)
            return

        def fade_new():
            try:
                if not target.isVisible() or target.width() <= 1:
                    return
                pix = target.grab()
                _bar_overlay(target, pix, 0.55, 1.0)
            except RuntimeError:
                pass

        from PySide6.QtCore import QTimer
        QTimer.singleShot(0, fade_new)

    class _PressWatcher(QObject):
        def eventFilter(self, obj, event):
            if event.type() in (QEvent.MouseButtonPress, QEvent.KeyPress):
                remember_old()
            return False

    watcher = _PressWatcher(bar)
    bar._scl_press_watcher = watcher
    bar.installEventFilter(watcher)
    bar.currentChanged.connect(on_current_changed)


class _TabAnimationFilter(QObject):
    def eventFilter(self, obj, event):
        try:
            etype = event.type()
        except Exception:
            return False
        if etype in (QEvent.Show, QEvent.Polish):
            try:
                if isinstance(obj, QTabWidget):
                    _attach_tab_widget(obj)
                elif isinstance(obj, QTabBar):
                    _attach_tab_bar(obj)
            except Exception:
                pass
        elif etype == QEvent.ChildAdded and isinstance(obj, QTabWidget):
            try:
                _attach_tab_widget(obj)
            except Exception:
                pass
        return False


def install_tab_animations(app=None):
    global _FILTER
    if app is None:
        app = QApplication.instance()
    if app is None:
        return None
    if _FILTER is not None:
        try:
            if _FILTER.parent() is app:
                return _FILTER
        except RuntimeError:
            pass
    _FILTER = _TabAnimationFilter(app)
    app.installEventFilter(_FILTER)
    try:
        for widget in app.allWidgets():
            if isinstance(widget, QTabWidget):
                _attach_tab_widget(widget)
            elif isinstance(widget, QTabBar):
                _attach_tab_bar(widget)
    except Exception:
        pass
    return _FILTER


__all__ = ['install_tab_animations']
