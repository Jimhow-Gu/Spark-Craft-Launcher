"""主窗口整个构建失败时的最小安全界面。"""
from __future__ import annotations

import zipfile
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QLabel, QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core import hotload


class SafeFallbackWindow(QWidget):
    def __init__(self, error='', parent=None):
        super().__init__(parent)
        self.setWindowTitle('Spark Craft Launcher - 安全界面')
        self.resize(520, 300)
        self.setStyleSheet(
            'QWidget { background:#121717; color:#EEFFFF; font-size:13px; }'
            'QPushButton { background:rgba(136,221,221,0.18); color:#EEFFFF;'
            ' border:1px solid rgba(136,221,221,0.45); border-radius:8px;'
            ' padding:10px 18px; }'
            'QPushButton:hover { background:rgba(136,221,221,0.34); }'
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(14)
        title = QLabel('启动器主界面初始化失败，已进入最小安全界面。')
        title.setWordWrap(True)
        title.setStyleSheet('font-size:16px; font-weight:900; color:#f0b35a;')
        layout.addWidget(title)
        if error:
            detail = QLabel(str(error)[:600])
            detail.setWordWrap(True)
            detail.setStyleSheet('color:rgba(238,255,255,0.65); font-size:12px;')
            layout.addWidget(detail)
        for text, handler in (
            ('版本列表', self.show_version_list),
            ('设置', self.open_settings),
            ('日志导出', self.export_logs),
        ):
            button = QPushButton(text)
            button.setCursor(Qt.PointingHandCursor)
            hotload.wire(button, 'clicked', handler)
            layout.addWidget(button)
        layout.addStretch(1)
        hint = QLabel(f'版本: {hotload.version_label()}')
        hint.setAlignment(Qt.AlignCenter)
        hint.setStyleSheet('color:rgba(238,255,255,0.45); font-size:11px;')
        layout.addWidget(hint)

    def _mc_dir(self):
        try:
            from core.config import ConfigManager
            return Path(ConfigManager().get_mc_dir())
        except Exception:
            return Path('.minecraft')

    def show_version_list(self):
        mc_dir = self._mc_dir()
        names = []
        try:
            versions_dir = mc_dir / 'versions'
            if versions_dir.is_dir():
                names = sorted(
                    p.name for p in versions_dir.iterdir() if p.is_dir()
                )
        except Exception:
            names = []
        text = chr(10).join(names) if names else '当前游戏目录没有已安装版本。'
        QMessageBox.information(self, '版本列表', text)

    def open_settings(self):
        try:
            from core.paths import scl_dir
            target = scl_dir() / 'config.json'
        except Exception:
            target = Path('SCL') / 'config.json'
        try:
            from core.config import ConfigManager
            ConfigManager().save()
        except Exception:
            pass
        if target.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))
        QMessageBox.information(self, '设置', f'配置文件位置：{target}')

    def export_logs(self):
        try:
            from core.paths import scl_dir
            log_dir = scl_dir() / 'log'
        except Exception:
            log_dir = Path('SCL') / 'log'
        default = str(Path.home() / 'scl-logs.zip')
        dest, _ = QFileDialog.getSaveFileName(
            self, '导出日志', default, 'ZIP 压缩包 (*.zip)'
        )
        if not dest:
            return
        try:
            with zipfile.ZipFile(dest, 'w', zipfile.ZIP_DEFLATED) as zf:
                if log_dir.is_dir():
                    for path in sorted(log_dir.rglob('*')):
                        if path.is_file():
                            zf.write(path, path.relative_to(log_dir).as_posix())
            QMessageBox.information(self, '日志导出', f'日志已导出到：{dest}')
        except Exception as exc:
            QMessageBox.warning(self, '日志导出', f'导出失败：{exc}')


__all__ = ['SafeFallbackWindow']
