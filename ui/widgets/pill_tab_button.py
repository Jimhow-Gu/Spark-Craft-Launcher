'''账号登录模式切换用的自绘胶囊按钮。

Qt 在 Windows 10 的某些样式/主题组合下，会让可选中 QPushButton 的
``QPushButton:checked`` 背景丢掉 QSS 的 border-radius，显示成矩形。
这里完全自绘圆角胶囊背景、图标与文字，保证所有 Windows 版本一致。
'''

from __future__ import annotations

from PySide6.QtCore import (
    Property, QEasingCurve, QRectF, QSize, Qt, QVariantAnimation,
)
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
        self._selection = 1.0 if self.isChecked() else 0.0
        self._selection_anim = None
        self.toggled.connect(self._animate_selection)

    def get_selection(self):
        return float(self._selection)

    def set_selection(self, value):
        try:
            self._selection = max(0.0, min(1.0, float(value)))
        except (TypeError, ValueError):
            self._selection = 0.0
        self.update()

    selection = Property(float, get_selection, set_selection)

    def _animate_selection(self, checked):
        target = 1.0 if checked else 0.0
        anim = self._selection_anim
        if anim is not None:
            try:
                anim.stop()
            except RuntimeError:
                pass
            self._selection_anim = None
        try:
            visible = self.isVisible()
        except RuntimeError:
            visible = False
        if not visible:
            self.set_selection(target)
            return
        anim = QVariantAnimation(self)
        anim.setDuration(160)
        anim.setStartValue(float(self._selection))
        anim.setEndValue(target)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.valueChanged.connect(self.set_selection)
        anim.finished.connect(
            lambda a=anim: setattr(self, '_selection_anim', None)
            if self._selection_anim is a else None
        )
        self._selection_anim = anim
        anim.start()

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
        selection = max(0.0, min(1.0, float(self._selection)))
        if getattr(self, '_hovered', False) and not checked:
            off_bg = QColor(0, 0, 0, 16) if light else QColor(255, 255, 255, 22)
            off_fg = QColor(27, 27, 27) if light else QColor(240, 240, 240)
        else:
            off_bg = QColor(0, 0, 0, 0) if light else QColor(255, 255, 255, 0)
            off_fg = (
                QColor(27, 27, 27, 170) if light
                else QColor(255, 255, 255, 170)
            )
        on_bg = QColor('#90D9D9')
        on_fg = QColor('#122828')
        background = QColor(
            int(off_bg.red() + (on_bg.red() - off_bg.red()) * selection),
            int(off_bg.green() + (on_bg.green() - off_bg.green()) * selection),
            int(off_bg.blue() + (on_bg.blue() - off_bg.blue()) * selection),
            int(off_bg.alpha() + (on_bg.alpha() - off_bg.alpha()) * selection),
        )
        foreground = QColor(
            int(off_fg.red() + (on_fg.red() - off_fg.red()) * selection),
            int(off_fg.green() + (on_fg.green() - off_fg.green()) * selection),
            int(off_fg.blue() + (on_fg.blue() - off_fg.blue()) * selection),
            int(off_fg.alpha() + (on_fg.alpha() - off_fg.alpha()) * selection),
        )
        if background.alpha() > 0:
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
