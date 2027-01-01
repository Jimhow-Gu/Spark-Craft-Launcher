'''统一的加载遮罩：主题圆角卡片、循环 GIF、实时百分比和失败状态。'''

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QEasingCurve, QElapsedTimer, QEvent, QPropertyAnimation, Qt, QTimer,
    QVariantAnimation, Signal,
)
from PySide6.QtGui import QColor, QMovie, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.app_font import ui_font
from ui.refresh_rate import RefreshRateWatcher, frame_interval_ms
from ui.widgets.toast import show_toast

try:
    from core.resources import asset_path as _asset_path
    _LOADING_GIF = _asset_path('Loading_small.gif')
    if not _LOADING_GIF.is_file():
        _LOADING_GIF = _asset_path('Loading.gif')
except Exception:
    _LOADING_GIF = Path()
_RAW_LOADING_FRAMES = None
_SCALED_LOADING_FRAMES = {}


def _raw_loading_frames():
    '''整个进程只解码一次加载 GIF，所有加载遮罩共享同一组帧。'''

    global _RAW_LOADING_FRAMES
    if _RAW_LOADING_FRAMES is not None:
        return _RAW_LOADING_FRAMES
    frames = []
    try:
        movie = QMovie(str(_LOADING_GIF))
        movie.setCacheMode(QMovie.CacheAll)
        if movie.isValid():
            movie.start()
            for index in range(max(1, movie.frameCount())):
                if not movie.jumpToFrame(index):
                    continue
                pix = movie.currentPixmap()
                if not pix.isNull():
                    frames.append(pix)
            movie.stop()
    except Exception:
        frames = []
    if not frames:
        frames = _programmatic_loading_frames()
    _RAW_LOADING_FRAMES = frames
    return frames


def _programmatic_loading_frames():
    try:
        frames = []
        accent = QColor('#88DDDD')
        side = 84
        for index in range(12):
            pixmap = QPixmap(side, side)
            pixmap.fill(Qt.transparent)
            painter = QPainter(pixmap)
            painter.setRenderHint(QPainter.Antialiasing, True)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(136, 221, 221, 34))
            painter.drawEllipse(10, 10, side - 20, side - 20)
            pen = QPen(accent, 7, Qt.SolidLine, Qt.RoundCap)
            painter.setPen(pen)
            start_angle = int((index * 30) * 16)
            painter.drawArc(14, 14, side - 28, side - 28, start_angle, 90 * 16)
            painter.end()
            frames.append(pixmap)
        return frames
    except Exception:
        return []


def _error_pixmap(size=64):
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor('#e0443e'))
    painter.drawEllipse(2, 2, size - 4, size - 4)
    pen = QPen(QColor('#ffffff'), max(3.0, size * 0.11))
    pen.setCapStyle(Qt.RoundCap)
    painter.setPen(pen)
    margin = size * 0.29
    painter.drawLine(int(margin), int(margin), int(size - margin), int(size - margin))
    painter.drawLine(int(size - margin), int(margin), int(margin), int(size - margin))
    painter.end()
    return pixmap


