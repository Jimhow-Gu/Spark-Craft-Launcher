"""PCL 主页「下载文件」事件的安全下载入口。

主页 XAML 里的下载按钮只提供 URL 和文件名；这里先让用户确认来源，
再走 SCL 的下载任务/状态条，避免网页静默往磁盘写文件。
"""
from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

from PySide6.QtCore import QStandardPaths, QThread, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QWidget

from core.download_manager import DownloadManager


_active: dict[str, "HomepageDownloadWorker"] = {}
_INVALID_FILENAME = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
_RESERVED_NAMES = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
}


def _format_bytes(value: float) -> str:
    value = max(0.0, float(value or 0))
    for unit in ('B', 'KB', 'MB', 'GB'):
        if value < 1024 or unit == 'GB':
            return f'{value:.1f} {unit}' if unit != 'B' else f'{int(value)} B'
        value /= 1024
    return '0 B'


def _format_remaining(seconds: float) -> str:
    try:
        seconds = max(0, int(seconds))
    except (TypeError, ValueError):
        return '未知'
    if seconds < 60:
        return f'{seconds} 秒'
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f'{minutes} 分 {seconds} 秒'
    hours, minutes = divmod(minutes, 60)
    return f'{hours} 小时 {minutes} 分'


def _safe_filename(name: str, url: str) -> str:
    value = unquote(str(name or '')).replace('\\', '/')
    value = value.rsplit('/', 1)[-1].strip()
    if not value:
        value = unquote(urlparse(url).path).replace('\\', '/').rsplit('/', 1)[-1].strip()
    value = _INVALID_FILENAME.sub('_', value).strip().rstrip('. ')
    if not value:
        value = '下载文件'
    stem, dot, suffix = value.rpartition('.')
    if dot and stem and stem.upper() in _RESERVED_NAMES:
        value = f'_{value}'
    if len(value) > 140:
        suffix = Path(value).suffix[:20]
        value = value[:140 - len(suffix)] + suffix
    return value


def _download_dir() -> Path:
    root = QStandardPaths.writableLocation(QStandardPaths.DownloadLocation)
    if not root:
        root = str(Path.home() / 'Downloads')
    folder = Path(root)
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        folder = Path.home()
    return folder


def _unique_destination(filename: str) -> Path:
    folder = _download_dir()
    dest = folder / filename
    if not dest.exists():
        return dest
    stem = dest.stem
    suffix = dest.suffix
    for index in range(1, 10000):
        candidate = folder / f'{stem} ({index}){suffix}'
        if not candidate.exists():
            return candidate
    return folder / f'{stem} ({int(time.time())}){suffix}'


def _valid_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        return parsed.scheme in {'http', 'https'} and bool(parsed.hostname)
    except ValueError:
        return False


class HomepageDownloadWorker(QThread):
    progressed = Signal(int, int, str, str)
    completed = Signal(bool, str, str)

    def __init__(self, url: str, dest: Path, filename: str, parent=None):
        super().__init__(parent)
        self.url = url
        self.dest = Path(dest)
        self.filename = filename
        self._cancel = threading.Event()

    def cancel(self) -> None:
        self._cancel.set()

    def run(self) -> None:
        from core.downloading import DownloadClient, RemoteFile
        from core.net import DownloadCancelled

        client = DownloadClient(
            mc_dir=None, source='auto', timeout=30, retries=2, rounds=2,
        )
        remote = RemoteFile(
            label=self.filename,
            dest=self.dest,
            urls=[self.url],
        )
        state = {
            'last_bytes': 0, 'last_time': time.monotonic(),
            'last_emit': 0.0, 'speed': 0.0,
        }

        def progress(current, total):
            if self._cancel.is_set():
                return
            now = time.monotonic()
            if now - state['last_emit'] < 0.12:
                return
            state['last_emit'] = now
            elapsed = max(0.001, now - state['last_time'])
            current = max(0, int(current or 0))
            moved = current - int(state.get('last_bytes') or 0)
            if moved > 0:
                state['speed'] = moved / elapsed
                state['last_bytes'] = current
                state['last_time'] = now
            elif now - state['last_time'] >= 1.0:
                state['last_time'] = now
                state['last_bytes'] = current
            speed = float(state.get('speed') or 0.0)
            remaining = (
                (total - current) / speed if total > current and speed > 0
                else 0
            )
            self.progressed.emit(
                int(current), int(total), _format_bytes(speed),
                _format_remaining(remaining) if remaining else '未知',
            )

        try:
            client.download(
                remote,
                cancel=self._cancel.is_set,
                progress=progress,
            )
            self.completed.emit(True, '下载完成', str(self.dest))
        except DownloadCancelled:
            self.completed.emit(False, '已取消', str(self.dest))
        except Exception as exc:
            self.completed.emit(False, str(exc or '下载失败'), str(self.dest))
        finally:
            client.close()


def request_homepage_download(
    raw: str, parent: QWidget | None = None,
) -> bool | None:
    """弹出来源确认并启动下载；None=数据无效，False=用户取消。"""

    from ui.widgets.dark_dialog import DarkQuestionDialog

    text = str(raw or '').strip()
    if not text:
        return None
    url, separator, filename = text.partition('|')
    url = url.strip().replace('\\', '/')
    if not _valid_url(url):
        return None
    filename = _safe_filename(filename if separator else '', url)
    dest = _unique_destination(filename)
    host = urlparse(url).hostname or url
    dialog = DarkQuestionDialog(
        parent,
        '下载文件',
        f'主页请求下载文件：\n\n文件名：{filename}\n来源：{host}\n'
        f'保存到：{dest}\n\n只应从可信来源下载文件。',
        actions=[('下载', 'download', True), ('取消', 'cancel', False)],
        icon_text='↓',
        icon_color='#88DDDD',
    )
    dialog.exec()
    if dialog.choice != 'download':
        return False
    start_homepage_download(url, filename, dest, parent)
    return True


def start_homepage_download(
    url: str, filename: str, dest: Path, parent: QWidget | None = None,
) -> None:
    manager = DownloadManager.instance()
    task_id = f'homepage-{id(dest)}-{time.monotonic_ns()}'
    manager.start_task(task_id, f'下载 {filename}', steps=[
        {'text': filename, 'state': 'active'},
    ])
    worker = HomepageDownloadWorker(url, dest, filename, parent)
    _active[task_id] = worker

    def on_progress(current: int, total: int, speed: str, remaining: str):
        percent = (current * 100.0 / total) if total > 0 else 0.0
        status = (
            f'{_format_bytes(current)} / {_format_bytes(total)}'
            if total > 0 else f'已下载 {_format_bytes(current)}'
        )
        manager.update_task(
            task_id,
            percent=percent,
            status=status,
            speed=speed,
            remaining=remaining,
        )

    def on_completed(success: bool, message: str, path: str):
        manager.finish_task(task_id, success, message)
        _active.pop(task_id, None)
        if not success and message == '已取消':
            return
        from ui.widgets.toast import show_toast
        if success:
            show_toast(
                f'已下载：{filename}', 'success', parent, 5200,
                on_click=lambda p=Path(path): QDesktopServices.openUrl(
                    QUrl.fromLocalFile(str(p.parent))
                ),
            )
        else:
            show_toast(f'下载失败：{message}', 'error', parent, 6000)

    worker.progressed.connect(on_progress)
    worker.completed.connect(on_completed)
    worker.finished.connect(worker.deleteLater)
    manager.set_cancel_callback(task_id, worker.cancel)
    worker.start()
