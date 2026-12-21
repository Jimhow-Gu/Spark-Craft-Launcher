"""下载页版本浏览：虚拟化两行版本列表。"""

from __future__ import annotations

import time

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QColor, QCursor, QFont, QFontMetrics, QIcon, QPainter, QPalette,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QListWidget, QListWidgetItem, QStyle,
    QStyledItemDelegate,
)

from core.app_font import ui_font
from ui.widgets.painted_icons import painted_icon

ROW_HEIGHT = 46
ICON_SIZE = 34
ACTION_SIZE = 30
ACTION_GAP = 6
ACTION_RIGHT = 8
ACTION_ICON_SIZE = 18
VERSION_ACTION_SPECS = (
    ('save', '另存为'),
    ('changelog', '更新日志'),
    ('server', '下载服务端'),
)


def _row_content_rect(rect):
    return rect.adjusted(2, 1, -2, -1)


ACTION_ICONS = {
    'save': 'save',
    'changelog': 'info',
    'server': 'server',
}


def _version_action_rects(rect):
    """计算悬浮图标按钮在行内的位置（绘制与点击命中共用）。"""

    count = len(VERSION_ACTION_SPECS)
    total = ACTION_SIZE * count + ACTION_GAP * (count - 1)
    # 宽度不足时隐藏悬浮按钮，保证标题和整行点击区域不会被挤占。
    if rect.width() - total - 54 - 18 < 100:
        return []
    x = rect.right() - ACTION_RIGHT - total + 1
    y = rect.center().y() - ACTION_SIZE // 2
    result = []
    for key, label in VERSION_ACTION_SPECS:
        result.append(
            (key, label, QRect(x, y, ACTION_SIZE, ACTION_SIZE), None)
        )
        x += ACTION_SIZE + ACTION_GAP
    return result


