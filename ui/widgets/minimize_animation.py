'''Windows 风格最小化动画：截图覆盖层缩向任务栏并渐隐。

无边框透明窗口直接调用系统最小化时在部分 Windows 配置下会瞬间消失，
因此这里抓取窗口画面作为顶层覆盖层，播放缩向任务栏的 200ms 动画后再
让窗口保持最小化状态。
'''

from __future__ import annotations

import os
import time

from PySide6.QtCore import (
    QEasingCurve, QObject, QPointF, QRect, QRectF, Qt, QTimer,
    QVariantAnimation,
)
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QWidget

DURATION_MS = 200
RESTORE_DURATION_MS = 220
OVERLAY_PRESENT_TIMEOUT_MS = 120


def _present_overlay(overlay, callback, parent, timeout_ms=OVERLAY_PRESENT_TIMEOUT_MS):
    '''等覆盖层完成首帧绘制后再回调，避免主窗口先隐藏闪出桌面。

    show() 之后窗口要等事件循环处理 Expose/Paint 才真正绘制；之前
    直接 repaint() 并不会立刻把内容送到 DWM。这里轮询覆盖层的首次
    绘制标记，画完后再让调用方隐藏/透明化主窗口并启动动画。
    '''

    timer = QTimer(parent)
    timer.setInterval(2)
    deadline = time.monotonic() + max(1, int(timeout_ms)) / 1000.0
    fired = False

    def finish():
        nonlocal fired
        if fired:
            return
        fired = True
        try:
            timer.stop()
            timer.deleteLater()
        except RuntimeError:
            pass
        QTimer.singleShot(0, callback)

    def check():
        if fired:
            return
        try:
            if not timer.isActive():
                return
            painted = bool(getattr(overlay, '_painted', True))
        except RuntimeError:
            return
        except Exception:
            painted = True
        if painted or time.monotonic() >= deadline:
            finish()

    timer.timeout.connect(check)
    timer.start()
    QTimer.singleShot(0, check)
    return timer


def minimize_animation_rects(start_rect, screen_rect, available_rect=None):
    '''计算最小化动画的起始矩形、结束矩形和任务栏方向目标点。'''

    start = QRectF(start_rect)
    screen = QRectF(screen_rect)
    avail = QRectF(available_rect) if available_rect is not None else QRectF(screen_rect)
    cx = start.center().x()
    cy = start.center().y()
    # 任务栏占据屏幕与可用区域之间的边缘；动画终点落在该边缘的中点。
    if avail.bottom() + 0.5 < screen.bottom():
        target = QPointF(cx, (avail.bottom() + screen.bottom()) / 2.0)
    elif avail.top() > screen.top() + 0.5:
        target = QPointF(cx, (avail.top() + screen.top()) / 2.0)
    elif avail.left() > screen.left() + 0.5:
        target = QPointF((avail.left() + screen.left()) / 2.0, cy)
    elif avail.right() + 0.5 < screen.right():
        target = QPointF((avail.right() + screen.right()) / 2.0, cy)
    else:
        # 没有可见任务栏（自动隐藏或全屏）时缩向屏幕底部中心附近。
        target = QPointF(cx, screen.bottom() - max(8.0, screen.height() * 0.012))
    aspect = start.width() / start.height() if start.height() > 0 else 1.0
    end_w = max(28.0, min(88.0, start.width() * 0.075))
    end_h = end_w / aspect if aspect > 0 else end_w
    end = QRectF(
        target.x() - end_w / 2.0,
        target.y() - end_h / 2.0,
        end_w,
        end_h,
    )
    return start, end, target


