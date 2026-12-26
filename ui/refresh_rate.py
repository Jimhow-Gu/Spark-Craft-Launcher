'''动画刷新率工具：动态跟随全部显示器中的最高刷新率（不设低上限）。'''

from __future__ import annotations

import math

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QWidget

# 只是防御异常值的极值，不再把高刷显示器限制在 120/60/30 FPS。
MAX_FPS = 1000
MIN_FPS = 30
DEFAULT_HZ = 60.0
POLL_INTERVAL_MS = 500


def _valid_hz(value) -> float:
    try:
        hz = float(value)
    except (TypeError, ValueError):
        return DEFAULT_HZ
    if not math.isfinite(hz) or hz <= 0:
        return DEFAULT_HZ
    return hz


def highest_refresh_rate(screens=None) -> float:
    '''返回所有屏幕中的最高刷新率；无效/缺失时回退 60Hz。'''

    if screens is None:
        app = QGuiApplication.instance()
        try:
            screens = list(app.screens()) if app is not None else []
        except Exception:
            screens = []
    rates = []
    for screen in screens or ():
        try:
            hz = float(screen.refreshRate())
        except (TypeError, ValueError, RuntimeError, AttributeError):
            continue
        if math.isfinite(hz) and hz > 0:
            rates.append(hz)
    return max(rates) if rates else DEFAULT_HZ


def screen_refresh_rate(_widget: QWidget | None = None) -> float:
    '''返回当前系统全部显示器中的最高刷新率。

    多显示器时取最高值；窗口移动到哪块屏幕不影响动画档位。
    '''

    return highest_refresh_rate()


def _target_from_rate(hz: float, max_fps: int = MAX_FPS) -> float:
    try:
        limit = max(float(MIN_FPS), min(float(max_fps), float(MAX_FPS)))
    except (TypeError, ValueError):
        limit = float(MAX_FPS)
    return min(max(float(hz), float(MIN_FPS)), limit)


def target_refresh_rate(widget: QWidget | None, max_fps: int = MAX_FPS) -> float:
    return _target_from_rate(screen_refresh_rate(widget), max_fps)


def _interval_for_rate(hz: float) -> int:
    # 用 round 取最近整数毫秒，保证 144/165/240Hz 等不会因为 ceil
    # 被压到明显低于显示器上限；Qt 定时器最低 1ms。
    return max(1, int(round(1000.0 / max(1.0, float(hz)))))


def frame_interval_ms(widget: QWidget | None, max_fps: int = MAX_FPS) -> int:
    '''按显示器最高刷新率计算 QTimer 间隔（毫秒）。'''

    return _interval_for_rate(target_refresh_rate(widget, max_fps))


