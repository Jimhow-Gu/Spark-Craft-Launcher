'''主页 - Minecraft 新闻页。

数据来源与 PCL2 新闻主页一致：https://mcnews.meloong.com
默认展开最新版本，历史版本/反馈折叠显示。
'''

from __future__ import annotations

import hashlib
import html
import logging
import math
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

from PySide6.QtCore import (Qt, QEvent, QEasingCurve, QObject, QPropertyAnimation, QSize, QTimer, QUrl, Signal)
from PySide6.QtGui import QDesktopServices, QIcon, QPalette, QPixmap
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)

from core.app_font import ui_font
from core.config import ConfigManager
from core.paths import safe_rmtree, scl_dir
from ui.pages.news_detail import VersionDetailPage, detail_xaml_to_html
from ui.widgets.clickable_label import ClickableLabel
from ui.widgets.height_animation import HeightAnimation
from ui.widgets.rotating_chevron import RotatingChevronButton
from ui.widgets.rounded_surface import RoundedFrame
from ui.widgets.news_visuals import (
    BackToTopButton, NewsContentBrowser, NewsImageLabel, TranslationPending,
    pixmap_from_data,
)
from ui.widgets.toast import show_toast
from ui.widgets.window_pump import pump_window_events

NEWS_URL = 'https://news.bugjump.net'
NEWS_AUTO_REFRESH_SECONDS = 15 * 60
REFRESH_COOLDOWN_SECONDS = 5.0
MAX_NEWS_XAML_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 20 * 1024 * 1024
logger = logging.getLogger('NewsPage')
NEWS_SOURCE_URL = 'https://github.com/Light-Beacon/PCL2-NewsHomepage'
NEWS_UA = 'PCL2/2.13'


def _text(value):
    value = html.unescape(str(value or ''))
    return re.sub(r'\s+', ' ', value).strip()


def _attr(attrs, name):
    match = re.search(rf'\b{re.escape(name)}="([^"]*)"', attrs or '', re.I)
    return _text(match.group(1)) if match else ''


def parse_news_page(text):
    '''从 PCL 新闻主页 XAML 中提取版本、历史日志和反馈卡片。'''

    items = []
    for match in re.finditer(
        r'<local:MyCard\b([^>]*)>(.*?)</local:MyCard>',
        str(text or ''), re.S,
    ):
        attrs, body = match.group(1), match.group(2)
        title = _attr(attrs, 'Title')
        version_match = re.search(
            r'<TextBlock[^>]*VersionTitleBlock[^>]*\bText="([^"]*)"',
            body, re.S,
        )
        if version_match:
            version = _text(version_match.group(1))
            if not version:
                continue
            date_match = re.search(r'Text="最后更新：([^"]*)"', body)
            image_urls = []
            for image_attrs in re.findall(r'<local:MyImage\b([^>]*?)/>', body, re.S):
                for key in ('Source', 'FallbackSource'):
                    url = _attr(image_attrs, key)
                    if url and url not in image_urls:
                        image_urls.append(url)
            links = []
            for button_attrs in re.findall(r'<local:MyIconTextButton\b(.*?)/>', body, re.S):
                label = _attr(button_attrs, 'Text')
                url = _attr(button_attrs, 'EventData')
                event = _attr(button_attrs, 'EventType')
                if not label or event != '打开网页' or not url.startswith(('http://', 'https://')):
                    continue
                if label == '启动' or all(label != item[0] for item in links):
                    if label != '启动':
                        links.append((label, url))
            detail_url = ''
            for item_attrs in re.findall(r'<local:MyListItem([^>]*)>', body, re.S):
                item_title = _attr(item_attrs, 'Title')
                if '更新日志' not in item_title:
                    continue
                detail_url = _attr(item_attrs, 'EventData')
                if detail_url:
                    detail_url = detail_url.replace('VersionDetail.json', 'VersionDetail.xaml')
                    break
            content_html = ''
            if '<FlowDocument>' in body and '翻译施工中' not in body:
                try:
                    content_html = detail_xaml_to_html(body, False)
                except Exception:
                    logger.warning('转换新闻正文失败', exc_info=True)
                    content_html = ''
            if not detail_url and content_html:
                plain = re.sub(r'<[^>]+>', '', body)
                plain = re.sub(r'\s+', '', html.unescape(plain))
                if len(plain) >= 1600:
                    detail_url = (
                        'https://mcnews.meloong.com/VersionDetail.xaml?ver='
                        + quote(version, safe='')
                    )
            items.append({
                'kind': 'version',
                'title': title or version,
                'version': version,
                'date': _text(date_match.group(1)) if date_match else '',
                'images': image_urls,
                'links': links,
                'translation_pending': '翻译施工中' in body,
                'content_html': content_html,
                'content_xaml': body if content_html else '',
                'detail_url': detail_url,
            })
            continue
        if '历史版本更新日志' in body or '点击查看更多更新日志' in body:
            info_match = re.search(r'<local:MyListItem\b([^>]*)>', body, re.S)
            info_attrs = info_match.group(1) if info_match else ''
            items.append({
                'kind': 'history',
                'title': _attr(info_attrs, 'Title') or '历史版本更新日志',
                'info': _attr(info_attrs, 'Info') or '点击查看更多更新日志',
                'event_type': _attr(info_attrs, 'EventType'),
                'event_data': _attr(info_attrs, 'EventData'),
            })
            continue
    return items


