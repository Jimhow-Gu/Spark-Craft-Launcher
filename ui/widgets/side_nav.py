'''折叠式侧边导航：图标栏 + 悬停展开后的图标和文字。'''

from __future__ import annotations

from PySide6.QtCore import (
    Property, QRectF, QSize, Qt, QPropertyAnimation, QVariantAnimation,
    QEasingCurve,
)
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication, QListWidget, QSizePolicy, QStyle, QStyledItemDelegate,
)

from ui.design import ACCENT, MUTED_DARK, MUTED_LIGHT, ON_ACCENT, PRIMARY
from ui.widgets.painted_icons import painted_icon

NAV_ICON_ROLE = int(Qt.UserRole) + 10
NAV_HEADER_ROLE = int(Qt.UserRole) + 11


class SideNavDelegate(QStyledItemDelegate):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.collapsed = True
        self.light = False
        self._text_opacity = 1.0
        self._content_opacity = 1.0
        self._scale = 1.0

    def set_scale(self, scale):
        self._scale = max(0.72, min(1.0, float(scale)))
        parent = self.parent()
        if parent is not None:
            parent.doItemsLayout()
            parent.viewport().update()

    def get_text_opacity(self):
        return self._text_opacity

    def set_text_opacity(self, value):
        self._text_opacity = max(0.0, min(1.0, float(value)))
        parent = self.parent()
        if parent is not None:
            parent.viewport().update()

    textOpacity = Property(float, get_text_opacity, set_text_opacity)

    def get_content_opacity(self):
        return self._content_opacity

    def set_content_opacity(self, value):
        self._content_opacity = max(0.0, min(1.0, float(value)))
        parent = self.parent()
        if parent is not None:
            parent.viewport().update()

    contentOpacity = Property(
        float, get_content_opacity, set_content_opacity
    )

    def set_collapsed(self, collapsed: bool):
        self.collapsed = bool(collapsed)
        self._text_opacity = 1.0

    def set_light(self, light: bool):
        self.light = bool(light)

    def paint(self, painter: QPainter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(option.rect)
        if index.data(NAV_HEADER_ROLE):
            if self.collapsed:
                line_color = QColor(255, 255, 255, 24) if not self.light else QColor(0, 0, 0, 22)
                painter.setOpacity(1.0)
                painter.setPen(QPen(line_color, 1))
                y = int(rect.center().y())
                painter.drawLine(int(rect.left()) + 22, y, int(rect.right()) - 22, y)
            else:
                painter.setOpacity(self._content_opacity)
                painter.setPen(QColor(MUTED_LIGHT if self.light else MUTED_DARK))
                font = QFont(option.font)
                font.setPointSizeF(max(8.0, 9.0 * self._scale))
                font.setWeight(QFont.Medium)
                painter.setFont(font)
                painter.drawText(
                    rect.adjusted(33, 0, -33, 0),
                    Qt.AlignLeft | Qt.AlignVCenter,
                    index.data(Qt.DisplayRole) or '',
                )
            painter.restore()
            return

        selected = bool(option.state & QStyle.State_Selected)
        hover_row = getattr(self.parent(), '_hover_row', -1)
        hover = bool(option.state & QStyle.State_MouseOver) or hover_row == index.row()
        inset = 8.0 if self.collapsed else 6.0
        body = rect.adjusted(inset, 2.0, -inset, -2.0)
        if selected:
            painter.setPen(Qt.NoPen)
            if self.light:
                painter.setBrush(QColor(ACCENT))
            else:
                selected_bg = QColor(PRIMARY)
                selected_bg.setAlpha(46)
                painter.setBrush(selected_bg)
            painter.drawRoundedRect(body, 9.0, 9.0)
        elif hover:
            color = (
                QColor(0, 0, 0, 22)
                if self.light else QColor(255, 255, 255, 28)
            )
            painter.setPen(Qt.NoPen)
            painter.setBrush(color)
            painter.drawRoundedRect(body, 9.0, 9.0)

        icon_name = index.data(NAV_ICON_ROLE) or ''
        size = max(18, int(round(24 * self._scale)))
        if selected:
            icon_color = ON_ACCENT if self.light else PRIMARY
        else:
            icon_color = '#4f5866' if self.light else '#c5cbd6'

        icon_x = rect.left() + 33.0
        text = ''
        text_rect = QRectF()
        if not self.collapsed:
            text = str(index.data(Qt.DisplayRole) or '')
            font = QFont(option.font)
            font.setPointSizeF(max(9.5, 10.5 * self._scale))
            font.setWeight(QFont.Medium)
            painter.setFont(font)
            metrics = QFontMetrics(font)
            # 图标与“通用”等分组小字共用左侧起点；右侧留白与左侧相同。
            text_left = rect.left() + 62.0
            max_text_width = max(0.0, rect.right() - 33.0 - text_left)
            text = metrics.elidedText(text, Qt.ElideRight, int(max_text_width))
            text_rect = QRectF(
                text_left,
                rect.top(),
                max(0.0, max_text_width),
                rect.height(),
            )

        if icon_name:
            icon = painted_icon(str(icon_name), size, icon_color, light_safe=True)
            pixmap = icon.pixmap(QSize(size, size))
            y = body.center().y() - size / 2.0
            # 左侧图标保持常亮，不参与文本的淡出/淡入动画。
            painter.setOpacity(1.0)
            painter.drawPixmap(int(round(icon_x)), int(round(y)), pixmap)
            painter.setOpacity(1.0)

        if not self.collapsed:
            painter.setOpacity(self._content_opacity)
            if selected:
                painter.setPen(QColor(ON_ACCENT) if self.light else QColor(PRIMARY))
            else:
                painter.setPen(QColor('#222222' if self.light else '#EEFFFF'))
            painter.drawText(
                text_rect, Qt.AlignLeft | Qt.AlignVCenter, text
            )
        elif selected:
            painter.setOpacity(1.0)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(ACCENT) if self.light else QColor(PRIMARY))
            painter.drawRoundedRect(
                QRectF(rect.left() + 1.0, rect.top() + 9.0, 3.0, rect.height() - 18.0),
                1.5,
                1.5,
            )
        painter.restore()

    def sizeHint(self, option, index):
        if index.data(NAV_HEADER_ROLE):
            return QSize(0, max(15, int(round(18 * self._scale))))
        return QSize(0, max(26, int(round(36 * self._scale))))


