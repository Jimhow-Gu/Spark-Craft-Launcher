'''全局平滑滚轮：列表、表格和滚动页面使用缓动动画滚动。'''

from __future__ import annotations

from PySide6.QtCore import (
    QEasingCurve, QEvent, QObject, QPropertyAnimation, Qt,
)
from PySide6.QtWidgets import (
    QAbstractItemView, QAbstractScrollArea, QComboBox, QScrollBar, QSlider,
    QWidget,
)


class SmoothScroller(QObject):
    """拦截滚轮事件，将步进转换为带缓出的平滑滚动动画。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        # id(area) -> {'area', 'bar', 'anim', 'target'}
        self._states = {}
        self._destroy_hooks = set()

    def _forget(self, key):
        state = self._states.pop(key, None)
        if state is None:
            return
        anim = state.get('anim')
        if anim is not None:
            try:
                anim.stop()
                anim.deleteLater()
            except RuntimeError:
                pass

    def _watch_destroyed(self, area):
        key = id(area)
        if key in self._destroy_hooks:
            return
        self._destroy_hooks.add(key)

        def on_destroyed(*_args, area_key=key):
            self._destroy_hooks.discard(area_key)
            self._forget(area_key)

        try:
            area.destroyed.connect(on_destroyed)
        except (AttributeError, RuntimeError):
            pass

    @staticmethod
    def _area_for(obj):
        widget = obj if isinstance(obj, QWidget) else None
        while widget is not None:
            if isinstance(widget, (QComboBox, QSlider)):
                return None
            if isinstance(widget, QAbstractScrollArea):
                return widget
            widget = widget.parentWidget()
        return None

    def eventFilter(self, obj, event):
        if event.type() != QEvent.Wheel:
            return False
        if isinstance(obj, (QComboBox, QSlider, QScrollBar)):
            return False
        area = self._area_for(obj)
        if area is None:
            return False
        try:
            pixel = event.pixelDelta()
            angle = event.angleDelta()
            use_horizontal = (
                abs(angle.x()) > abs(angle.y())
                or abs(pixel.x()) > abs(pixel.y())
                or bool(event.modifiers() & Qt.ShiftModifier)
            )
            if use_horizontal:
                bar = area.horizontalScrollBar()
            else:
                bar = area.verticalScrollBar()
            if bar is None or bar.maximum() <= bar.minimum():
                bar = (
                    area.horizontalScrollBar()
                    if not use_horizontal else area.verticalScrollBar()
                )
            if bar is None or bar.maximum() <= bar.minimum():
                return False
            if isinstance(area, QAbstractItemView):
                if use_horizontal:
                    if area.horizontalScrollMode() != QAbstractItemView.ScrollPerPixel:
                        area.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
                elif area.verticalScrollMode() != QAbstractItemView.ScrollPerPixel:
                    area.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
            if use_horizontal:
                pixel_delta = pixel.x()
                angle_delta = angle.x()
            else:
                pixel_delta = pixel.y()
                angle_delta = angle.y()
            if pixel_delta:
                step = int(-pixel_delta * 1.15)
            elif angle_delta:
                # 一个普通滚轮刻度约 78px，连续滚动叠加到目标位置。
                step = int(-angle_delta * 0.65)
            else:
                return False
            if not step:
                step = -1 if (pixel_delta or angle_delta) > 0 else 1

            key = id(area)
            state = self._states.get(key)
            if state is not None:
                base = int(state.get('target', bar.value()))
                old_anim = state.get('anim')
                if old_anim is not None:
                    try:
                        old_anim.stop()
                        old_anim.deleteLater()
                    except RuntimeError:
                        pass
                    state['anim'] = None
            else:
                base = int(bar.value())
            target = max(bar.minimum(), min(bar.maximum(), base + step))
            if target == bar.value() and target == base:
                self._states.pop(key, None)
                return True
            distance = abs(target - int(bar.value()))
            duration = max(170, min(430, int(160 + distance * 1.05)))
            anim = QPropertyAnimation(bar, b'value', self)
            anim.setDuration(duration)
            anim.setStartValue(bar.value())
            anim.setEndValue(target)
            anim.setEasingCurve(QEasingCurve.OutQuint)
            self._states[key] = {
                'area': area,
                'bar': bar,
                'anim': anim,
                'target': target,
            }
            self._watch_destroyed(area)

            def finish(area_key=key, animation=anim):
                current = self._states.get(area_key)
                if current is not None and current.get('anim') is animation:
                    self._states.pop(area_key, None)
                try:
                    animation.deleteLater()
                except RuntimeError:
                    pass

            anim.finished.connect(finish)
            anim.start()
            return True
        except Exception:
            return False


__all__ = ['SmoothScroller']