class NewsCard(RoundedFrame):
    def __init__(self, data, page, *, expanded=True, is_latest=False, parent=None):
        super().__init__(parent, radius=12)
        self._is_latest = bool(is_latest)
        self.setObjectName('NewsCard')
        self.setProperty('_theme_ignore', True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 14)
        layout.setSpacing(8)

        self.header_widget = QWidget()
        self.header_widget.setCursor(Qt.PointingHandCursor)
        self.header_widget.setAttribute(Qt.WA_StyledBackground, False)
        self.header_widget.installEventFilter(self)
        header = QHBoxLayout(self.header_widget)
        header.setContentsMargins(0, 0, 0, 0)
        self.title_label = QLabel(str(data.get('title') or data.get('version') or 'Minecraft 新闻'))
        self.title_label.setWordWrap(True)
        self.title_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.title_label.setProperty('_theme_ignore', True)
        header.addWidget(self.title_label, 1)
        self.toggle_btn = RotatingChevronButton(
            size=30, collapsed_angle=0, expanded_angle=180,
            light_color='#2F6F6F', dark_color='#A8E6E6',
        )
        self.toggle_btn.setToolTip('收起' if expanded else '展开')
        self.toggle_btn.setCursor(Qt.ArrowCursor)
        self.toggle_btn.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.toggle_btn.set_expanded(expanded, animate=False)
        header.addWidget(self.toggle_btn)
        layout.addWidget(self.header_widget)

        self.body = QWidget()
        self._expanded = bool(expanded)
        self._body_anim = None
        self._page = page
        self._light = self.palette().color(QPalette.Window).lightness() > 128
        self._apply_card_style()
        self._image_urls = list(data.get('images') or [])
        self._image_requested = False
        self.image_label = None
        self._content_html = str(data.get('content_html') or '')
        self._content_xaml = str(data.get('content_xaml') or '')
        self._content_host = None
        self._content_layout = None
        self._content_browser = None
        self.body.setMaximumHeight(16777215 if expanded else 0)
        body_layout = QVBoxLayout(self.body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(8)

        meta_text = f"版本 {data.get('version', '')}"
        self.meta_label = QLabel(meta_text)
        self.meta_label.setProperty('_theme_ignore', True)
        body_layout.addWidget(self.meta_label)

        if self._image_urls:
            self.image_label = NewsImageLabel()
            body_layout.addWidget(self.image_label)
            if expanded:
                self._load_image()

        if self._content_html:
            self._content_host = QWidget()
            self._content_host.setStyleSheet('background: transparent;')
            self._content_layout = QVBoxLayout(self._content_host)
            self._content_layout.setContentsMargins(0, 0, 0, 0)
            self._content_layout.setSpacing(0)
            body_layout.addWidget(self._content_host)
            if expanded:
                self._load_content()

        if data.get('translation_pending'):
            body_layout.addWidget(TranslationPending())

        # 最新文章直接完整展开，不再提供详情按钮；旧版本保留详情入口。
        self._detail_btn = None
        if data.get('detail_url') and not self._is_latest:
            detail_btn = QPushButton('查看版本详情')
            detail_btn.setCursor(Qt.PointingHandCursor)
            from core.resources import asset_path as _asset_path
            detail_btn.setIcon(QIcon(str(_asset_path('Release.png'))))
            detail_btn.setIconSize(QSize(20, 20))
            detail_btn.setToolTip('查看完整版本更新日志')
            detail_btn.setMinimumHeight(36)
            detail_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            detail_btn.setProperty('_theme_ignore', True)
            detail_btn.clicked.connect(lambda: page.open_version_detail(data))
            body_layout.addWidget(detail_btn)
            self._detail_btn = detail_btn

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)
        links = data.get('links') or []
        self._link_buttons = []
        for label, url in links:
            button = QPushButton(label)
            button.setCursor(Qt.PointingHandCursor)
            button.setMinimumHeight(30)
            button.setProperty('_theme_ignore', True)
            button.clicked.connect(
                lambda checked=False, link=url: QDesktopServices.openUrl(QUrl(link))
            )
            bottom_row.addWidget(button)
            self._link_buttons.append(button)
        bottom_row.addStretch(1)
        self.date_label = None
        if data.get('date'):
            self.date_label = QLabel(f"最后更新：{data['date']}")
            self.date_label.setProperty('_theme_ignore', True)
            bottom_row.addWidget(self.date_label, 0, Qt.AlignRight)
        body_layout.addLayout(bottom_row)
        layout.addWidget(self.body)
        if not expanded:
            self.body.hide()
        self.toggle_btn.clicked.connect(lambda *_: self._toggle())
        self._apply_theme_styles()

    def _apply_card_style(self):
        self.setStyleSheet(
            'QFrame#NewsCard QLabel { background: transparent; border: none; }'
        )
        self.update()

    def _apply_theme_styles(self):
        self._apply_card_style()
        title_color = '#1b1b1b' if self._light else '#f4fbfb'
        muted = '#3f6666' if self._light else '#bfe3e3'
        self.title_label.setStyleSheet(
            f'color:{title_color}; font-size:17px; font-weight:900;'
        )
        self.meta_label.setStyleSheet(f'color:{muted}; font-size:12px;')
        self.toggle_btn.set_light(self._light)
        if self.date_label is not None:
            self.date_label.setStyleSheet(f'color:{muted}; font-size:12px;')
        if self._light:
            link_color = '#2F6F6F'
            link_border = 'rgba(64,153,153,0.50)'
            link_hover = 'rgba(64,153,153,0.12)'
            detail_bg = 'rgba(64,153,153,0.08)'
            detail_color = '#1F4F4F'
            detail_border = 'rgba(64,153,153,0.32)'
            detail_hover = 'rgba(64,153,153,0.16)'
        else:
            link_color = '#A8E6E6'
            link_border = 'rgba(136,221,221,0.62)'
            link_hover = 'rgba(136,221,221,0.24)'
            detail_bg = 'rgba(136,221,221,0.10)'
            detail_color = '#d9f7f7'
            detail_border = 'rgba(136,221,221,0.38)'
            detail_hover = 'rgba(136,221,221,0.22)'
        for button in self._link_buttons:
            button.setStyleSheet(
                f'QPushButton {{ background:transparent; color:{link_color};'
                f' border:1px solid {link_border}; border-radius:6px;'
                ' padding:5px 12px; font-weight:600; }'
                f'QPushButton:hover {{ background:{link_hover}; }}'
            )
        if self._detail_btn is not None:
            self._detail_btn.setStyleSheet(
                f'QPushButton {{ background:{detail_bg}; color:{detail_color};'
                f' border:1px solid {detail_border}; border-radius:6px;'
                ' padding:6px 14px; text-align:left; font-weight:600; }'
                f'QPushButton:hover {{ background:{detail_hover}; }}'
                f'QPushButton:pressed {{ background:{link_hover}; }}'
            )

    def eventFilter(self, obj, event):
        if obj is self.header_widget and event.type() == QEvent.MouseButtonRelease:
            if event.button() == Qt.LeftButton:
                self._toggle()
                return True
        return super().eventFilter(obj, event)

    def _toggle(self):
        self._animate_body(not self._expanded)

    def _content_html_for_theme(self):
        if self._content_xaml:
            try:
                converted = detail_xaml_to_html(self._content_xaml, self._light)
            except Exception:
                logger.warning('转换新闻正文主题失败', exc_info=True)
                converted = ''
            if converted:
                return converted
        return self._content_html

    def set_light(self, light):
        light = bool(light)
        if light == self._light:
            return
        self._light = light
        self._apply_theme_styles()
        if self._content_browser is None:
            return
        html_text = self._content_html_for_theme()
        if not html_text:
            return
        try:
            self._content_browser.set_html(html_text, max(240, self.width() - 36))
        except RuntimeError:
            pass

    def _load_content(self):
        if self._content_browser is not None:
            return
        if self._content_layout is None:
            return
        html_text = self._content_html_for_theme()
        if not html_text:
            return
        browser = NewsContentBrowser()
        browser.set_html(html_text, max(240, self.width() - 36))
        self._content_layout.addWidget(browser)
        self._content_browser = browser

    def _load_image(self):
        '''折叠卡片的图片延迟到展开时再下载，减少启动资源占用。'''

        if self._image_requested or self.image_label is None:
            return
        self._image_requested = True
        self._page.request_image(self.image_label, self._image_urls)

    def refresh_image(self):
        '''手动刷新时重新请求图片；页面会绕过旧磁盘缓存。'''

        if self.image_label is None:
            return
        self._image_requested = False
        if self._expanded:
            self._load_image()

    def _animate_body(self, expand):
        self._expanded = bool(expand)
        self.toggle_btn.set_expanded(self._expanded, animate=True)
        self.toggle_btn.setToolTip('收起' if self._expanded else '展开')
        if expand:
            self._load_image()
            self._load_content()
        if self._body_anim is not None:
            try:
                self._body_anim.stop()
            except RuntimeError:
                pass
        if expand:
            self.body.show()
            self.body.setMaximumHeight(0)
            target = max(1, self.body.sizeHint().height())
            start = 0
        else:
            target = 0
            start = max(1, self.body.height())
            self.body.setMaximumHeight(start)
        animation = HeightAnimation(self.body, self)
        animation.setDuration(190)
        animation.setStartValue(start)
        animation.setEndValue(target)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        if expand:
            animation.finished.connect(
                lambda: self.body.setMaximumHeight(16777215)
            )
        else:
            animation.finished.connect(self.body.hide)
        self._body_anim = animation
        animation.start()


