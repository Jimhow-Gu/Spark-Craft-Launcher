'''账号登录模式切换用的自绘胶囊按钮。

Qt 在 Windows 10 的某些样式/主题组合下，会让可选中 QPushButton 的
``QPushButton:checked`` 背景丢掉 QSS 的 border-radius，显示成矩形。
这里完全自绘圆角胶囊背景、图标与文字，保证所有 Windows 版本一致。
'''

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette
from PySide6.QtWidgets import QApplication, QPushButton

from core.app_font import ui_font


class PillTabButton(QPushButton):
    def __init__(self, text='', parent=None):
        super().__init__(str(text or ''), parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(34)
        self.setIconSize(QSize(18, 18))
        self.setFont(ui_font(10, QFont.DemiBold))
        self.setAttribute(Qt.WA_Hover, True)
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setProperty('_theme_ignore', True)
        self.setStyleSheet('QPushButton { background: transparent; border: none; padding: 0; }')
        try:
            self._light = (
                QApplication.palette().color(QPalette.Window).lightness() > 128
            )
        except Exception:
            self._light = False
        self._hovered = False
        self.toggled.connect(lambda _checked: self.update())

    def set_light(self, light):
        light = bool(light)
        if light == self._light:
            return
        self._light = light
        self.update()

    def setIcon(self, icon):
        super().setIcon(icon)
        self.update()

    def sizeHint(self):
        metrics = self.fontMetrics()
        text_width = metrics.horizontalAdvance(self.text())
        icon_width = 0
        if not self.icon().isNull():
            icon_width = max(1, self.iconSize().width())
        gap = 6 if icon_width else 0
        return QSize(max(96, int(28 + icon_width + gap + text_width + 28)), 34)

    def minimumSizeHint(self):
        return self.sizeHint()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        height = max(1.0, rect.height())
        radius = height / 2.0
        checked = self.isChecked()
        light = bool(getattr(self, '_light', False))
        if checked:
            background = QColor('#90D9D9')
            foreground = QColor('#122828')
        elif getattr(self, '_hovered', False):
            background = QColor(0, 0, 0, 16) if light else QColor(255, 255, 255, 22)
            foreground = QColor(27, 27, 27) if light else QColor(240, 240, 240)
        else:
            background = None
            foreground = (
                QColor(27, 27, 27, 170) if light
                else QColor(255, 255, 255, 170)
            )
        if background is not None:
            painter.setPen(Qt.NoPen)
            painter.setBrush(background)
            painter.drawRoundedRect(rect, radius, radius)
        icon = self.icon()
        icon_width = 0
        icon_height = 0
        if not icon.isNull():
            icon_size = self.iconSize()
            icon_width = max(1, icon_size.width())
            icon_height = max(1, icon_size.height())
        metrics = self.fontMetrics()
        text = self.text()
        text_width = metrics.horizontalAdvance(text)
        gap = 6 if icon_width else 0
        content_width = icon_width + gap + text_width
        start_x = max(10.0, (self.width() - content_width) / 2.0)
        if icon_width:
            icon_rect = QRectF(
                start_x, (self.height() - icon_height) / 2.0,
                icon_width, icon_height,
            )
            icon.paint(
                painter, icon_rect.toRect(), Qt.AlignCenter,
                QIcon.Mode.Normal,
                QIcon.State.On if checked else QIcon.State.Off,
            )
        text_x = start_x + icon_width + gap
        painter.setPen(foreground)
        painter.setFont(self.font())
        painter.drawText(
            QRectF(text_x, 0, max(1.0, self.width() - text_x - 8), self.height()),
            Qt.AlignVCenter | Qt.AlignLeft,
            text,
        )
        painter.end()

    def enterEvent(self, event):
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        self.update()
        super().leaveEvent(event)


__all__ = ['PillTabButton']