class DisplayRefreshMonitor(QObject):
    '''监听系统显示器刷新率变化：多屏取最高，信号触发 + 定时兜底。'''

    rate_changed = Signal(float)

    def __init__(self):
        super().__init__(None)
        self._app = None
        self._screens = []
        self._rate = highest_refresh_rate()
        self._users = 0
        self._poll = QTimer(self)
        self._poll.setInterval(POLL_INTERVAL_MS)
        self._poll.timeout.connect(self.refresh)

    def refresh_rate(self) -> float:
        return float(self._rate)

    def _on_screens_changed(self, *_args) -> None:
        self.refresh()

    def _on_screen_rate_changed(self, *_args) -> None:
        self.refresh()

    def _disconnect_screen(self, screen) -> None:
        signal = getattr(screen, 'refreshRateChanged', None)
        if signal is None:
            return
        try:
            signal.disconnect(self._on_screen_rate_changed)
        except Exception:
            pass

    def _connect_screen(self, screen) -> None:
        signal = getattr(screen, 'refreshRateChanged', None)
        if signal is None:
            return
        try:
            signal.connect(self._on_screen_rate_changed)
        except Exception:
            pass

    def _ensure_app_signals(self) -> None:
        app = QGuiApplication.instance()
        if app is None:
            return
        if app is not self._app:
            if self._app is not None:
                for old in list(self._screens):
                    self._disconnect_screen(old)
            self._app = app
            self._screens = []
            try:
                app.screenAdded.connect(self._on_screens_changed)
                app.screenRemoved.connect(self._on_screens_changed)
                app.primaryScreenChanged.connect(self._on_screens_changed)
            except Exception:
                pass
        try:
            screens = list(app.screens())
        except Exception:
            screens = []
        current_ids = {id(screen) for screen in screens}
        for old in list(self._screens):
            if id(old) not in current_ids:
                self._disconnect_screen(old)
                self._screens.remove(old)
        bound_ids = {id(screen) for screen in self._screens}
        for screen in screens:
            if id(screen) in bound_ids:
                continue
            self._connect_screen(screen)
            self._screens.append(screen)
            bound_ids.add(id(screen))

    def refresh(self) -> float:
        self._ensure_app_signals()
        app = QGuiApplication.instance()
        try:
            screens = list(app.screens()) if app is not None else []
        except Exception:
            screens = []
        rate = highest_refresh_rate(screens)
        if abs(rate - self._rate) > 0.01:
            self._rate = rate
            self.rate_changed.emit(rate)
        return self._rate

    def acquire(self) -> None:
        self._users += 1
        if self._users == 1:
            self._ensure_app_signals()
            self.refresh()
            self._poll.start()

    def release(self) -> None:
        self._users = max(0, self._users - 1)
        if self._users == 0:
            self._poll.stop()


_display_monitor: DisplayRefreshMonitor | None = None


def display_monitor() -> DisplayRefreshMonitor:
    global _display_monitor
    if _display_monitor is None:
        _display_monitor = DisplayRefreshMonitor()
    return _display_monitor


def current_max_refresh_rate() -> float:
    monitor = _display_monitor
    if monitor is not None:
        return monitor.refresh_rate()
    return screen_refresh_rate()


class RefreshRateWatcher(QObject):
    '''把显示器最高刷新率变化实时同步给动画定时器。'''

    interval_changed = Signal(int)

    def __init__(self, widget: QWidget, max_fps: int = MAX_FPS, parent=None):
        super().__init__(parent if parent is not None else widget)
        self._widget = widget
        self._max_fps = int(max_fps)
        self._interval = 0
        self._rate = 0.0
        self._monitor = None

    def _on_monitor_rate_changed(self, _rate=None) -> None:
        self.refresh()

    def refresh(self) -> None:
        monitor = self._monitor
        if monitor is not None:
            hz = monitor.refresh_rate()
        else:
            hz = screen_refresh_rate(self._widget)
        rate = _target_from_rate(hz, self._max_fps)
        interval = _interval_for_rate(rate)
        self._rate = rate
        if interval != self._interval:
            self._interval = interval
            self.interval_changed.emit(interval)

    def start(self) -> None:
        monitor = display_monitor()
        if self._monitor is not monitor:
            if self._monitor is not None:
                self.stop()
            try:
                monitor.rate_changed.connect(self._on_monitor_rate_changed)
            except Exception:
                pass
            monitor.acquire()
            self._monitor = monitor
        self.refresh()

    def stop(self) -> None:
        monitor = self._monitor
        self._monitor = None
        if monitor is None:
            return
        try:
            monitor.rate_changed.disconnect(self._on_monitor_rate_changed)
        except Exception:
            pass
        monitor.release()


__all__ = [
    'DEFAULT_HZ',
    'DisplayRefreshMonitor',
    'MAX_FPS',
    'MIN_FPS',
    'RefreshRateWatcher',
    'current_max_refresh_rate',
    'display_monitor',
    'frame_interval_ms',
    'highest_refresh_rate',
    'screen_refresh_rate',
    'target_refresh_rate',
]
