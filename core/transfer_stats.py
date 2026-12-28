'''下载速度/剩余时间估算工具。

原来的进度槽位只在 0.35 秒采样一次，并把 ``moved >= 0`` 的
情况也写入速度，导致进度回调重复或短暂停顿时显示 0 B/s，并覆盖
之前有效的速度。这里统一用平滑速度跟踪器，只有字节数真正增长
时才更新速度。
'''

from __future__ import annotations

import math
import time


def format_speed(bytes_per_second):
    try:
        value = float(bytes_per_second or 0.0)
    except (TypeError, ValueError):
        return ''
    if not math.isfinite(value) or value <= 0:
        return ''
    if value >= 1024 ** 3:
        return f'{value / 1024 ** 3:.2f} GB/s'
    if value >= 1024 ** 2:
        return f'{value / 1024 ** 2:.2f} MB/s'
    if value >= 1024:
        return f'{value / 1024:.1f} KB/s'
    return f'{value:.0f} B/s'


def format_eta(seconds):
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return ''
    if not math.isfinite(value) or value <= 0:
        return ''
    value = int(round(value))
    if value < 60:
        return f'{value} 秒'
    minutes, secs = divmod(value, 60)
    if minutes < 60:
        return f'{minutes} 分 {secs:02d} 秒'
    hours, minutes = divmod(minutes, 60)
    return f'{hours} 时 {minutes:02d} 分'


class SpeedTracker:
    '''根据已完成字节数计算平滑下载速度，不因重复进度回落到 0。'''

    def __init__(self, interval=0.35, start_time=None):
        try:
            self._interval = max(0.1, float(interval))
        except (TypeError, ValueError):
            self._interval = 0.35
        self._started_at = None
        self._start_time = start_time
        self._last_time = None
        self._last_bytes = 0
        self._speed = 0.0
        self._text = ''
        if start_time is not None:
            self.reset(start_time)

    def reset(self, now=None):
        now = time.monotonic() if now is None else float(now)
        self._started_at = now
        self._last_time = now
        self._last_bytes = 0
        self._speed = 0.0
        self._text = ''

    def update(self, done, now=None):
        '''传入累计完成字节数，返回最新速度文本（未采样时为空）。'''

        try:
            done = max(0, int(done or 0))
        except (TypeError, ValueError):
            done = 0
        now = time.monotonic() if now is None else float(now)
        if self._started_at is None:
            self.reset(now)
        if done < self._last_bytes:
            # 切换更新源/重新下载时字节数会归零，重新开始统计。
            self.reset(now)
        if self._speed <= 0.0:
            elapsed = now - self._started_at
            if done > 0 and elapsed >= 0.12:
                self._speed = done / elapsed
                self._last_time = now
                self._last_bytes = done
                self._text = format_speed(self._speed)
            return self._text
        elapsed = now - self._last_time
        if elapsed < self._interval:
            return self._text
        moved = done - self._last_bytes
        if moved > 0:
            instant = moved / max(0.001, elapsed)
            # 轻量平滑，避免单个 chunk 抖动造成速度跳动。
            self._speed = 0.7 * instant + 0.3 * self._speed
            self._last_time = now
            self._last_bytes = done
            self._text = format_speed(self._speed)
        elif elapsed >= self._interval * 4:
            # 长时间没有新增字节时保留最后一次有效速度，仅开启新采样窗口，
            # 避免待处理/重复回调把界面刷成 0 B/s。
            self._last_time = now
            self._last_bytes = done
        return self._text

    @property
    def speed(self):
        return self._speed

    @property
    def text(self):
        return self._text

    def remaining_text(self, done, total):
        try:
            done = max(0, int(done or 0))
            total = max(0, int(total or 0))
        except (TypeError, ValueError):
            return ''
        if total <= done or self._speed <= 0:
            return ''
        return format_eta((total - done) / self._speed)


__all__ = [
    'SpeedTracker', 'format_eta', 'format_speed',
]
