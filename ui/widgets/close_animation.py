'''Windows 风格关闭窗口动画：窗口轻缩并渐隐。

关闭前先抓取窗口画面作为顶层覆盖层，真实窗口随即隐藏，覆盖层在
约 170ms 内从原尺寸缩到 94% 并淡出；动画结束后再执行落盘/释放资源
与退出流程，避免关闭瞬间桌面直接“啪”一下切走。
'''

from __future__ import annotations

import os

from PySide6.QtCore import (
    QEasingCurve, QObject, QRectF, QVariantAnimation,
)
from PySide6.QtWidgets import QApplication

from ui.widgets.minimize_animation import MinimizeOverlay, _present_overlay

DURATION_MS = 170
END_SCALE = 0.94


def close_animation_frame(start_rect, progress):
    '''按进度返回关闭动画的矩形与透明度（0→1）。'''

    t = max(0.0, min(1.0, float(progress)))
    scaled = 1.0 - (1.0 - END_SCALE) * (1.0 - (1.0 - t) ** 3)
    base = QRectF(start_rect)
    center = base.center()
    width = base.width() * scaled
    height = base.height() * scaled
    frame = QRectF(
        center.x() - width / 2.0,
        center.y() - height / 2.0,
        width,
        height,
    )
    opacity = 1.0 - t
    return frame, opacity


class CloseWindowAnimator(QObject):
    '''管理关闭覆盖层与动画；start() 返回是否已启动动画。'''

    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._overlay = None
        self._anim = None
        self._callback = None
        self._active = False
        self._hid_window = False
        self._present_timer = None
        self._paint_token = 0

    def is_active(self):
        return self._active

    @staticmethod
    def _disabled():
        return bool(
            os.environ.get('SCL_DISABLE_CLOSE_ANIMATION')
            or QApplication.platformName() == 'offscreen'
        )

    def start(self, finalize_callback=None):
        if self._active:
            return False
        if self._disabled():
            return False
        try:
            window = self._window
            if window is None or not window.isVisible() or window.isMinimized():
                return False
            geometry = QRectF(window.geometry())
            pixmap = window.grab()
            if pixmap.isNull() or geometry.width() <= 1 or geometry.height() <= 1:
                return False
        except Exception:
            return False
        try:
            overlay = MinimizeOverlay(pixmap, geometry.toAlignedRect())
            animation = QVariantAnimation(self)
            animation.setDuration(DURATION_MS)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.Linear)

            def apply_frame(value):
                try:
                    frame, opacity = close_animation_frame(
                        geometry, float(value)
                    )
                    overlay.set_frame(frame, opacity)
                except (RuntimeError, TypeError, ValueError):
                    pass

            animation.valueChanged.connect(apply_frame)
            animation.finished.connect(self._finish)
            self._overlay = overlay
            self._anim = animation
            self._callback = finalize_callback
            self._active = True
            self._hid_window = False
            self._paint_token += 1
            token = self._paint_token
            overlay.show()
            overlay.raise_()
            overlay.repaint()
            overlay.update()
            # 等覆盖层真正完成首帧绘制后再隐藏真实窗口；否则点击关闭
            # 的瞬间主窗口先隐藏、覆盖层还没上屏，会闪一下桌面。
            self._present_timer = _present_overlay(
                overlay,
                lambda: self._commit_close(token),
                self,
            )
            return True
        except Exception:
            self._cleanup(restore_window=True)
            return False

    def _commit_close(self, token):
        if token != self._paint_token or not self._active:
            return
        self._present_timer = None
        window = self._window
        animation = self._anim
        overlay = self._overlay
        callback = self._callback
        try:
            if window is None or animation is None or overlay is None:
                self._cleanup(restore_window=False)
                if callable(callback):
                    callback()
                return
            if not window.isVisible() or window.isMinimized():
                self._cleanup(restore_window=False)
                if callable(callback):
                    callback()
                return
            overlay.raise_()
            window.hide()
            self._hid_window = True
            animation.start()
        except Exception:
            self._cleanup(restore_window=True)

    def _finish(self):
        callback = self._callback
        self._cleanup(restore_window=False)
        if callable(callback):
            callback()

    def cancel(self):
        animation = self._anim
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
        self._cleanup(restore_window=self._hid_window)

    def _cleanup(self, restore_window: bool = False):
        self._paint_token += 1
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
        self._callback = None
        self._active = False
        window = self._window
        if restore_window and window is not None:
            try:
                window.setWindowOpacity(1.0)
                window.show()
            except Exception:
                pass
        self._hid_window = False
        if overlay is not None:
            try:
                overlay.hide()
                overlay.close()
                overlay.deleteLater()
            except RuntimeError:
                pass


__all__ = [
    'CloseWindowAnimator', 'DURATION_MS', 'END_SCALE',
    'close_animation_frame',
]
