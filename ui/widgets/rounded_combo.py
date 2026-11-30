"""圆角下拉框与弹出菜单。

Qt 的 QComboBox 弹出列表是顶层 popup，QSS 只能给内部 view 画圆角；
这里在 popup 显示后给它设置真正的圆角 mask，并用委托绘制圆角选中项。
"""

from __future__ import annotations

import time

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRectF, Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor, QPainter, QPainterPath, QPalette, QRegion,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QComboBox, QGraphicsOpacityEffect,
    QMenu, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
)

RADIUS = 10
ITEM_RADIUS = 6
ACCENT = QColor('#88DDDD')
ACCENT_TEXT = QColor('#102020')


def _rounded_region(rect, radius=RADIUS):
    path = QPainterPath()
    path.addRoundedRect(
        QRectF(0, 0, max(1, rect.width()), max(1, rect.height())),
        radius,
        radius,
    )
    return QRegion(path.toFillPolygon().toPolygon())


def apply_popup_rounding(widget):
    if widget is None:
        return
    try:
        widget.setAttribute(Qt.WA_TranslucentBackground, True)
        widget.setMask(_rounded_region(widget.rect()))
        widget.installEventFilter(_POPUP_FILTER)
    except (RuntimeError, AttributeError):
        pass


class RoundedItemDelegate(QStyledItemDelegate):
    """在 combo popup 内绘制圆角 hover/选中背景。"""

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = option.rect.adjusted(2, 1, -2, -1)
        view = option.widget
        # 某些平台/主题会给 popup 的每一行都带上 State_Selected；下拉
        # 是单选控件，只允许当前项绘制强调色，避免整列变成青色。
        current = view.currentIndex() if view is not None else None
        selected = (
            bool(option.state & QStyle.State_Selected)
            and current is not None
            and current.isValid()
            and index == current
        )
        hovered = (
            view is not None
            and index.row() == getattr(view, '_hover_index', -1)
        )
        if selected or hovered:
            painter.setPen(Qt.NoPen)
            painter.setBrush(
                ACCENT if selected else QColor(136, 221, 221, 42)
            )
            painter.drawRoundedRect(
                QRectF(rect), ITEM_RADIUS, ITEM_RADIUS
            )
        view_option = QStyleOptionViewItem(option)
        self.initStyleOption(view_option, index)
        view_option.state &= ~(
            QStyle.State_Selected
            | QStyle.State_HasFocus
            | QStyle.State_MouseOver
        )
        from PySide6.QtGui import QBrush
        view_option.backgroundBrush = QBrush(Qt.NoBrush)
        if selected:
            view_option.palette.setColor(QPalette.Text, ACCENT_TEXT)
            view_option.palette.setColor(QPalette.HighlightedText, ACCENT_TEXT)
        QApplication.style().drawControl(
            QStyle.CE_ItemViewItem, view_option, painter, option.widget
        )
        painter.restore()


