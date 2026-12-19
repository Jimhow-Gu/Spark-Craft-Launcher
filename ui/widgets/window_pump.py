"""加载期间安全地处理窗口移动/缩放事件。

页面构建、新闻渲染或文件列表生成会占用主线程；期间如果完全阻塞或使用
``ExcludeUserInputEvents``，标题栏拖动和窗口边缘缩放会被一起屏蔽。这里在
短暂让出事件循环时只放行标题栏和缩放边缘的鼠标事件，其余页面输入仍然
拦截，避免误点正在构建中的界面。
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QWidget

_MOUSE_INPUT_EVENTS = frozenset((
    QEvent.MouseButtonPress,
    QEvent.MouseButtonRelease,
    QEvent.MouseButtonDblClick,
    QEvent.MouseMove,
    QEvent.Wheel,
    QEvent.ContextMenu,
))
_KEY_INPUT_EVENTS = frozenset((
    QEvent.KeyPress,
    QEvent.KeyRelease,
    QEvent.ShortcutOverride,
))
_USER_INPUT_EVENTS = _MOUSE_INPUT_EVENTS | _KEY_INPUT_EVENTS


class _WindowInputGuard(QObject):
    def __init__(self, window):
        super().__init__(window)
        self._window = window

    def _is_window_control(self, obj):
        if not isinstance(obj, QWidget):
            return False
        title_bar = getattr(self._window, 'title_bar', None)
        if title_bar is not None:
            try:
                if obj is title_bar or title_bar.isAncestorOf(obj):
                    return True
            except RuntimeError:
                pass
        resize_overlay = getattr(self._window, 'resize_overlay', None)
        if resize_overlay is not None:
            try:
                if obj is resize_overlay or resize_overlay.isAncestorOf(obj):
                    return True
            except RuntimeError:
                pass
        return False

    def eventFilter(self, obj, event):
        if event.type() not in _USER_INPUT_EVENTS:
            return False
        if self._is_window_control(obj):
            return False
        # 加载期间屏蔽页面内的点击、滚轮和键盘输入，但不影响窗口移动/缩放。
        return True


def pump_window_events(widget):
    """让出一次事件循环，只允许标题栏/缩放边缘交互及定时器绘制。"""

    app = QApplication.instance()
    if app is None:
        return
    window = widget.window() if isinstance(widget, QWidget) else None
    pump = getattr(window, 'pump_window_events', None)
    if callable(pump):
        try:
            pump()
        except RuntimeError:
            pass


__all__ = ['pump_window_events']
