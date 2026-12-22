"""可选 FFmpeg 解码组件设置面板。

面板只显示本地状态，只有用户点击按钮才会请求清单和下载组件。下载在
QThread 中执行，避免阻塞设置页；启动器导入 PySide6 前读取 active.json。
"""

from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget,
)

from core import media_pack
from core.app_font import ui_font


class RoundedProgressBar(QProgressBar):
    '''自绘胶囊圆角进度条，避免 QSS 圆角在部分主题下被裁成直角。'''

    def __init__(self, parent=None):
        super().__init__(parent)
        self._track_color = QColor(255, 255, 255, 20)
        self._chunk_color = QColor('#88DDDD')
        self._text_color = QColor(255, 255, 255, 224)
        self._busy_phase = 0.0
        self._busy_timer = QTimer(self)
        self._busy_timer.setInterval(28)
        self._busy_timer.timeout.connect(self._advance_busy)
        self.setStyleSheet('background: transparent; border: none;')

    def set_colors(self, track, chunk, text):
        self._track_color = QColor(track)
        self._chunk_color = QColor(chunk)
        self._text_color = QColor(text)
        self.update()

    def setRange(self, minimum, maximum):
        super().setRange(minimum, maximum)
        if minimum == 0 and maximum == 0:
            if not self._busy_timer.isActive():
                self._busy_timer.start()
        else:
            self._busy_timer.stop()
        self.update()

    def _advance_busy(self):
        self._busy_phase = (self._busy_phase + 0.045) % 1.0
        self.update()

    def hideEvent(self, event):
        self._busy_timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = QRectF(self.rect())
        if rect.width() <= 0 or rect.height() <= 0:
            painter.end()
            return
        radius = rect.height() / 2.0
        track_path = QPainterPath()
        track_path.addRoundedRect(rect, radius, radius)
        painter.fillPath(track_path, self._track_color)

        busy = self.minimum() == 0 and self.maximum() == 0
        fraction = 0.0
        if not busy:
            span = self.maximum() - self.minimum()
            if span > 0:
                fraction = max(
                    0.0, min(1.0, (self.value() - self.minimum()) / span)
                )
        painter.save()
        painter.setClipPath(track_path)
        if busy:
            chunk_w = max(rect.height(), rect.width() * 0.28)
            travel = rect.width() + chunk_w
            left = rect.left() - chunk_w + travel * self._busy_phase
            chunk_rect = QRectF(left, rect.top(), chunk_w, rect.height())
            chunk_radius = chunk_rect.height() / 2.0
            chunk_path = QPainterPath()
            chunk_path.addRoundedRect(chunk_rect, chunk_radius, chunk_radius)
            painter.fillPath(chunk_path, self._chunk_color)
        elif fraction > 0:
            chunk_w = rect.width() * fraction
            chunk_rect = QRectF(
                rect.left(), rect.top(), chunk_w, rect.height()
            )
            chunk_radius = min(radius, chunk_w / 2.0)
            chunk_path = QPainterPath()
            chunk_path.addRoundedRect(
                chunk_rect, chunk_radius, chunk_radius
            )
            painter.fillPath(chunk_path, self._chunk_color)
        painter.restore()

        if self.isTextVisible():
            text = self.text()
            if text:
                painter.setPen(self._text_color)
                painter.drawText(rect, Qt.AlignCenter, text)
        painter.end()


class MediaPackInstallWorker(QThread):
    progress = Signal(int, int)
    status = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

    def run(self):
        try:
            self.status.emit('正在寻找高速下载路线...')
            manifest = media_pack.fetch_manifest()
            download_started = False

            def on_progress(done, total):
                nonlocal download_started
                if not download_started:
                    download_started = True
                    self.status.emit('正在下载解码组件...')
                self.progress.emit(int(done or 0), int(total or 0))

            root = media_pack.install_media_pack(
                manifest,
                progress=on_progress,
                force=True,
            )
            self.succeeded.emit(str(root))
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)


