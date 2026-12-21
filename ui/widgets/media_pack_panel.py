"""可选 FFmpeg 解码组件设置面板。

面板只显示本地状态，只有用户点击按钮才会请求清单和下载组件。下载在
QThread 中执行，避免阻塞设置页；启动器导入 PySide6 前读取 active.json。
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout,
    QWidget,
)

from core import media_pack
from core.app_font import ui_font


class MediaPackInstallWorker(QThread):
    progress = Signal(int, int)
    status = Signal(str)
    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)

    def run(self):
        try:
            self.status.emit('正在获取解码组件清单...')
            manifest = media_pack.fetch_manifest()
            self.status.emit('正在下载解码组件...')
            root = media_pack.install_media_pack(
                manifest,
                progress=lambda done, total: self.progress.emit(
                    int(done or 0), int(total or 0)
                ),
            )
            self.succeeded.emit(str(root))
        except Exception as exc:
            self.failed.emit(str(exc) or type(exc).__name__)


class MediaPackPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._light = False
        self._worker = None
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

        self.progress_bar = QProgressBar()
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
        self.install_btn.clicked.connect(self._install)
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
            bar_bg = 'rgba(0,0,0,0.08)'
        else:
            text = 'rgba(255,255,255,0.88)'
            muted = 'rgba(255,255,255,0.58)'
            button_bg = 'rgba(255,255,255,0.06)'
            button_hover = 'rgba(255,255,255,0.12)'
            border = 'rgba(255,255,255,0.14)'
            primary_bg = '#88DDDD'
            primary_text = '#102020'
            bar_bg = 'rgba(255,255,255,0.08)'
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
        self.progress_bar.setStyleSheet(
            f'QProgressBar {{ background:{bar_bg}; border:none; border-radius:5px;'
            ' text-align:center; }'
            f'QProgressBar::chunk {{ background:{primary_bg}; border-radius:5px; }}'
            f'QProgressBar {{ color:{text}; font-size:10px; }}'
        )

    def set_light(self, light):
        self._light = bool(light)
        self._apply_style()

    def refresh_status(self):
        if self._worker is not None and self._worker.isRunning():
            return
        root = media_pack.active_root()
        if root is not None:
            version = media_pack.active_version() or root.name
            self.status_label.setText(
                f'已安装解码组件（{version}）。重启启动器后生效；移除后重启可恢复系统解码。'
            )
            self.install_btn.setText('重新安装解码组件')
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

    def _install(self):
        if self._worker is not None and self._worker.isRunning():
            return
        if not media_pack.manifest_urls():
            self.status_label.setText('当前版本暂未提供可选解码组件下载。')
            self.install_btn.setEnabled(False)
            return
        self.install_btn.setEnabled(False)
        self.install_btn.setText('下载中...')
        self.remove_btn.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.show()
        self.status_label.setText('准备下载解码组件...')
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
        self.status_label.setText('解码组件安装完成，重启启动器后生效。')
        self.install_btn.setEnabled(True)
        self.remove_btn.setEnabled(True)
        self.install_btn.setText('重新安装解码组件')

    def _on_failed(self, message):
        self.progress_bar.hide()
        self.status_label.setText(f'安装失败：{message}')
        self.install_btn.setEnabled(True)
        active = bool(media_pack.active_root())
        self.install_btn.setText(
            '重新安装解码组件' if active else '下载解码组件'
        )
        self.remove_btn.setEnabled(active)

    def _on_finished(self):
        self._worker = None

    def _remove(self):
        if self._worker is not None and self._worker.isRunning():
            return
        media_pack.remove_media_pack()
        self.progress_bar.hide()
        self.status_label.setText('已移除解码组件，重启启动器后恢复系统解码。')
        self.install_btn.setText('下载解码组件')
        self.remove_btn.setEnabled(False)


__all__ = ['MediaPackInstallWorker', 'MediaPackPanel']