class RoundedComboBox(QComboBox):
    """所有 QComboBox 的统一入口，popup 外框和选中项都圆角。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMaxVisibleItems(10)
        self.view().setSelectionMode(QAbstractItemView.SingleSelection)
        self.view().setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view().setAlternatingRowColors(False)
        self.view().setObjectName('RoundedComboView')
        self.view().setMouseTracking(True)
        self.view().setItemDelegate(RoundedItemDelegate(self.view()))
        self.view().setProperty('_theme_ignore', True)
        self._syncing_view_style = False
        self._view_style_cache = ''
        self._sync_view_palette()
        self.view().viewport().installEventFilter(self)
        self.view().entered.connect(self._set_hover_index)
        self._hover_index = -1
        # 委托拿到的 option.widget 是内部 view，不是 combo 本身；
        # 同步一份到 view，保证 delegate 能读到显式 hover。
        self.view()._hover_index = -1
        self._open_on_release = False
        self._suppress_release = False
        self._opened_at = 0.0
        self._open_timer = QTimer(self)
        self._open_timer.setSingleShot(True)
        self._open_timer.setInterval(0)
        self._open_timer.timeout.connect(self._open_from_release)
        self._popup_anim = None
        self._popup_effect = None
        self._popup_hiding = False

    def _sync_view_palette(self):
        # 半透明父级 QSS 会把子控件 Base 解析成透明灰色；combo popup
        # 的全局 QSS 用 palette(base) 画背景，必须换成应用级不透明色。
        # 同时显式写死 popup 的 Text/背景，避免浅色主题白底白字。
        if self._syncing_view_style:
            return
        self._syncing_view_style = True
        try:
            app_palette = QApplication.palette()
            base = QColor(app_palette.color(QPalette.Base))
            base.setAlpha(255)
            text = QColor(app_palette.color(QPalette.Text))
            text.setAlpha(255)
            mid = QColor(app_palette.color(QPalette.Mid))
            mid.setAlpha(255)
            palette = self.view().palette()
            palette.setColor(QPalette.Base, base)
            palette.setColor(QPalette.Window, base)
            for role in (
                QPalette.Text, QPalette.WindowText, QPalette.ButtonText,
                QPalette.ToolTipText, QPalette.PlaceholderText,
            ):
                color = QColor(app_palette.color(role))
                color.setAlpha(255)
                palette.setColor(role, color)
            palette.setColor(
                QPalette.HighlightedText,
                app_palette.color(QPalette.HighlightedText),
            )
            self.view().setPalette(palette)
            qss = (
                f'QListView#RoundedComboView {{ background: {base.name()};'
                f' color: {text.name()}; border: 1px solid {mid.name()};'
                ' border-radius: 10px; padding: 4px; outline: 0; }'
                f'QListView#RoundedComboView::item {{ background: transparent;'
                ' min-height: 28px;'
                ' padding: 5px 10px; border-radius: 6px; }'
                'QListView#RoundedComboView::item:selected {'
                ' color: #102020; background: transparent; }'
                'QListView#RoundedComboView QScrollBar:vertical {'
                ' background: transparent; width: 8px;'
                ' margin: 2px; border-radius: 4px; }'
                f'QListView#RoundedComboView QScrollBar::handle:vertical {{'
                f' background: {mid.name()}; min-height: 20px;'
                ' border-radius: 4px; }'
                'QListView#RoundedComboView QScrollBar::add-line:vertical,'
                ' QListView#RoundedComboView QScrollBar::sub-line:vertical {'
                ' height: 0px; }'
                'QListView#RoundedComboView QScrollBar::add-page:vertical,'
                ' QListView#RoundedComboView QScrollBar::sub-page:vertical {'
                ' background: transparent; }'
            )
            if qss != self._view_style_cache:
                self._view_style_cache = qss
                self.view().setStyleSheet(qss)
        except (RuntimeError, AttributeError):
            pass
        finally:
            self._syncing_view_style = False

    def changeEvent(self, event):
        if event.type() in (QEvent.PaletteChange, QEvent.StyleChange):
            self._sync_view_palette()
        super().changeEvent(event)

    def _set_hover_index(self, index):
        row = index.row() if index is not None and index.isValid() else -1
        if row == self._hover_index:
            return
        self._hover_index = row
        self.view()._hover_index = row
        self.view().viewport().update()

    def _clear_hover(self):
        if self._hover_index < 0:
            return
        self._hover_index = -1
        self.view()._hover_index = -1
        self.view().viewport().update()

    def _should_open_from_click(self, event):
        if not self.isEditable():
            return True
        return event.position().x() >= self.width() - 30

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self._should_open_from_click(event):
            if self.view().isVisible() and time.monotonic() - self._opened_at < 0.28:
                self._suppress_release = True
                event.accept()
                return
            self._open_on_release = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if getattr(self, '_suppress_release', False):
            self._suppress_release = False
            event.accept()
            return
        if getattr(self, '_open_on_release', False):
            self._open_on_release = False
            if self.rect().contains(event.position().toPoint()):
                # 等释放事件处理完再展开，避免 popup 抢鼠标后把这次
                # 释放误判为外部点击，表现为“点一下马上收起”。
                self._open_timer.start()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _open_from_release(self):
        if self.isVisible() and self.isEnabled():
            self.showPopup()

    def _position_popup(self):
        try:
            popup = self.view().window()
            if not popup.isVisible():
                return
            view = self.view()
            # QSS 给 item 设置 min-height 后，Qt 会忽略 maxVisibleItems，
            # 21 项预设会把弹层拉到整屏。这里显式限制可见行数。
            try:
                row_h = max(1, view.sizeHintForRow(0))
                max_h = row_h * max(1, self.maxVisibleItems()) + 12
                if popup.height() > max_h:
                    popup.resize(popup.width(), max_h)
            except Exception:
                pass
            current = view.currentIndex()
            if current.isValid():
                rect = view.visualRect(current)
                if not view.viewport().rect().contains(rect):
                    view.scrollTo(
                        current, QAbstractItemView.EnsureVisible
                    )

            anchor = self.mapToGlobal(QPoint(0, self.height()))
            top = self.mapToGlobal(QPoint(0, 0))
            screen = QApplication.screenAt(anchor) or self.screen()
            area = screen.availableGeometry() if screen is not None else None
            width = max(1, popup.width(), popup.sizeHint().width())
            height = max(1, popup.height(), popup.sizeHint().height())
            x = anchor.x()
            y = anchor.y()
            if area is not None:
                x = min(
                    max(x, area.left()),
                    max(area.left(), area.right() - width + 1),
                )
                below = y
                above = top.y() - height
                if below + height > area.bottom() and above >= area.top():
                    y = above
                else:
                    y = min(
                        below,
                        max(area.top(), area.bottom() - height + 1),
                    )
            popup.move(x, y)
        except RuntimeError:
            pass

    def showPopup(self):
        self._open_timer.stop()
        self._popup_hiding = False
        self._sync_view_palette()
        self._clear_hover()
        super().showPopup()
        self._opened_at = time.monotonic()
        self._position_popup()
        QTimer.singleShot(0, lambda: self._round_popup())
        QTimer.singleShot(0, self._animate_popup_open)
        QTimer.singleShot(0, self._position_popup)
        QTimer.singleShot(30, self._position_popup)

    def _stop_popup_animation(self):
        animation, effect = self._popup_anim, self._popup_effect
        self._popup_anim = None
        self._popup_effect = None
        if animation is not None:
            animations = (
                animation if isinstance(animation, (tuple, list))
                else (animation,)
            )
            for item in animations:
                try:
                    item.stop()
                except RuntimeError:
                    pass
        if effect is not None:
            try:
                popup = self.view().window()
                popup.setGraphicsEffect(None)
            except RuntimeError:
                pass

    def _animate_popup_open(self):
        try:
            popup = self.view().window()
            if not popup.isVisible():
                return
            self._stop_popup_animation()
            effect = QGraphicsOpacityEffect(popup)
            effect.setOpacity(0.0)
            popup.setGraphicsEffect(effect)
            fade = QPropertyAnimation(effect, b'opacity', self)
            fade.setDuration(120)
            fade.setStartValue(0.0)
            fade.setEndValue(1.0)
            fade.setEasingCurve(QEasingCurve.OutCubic)
            fade.finished.connect(
                lambda: self._finish_popup_open(popup)
            )
            self._popup_anim = (fade,)
            self._popup_effect = effect
            fade.start()
        except RuntimeError:
            pass

    def _finish_popup_open(self, popup):
        try:
            popup.setGraphicsEffect(None)
        except RuntimeError:
            pass
        self._popup_anim = None
        self._popup_effect = None

    def hidePopup(self):
        if self._popup_hiding:
            return
        self._open_timer.stop()
        self._clear_hover()
        try:
            popup = self.view().window()
            animation = self._popup_anim
        except RuntimeError:
            super().hidePopup()
            return
        if animation is None or not popup.isVisible():
            super().hidePopup()
            return
        self._stop_popup_animation()
        effect = QGraphicsOpacityEffect(popup)
        effect.setOpacity(1.0)
        popup.setGraphicsEffect(effect)
        fade = QPropertyAnimation(effect, b'opacity', self)
        fade.setDuration(100)
        fade.setStartValue(1.0)
        fade.setEndValue(0.0)
        fade.setEasingCurve(QEasingCurve.OutCubic)

        def finish():
            self._popup_hiding = True
            try:
                popup.setGraphicsEffect(None)
            except RuntimeError:
                pass
            self._popup_anim = None
            self._popup_effect = None
            QComboBox.hidePopup(self)
            self._popup_hiding = False

        fade.finished.connect(finish)
        self._popup_anim = (fade,)
        self._popup_effect = effect
        fade.start()

    def _round_popup(self):
        try:
            popup = self.view().window()
        except RuntimeError:
            return
        apply_popup_rounding(popup)
        try:
            popup.installEventFilter(self)
        except RuntimeError:
            pass

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Resize:
            try:
                if self.view().window() is obj:
                    apply_popup_rounding(obj)
            except RuntimeError:
                pass
        elif event.type() in (QEvent.MouseMove, QEvent.Leave):
            try:
                view = self.view()
                if obj is view.viewport():
                    if event.type() == QEvent.Leave:
                        self._clear_hover()
                    else:
                        self._set_hover_index(
                            view.indexAt(event.position().toPoint())
                        )
            except RuntimeError:
                pass
        return super().eventFilter(obj, event)


class PopupRoundFilter(QObject):
    """给 QMenu 等 Qt 内部 popup 补圆角 mask。"""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show and isinstance(obj, QMenu):
            QTimer.singleShot(0, lambda w=obj: apply_popup_rounding(w))
        elif event.type() == QEvent.Resize and isinstance(obj, QMenu):
            apply_popup_rounding(obj)
        return False


class ComboSelectionGuard(QObject):
    """Qt 内部 combo popup 只允许当前项高亮。

    某些平台样式会给 popup 的每一行都带上 State_Selected，表现为整个
    下拉列表全变成强调色。这里对所有 QComboBox（包括未使用
    RoundedComboBox 的旧控件）做一次单选的兜底。
    """

    @staticmethod
    def _cap_popup_height(view):
        try:
            window = view.window()
            combo = window.parent() if window is not None else None
            rows = 10
            if combo is not None and hasattr(combo, 'maxVisibleItems'):
                rows = max(1, int(combo.maxVisibleItems()))
            row_h = max(1, view.sizeHintForRow(0))
            max_h = row_h * rows + 16
            if window is not None and window.height() > max_h:
                window.resize(window.width(), max_h)
        except (RuntimeError, TypeError, ValueError):
            pass

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show and isinstance(obj, QAbstractItemView):
            try:
                window = obj.window()
                if (
                    window is not None
                    and window.inherits('QComboBoxPrivateContainer')
                ):
                    obj.setSelectionMode(QAbstractItemView.SingleSelection)
                    obj.setSelectionBehavior(QAbstractItemView.SelectRows)
                    current = obj.currentIndex()
                    obj.clearSelection()
                    if current.isValid():
                        obj.setCurrentIndex(current)
                    QTimer.singleShot(
                        0, lambda v=obj: self._cap_popup_height(v)
                    )
            except RuntimeError:
                pass
        return super().eventFilter(obj, event)


_POPUP_FILTER = PopupRoundFilter(QApplication.instance())


def install_popup_rounding(app=None):
    app = app or QApplication.instance()
    if app is None:
        return None
    global _POPUP_FILTER
    _POPUP_FILTER = PopupRoundFilter(app)
    app.installEventFilter(_POPUP_FILTER)
    guard = getattr(app, '_combo_selection_guard', None)
    if guard is None:
        guard = ComboSelectionGuard(app)
        app._combo_selection_guard = guard
        app.installEventFilter(guard)
    return _POPUP_FILTER


__all__ = [
    'ComboSelectionGuard', 'PopupRoundFilter', 'RoundedComboBox',
    'RoundedItemDelegate', 'apply_popup_rounding', 'install_popup_rounding',
]