class HistoryCard(QFrame):
    def __init__(self, data, page, parent=None):
        super().__init__(parent)
        self.setStyleSheet(
            'QFrame { background: rgba(30,41,41,0.88);'
            ' border: 1px solid rgba(255,255,255,0.18); border-radius: 10px; }'
            'QFrame QLabel { background: transparent; border: none; }'
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        icon = QLabel('▤')
        icon.setStyleSheet('color:#A8E6E6; font-size:20px;')
        layout.addWidget(icon)
        text = QVBoxLayout()
        text.setSpacing(2)
        title = QLabel(str(data.get('title') or '历史版本更新日志'))
        title.setStyleSheet('color:#f4fbfb; font-size:14px; font-weight:700;')
        info = QLabel(str(data.get('info') or '点击查看更多更新日志'))
        info.setStyleSheet('color:#bfe3e3; font-size:12px;')
        text.addWidget(title)
        text.addWidget(info)
        layout.addLayout(text, 1)
        button = QPushButton('查看')
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(
            'QPushButton { background:transparent; color:#A8E6E6;'
            ' border:1px solid rgba(136,221,221,0.62); border-radius:6px;'
            ' padding:5px 14px; } QPushButton:hover { background:rgba(136,221,221,0.24); }'
        )
        button.clicked.connect(
            lambda: page.open_archive_list(
                str(data.get('event_data') or ''),
                str(data.get('title') or '历史版本更新日志'),
            )
        )
        layout.addWidget(button)


class NewsSection(QWidget):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 8, 0, 2)
        layout.setSpacing(10)
        for _ in range(2):
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setStyleSheet('color: rgba(136,221,221,0.45); background:rgba(136,221,221,0.45);')
            line.setFixedHeight(1)
            layout.addWidget(line, 1)
        label = QLabel(str(title))
        label.setStyleSheet('color:#A8E6E6; font-size:13px; font-weight:700;')
        layout.addWidget(label)
        for _ in range(2):
            line = QFrame()
            line.setFrameShape(QFrame.HLine)
            line.setStyleSheet('color: rgba(136,221,221,0.45); background:rgba(136,221,221,0.45);')
            line.setFixedHeight(1)
            layout.addWidget(line, 1)


class _NewsHttpBridge(QObject):
    loaded = Signal(int, str)
    failed = Signal(int, str)


class NewsPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('NewsPage')
        self._loaded = False
        self._reply = None
        self._image_manager = QNetworkAccessManager(self)
        self._image_pending = {}
        self._cards = []
        self._news_signature = ''
        self._image_generation = 0
        self._force_image_refresh = False
        self._refresh_manual = False
        self._last_error_reason = ''
        self._cache_prune_scheduled = False
        self._last_request_at = 0.0
        self._last_manual_refresh_at = 0.0
        self._http_generation = 0
        self._http_fallback_started = False
        self._http_bridge = _NewsHttpBridge(self)
        self._http_bridge.loaded.connect(self._on_http_news_loaded)
        self._http_bridge.failed.connect(self._on_http_news_failed)
        self._refresh_cooldown_timer = QTimer(self)
        self._refresh_cooldown_timer.setSingleShot(True)
        self._refresh_cooldown_timer.timeout.connect(
            self._finish_refresh_cooldown
        )
        self._auto_refresh_timer = QTimer(self)
        self._auto_refresh_timer.setInterval(3 * 60 * 1000)
        self._auto_refresh_timer.timeout.connect(self._auto_refresh_news)
        self._auto_refresh_timer.start()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        root.addWidget(self.stack, 1)
        self.news_view = QWidget()
        news_layout = QVBoxLayout(self.news_view)
        news_layout.setContentsMargins(0, 0, 0, 0)
        news_layout.setSpacing(0)
        self.stack.addWidget(self.news_view)
        self._detail_pages = {}
        self._archive_pages = []
        self._archive_version_pages = []
        self.header_widget = QWidget()
        header = QHBoxLayout(self.header_widget)
        header.setContentsMargins(40, 24, 40, 8)
        self.title_label = QLabel('欢迎使用新闻主页！')
        self.title_label.setFont(ui_font(24, 700))
        self.title_label.setProperty('_theme_ignore', True)
        self.title_label.setStyleSheet(f"color: {self._title_color()}; font-size:24px; font-weight:900;")
        header.addWidget(self.title_label)
        header.addStretch(1)
        self.refresh_btn = QPushButton('刷新')
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.setFixedSize(92, 34)
        self.refresh_btn.setProperty('_theme_ignore', True)
        self.refresh_btn.setStyleSheet(
            'QPushButton { background:transparent; color:#A8E6E6;'
            ' border:1px solid rgba(136,221,221,0.62); border-radius:7px; }'
            'QPushButton:hover { background:rgba(136,221,221,0.24); }'
            'QPushButton:disabled { color:rgba(255,255,255,0.3); }'
        )
        self.refresh_btn.clicked.connect(lambda: self.load(force=True))
        header.addWidget(self.refresh_btn)
        news_layout.addWidget(self.header_widget)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        # 始终预留滚动条宽度，避免卡片展开/收起时滚动条出现或消失，
        # 导致卡片宽度变化。
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOn)
        self.scroll.setStyleSheet('QScrollArea { background: transparent; border: none; }')
        self.content = QWidget()
        self.content.setStyleSheet('background: transparent;')
        content_layout = QVBoxLayout(self.content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self.cards_container = QWidget()
        self.cards_container.setStyleSheet('background: transparent;')
        self.cards_layout = QVBoxLayout(self.cards_container)
        self.cards_layout.setContentsMargins(40, 4, 40, 24)
        self.cards_layout.setSpacing(12)
        content_layout.addWidget(self.cards_container, 1)

        self.footer = QLabel(
            f'<a href="{NEWS_SOURCE_URL}">'
            '新闻数据来源：PCL2 新闻主页 · 最亮的信标</a>'
        )
        self.footer.setTextFormat(Qt.RichText)
        self.footer.setOpenExternalLinks(True)
        self.footer.setAlignment(Qt.AlignCenter)
        self.footer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.footer.setProperty('_theme_ignore', True)
        self.footer.setStyleSheet(f'color: {self._muted_color()}; font-size:11px; padding:6px;')
        content_layout.addWidget(self.footer)
        self.scroll.setWidget(self.content)
        news_layout.addWidget(self.scroll, 1)

        self._back_to_top_visible = False
        self._back_to_top_scroll_anim = None
        self.back_to_top_btn = BackToTopButton(self.news_view)
        self.back_to_top_btn.clicked.connect(self._scroll_to_top)
        self.back_to_top_btn.installEventFilter(self)
        scroll_bar = self.scroll.verticalScrollBar()
        scroll_bar.valueChanged.connect(self._update_back_to_top)
        scroll_bar.rangeChanged.connect(self._on_news_scroll_range_changed)
        scroll_bar.sliderPressed.connect(self._stop_back_to_top_scroll)
        scroll_bar.actionTriggered.connect(
            lambda _action: self._stop_back_to_top_scroll()
        )
        self.scroll.viewport().installEventFilter(self)
        scroll_bar.installEventFilter(self)
        self.stack.currentChanged.connect(self._on_news_stack_changed)

        self._image_manager.finished.connect(self._on_image_finished)
        self._homepage_mode = 'preset'
        self.apply_homepage_mode()

    def _title_color(self):
        try:
            light = self.palette().color(QPalette.Window).lightness() > 128
        except Exception:
            light = False
        return '#1b1b1b' if light else '#f0f1f3'

    def set_light(self, light):
        light = bool(light)
        title_color = '#1b1b1b' if light else '#f0f1f3'
        muted = '#3f6666' if light else 'rgba(205,238,238,0.78)'
        if light:
            accent = '#2F6F6F'
            border = 'rgba(64,153,153,0.50)'
            hover = 'rgba(64,153,153,0.12)'
            disabled = 'rgba(0,0,0,0.30)'
        else:
            accent = '#A8E6E6'
            border = 'rgba(136,221,221,0.62)'
            hover = 'rgba(136,221,221,0.24)'
            disabled = 'rgba(255,255,255,0.30)'
        try:
            self.title_label.setStyleSheet(
                f'color:{title_color}; font-size:24px; font-weight:900;'
            )
            self.footer.setStyleSheet(
                f'color:{muted}; font-size:11px; padding:6px;'
            )
            self.refresh_btn.setStyleSheet(
                f'QPushButton {{ background:transparent; color:{accent};'
                f' border:1px solid {border}; border-radius:7px; }}'
                f'QPushButton:hover {{ background:{hover}; }}'
                f'QPushButton:disabled {{ color:{disabled}; }}'
            )
        except RuntimeError:
            pass
        self.update()

    def _muted_color(self):
        try:
            light = self.palette().color(QPalette.Window).lightness() > 128
        except Exception:
            light = False
        return '#3f6666' if light else 'rgba(205,238,238,0.78)'

    def _on_news_scroll_range_changed(self, _minimum, _maximum):
        self._update_back_to_top()

    def _on_news_stack_changed(self, _index):
        if self.stack.currentWidget() is self.news_view:
            QTimer.singleShot(0, self._update_back_to_top)
            return
        self._stop_back_to_top_scroll()
        self._back_to_top_visible = False
        try:
            self.back_to_top_btn.set_reveal(0.0)
            self.back_to_top_btn.hide()
        except RuntimeError:
            pass

    def _update_back_to_top(self, _value=None):
        button = getattr(self, 'back_to_top_btn', None)
        if button is None:
            return
        if self.stack.currentWidget() is not self.news_view:
            return
        bar = self.scroll.verticalScrollBar()
        maximum = bar.maximum()
        value = bar.value()
        if maximum <= 0 or value <= 0:
            if self._back_to_top_visible:
                self._back_to_top_visible = False
                button.hide_animated()
            elif button.isVisible() and button.get_reveal() >= 0.999:
                button.hide_animated()
            return
        threshold = max(1, int(round(maximum * 3.0 / 8.0)))
        if value >= threshold and not self._back_to_top_visible:
            self._back_to_top_visible = True
            self._position_back_to_top()
            button.show_animated()

    def _scroll_to_top(self):
        bar = self.scroll.verticalScrollBar()
        self._stop_back_to_top_scroll()
        if bar.value() <= 0:
            self._update_back_to_top()
            return
        animation = QPropertyAnimation(bar, b'value', self)
        animation.setDuration(max(300, min(560, int(bar.value() / 10))))
        animation.setStartValue(bar.value())
        animation.setEndValue(0)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        animation.finished.connect(
            lambda anim=animation: self._finish_back_to_top_scroll(anim)
        )
        self._back_to_top_scroll_anim = animation
        animation.start()

    def _finish_back_to_top_scroll(self, animation):
        if self._back_to_top_scroll_anim is animation:
            self._back_to_top_scroll_anim = None
        animation.deleteLater()
        self._update_back_to_top()

    def _stop_back_to_top_scroll(self):
        animation = self._back_to_top_scroll_anim
        self._back_to_top_scroll_anim = None
        if animation is None:
            return
        try:
            animation.stop()
            animation.deleteLater()
        except RuntimeError:
            pass

    def _position_back_to_top(self):
        button = getattr(self, 'back_to_top_btn', None)
        if button is None:
            return
        scroll_bottom = self.scroll.y() + self.scroll.height()
        scroll_right = self.scroll.x() + self.scroll.width()
        x = scroll_right - button.width() - 24
        y = scroll_bottom - button.height() - 20
        button.move(max(0, x), max(0, y))
        button.raise_()

    def eventFilter(self, obj, event):
        if obj is getattr(self, 'back_to_top_btn', None) and event.type() == QEvent.Resize:
            QTimer.singleShot(0, self._position_back_to_top)
        elif event.type() == QEvent.Wheel and obj in (
            self.scroll.viewport(),
            self.scroll.verticalScrollBar(),
        ):
            self._stop_back_to_top_scroll()
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'back_to_top_btn'):
            QTimer.singleShot(0, self._position_back_to_top)

    def apply_homepage_mode(self, mode=None):
        if mode is None:
            mode = str(ConfigManager().get('homepage_mode', 'preset') or 'preset')
        self._homepage_mode = 'blank' if str(mode) == 'blank' else 'preset'
        visible = self._homepage_mode != 'blank'
        self.stack.setVisible(visible)
        if visible and self.isVisible() and not self._loaded:
            self.load()
        elif not visible:
            self._release_detail_pages()
            self._release_archive_pages()
        if visible and hasattr(self, 'back_to_top_btn'):
            QTimer.singleShot(0, self._position_back_to_top)
            QTimer.singleShot(0, self._update_back_to_top)

    def showEvent(self, event):
        super().showEvent(event)
        if self._homepage_mode == 'blank':
            return
        self.load()
        QTimer.singleShot(0, self._position_back_to_top)
        self._update_back_to_top()

    def hideEvent(self, event):
        super().hideEvent(event)
        # 离开主页后详情页不会被再次显示（返回主页会先回到新闻列表），
        # 及时释放大文档和图片，避免长期占用内存。
        self._release_detail_pages()
        self._release_archive_pages()

    def shutdown(self):
        self._http_generation += 1
        self._http_fallback_started = False
        self._release_archive_pages()
        self._auto_refresh_timer.stop()
        self._refresh_cooldown_timer.stop()
        self._stop_back_to_top_scroll()
        for detail in list(self._detail_pages.values()):
            try:
                detail.shutdown()
            except RuntimeError:
                pass
        reply = self._reply
        self._reply = None
        if reply is not None:
            try:
                reply.abort()
                reply.deleteLater()
            except RuntimeError:
                pass

    def _cache_path(self):
        return scl_dir() / 'cache' / 'mcnews_home.xaml'

    def _refresh_cooldown_remaining(self):
        if not self._last_manual_refresh_at:
            return 0.0
        return max(
            0.0,
            REFRESH_COOLDOWN_SECONDS
            - (time.monotonic() - self._last_manual_refresh_at),
        )

    def _restore_refresh_button(self):
        '''请求结束后按 5 秒冷却决定是否立即恢复刷新按钮。'''

        self.refresh_btn.setText('刷新')
        if self._reply is not None:
            return
        remaining = self._refresh_cooldown_remaining()
        if remaining <= 0:
            self.refresh_btn.setEnabled(True)
            self._refresh_cooldown_timer.stop()
            return
        self.refresh_btn.setEnabled(False)
        self._refresh_cooldown_timer.start(
            max(1, int(remaining * 1000) + 50)
        )

    def _finish_refresh_cooldown(self):
        if self._reply is not None:
            return
        self.refresh_btn.setText('刷新')
        self.refresh_btn.setEnabled(True)

    def _auto_refresh_news(self):
        if self._homepage_mode == 'blank' or not self.isVisible():
            return
        if self.stack.currentWidget() is not self.news_view:
            return
        self.load()

    def load(self, force=False):
        manual = bool(force)
        if self._reply is not None:
            # 按钮在刷新期间已经显示“刷新中…”，这里再给程序化调用一个反馈。
            if manual:
                try:
                    show_toast('正在刷新，请稍候...', 'info', self, 2200)
                except Exception:
                    pass
            return
        if manual:
            remaining = self._refresh_cooldown_remaining()
            if remaining > 0:
                try:
                    show_toast(
                        f'刷新太快，请 {math.ceil(remaining)} 秒后再试',
                        'info', self, 2200,
                    )
                except Exception:
                    pass
                return
            self._last_manual_refresh_at = time.monotonic()
        if (
            not force
            and self._cards
            and time.monotonic() - self._last_request_at
            < NEWS_AUTO_REFRESH_SECONDS
        ):
            return
        if not self._cards:
            try:
                cached = self._cache_path().read_text(encoding='utf-8', errors='replace')
            except OSError:
                cached = ''
            if cached:
                try:
                    items = parse_news_page(cached)
                    if items:
                        self._news_signature = hashlib.sha1(cached.encode('utf-8')).hexdigest()[:16]
                        self._render(items)
                except Exception:
                    logger.warning('解析缓存的新闻内容失败', exc_info=True)
        self._loaded = True
        self._refresh_manual = manual
        self._force_image_refresh = manual
        if manual:
            # 手动刷新可能只需要更新同一 URL 下的图片；提升代际号可让
            # 刷新前发出的旧图片回包失效，避免把旧图写进新缓存。
            self._image_generation += 1
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText('刷新中…')
        self._last_request_at = time.monotonic()
        self._request_news()
        if not self._cache_prune_scheduled:
            self._cache_prune_scheduled = True
            QTimer.singleShot(2500, self._prune_caches)

    def _request_news(self):
        self._http_generation += 1
        self._http_fallback_started = False
        request = QNetworkRequest(QUrl(NEWS_URL))
        request.setRawHeader(b'User-Agent', NEWS_UA.encode('ascii'))
        request.setRawHeader(b'Accept', b'application/xml')
        request.setRawHeader(b'Cache-Control', b'no-cache')
        request.setRawHeader(b'Pragma', b'no-cache')
        try:
            request.setAttribute(
                QNetworkRequest.CacheLoadControlAttribute,
                QNetworkRequest.AlwaysNetwork,
            )
            request.setAttribute(
                QNetworkRequest.CacheSaveControlAttribute, False
            )
        except Exception:
            pass
        try:
            request.setTransferTimeout(15000)
        except Exception:
            pass
        reply = self._image_manager.get(request)
        try:
            if not bool(ConfigManager().get('verify_ssl', True)):
                reply.sslErrors.connect(lambda _errors, r=reply: r.ignoreSslErrors())
        except Exception:
            pass
        reply.finished.connect(lambda r=reply: self._on_news_reply(r))
        self._reply = reply

    def _on_news_reply(self, reply):
        if reply is not self._reply:
            reply.deleteLater()
            return
        self._reply = None
        self._restore_refresh_button()
        error = ''
        text = ''
        if reply.error() != QNetworkReply.NoError:
            error = reply.errorString() or '网络请求失败'
        else:
            try:
                length = int(reply.header(QNetworkRequest.ContentLengthHeader) or 0)
            except Exception:
                length = 0
            if length > MAX_NEWS_XAML_BYTES:
                error = '新闻源返回内容过大'
            else:
                raw = bytes(reply.readAll())
                if len(raw) > MAX_NEWS_XAML_BYTES:
                    error = '新闻源返回内容过大'
                else:
                    text = raw.decode('utf-8', errors='replace')
                    if '<local:MyCard' not in text:
                        error = '新闻源返回内容异常'
        reply.deleteLater()
        if error:
            if self._should_use_http_fallback(error):
                self._start_news_http_fallback()
            else:
                self._on_news_error(error)
        else:
            self._on_news_loaded(text)

    @staticmethod
    def _should_use_http_fallback(error):
        text = str(error or '').lower()
        return any(
            marker in text
            for marker in (
                'tls initialization failed', 'ssl handshake failed',
                'ssl library', 'ssl error', 'tls error',
                'certificate verify failed', 'certificate has expired',
                'certificate is not yet valid',
            )
        )

    def _start_news_http_fallback(self):
        if self._http_fallback_started:
            return
        self._http_fallback_started = True
        self._http_generation += 1
        seq = self._http_generation
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText('刷新中…')
        bridge = self._http_bridge

        def worker():
            client = None
            try:
                from core.net import HttpClient
                client = HttpClient(timeout=15, retries=2)
                response = client.get(
                    NEWS_URL,
                    headers={
                        'User-Agent': NEWS_UA,
                        'Accept': 'application/xml',
                        'Cache-Control': 'no-cache',
                        'Pragma': 'no-cache',
                    },
                    timeout=15,
                )
                raw = response.content
                if len(raw) > MAX_NEWS_XAML_BYTES:
                    raise ValueError('新闻源返回内容过大')
                text = raw.decode('utf-8', errors='replace')
                if '<local:MyCard' not in text:
                    raise ValueError('新闻源返回内容异常')
                try:
                    bridge.loaded.emit(seq, text)
                except RuntimeError:
                    pass
            except Exception as exc:
                try:
                    bridge.failed.emit(seq, str(exc))
                except RuntimeError:
                    pass
            finally:
                if client is not None:
                    try:
                        client.close()
                    except Exception:
                        pass

        import threading
        threading.Thread(
            target=worker, name='NewsHttpFallback', daemon=True
        ).start()

    def _on_http_news_loaded(self, seq, text):
        if seq != self._http_generation:
            return
        self._http_fallback_started = False
        self._restore_refresh_button()
        self._on_news_loaded(text)

    def _on_http_news_failed(self, seq, message):
        if seq != self._http_generation:
            return
        self._http_fallback_started = False
        self._restore_refresh_button()
        self._on_news_error(message or '网络请求失败')

    def _on_news_loaded(self, text):
        manual = self._refresh_manual
        try:
            signature = hashlib.sha1(text.encode('utf-8')).hexdigest()[:16]
            if self._cards and signature == self._news_signature:
                self._refresh_manual = False
                if manual:
                    # 新闻 XAML 没变不代表图片没变；手动刷新要重新拉取
                    # 卡片图片，绕过此前缓存的旧图。
                    self._refresh_card_images()
                    self._scroll_to_top()
                    try:
                        show_toast('已刷新', 'info', self, 2400)
                    except Exception:
                        pass
                return
            items = parse_news_page(text)
            if not items:
                self._on_news_error('新闻源没有可用的版本新闻')
                return
            self._news_signature = signature
            try:
                cache = self._cache_path()
                cache.parent.mkdir(parents=True, exist_ok=True)
                cache.write_text(text, encoding='utf-8')
            except OSError:
                pass
            self._render(items)
            self._refresh_manual = False
            if manual:
                QTimer.singleShot(0, self._scroll_to_top)
        except Exception as exc:
            logger.warning('渲染新闻内容失败', exc_info=True)
            self._on_news_error('新闻内容解析失败')

    def _on_news_error(self, message):
        # 完整异常只写日志；UI 统一显示可重试的失败状态。
        self._last_error_reason = str(message or '未知错误')
        logger.warning('新闻页面加载失败: %s', self._last_error_reason)
        self._refresh_manual = False
        self._force_image_refresh = False
        if not self._cards:
            self._show_error('加载失败，请点击重试')
        if self.isVisible():
            self._show_refresh_error_toast()

    def _show_refresh_error_toast(self):
        try:
            show_toast('新闻页面刷新失败，请稍后重试', 'error', self)
        except Exception:
            pass

    def _show_error(self, message):
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        card = QFrame()
        card.setStyleSheet(
            'QFrame { background:rgba(30,41,41,0.88); border:1px solid rgba(255,255,255,0.18);'
            ' border-radius:10px; } QLabel { background:transparent; }'
        )
        layout = QVBoxLayout(card)
        label = ClickableLabel(f'暂时无法获取新闻。\n{message}')
        label.setWordWrap(True)
        label.setStyleSheet('color:#f4fbfb; font-size:13px;')
        label.clicked.connect(lambda: self.load(force=True))
        layout.addWidget(label)
        retry = QPushButton('重试')
        retry.setFixedWidth(90)
        retry.clicked.connect(lambda: self.load(force=True))
        layout.addWidget(retry, 0, Qt.AlignLeft)
        self.cards_layout.addWidget(card)
        self.cards_layout.addStretch(1)

    def _render(self, items):
        # 重建卡片时让旧卡片的图片请求回包失效，避免旧图覆盖新卡片。
        self._image_generation += 1
        while self.cards_layout.count():
            item = self.cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._cards = []
        versions = [item for item in items if item.get('kind') == 'version']
        last_pump = time.monotonic()
        for index, data in enumerate(versions):
            self.cards_layout.addWidget(
                NewsCard(
                    data, self, expanded=(index == 0),
                    is_latest=(index == 0),
                )
            )
            if index == 0 and len(versions) > 1:
                self.cards_layout.addWidget(NewsSection('历 史 版 本'))
            if time.monotonic() - last_pump >= 0.025:
                pump_window_events(self)
                last_pump = time.monotonic()
        history = next((item for item in items if item.get('kind') == 'history'), None)
        if history:
            self.cards_layout.addWidget(HistoryCard(history, self))
        self.cards_layout.addStretch(1)
        self._cards = items

    def _refresh_card_images(self):
        for card in self.cards_container.findChildren(NewsCard):
            card.refresh_image()

    def _prune_caches(self):
        '''限制新闻相关磁盘缓存，避免长期使用后无限增长。'''

        root = scl_dir() / 'cache'
        try:
            image_root = root / 'mcnews_images'
            dirs = [path for path in image_root.iterdir() if path.is_dir()]
            dirs.sort(key=lambda path: path.stat().st_mtime, reverse=True)
            keep = {self._news_signature or 'default'}
            kept = 0
            for path in dirs:
                if path.name in keep:
                    continue
                if kept < 2:
                    kept += 1
                    continue
                safe_rmtree(path)
        except Exception:
            pass
        for name, limit in (('mcnews_detail_images', 80), ('mcnews_details', 40)):
            try:
                folder = root / name
                files = [path for path in folder.iterdir() if path.is_file()]
                files.sort(key=lambda path: path.stat().st_mtime, reverse=True)
                for path in files[limit:]:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        pass
            except Exception:
                continue

    def _image_cache_path(self, url, signature=None):
        key = hashlib.sha1(str(url).encode('utf-8')).hexdigest()
        signature = signature or self._news_signature or 'default'
        return scl_dir() / 'cache' / 'mcnews_images' / signature / key

    def _cached_image(self, url, signature=None):
        path = self._image_cache_path(url, signature)
        if not path.is_file():
            return None
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        return pixmap

    def open_archive_list(self, url, title='', back_page=None):
        url = str(url or '').strip()
        if not url:
            show_toast('历史版本页面地址缺失', 'error', self, 3500)
            return None
        from ui.pages.news_archive import ArchiveListPage
        page = ArchiveListPage(url, title, self.stack)
        page.back_requested.connect(
            (lambda p=page, b=back_page: self._return_from_archive(p, b))
        )
        page.open_archive.connect(
            (lambda next_url, next_title, p=page:
             self.open_archive_list(next_url, next_title, p))
        )
        page.open_version.connect(
            (lambda data, p=page: self.open_archive_version(data, p))
        )
        self.stack.addWidget(page)
        self._archive_pages.append(page)
        self.stack.setCurrentWidget(page)
        return page

    def _return_from_archive(self, page, back_page=None):
        target = back_page or self.news_view
        if self.stack.indexOf(target) >= 0:
            self.stack.setCurrentWidget(target)

    def open_archive_version(self, data, back_page):
        from core import hotload
        page = hotload.build(
            hotload.PAGE_ALIASES['news_detail'],
            {'data': dict(data or {}), 'parent': self.stack},
        )
        hotload.wire(
            page, 'back_requested',
            lambda p=page, b=back_page: self._return_from_archive(p, b),
        )
        self.stack.addWidget(page)
        self._archive_version_pages.append(page)
        self.stack.setCurrentWidget(page)
        return page

    def open_version_detail(self, data):
        '''在主页内部切换到版本详情页，不使用独立窗口。'''

        data = dict(data or {})
        key = str(data.get('version') or data.get('title') or '')
        page = self._detail_pages.get(key)
        if page is None:
            from core import hotload
            page = hotload.build(
                hotload.PAGE_ALIASES['news_detail'],
                {'data': data, 'parent': self.stack},
            )
            hotload.wire(page, 'back_requested', self.show_news_home)
            self.stack.addWidget(page)
            self._detail_pages[key] = page
            while len(self._detail_pages) > 2:
                old_key = next(
                    (k for k, v in self._detail_pages.items() if v is not page),
                    None,
                )
                if old_key is None:
                    break
                old_page = self._detail_pages.pop(old_key)
                self.stack.removeWidget(old_page)
                try:
                    old_page.shutdown()
                except RuntimeError:
                    pass
                old_page.deleteLater()
        self.stack.setCurrentWidget(page)

    def show_news_home(self, force: bool = False):
        self._release_archive_pages()
        self.stack.setCurrentWidget(self.news_view)
        self.load(force=bool(force))
        QTimer.singleShot(0, self._position_back_to_top)
        QTimer.singleShot(0, self._update_back_to_top)

    def _release_archive_pages(self):
        pages = self._archive_pages + self._archive_version_pages
        self._archive_pages = []
        self._archive_version_pages = []
        if not pages:
            return
        if self.stack.currentWidget() in pages:
            self.stack.setCurrentWidget(self.news_view)
        for page in pages:
            self.stack.removeWidget(page)
            try:
                page.shutdown()
            except RuntimeError:
                pass
            page.deleteLater()

    def _release_detail_pages(self):
        if not self._detail_pages:
            return
        pages = list(self._detail_pages.values())
        self._detail_pages.clear()
        if self.stack.currentWidget() is not self.news_view:
            self.stack.setCurrentWidget(self.news_view)
        for page in pages:
            self.stack.removeWidget(page)
            try:
                page.shutdown()
            except RuntimeError:
                pass
            page.deleteLater()

    def request_image(self, label, urls, force=False):
        urls = [u for u in urls or [] if u]
        if not urls:
            label.setText('无新闻图片')
            return
        signature = self._news_signature or 'default'
        generation = self._image_generation
        force = bool(force or self._force_image_refresh)
        if not force:
            for url in urls:
                cached = self._cached_image(url, signature)
                if cached is not None:
                    label.set_source(cached)
                    return
        self._next_image(
            label, urls, signature=signature,
            generation=generation, force=force,
        )

    def _next_image(
        self, label, urls, *, signature='', generation=None, force=False,
    ):
        if not urls:
            try:
                if (
                    isinstance(label, NewsImageLabel)
                    and label.has_source()
                ):
                    # 强制刷新失败时保留旧图，不把正常画面替换成错误提示。
                    return
                label.setText('新闻图片加载失败')
            except RuntimeError:
                pass
            return
        signature = signature or self._news_signature or 'default'
        if generation is None:
            generation = self._image_generation
        url = urls.pop(0)
        if not force:
            cached = self._cached_image(url, signature)
            if cached is not None:
                label.set_source(cached)
                return
        request = QNetworkRequest(QUrl(url))
        request.setRawHeader(b'User-Agent', b'PMGL-Launcher/1.1')
        if force:
            # 手动刷新必须绕过 Qt/系统网络缓存，否则同一 URL 仍可能
            # 返回刷新前的旧图。
            request.setRawHeader(b'Cache-Control', b'no-cache')
            request.setRawHeader(b'Pragma', b'no-cache')
            try:
                request.setAttribute(
                    QNetworkRequest.CacheLoadControlAttribute,
                    QNetworkRequest.AlwaysNetwork,
                )
                request.setAttribute(
                    QNetworkRequest.CacheSaveControlAttribute, False
                )
            except Exception:
                pass
        try:
            request.setTransferTimeout(8000)
        except Exception:
            pass
        reply = self._image_manager.get(request)
        try:
            if not bool(ConfigManager().get('verify_ssl', True)):
                reply.sslErrors.connect(lambda _errors, r=reply: r.ignoreSslErrors())
        except Exception:
            pass
        self._image_pending[reply] = (
            label, urls, url, signature, generation, force,
        )

    def _on_image_finished(self, reply):
        (
            label, urls, url, signature, generation, force,
        ) = self._image_pending.pop(
            reply, (None, [], '', '', -1, False)
        )
        if label is None:
            reply.deleteLater()
            return
        if generation != self._image_generation:
            # 卡片已经重建或手动刷新已开始；旧回包不得写入当前签名
            # 的缓存，否则会把上一张图“刷新”回来。
            reply.deleteLater()
            return
        data = b''
        if reply.error() == QNetworkReply.NoError:
            try:
                length = int(reply.header(QNetworkRequest.ContentLengthHeader) or 0)
            except Exception:
                length = 0
            if length <= MAX_IMAGE_BYTES:
                raw = bytes(reply.readAll())
                if len(raw) <= MAX_IMAGE_BYTES:
                    data = raw
        pixmap = pixmap_from_data(data)
        reply.deleteLater()
        if not pixmap.isNull():
            try:
                if data:
                    cache = self._image_cache_path(url, signature)
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    if force or not cache.is_file():
                        temp = cache.with_name(cache.name + '.tmp')
                        temp.write_bytes(data)
                        os.replace(temp, cache)
                if isinstance(label, NewsImageLabel):
                    label.set_source(pixmap)
                else:
                    label.setPixmap(
                        pixmap.scaled(680, 180, Qt.KeepAspectRatio, Qt.SmoothTransformation)
                    )
                    label.setText('')
                return
            except OSError:
                # 缓存写失败不能阻止当前图片显示。
                try:
                    if isinstance(label, NewsImageLabel):
                        label.set_source(pixmap)
                    else:
                        label.setPixmap(
                            pixmap.scaled(
                                680, 180, Qt.KeepAspectRatio,
                                Qt.SmoothTransformation,
                            )
                        )
                        label.setText('')
                except RuntimeError:
                    pass
                return
            except RuntimeError:
                return
        try:
            self._next_image(
                label, urls, signature=signature,
                generation=generation, force=force,
            )
        except RuntimeError:
            pass


def build(ctx=None):
    parent = ctx.get('parent') if isinstance(ctx, dict) else ctx
    return NewsPage(parent)