class _VersionDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self._view = view
        self._title_font = ui_font(13, QFont.DemiBold)
        self._subtitle_font = ui_font(11, QFont.Medium)
        self._title_metrics = QFontMetrics(self._title_font)
        self._subtitle_metrics = QFontMetrics(self._subtitle_font)

    def sizeHint(self, option, index):
        return QSize(option.rect.width(), ROW_HEIGHT)

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = _row_content_rect(option.rect)
        hovered = (
            bool(option.state & QStyle.State_MouseOver)
            or index.row() == getattr(self._view, '_hover_row', -1)
        )
        if hovered:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(136, 221, 221, 20))
            painter.drawRoundedRect(rect, 8, 8)
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(
                painter,
                QRect(
                    rect.left() + 10,
                    rect.center().y() - ICON_SIZE // 2,
                    ICON_SIZE,
                    ICON_SIZE,
                ),
                Qt.AlignCenter,
            )
        title = str(index.data(Qt.DisplayRole) or '')
        subtitle = str(index.data(Qt.UserRole + 1) or '')
        right_pad = 10
        actions = []
        if hovered:
            actions = _version_action_rects(rect)
            if actions:
                right_pad = rect.right() - actions[0][2].left() + 8
        text_rect = rect.adjusted(54, 0, -right_pad, 0)
        painter.setFont(self._title_font)
        painter.setPen(option.palette.color(QPalette.Text))
        title_rect = QRect(
            text_rect.left(), text_rect.top() + 4,
            max(0, text_rect.width()), 20,
        )
        if title_rect.width() > 0:
            painter.drawText(
                title_rect,
                Qt.AlignLeft | Qt.AlignVCenter,
                self._title_metrics.elidedText(
                    title, Qt.ElideRight, title_rect.width()
                ),
            )
        painter.setFont(self._subtitle_font)
        painter.setPen(option.palette.color(QPalette.PlaceholderText))
        subtitle_rect = QRect(
            text_rect.left(), text_rect.top() + 24,
            max(0, text_rect.width()), 18,
        )
        if subtitle_rect.width() > 0:
            painter.drawText(
                subtitle_rect,
                Qt.AlignLeft | Qt.AlignVCenter,
                self._subtitle_metrics.elidedText(
                    subtitle, Qt.ElideRight, subtitle_rect.width()
                ),
            )
        if actions:
            hover_row = getattr(self._view, '_hover_row', -1)
            hover_action = getattr(self._view, '_hover_action', '')
            light = option.palette.color(QPalette.Window).lightness() > 128
            active_row = index.row() == hover_row
            for key, _label, button, _unused in actions:
                active = active_row and key == hover_action
                if light:
                    fill = QColor(47, 111, 111, 54 if active else 26)
                    border = QColor(47, 111, 111, 150 if active else 86)
                    icon_color = '#1F5C5C'
                else:
                    fill = QColor(136, 221, 221, 56 if active else 26)
                    border = QColor(136, 221, 221, 155 if active else 88)
                    icon_color = option.palette.color(QPalette.Text).name()
                box = QRectF(button).adjusted(0.5, 0.5, -0.5, -0.5)
                painter.setPen(Qt.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(box, 7, 7)
                painter.setBrush(Qt.NoBrush)
                painter.setPen(border)
                painter.drawRoundedRect(box, 7, 7)
                icon = painted_icon(
                    ACTION_ICONS.get(key, 'info'),
                    ACTION_ICON_SIZE, icon_color, 1.8, light_safe=True,
                )
                icon_rect = QRect(
                    button.center().x() - ACTION_ICON_SIZE // 2,
                    button.center().y() - ACTION_ICON_SIZE // 2,
                    ACTION_ICON_SIZE, ACTION_ICON_SIZE,
                )
                icon.paint(painter, icon_rect, Qt.AlignCenter)
        painter.restore()


class VersionBrowserView(QListWidget):
    """虚拟化版本列表：只绘制可见行，不再创建每行 QWidget。"""

    version_activated = Signal(str)
    version_action_requested = Signal(str, str)
    version_save_requested = Signal(str)
    version_changelog_requested = Signal(str)
    version_server_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('VersionBrowser')
        self.setUniformItemSizes(True)
        self.setSpacing(0)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.viewport().setAttribute(Qt.WA_Hover, True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.setItemDelegate(_VersionDelegate(self))
        self.setStyleSheet(
            'QListWidget#VersionBrowser { background: palette(base);'
            ' border: 1px solid palette(mid); border-radius: 10px;'
            ' padding: 6px; outline: 0; }'
            'QListWidget#VersionBrowser::item { background: transparent;'
            ' border: none; padding: 0px; margin: 0px; }'
        )
        self._hover_row = -1
        self._hover_action = ''
        self._action_labels = dict(VERSION_ACTION_SPECS)
        self._pressed_version = ''
        self._pressed_action = None
        self._last_activation = ('', 0.0)
        self._action_tip_timer = QTimer(self)
        self._action_tip_timer.setSingleShot(True)
        self._action_tip_timer.setInterval(450)
        self._action_tip_timer.timeout.connect(self._show_action_tooltip)
        self._action_tip_label = ''
        self._theme_light = None

    def set_light(self, light):
        '''主题切换时重新应用 palette() 风格的 QSS 并重绘列表。

        Qt 会缓存 stylesheet 里的 palette(base/mid) 解析结果，只更新全局
        palette 不会刷新列表背景；unpolish/polish 后才会立即生效。
        '''

        light = bool(light)
        if self._theme_light == light:
            return
        self._theme_light = light
        try:
            style = self.style()
            style.unpolish(self)
            style.polish(self)
            self.viewport().update()
            self.update()
        except RuntimeError:
            pass

    def _hide_action_tooltip(self):
        try:
            self._action_tip_timer.stop()
        except RuntimeError:
            pass
        self._action_tip_label = ''
        try:
            from ui.widgets.themed_tooltip import ThemedToolTip
            tip = ThemedToolTip._instance
            if tip is not None:
                tip.hide_animated()
        except Exception:
            pass

    def _show_action_tooltip(self):
        label = self._action_tip_label
        if not label or not self._hover_action:
            return
        pos = QCursor.pos()
        try:
            from ui.widgets.themed_tooltip import ThemedToolTip
            ThemedToolTip.instance().show_text(label, pos)
        except Exception:
            try:
                from PySide6.QtWidgets import QToolTip
                QToolTip.showText(pos, label, self.viewport())
            except Exception:
                pass

    def _action_hit(self, pos):
        item = self.itemAt(pos)
        if item is None:
            return None, ''
        rect = _row_content_rect(self.visualItemRect(item))
        for key, _label, button, _font in _version_action_rects(rect):
            if button.contains(pos):
                return item, key
        return item, ''

    def _update_hover(self, pos):
        item, action = self._action_hit(pos)
        row = self.row(item) if item is not None else -1
        changed = row != self._hover_row or action != self._hover_action
        self._hover_row = row
        self._hover_action = action
        if changed:
            self.viewport().update()
        self.viewport().setCursor(
            Qt.PointingHandCursor if action else Qt.ArrowCursor
        )
        label = self._action_labels.get(action, '') if action else ''
        if self.viewport().toolTip() != label:
            self.viewport().setToolTip(label)
        if changed:
            self._hide_action_tooltip()
            if action and label:
                self._action_tip_label = label
                self._action_tip_timer.start()

    def _activate_item(self, item):
        version_id = str(item.data(Qt.UserRole) or '')
        if not version_id:
            return
        now = time.monotonic()
        last_id, last_time = self._last_activation
        if version_id == last_id and now - last_time < 0.35:
            return
        self._last_activation = (version_id, now)
        self.version_activated.emit(version_id)

    def _emit_action(self, item, action):
        version_id = str(item.data(Qt.UserRole) or '') if item is not None else ''
        if not version_id or not action:
            return
        self.version_action_requested.emit(version_id, action)
        if action == 'save':
            self.version_save_requested.emit(version_id)
        elif action == 'changelog':
            self.version_changelog_requested.emit(version_id)
        elif action == 'server':
            self.version_server_requested.emit(version_id)

    def mouseMoveEvent(self, event):
        self._update_hover(event.position().toPoint())
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover_row = -1
        self._hover_action = ''
        self._hide_action_tooltip()
        self.viewport().setCursor(Qt.ArrowCursor)
        self.viewport().setToolTip('')
        self.viewport().update()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        self._hide_action_tooltip()
        super().wheelEvent(event)

    def mousePressEvent(self, event):
        self._hide_action_tooltip()
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            item, action = self._action_hit(pos)
            if action and item is not None:
                self._pressed_action = (
                    str(item.data(Qt.UserRole) or ''), action
                )
                self._pressed_version = ''
                event.accept()
                return
            if item is not None:
                self._pressed_action = None
                self._pressed_version = str(item.data(Qt.UserRole) or '')
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            item, action = self._action_hit(pos)
            pressed_action = self._pressed_action
            pressed_version = self._pressed_version
            self._pressed_action = None
            self._pressed_version = ''
            if pressed_action and item is not None and action == pressed_action[1]:
                version_id = str(item.data(Qt.UserRole) or '')
                if version_id == pressed_action[0]:
                    self._emit_action(item, action)
                event.accept()
                return
            if pressed_version and item is not None and not action:
                version_id = str(item.data(Qt.UserRole) or '')
                if version_id == pressed_version:
                    self._activate_item(item)
                event.accept()
                return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint()
            item, action = self._action_hit(pos)
            if item is not None and not action:
                self._activate_item(item)
            elif action and item is not None:
                self._emit_action(item, action)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def is_empty(self):
        return self.count() == 0

    def version_ids(self):
        return [
            str(self.item(index).data(Qt.UserRole) or '')
            for index in range(self.count())
        ]

    def subtitle_at(self, index):
        item = self.item(index)
        return str(item.data(Qt.UserRole + 1) or '') if item else ''

    def set_data(
        self, *, latest_items=(), sections=(), flat_items=(),
        row_info, icon_provider, all_mode=True, preserve_scroll=False,
    ):
        scroll = self.verticalScrollBar().value()
        self.clear()
        if all_mode:
            items = list(latest_items)
            for _key, _title, section_items in sections:
                items.extend(section_items)
        else:
            items = list(flat_items)
        # 构建期间关闭重绘，避免每插入一项都触发布局/滚动条绘制。
        self.setUpdatesEnabled(False)
        try:
            for version, category in items:
                item = QListWidgetItem()
                version_id = str(version.get('id') or '')
                item.setText(version_id)
                item.setData(Qt.UserRole, version_id)
                item.setData(Qt.UserRole + 1, row_info(version, category))
                item.setData(Qt.DecorationRole, icon_provider(version, category))
                item.setSizeHint(QSize(0, ROW_HEIGHT))
                self.addItem(item)
        finally:
            self.setUpdatesEnabled(True)
        if preserve_scroll:
            QTimer.singleShot(
                0, lambda: self.verticalScrollBar().setValue(scroll)
            )
        else:
            self.verticalScrollBar().setValue(0)

    def clear(self):
        super().clear()
        self._hide_action_tooltip()
        self._hover_row = -1
        self._hover_action = ''
        self._action_labels = dict(VERSION_ACTION_SPECS)
        self._pressed_version = ''
        self._pressed_action = None
        self.verticalScrollBar().setValue(0)

    def fade_in(self):
        self.viewport().update()


__all__ = ['VersionBrowserView']