class SideNavList(QListWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._delegate = SideNavDelegate(self)
        self.setItemDelegate(self._delegate)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.viewport().setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setSpacing(0)
        self.setMinimumHeight(0)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self._hover_row = -1
        self.itemEntered.connect(self._on_item_entered)
        self.setStyleSheet(
            'QListWidget { background:transparent; border:none; outline:none; }'
            'QListWidget::item { background:transparent; border:none; }'
        )

    def _on_item_entered(self, item):
        try:
            row = self.row(item)
        except RuntimeError:
            return
        if row != self._hover_row:
            self._hover_row = row
            self.viewport().update()

    def apply_control_scale(self, scale):
        self._delegate.set_scale(scale)

    def leaveEvent(self, event):
        self._hover_row = -1
        self.viewport().update()
        super().leaveEvent(event)

    def _stop_content_animations(self):
        for attr in ('_content_anim', '_text_anim'):
            anim = getattr(self, attr, None)
            if anim is not None:
                try:
                    anim.stop()
                except RuntimeError:
                    pass
            setattr(self, attr, None)

    def _freeze_sidebar_spacer(self):
        """侧栏展开是覆盖层效果：取消右侧页面逐帧重排，消除卡顿。"""
        try:
            window = self.window()
        except RuntimeError:
            return
        if window is None:
            return
        anim = getattr(window, '_sidebar_spacer_anim', None)
        if anim is not None:
            try:
                anim.stop()
            except RuntimeError:
                pass
            try:
                window._sidebar_spacer_anim = None
            except Exception:
                pass
        spacer = getattr(window, 'sidebar_spacer', None)
        collapsed_width = int(getattr(window, '_sidebar_collapsed_width', 90))
        if spacer is not None:
            try:
                if spacer.width() != collapsed_width:
                    spacer.setFixedWidth(collapsed_width)
            except RuntimeError:
                pass

    def _snap_collapsed(self, collapsed):
        self._stop_content_animations()
        self._delegate.set_collapsed(bool(collapsed))
        self._delegate.set_text_opacity(1.0)
        self._delegate.set_content_opacity(1.0)
        self.viewport().update()

    def set_collapsed(self, collapsed: bool):
        collapsed = bool(collapsed)
        self._freeze_sidebar_spacer()
        if self._delegate.collapsed == collapsed:
            return
        animate = (
            self.isVisible()
            and QApplication.platformName() != 'offscreen'
        )
        if not animate:
            self._snap_collapsed(collapsed)
            return
        self._stop_content_animations()
        start_opacity = float(self._delegate.get_content_opacity())
        swapped = [False]
        animation = QVariantAnimation(self)
        animation.setDuration(150)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.OutCubic)

        def apply(value):
            t = max(0.0, min(1.0, float(value)))
            if t < 0.5:
                opacity = start_opacity * (1.0 - t / 0.5)
            else:
                if not swapped[0]:
                    # 先让旧文本和图标淡出，再切换状态并淡入新状态。
                    self._delegate.set_collapsed(collapsed)
                    swapped[0] = True
                opacity = (t - 0.5) / 0.5
            self._delegate.set_content_opacity(opacity)

        def finished():
            self._content_anim = None
            self._delegate.set_collapsed(collapsed)
            self._delegate.set_text_opacity(1.0)
            self._delegate.set_content_opacity(1.0)
            self.viewport().update()

        animation.valueChanged.connect(apply)
        animation.finished.connect(finished)
        self._content_anim = animation
        animation.start()

    def animate_expanded(self, expanded: bool, duration=190, animate=True):
        if not animate:
            self._snap_collapsed(not bool(expanded))
            return
        self.set_collapsed(not bool(expanded))

    def is_transitioning(self):
        anim = getattr(self, '_content_anim', None)
        try:
            return anim is not None and anim.state() == QVariantAnimation.Running
        except RuntimeError:
            return False

    def set_light(self, light: bool):
        self._delegate.set_light(light)
        self.viewport().update()


__all__ = [
    'NAV_HEADER_ROLE', 'NAV_ICON_ROLE', 'SideNavDelegate', 'SideNavList',
]
