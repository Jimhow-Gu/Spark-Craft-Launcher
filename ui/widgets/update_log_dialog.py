'''更新日志窗口：显示 GitHub Release 的更新说明。'''

from __future__ import annotations

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QPushButton,
    QTextBrowser, QVBoxLayout, QWidget,
)


def format_release_notes(info) -> str:
    info = dict(info or {})
    notes = str(info.get('body') or '').strip()
    notes = re.sub(
        r'(?im)^\s*(?:DLL[\s_-]*BUILD|DLL版号)\s*[:=：].*$', '', notes
    ).strip()
    return notes


class UpdateLogDialog(QDialog):
    '''独立展示更新日志；原 UpdateDialog 内的日志显示迁移到这里。'''

    def __init__(self, parent, info):
        super().__init__(parent)
        self.info = dict(info or {})
        try:
            self._light = (
                QApplication.palette().color(QPalette.Window).lightness() > 128
            )
        except Exception:
            self._light = False
        self.setWindowTitle('更新日志')
        self.setModal(True)
        self.setMinimumSize(560, 430)
        self.resize(640, 500)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 20, 24, 18)
        outer.setSpacing(12)
        title = QLabel('更新日志')
        title.setStyleSheet('font-size:18px; font-weight:900;')
        outer.addWidget(title)
        name = str(self.info.get('name') or self.info.get('tag') or 'Spark Craft Launcher')
        self.version_label = QLabel(name)
        self.version_label.setWordWrap(True)
        self.version_label.setStyleSheet('font-size:13px;')
        outer.addWidget(self.version_label)
        published = str(self.info.get('published_at') or '').strip()
        if published:
            date_text = published[:10]
            self.date_label = QLabel(f'发布日期：{date_text}')
            self.date_label.setStyleSheet('font-size:12px;')
            outer.addWidget(self.date_label)
        else:
            self.date_label = None
        self.body = QTextBrowser()
        self.body.setFrameShape(QFrame.NoFrame)
        self.body.setOpenExternalLinks(False)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.body.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        notes = format_release_notes(self.info)
        self.body.setPlainText(notes or '暂无更新日志。')
        outer.addWidget(self.body, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton('关闭')
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.accept)
        row.addWidget(self.close_btn)
        outer.addLayout(row)
        for widget in [self, *self.findChildren(QWidget)]:
            widget.setProperty('_theme_ignore', True)
        self._apply_theme()

    def _apply_theme(self):
        light = bool(self._light)
        background = '#f7fbfb' if light else '#1f2229'
        text = '#1b1b1b' if light else '#f0f0f0'
        muted = 'rgba(0,0,0,0.58)' if light else 'rgba(255,255,255,0.65)'
        body = 'rgba(0,0,0,0.76)' if light else 'rgba(255,255,255,0.8)'
        button_bg = '#e8efef' if light else '#3a3d47'
        button_hover = '#dbe7e7' if light else '#4a4d57'
        border = 'rgba(0,0,0,0.12)' if light else 'rgba(255,255,255,0.12)'
        self.setStyleSheet(
            f'QDialog {{ background:{background}; }}'
            f'QLabel {{ color:{text}; background:transparent; }}'
            f'QTextBrowser {{ background:transparent; border:none; color:{body}; font-size:13px; }}'
            f'QPushButton {{ background:{button_bg}; color:{text};'
            f' border:1px solid {border}; border-radius:7px; padding:7px 20px; }}'
            f'QPushButton:hover {{ background:{button_hover}; }}'
        )
        self.version_label.setStyleSheet(f'color:{muted}; font-size:13px;')
        if self.date_label is not None:
            self.date_label.setStyleSheet(f'color:{muted}; font-size:12px;')

    def set_light(self, light):
        light = bool(light)
        if light == getattr(self, '_light', None):
            return
        self._light = light
        self._apply_theme()

    def showEvent(self, event):
        try:
            light = (
                QApplication.palette().color(QPalette.Window).lightness() > 128
            )
            if light != self._light:
                self._light = light
                self._apply_theme()
        except Exception:
            pass
        super().showEvent(event)


__all__ = ['UpdateLogDialog', 'format_release_notes']