class _SmoothIconLabel(QWidget):
    '''用 60fps 交叉淡化播放原加载图标的每一帧，避免 GIF 3.7fps 的卡顿。'''

    FRAME_MS = 270

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frames = []
        self._frame_key = None
        self._error = None
        self._clock = QElapsedTimer()
        self._running = False
        self._window = None
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(frame_interval_ms(self))
        self._timer.timeout.connect(self._frame_tick)
        self._rate_watcher = RefreshRateWatcher(self, parent=self)
        self._rate_watcher.interval_changed.connect(self._on_frame_interval)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFixedSize(84, 84)

    def _ensure_frames(self):
        try:
            dpr = max(1.0, float(self.devicePixelRatioF()))
        except Exception:
            dpr = 1.0
        dpr = round(dpr, 2)
        key = (dpr, self.width(), self.height())
        if self._frame_key == key and self._frames:
            return
        frames = _SCALED_LOADING_FRAMES.get(key)
        if frames is None:
            raw = _raw_loading_frames()
            side = max(
                1, int(round(min(self.width(), self.height()) * dpr))
            )
            frames = []
            for pix in raw:
                scaled = pix.scaled(
                    side, side, Qt.KeepAspectRatio,
                    Qt.SmoothTransformation,
                )
                scaled.setDevicePixelRatio(dpr)
                frames.append(scaled)
            _SCALED_LOADING_FRAMES[key] = frames
        self._frames = frames
        self._frame_key = key

    def _on_frame_interval(self, interval):
        interval = max(1, int(interval))
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)

    def _start_animation(self):
        self._ensure_frames()
        if not self._frames:
            return
        self._timer.setInterval(frame_interval_ms(self))
        self._rate_watcher.start()
        self._timer.start()

    def _stop_animation(self):
        self._timer.stop()
        self._rate_watcher.stop()

    def _frame_tick(self):
        try:
            if not self.isVisible() or self.window().isMinimized():
                self._stop_animation()
                return
        except (RuntimeError, AttributeError):
            pass
        self.update()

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
        if obj is self._window and event.type() == QEvent.WindowStateChange:
            try:
                minimized = obj.isMinimized()
            except (RuntimeError, AttributeError):
                minimized = False
            if minimized:
                self._stop_animation()
            elif self._running:
                self._start_animation()
        return super().eventFilter(obj, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._watch_window()
        if self._running:
            self._start_animation()

    def hideEvent(self, event):
        self._stop_animation()
        super().hideEvent(event)

    def start(self):
        self._error = None
        self._running = True
        self._ensure_frames()
        if self._frames and not self._timer.isActive():
            self._clock.start()
            self._start_animation()
        self.update()

    def stop(self):
        self._running = False
        self._stop_animation()
        self._error = None
        self.update()

    def show_error(self, pixmap):
        self._running = False
        self._stop_animation()
        self._error = pixmap
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        if self._error is not None and not self._error.isNull():
            side = min(self.width(), self.height())
            pix = self._error.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            painter.drawPixmap(
                (self.width() - pix.width()) // 2,
                (self.height() - pix.height()) // 2,
                pix,
            )
            return
        count = len(self._frames)
        if count == 0:
            return
        position = self._clock.elapsed() / float(self.FRAME_MS)
        index = int(position) % count
        fraction = position - int(position)
        # 两帧交叉淡化；帧已按设备像素比预缩放，绘制时不再每帧缩放。
        def draw_frame(pix):
            dpr = max(1.0, float(pix.devicePixelRatio() or 1.0))
            width = pix.width() / dpr
            height = pix.height() / dpr
            x = int(round((self.width() - width) / 2.0))
            y = int(round((self.height() - height) / 2.0))
            painter.drawPixmap(x, y, pix)

        painter.setOpacity(1.0 - fraction)
        draw_frame(self._frames[index])
        if fraction > 0.0:
            painter.setOpacity(fraction)
            draw_frame(self._frames[(index + 1) % count])
        painter.end()


class LoadingOverlay(QWidget):
    '''覆盖在页面/列表上的加载卡片，支持进度、循环动画和失败状态。'''

    hidden = Signal()
    retry_requested = Signal()

    def __init__(self, parent=None, *, block_input=True):
        super().__init__(parent)
        self._host = None
        self._mode = 'idle'
        self._block_input = bool(block_input)
        self._reason = ''
        self._percent = 0
        self._auto_max = 90
        self._label_text = '正在加载'
        self._theme_key = None
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.setAttribute(Qt.WA_NoMousePropagation, True)
        self.setProperty('_theme_ignore', True)
        if not self._block_input:
            self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch(1)
        middle = QHBoxLayout()
        middle.addStretch(1)
        self.card = QFrame()
        self.card.setObjectName('LoadingCard')
        self.card.setFixedSize(250, 176)
        self.card.setProperty('_theme_ignore', True)
        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(18, 14, 18, 16)
        card_layout.setSpacing(7)
        self.media = QFrame()
        self.media.setObjectName('LoadingMedia')
        self.media.setFixedSize(94, 94)
        self.media.setProperty('_theme_ignore', True)
        media_layout = QVBoxLayout(self.media)
        media_layout.setContentsMargins(4, 4, 4, 4)
        media_layout.setAlignment(Qt.AlignCenter)
        self.image_label = _SmoothIconLabel()
        self.image_label.setProperty('_theme_ignore', True)
        media_layout.addWidget(self.image_label)
        card_layout.addWidget(self.media, 0, Qt.AlignHCenter)
        self.status_label = QLabel('正在加载 - 0%')
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setFont(ui_font(13, 500))
        self.status_label.setProperty('_theme_ignore', True)
        card_layout.addWidget(self.status_label)
        self.retry_btn = QPushButton('重试')
        self.retry_btn.setProperty('_theme_ignore', True)
        self.retry_btn.setStyleSheet(
            'QPushButton { background:#90D9D9; color:#122828; border:none;'
            ' border-radius:6px; padding:5px 18px; font-weight:700; }'
            'QPushButton:hover { background:#78CACA; }'
        )
        self.retry_btn.clicked.connect(self.retry_requested.emit)
        self.retry_btn.hide()
        card_layout.addWidget(self.retry_btn, 0, Qt.AlignHCenter)
        middle.addWidget(self.card)
        middle.addStretch(1)
        outer.addLayout(middle)
        outer.addStretch(1)

        self._display_percent = 0.0
        self._finish_effect = None
        self._finish_anim = None
        self._progress_anim = QVariantAnimation(self)
        self._progress_anim.setDuration(220)
        self._progress_anim.setEasingCurve(QEasingCurve.OutCubic)
        self._progress_anim.valueChanged.connect(self._on_progress_value)
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(140)
        self._auto_timer.timeout.connect(self._tick_auto)
        self._error_timer = QTimer(self)
        self._error_timer.setSingleShot(True)
        self._error_timer.timeout.connect(self._show_error_toast)
        self._apply_theme()
        self.hide()

    # ---------- 挂载与尺寸 ----------
    def attach_to(self, host):
        if self._host is host:
            return
        if self._host is not None:
            try:
                self._host.removeEventFilter(self)
            except (RuntimeError, AttributeError):
                pass
        self._host = host
        self.setParent(host)
        host.installEventFilter(self)
        self.setGeometry(host.rect())
        self.raise_()
        self.hide()

    def eventFilter(self, obj, event):
        if obj is self._host and event.type() in (QEvent.Resize, QEvent.Show):
            try:
                self.setGeometry(self._host.rect())
                if event.type() == QEvent.Show and self.isVisible():
                    self.raise_()
            except RuntimeError:
                pass
        return super().eventFilter(obj, event)

    # ---------- 主题 ----------
    def set_light(self, light):
        # ThemeManager 会在切换主题时显式调用；不依赖不同平台下是否
        # 能收到 PaletteChange/StyleChange 事件。
        self._apply_theme()

    def changeEvent(self, event):
        if event.type() in (QEvent.PaletteChange, QEvent.StyleChange):
            self._apply_theme()
        super().changeEvent(event)

    def _is_light(self):
        try:
            palette = QApplication.palette()
            return palette.color(QPalette.Window).lightness() > 128
        except Exception:
            return True

    def _apply_theme(self):
        light = self._is_light()
        theme_key = (bool(light), self._mode == 'error')
        if getattr(self, '_theme_key', None) == theme_key:
            return
        self._theme_key = theme_key
        if light:
            card_bg = '#ffffff'
            card_border = 'rgba(0,0,0,0.09)'
            text = '#1b1b1b'
        else:
            card_bg = '#20232b'
            card_border = 'rgba(255,255,255,0.12)'
            text = '#f0f1f3'
        self.card.setStyleSheet(
            f'QFrame#LoadingCard {{ background:{card_bg}; border:1px solid {card_border};'
            ' border-radius:14px; }'
            f'QFrame#LoadingCard QLabel {{ color:{text}; background:transparent; border:none; }}'
            'QFrame#LoadingMedia { background:transparent; border:none; }'
        )
        if self._mode == 'error':
            self.status_label.setStyleSheet(
                'color:#ff5a5a; background:transparent; border:none;'
            )
        else:
            self.status_label.setStyleSheet(
                f'color:{text}; background:transparent; border:none;'
            )

    # ---------- 状态 ----------
    def _clear_finish_fade(self):
        anim = self._finish_anim
        effect = self._finish_effect
        self._finish_anim = None
        self._finish_effect = None
        if anim is not None:
            try:
                anim.stop()
                anim.deleteLater()
            except RuntimeError:
                pass
        if effect is not None:
            try:
                if self.card.graphicsEffect() is effect:
                    self.card.setGraphicsEffect(None)
            except RuntimeError:
                pass

    def start(self, text='正在加载', percent=0, *, auto=False, auto_max=90):
        self._clear_finish_fade()
        self._mode = 'loading'
        self._reason = ''
        self._label_text = str(text or '正在加载').strip() or '正在加载'
        self._percent = max(0, min(100, int(percent or 0)))
        self._auto_max = max(1, min(99, int(auto_max)))
        self._error_timer.stop()
        self._auto_timer.stop()
        self._progress_anim.stop()
        self._display_percent = float(self._percent)
        self.retry_btn.hide()
        self.card.setFixedSize(250, 176)
        self.media.show()
        self.image_label.start()
        self.status_label.setText(
            f'{self._label_text} - {self._percent}%'
        )
        self._apply_theme()
        if self._host is not None:
            self.setGeometry(self._host.rect())
        self.show()
        self.raise_()
        if auto:
            self._auto_timer.start()

    def start_auto(self, text='正在加载', max_percent=90):
        self.start(text, 0, auto=True, auto_max=max_percent)

    def set_text(self, text):
        if self._mode != 'loading':
            return
        self._label_text = str(text or '正在加载').strip() or '正在加载'
        try:
            self.status_label.setText(self._label_text)
        except RuntimeError:
            pass

    def is_loading(self):
        return self._mode == 'loading'

    def is_error(self):
        return self._mode == 'error'

    def set_progress(self, percent):
        if self._mode != 'loading':
            return
        try:
            value = int(percent)
        except (TypeError, ValueError):
            return
        value = max(0, min(100, value))
        if value < self._percent:
            value = self._percent
        self._percent = value
        self._animate_progress(value)

    def _on_progress_value(self, value):
        try:
            self._display_percent = float(value)
        except (TypeError, ValueError):
            return
        self.status_label.setText(
            f'{self._label_text} - {int(round(self._display_percent))}%'
        )

    def _animate_progress(self, target, duration=220):
        target = max(0, min(100, int(target)))
        if target <= self._display_percent + 0.05:
            self._display_percent = max(self._display_percent, float(target))
            self._on_progress_value(self._display_percent)
            return
        self._progress_anim.stop()
        self._progress_anim.setDuration(int(duration))
        self._progress_anim.setStartValue(float(self._display_percent))
        self._progress_anim.setEndValue(float(target))
        self._progress_anim.start()

    def _tick_auto(self):
        if self._mode != 'loading':
            self._auto_timer.stop()
            return
        if self._percent >= self._auto_max:
            self._auto_timer.stop()
            return
        remaining = self._auto_max - self._percent
        step = max(1, int(remaining * 0.08))
        self.set_progress(self._percent + step)

    def finish(self):
        if self._mode == 'error':
            return
        if self._mode == 'finishing':
            return
        self._mode = 'finishing'
        self._auto_timer.stop()
        self._error_timer.stop()
        self._percent = 100
        try:
            self.raise_()
        except RuntimeError:
            pass
        self._animate_progress(100, 160)
        QTimer.singleShot(80, self._fade_out_after_finish)

    def _fade_out_after_finish(self):
        if self._mode != 'finishing':
            return
        try:
            effect = QGraphicsOpacityEffect(self.card)
            effect.setOpacity(1.0)
            self.card.setGraphicsEffect(effect)
            anim = QPropertyAnimation(effect, b'opacity', self)
            anim.setDuration(130)
            anim.setStartValue(1.0)
            anim.setEndValue(0.0)
            anim.setEasingCurve(QEasingCurve.OutCubic)
            anim.finished.connect(self._hide_after_finish)
            self._finish_effect = effect
            self._finish_anim = anim
            anim.start()
        except Exception:
            self._hide_after_finish()

    def _hide_after_finish(self):
        if self._mode != 'finishing':
            return
        self._mode = 'idle'
        self._progress_anim.stop()
        self.image_label.stop()
        self._display_percent = 100.0
        self.status_label.setText('正在加载 - 100%')
        self._clear_finish_fade()
        self.hide()
        self.hidden.emit()

    def fail(self, reason=''):
        self._mode = 'error'
        self._reason = str(reason or '').strip() or '请检查网络后重试'
        self._auto_timer.stop()
        self._progress_anim.stop()
        self.image_label.show_error(_error_pixmap(58))
        self.status_label.setText('加载失败！')
        self.retry_btn.show()
        self.card.setFixedSize(250, 212)
        self._apply_theme()
        if self._host is not None:
            self.setGeometry(self._host.rect())
        self.show()
        self.raise_()
        self._error_timer.start(650)

    def _show_error_toast(self):
        if self._mode != 'error' or not self.isVisible():
            return
        show_toast(f'加载失败：{self._reason}', 'error', self._host or self.window())

    def stop(self):
        self._mode = 'idle'
        self._clear_finish_fade()
        self.retry_btn.hide()
        self.card.setFixedSize(250, 176)
        self._auto_timer.stop()
        self._error_timer.stop()
        self._progress_anim.stop()
        self.image_label.stop()
        self.hide()

    # ---------- 输入拦截 ----------
    def mousePressEvent(self, event):
        if self._block_input:
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if self._mode == 'error':
            self.retry_requested.emit()
            event.accept()
            return
        if self._block_input:
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if self._block_input:
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        if self._block_input:
            event.accept()
            return
        super().wheelEvent(event)