class MediaPackPanel(QWidget):
    restart_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._light = False
        self._worker = None
        self._restart_pending = False
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignTop)

        self.desc_label = QLabel(
            '可选组件：安装随包的 Qt FFmpeg 多媒体后端和运行库，用于播放系统 '
            'Media Foundation 不支持的格式（如 Windows 10 上的部分 HEVC 视频）。'
            '未安装时自动使用系统解码，不影响启动。'
        )
        self.desc_label.setWordWrap(True)
        self.desc_label.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Preferred
        )
        layout.addWidget(self.desc_label)

        self.status_label = QLabel()
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Preferred
        )
        layout.addWidget(self.status_label)

        self.progress_bar = RoundedProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedHeight(16)
        bar_policy = QSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Fixed
        )
        # 隐藏时保留高度，下载开始/结束时不会把下方按钮和布局挤动。
        bar_policy.setRetainSizeWhenHidden(True)
        self.progress_bar.setSizePolicy(bar_policy)
        self.progress_bar.hide()
        layout.addWidget(self.progress_bar)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.install_btn = QPushButton('下载解码组件')
        self.remove_btn = QPushButton('移除组件')
        self.install_btn.setMinimumWidth(132)
        self.remove_btn.setMinimumWidth(84)
        self.install_btn.setCursor(Qt.PointingHandCursor)
        self.remove_btn.setCursor(Qt.PointingHandCursor)
        self.install_btn.clicked.connect(self._on_install_clicked)
        self.remove_btn.clicked.connect(self._remove)
        row.addWidget(self.install_btn)
        row.addWidget(self.remove_btn)
        row.addStretch(1)
        layout.addLayout(row)

        # Common aliases for callers/tests that use either naming style.
        self.install_button = self.install_btn
        self.remove_button = self.remove_btn
        self.progress = self.progress_bar
        self.status = self.status_label
        self._install_button = self.install_btn
        self._remove_button = self.remove_btn
        self._progress_bar = self.progress_bar
        self._status_label = self.status_label

        self._apply_style()
        self.refresh_status()

    def _apply_style(self):
        if self._light:
            text = 'rgba(24,32,32,0.88)'
            muted = 'rgba(24,32,32,0.62)'
            button_bg = 'rgba(0,0,0,0.05)'
            button_hover = 'rgba(0,0,0,0.10)'
            border = 'rgba(0,0,0,0.14)'
            primary_bg = '#2F6F6F'
            primary_text = '#FFFFFF'
            bar_bg = QColor(0, 0, 0, 22)
            bar_text = QColor(24, 32, 32, 225)
            bar_fill = QColor(primary_bg)
        else:
            text = 'rgba(255,255,255,0.88)'
            muted = 'rgba(255,255,255,0.58)'
            button_bg = 'rgba(255,255,255,0.06)'
            button_hover = 'rgba(255,255,255,0.12)'
            border = 'rgba(255,255,255,0.14)'
            primary_bg = '#88DDDD'
            primary_text = '#102020'
            bar_bg = QColor(255, 255, 255, 22)
            bar_text = QColor(255, 255, 255, 224)
            bar_fill = QColor(primary_bg)
        self.desc_label.setStyleSheet(f'color:{muted}; background:transparent; font-size:12px;')
        self.status_label.setStyleSheet(f'color:{text}; background:transparent; font-size:12px;')
        self.install_btn.setStyleSheet(
            f'QPushButton {{ background:{primary_bg}; color:{primary_text}; border:none;'
            ' border-radius:6px; padding:6px 12px; }'
            f'QPushButton:hover {{ background:{primary_bg}; }}'
            'QPushButton:disabled { opacity:0.55; }'
        )
        self.remove_btn.setStyleSheet(
            f'QPushButton {{ background:{button_bg}; color:{text}; border:1px solid {border};'
            ' border-radius:6px; padding:6px 12px; }'
            f'QPushButton:hover {{ background:{button_hover}; }}'
            'QPushButton:disabled { color:rgba(128,128,128,0.55); }'
        )
        self.progress_bar.set_colors(bar_bg, bar_fill, bar_text)

    def set_light(self, light):
        self._light = bool(light)
        self._apply_style()

    def refresh_status(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._restart_pending = False
        root = media_pack.active_root()
        if root is not None:
            version = media_pack.active_version() or root.name
            self.status_label.setText(
                f'已安装解码组件（{version}）。移除后重启可恢复系统解码。'
            )
            self.install_btn.setText('重新下载')
            self.remove_btn.setEnabled(True)
            self.install_btn.setEnabled(True)
        else:
            urls = media_pack.manifest_urls()
            if urls:
                self.status_label.setText('未安装，当前使用系统解码（Media Foundation）。')
            else:
                # 不把内部配置键暴露给普通用户；没有下载源时不提供无效按钮。
                self.status_label.setText('当前版本暂未提供可选解码组件下载。')
            self.install_btn.setText('下载解码组件')
            self.remove_btn.setEnabled(False)
            self.install_btn.setEnabled(bool(urls))

    refresh = refresh_status

    def _on_install_clicked(self):
        if self._restart_pending:
            self._restart_launcher()
            return
        self._install()

    def _restart_launcher(self):
        window = self.window()
        handler = getattr(window, 'restart_launcher', None)
        if callable(handler):
            try:
                handler()
                return
            except Exception:
                pass
        self.restart_requested.emit()

    def _install(self):
        if self._worker is not None and self._worker.isRunning():
            return
        if not media_pack.manifest_urls():
            self.status_label.setText('当前版本暂未提供可选解码组件下载。')
            self.install_btn.setEnabled(False)
            return
        self._restart_pending = False
        self.install_btn.setEnabled(False)
        self.install_btn.setText('下载中...')
        self.remove_btn.setEnabled(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.setText('正在寻找高速下载路线...')
        worker = MediaPackInstallWorker(self)
        worker.status.connect(self.status_label.setText)
        worker.progress.connect(self._on_progress)
        worker.succeeded.connect(self._on_success)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_progress(self, done, total):
        if total and total > 0:
            value = max(0, min(100, int(done * 100 / total)))
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(value)
        else:
            self.progress_bar.setRange(0, 0)

    def _on_success(self, root):
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(100)
        self.status_label.setText('解码组件安装完成，点击重启后生效。')
        self._restart_pending = True
        self.install_btn.setEnabled(True)
        self.remove_btn.setEnabled(True)
        self.install_btn.setText('重启')

    def _on_failed(self, message):
        self._restart_pending = False
        self.progress_bar.hide()
        self.status_label.setText(f'安装失败：{message}')
        self.install_btn.setEnabled(True)
        active = bool(media_pack.active_root())
        self.install_btn.setText('重新下载' if active else '下载解码组件')
        self.remove_btn.setEnabled(active)

    def _on_finished(self):
        self._worker = None

    def _remove(self):
        if self._worker is not None and self._worker.isRunning():
            return
        self._restart_pending = False
        media_pack.remove_media_pack()
        self.progress_bar.hide()
        self.status_label.setText('已移除解码组件，重启启动器后恢复系统解码。')
        self.install_btn.setText('下载解码组件')
        self.remove_btn.setEnabled(False)


__all__ = ['MediaPackInstallWorker', 'MediaPackPanel', 'RoundedProgressBar']