class MinimizeOverlay(QWidget):
    '''显示窗口截图的临时透明顶层窗口。'''

    def __init__(self, pixmap, start_rect):
        flags = (
            Qt.Tool
            | Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.WindowTransparentForInput
            | Qt.NoDropShadowWindowHint
        )
        super().__init__(None, flags)
        self._pixmap = pixmap
        self._opacity = 1.0
        self._painted = False
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setGeometry(QRectF(start_rect).toAlignedRect())

    def set_frame(self, rect, opacity):
        self._opacity = max(0.0, min(1.0, float(opacity)))
        aligned = QRectF(rect).toAlignedRect()
        if aligned.isValid() and aligned != self.geometry():
            self.setGeometry(aligned)
        self.update()

    def paintEvent(self, event):
        if self._pixmap.isNull() or self._opacity <= 0.0:
            self._painted = True
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.setOpacity(self._opacity)
        painter.drawPixmap(self.rect(), self._pixmap)
        painter.end()
        self._painted = True


class MinimizeAnimator(QObject):
    '''管理最小化覆盖层与动画；start() 返回是否已启动动画。'''

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._overlay = None
        self._anim = None
        self._active = False
        self._mode = ''
        self._last_pixmap = None
        self._last_geometry = None
        self._present_timer = None
        self._paint_token = 0
        self._pending_minimize = None
        self._system_hidden = False

    def is_active(self):
        return self._active

    def is_restoring(self):
        return self._active and self._mode == 'restore'

    @staticmethod
    def _disabled():
        return bool(
            os.environ.get('SCL_DISABLE_MINIMIZE_ANIMATION')
            or QApplication.platformName() == 'offscreen'
        )

    def start(self, minimize_callback):
        if self._active:
            return False
        if self._disabled():
            return False
        try:
            window = self._window
            if window is None or not window.isVisible() or window.isMinimized():
                return False
            pixmap = window.grab()
            if pixmap.isNull():
                return False
            screen = window.screen() or QApplication.primaryScreen()
            if screen is None:
                return False
            geometry = window.geometry()
            start_rect, end_rect, _target = minimize_animation_rects(
                geometry,
                screen.geometry(),
                screen.availableGeometry(),
            )
        except Exception:
            return False
        try:
            self._last_pixmap = pixmap
            self._last_geometry = QRect(geometry)
            overlay = MinimizeOverlay(pixmap, start_rect)
            animation = QVariantAnimation(self)
            animation.setDuration(DURATION_MS)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.InCubic)

            def apply_frame(value):
                try:
                    t = max(0.0, min(1.0, float(value)))
                    center = QPointF(
                        start_rect.center().x()
                        + (end_rect.center().x() - start_rect.center().x()) * t,
                        start_rect.center().y()
                        + (end_rect.center().y() - start_rect.center().y()) * t,
                    )
                    width = start_rect.width() + (
                        end_rect.width() - start_rect.width()
                    ) * t
                    height = start_rect.height() + (
                        end_rect.height() - start_rect.height()
                    ) * t
                    frame = QRectF(
                        center.x() - width / 2.0,
                        center.y() - height / 2.0,
                        width,
                        height,
                    )
                    fade_start = 0.58
                    if t > fade_start:
                        opacity = 1.0 - (t - fade_start) / (1.0 - fade_start)
                    else:
                        opacity = 1.0
                    overlay.set_frame(frame, opacity)
                except RuntimeError:
                    pass

            animation.valueChanged.connect(apply_frame)
            animation.finished.connect(self._finish)
            self._overlay = overlay
            self._anim = animation
            self._mode = 'minimize'
            self._active = True
            self._pending_minimize = minimize_callback
            self._paint_token += 1
            token = self._paint_token
            overlay.show()
            overlay.raise_()
            overlay.repaint()
            overlay.update()
            # 等覆盖层真正完成首帧绘制再最小化主窗口，避免点击时
            # 主窗口先消失、覆盖层还没显示导致桌面闪一下。
            self._present_timer = _present_overlay(
                overlay,
                lambda: self._commit_minimize(token),
                self,
            )
            return True
        except Exception:
            self._cleanup()
            return False

    def _commit_minimize(self, token):
        if (
            token != self._paint_token
            or not self._active
            or self._mode != 'minimize'
        ):
            return
        self._present_timer = None
        window = self._window
        animation = self._anim
        overlay = self._overlay
        callback = self._pending_minimize
        self._pending_minimize = None
        try:
            if window is None or animation is None or overlay is None:
                self._cleanup()
                return
            if not window.isVisible() or window.isMinimized():
                self._cleanup()
                return
            overlay.raise_()
            # 最小化前把真实窗口设为透明并一直保持到恢复动画结束：
            # 从任务栏恢复时系统先显示窗口，若仍是不透明就会在桌面闪
            # 一帧，然后才被覆盖层/恢复动画接管。
            try:
                window.setWindowOpacity(0.0)
            except Exception:
                pass
            if callable(callback):
                callback()
            if not self._active or self._anim is not animation:
                return
            animation.start()
        except Exception:
            self._cleanup()

    def start_system_minimize_animation(self):
        """系统/Win+D 已把窗口最小化后，补播缩向任务栏动画。"""

        if self._active:
            return False
        if self._disabled():
            return False
        try:
            window = self._window
            if window is None:
                return False
            geometry = QRect(window.geometry())
            if geometry.width() <= 1 or geometry.height() <= 1:
                return False
            pixmap = (
                self._last_pixmap
                if (
                    self._last_pixmap is not None
                    and not self._last_pixmap.isNull()
                    and self._last_geometry == geometry
                )
                else None
            )
            if pixmap is None or pixmap.isNull():
                pixmap = window.grab()
            if pixmap.isNull():
                return False
            screen = window.screen() or QApplication.primaryScreen()
            if screen is None:
                return False
            start_rect, end_rect, _target = minimize_animation_rects(
                geometry,
                screen.geometry(),
                screen.availableGeometry(),
            )
        except Exception:
            return False
        try:
            overlay = MinimizeOverlay(pixmap, start_rect)
            animation = QVariantAnimation(self)
            animation.setDuration(DURATION_MS)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.InCubic)

            def apply_frame(value):
                try:
                    t = max(0.0, min(1.0, float(value)))
                    center = QPointF(
                        start_rect.center().x()
                        + (end_rect.center().x() - start_rect.center().x()) * t,
                        start_rect.center().y()
                        + (end_rect.center().y() - start_rect.center().y()) * t,
                    )
                    width = start_rect.width() + (
                        end_rect.width() - start_rect.width()
                    ) * t
                    height = start_rect.height() + (
                        end_rect.height() - start_rect.height()
                    ) * t
                    frame = QRectF(
                        center.x() - width / 2.0,
                        center.y() - height / 2.0,
                        width,
                        height,
                    )
                    fade_start = 0.58
                    if t > fade_start:
                        opacity = 1.0 - (t - fade_start) / (1.0 - fade_start)
                    else:
                        opacity = 1.0
                    overlay.set_frame(frame, opacity)
                except RuntimeError:
                    pass

            animation.valueChanged.connect(apply_frame)
            animation.finished.connect(self._finish)
            self._last_pixmap = pixmap
            self._last_geometry = geometry
            self._overlay = overlay
            self._anim = animation
            self._mode = 'minimize'
            self._active = True
            self._pending_minimize = None
            self._system_hidden = True
            self._paint_token += 1
            overlay.show()
            overlay.raise_()
            overlay.update()
            animation.start()
            return True
        except Exception:
            self._cleanup()
            return False

    def start_restore(self):
        '''从任务栏恢复时，将截图从任务栏位置展开到窗口实际大小。'''

        if self._active:
            return False
        if self._disabled():
            return False
        try:
            window = self._window
            if window is None or window.isMinimized() or not window.isVisible():
                return False
            geometry = window.geometry()
            pixmap = None
            if (
                self._last_pixmap is not None
                and not self._last_pixmap.isNull()
                and self._last_geometry == geometry
            ):
                pixmap = self._last_pixmap
            if pixmap is None or pixmap.isNull():
                pixmap = window.grab()
            if pixmap.isNull():
                return False
            screen = window.screen() or QApplication.primaryScreen()
            if screen is None:
                return False
            full_rect, small_rect, _target = minimize_animation_rects(
                geometry,
                screen.geometry(),
                screen.availableGeometry(),
            )
            start_rect = small_rect
            end_rect = full_rect
        except Exception:
            return False
        try:
            overlay = MinimizeOverlay(pixmap, start_rect)
            overlay.set_frame(start_rect, 1.0)
            animation = QVariantAnimation(self)
            animation.setDuration(RESTORE_DURATION_MS)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.OutCubic)

            def apply_frame(value):
                try:
                    t = max(0.0, min(1.0, float(value)))
                    center = QPointF(
                        start_rect.center().x()
                        + (end_rect.center().x() - start_rect.center().x()) * t,
                        start_rect.center().y()
                        + (end_rect.center().y() - start_rect.center().y()) * t,
                    )
                    width = start_rect.width() + (
                        end_rect.width() - start_rect.width()
                    ) * t
                    height = start_rect.height() + (
                        end_rect.height() - start_rect.height()
                    ) * t
                    frame = QRectF(
                        center.x() - width / 2.0,
                        center.y() - height / 2.0,
                        width,
                        height,
                    )
                    overlay.set_frame(frame, 1.0)
                except RuntimeError:
                    pass

            animation.valueChanged.connect(apply_frame)
            animation.finished.connect(self._finish)
            self._overlay = overlay
            self._anim = animation
            self._mode = 'restore'
            self._active = True
            overlay.show()
            overlay.raise_()
            # 覆盖层先完成绘制再隐藏真实窗口，避免恢复时露出桌面一帧。
            overlay.repaint()
            try:
                window.setWindowOpacity(0.0)
            except Exception:
                pass
            animation.start()
            return True
        except Exception:
            self._cleanup()
            return False

    def _finish(self):
        self._cleanup()

    def cancel(self, keep_hidden: bool = False):
        animation = self._anim
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
        self._cleanup(keep_hidden=keep_hidden)

    def _cleanup(self, keep_hidden: bool = False):
        mode = self._mode
        self._mode = ''
        self._paint_token += 1
        self._pending_minimize = None
        timer = self._present_timer
        self._present_timer = None
        if timer is not None:
            try:
                timer.stop()
                timer.deleteLater()
            except RuntimeError:
                pass
        animation = self._anim
        self._anim = None
        if animation is not None:
            try:
                animation.deleteLater()
            except RuntimeError:
                pass
        overlay = self._overlay
        self._overlay = None
        self._active = False
        window = self._window
        if mode == 'restore':
            if window is not None:
                try:
                    # 先恢复真实窗口再撤掉覆盖层，避免中间出现透明帧；
                    # 若动画途中又被最小化，则继续保持透明防止恢复闪烁。
                    if not window.isMinimized():
                        window.setWindowOpacity(1.0)
                except Exception:
                    pass
            self._last_pixmap = None
            self._last_geometry = None
        elif mode == 'minimize' and window is not None:
            try:
                # 真实窗口保持最小化/隐藏时透明度维持 0，等恢复动画接管；
                # 动画被取消但窗口仍在桌面时恢复不透明，避免窗口消失。
                if (
                    not keep_hidden
                    and not self._system_hidden
                    and not window.isMinimized()
                ):
                    window.setWindowOpacity(1.0)
            except Exception:
                pass
        self._system_hidden = False
        if overlay is not None:
            try:
                overlay.hide()
                overlay.close()
                overlay.deleteLater()
            except RuntimeError:
                pass


__all__ = [
    'DURATION_MS', 'MinimizeAnimator', 'MinimizeOverlay',
    'OVERLAY_PRESENT_TIMEOUT_MS', 'RESTORE_DURATION_MS',
    '_present_overlay', 'minimize_animation_rects',
]
