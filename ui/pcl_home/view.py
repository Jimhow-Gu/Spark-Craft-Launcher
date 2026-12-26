"""可嵌入 SCL 主页页面的 PCL 主页容器。"""
from __future__ import annotations

import random
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEventLoop, Qt, QTimer, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSizePolicy, QVBoxLayout, QWidget,
)

from .images import ImageLoader
from .presets import by_key_or_pcl
from .renderer import HomeTheme, PclLabel, RenderContext, render_document
from .service import HomeContent, HomeContentService, HomeMode, HomeSettings
from .xaml import DEFAULT_CAVES, parse_xaml
from ui.widgets.loading_overlay import LoadingOverlay
from ui.widgets.window_pump import pump_window_events


def _mark_theme_ignore(widget: QWidget) -> None:
    """PCL 渲染树自带主题样式，禁止 ThemeManager 二次改写。"""

    widget.setProperty('_theme_ignore', True)
    for child in widget.findChildren(QWidget):
        child.setProperty('_theme_ignore', True)


class PclHomeView(QWidget):
    """四种模式共用的主页显示区。

    它只负责“显示”；来源选择、缓存、版本检查在 HomeContentService。
    """

    content_changed = Signal(object)

    def __init__(
        self, launcher_dir: str | Path, parent: QWidget | None = None,
        cache_dir: str | Path | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("PclHomeView")
        self.setProperty('_theme_ignore', True)
        self.launcher_dir = Path(launcher_dir)
        self.cache_dir = (
            Path(cache_dir) if cache_dir is not None
            else self.launcher_dir / "SCL" / "cache" / "pcl_home"
        )
        self.settings = HomeSettings()
        self._request_id = ""
        self._current_content: HomeContent | None = None
        self._pending_content = None
        self._rendering = False
        self._render_steps = 0
        self._last_render_pump = 0.0
        self._last_scroll = 0
        self._refresh_buttons: list = []
        self._variables: dict[str, str] = {}
        self._variable_render_pending = False
        self._render_ctx: RenderContext | None = None
        self._rendered_view = None
        self._builtin_text_current: dict[str, str] = {}
        self._builtin_text_kind = ''
        self._builtin_text_label: PclLabel | None = None
        self._light = self.palette().color(
            QPalette.Window
        ).lightness() > 128

        self._image_loader = ImageLoader(self.cache_dir / "images", self)
        self._service = HomeContentService(
            self.launcher_dir, self.cache_dir, self
        )
        self._service.content_ready.connect(self._on_content)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: none; }"
            "QScrollBar:vertical { background: rgba(0,0,0,0.10); width: 12px;"
            " border-radius: 6px; }"
            "QScrollBar::handle:vertical { background: rgba(136,221,221,0.34);"
            " border-radius: 6px; min-height: 24px; }"
            "QScrollBar::handle:vertical:hover { background: rgba(136,221,221,0.55); }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
        )
        self.container = QWidget()
        self.container.setAttribute(Qt.WA_TranslucentBackground, True)
        self.container_layout = QVBoxLayout(self.container)
        self.container_layout.setContentsMargins(32, 26, 32, 28)
        self.container_layout.setSpacing(0)
        self.container_layout.setSizeConstraint(QVBoxLayout.SetMinAndMaxSize)
        self.container.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
        self.container_layout.addStretch(0)
        self.scroll.setWidget(self.container)
        root.addWidget(self.scroll, 1)
        self._loading_overlay = LoadingOverlay(self.scroll.viewport())
        self._loading_overlay.attach_to(self.scroll.viewport())
        self._loading_overlay.retry_requested.connect(self.refresh)

    # ------------------------------------------------------------------
    def load(
        self, settings: HomeSettings | None = None, *,
        refresh: bool = False, force: bool = False,
    ) -> None:
        if settings is not None:
            self.settings = settings
            self._variables = dict(settings.variables)
        elif self._variables:
            # 「修改变量」事件可能修改了预设/自定义地址里的变量，刷新时
            # 需要把最新值同步回服务层，而不是仍用首次加载的旧变量。
            self.settings.variables = dict(self._variables)
        self._request_id = str(id(self)) + "-load"
        # 重新加载整页时重新抽取内置提示/回声文本。
        self._builtin_text_current = {}
        self._last_scroll = self.scroll.verticalScrollBar().value()
        # 加载/刷新时清空旧页面，避免旧缓存警告和“刷新中”按钮留在
        # 遮罩后面，也避免数千个旧控件持续重绘拖慢加载。
        self._show_loading(
            '正在刷新主页' if refresh else '正在加载主页', clear=True
        )
        self._set_refresh_busy(True)
        self._service.load(self.settings, self._request_id, force=force)

    def _show_loading(
        self, text: str = '正在加载主页', clear: bool = True,
    ) -> None:
        if clear:
            self._clear()
            self._refresh_buttons = []
        self._loading_overlay.start_auto(text)

    def _set_refresh_busy(self, busy: bool) -> None:
        for button in list(self._refresh_buttons):
            try:
                label = button.property('_pcl_refresh_label') or '刷新'
                button.setText('刷新中…' if busy else str(label))
                button.setEnabled(not busy)
            except RuntimeError:
                continue

    def _bind_refresh_buttons(self, view) -> None:
        self._refresh_buttons = []
        try:
            buttons = view.findChildren(QPushButton)
        except RuntimeError:
            return
        for button in buttons:
            text = (button.text() or '').strip()
            if text in {'刷新', '刷新主页'}:
                button.setProperty('_pcl_refresh_label', text)
                self._refresh_buttons.append(button)

    def _on_variable_changed(self, key: str, value: str) -> None:
        self._variables[str(key)] = str(value)
        self._variable_render_pending = True
        # 页面按钮常常连续修改变量，合并到下一轮事件循环只重绘一次。
        QTimer.singleShot(0, self._apply_variable_render)

    def _apply_variable_render(self) -> None:
        if not self._variable_render_pending:
            return
        self._variable_render_pending = False
        if self._current_content is not None:
            self._render_current()
            self._set_refresh_busy(False)

    def refresh(self) -> None:
        if self._variable_render_pending:
            # “上一张/下一张/隐藏”等事件同时带“修改变量 + 刷新页面”；
            # 这里直接本地重绘，不要重新联网拉取整页。
            self._apply_variable_render()
            return
        # 手动刷新必须强制重新下载，不能复用未变化的版本缓存。
        self.load(refresh=True, force=True)

    def shutdown(self) -> None:
        try:
            self._loading_overlay.stop()
        except RuntimeError:
            pass
        self._service.shutdown()

    def _handle_page_event(self, page: str, section: str = '') -> None:
        """响应 Custom.xaml / 预设里的「切换页面」事件。"""

        try:
            window = self.window()
            if window is None:
                return
            page_key = str(page or '').strip().lower()
            section_key = str(section or '').strip().lower()
            sections = {
                'available', 'installed', 'mod', 'modpack', 'datapack',
                'resourcepack', 'shader', 'backup',
            }
            if page_key in {'1', 'download', 'version', 'versions'}:
                target = section_key if section_key in sections else 'available'
                if hasattr(window, 'show_download_section'):
                    window.show_download_section(target)
                elif hasattr(window, '_switch_page'):
                    window._switch_page(1)
                return
            mapping = {
                '0': 0, 'launch': 0, 'start': 0,
                '2': 2, 'account': 2,
                '3': 3, 'settings': 3,
                '4': 4, 'about': 4,
                '6': 6, 'home': 6, 'news': 6,
            }
            index = mapping.get(page_key)
            if index is not None and hasattr(window, '_switch_page'):
                window._switch_page(index)
        except Exception:
            pass

    def _handle_launch_event(self, version_id: str = '', _extra: str = '') -> None:
        """响应「启动游戏」事件：选择目标版本并走现有启动检查流程。"""

        try:
            window = self.window()
            if window is None:
                return
            home = window.__dict__.get('home_page')
            if home is None:
                try:
                    home = window.home_page
                except Exception:
                    home = None
            if home is None:
                return
            version = str(version_id or '').strip()
            if version and version != getattr(home, 'selected_version_id', None):
                try:
                    home._on_version_clicked(version)
                except Exception:
                    pass
            home._on_action_clicked()
        except Exception:
            pass

    def _apply_page_surface(self, theme: HomeTheme) -> None:
        """所有 PCL 预设和自定义页面都保持透明页面底。

        与新闻页一致，让 SCL 背景图/视频透出；卡片、提示条和文件里显式
        写的 Background 才绘制半透明或自定义表面。
        """

        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet(
            "PclHomeView { background: transparent; }"
            " QScrollArea { background: transparent; border: none; }"
            " QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        try:
            self.scroll.setStyleSheet(
                "QScrollArea { background: transparent; border: none; }"
            )
            self.scroll.viewport().setAutoFillBackground(False)
            self.container.setStyleSheet("background: transparent;")
        except (AttributeError, RuntimeError):
            pass

    def set_light(self, light: bool) -> None:
        light = bool(light)
        if light == self._light:
            return
        self._light = light
        try:
            self._last_scroll = self.scroll.verticalScrollBar().value()
        except (AttributeError, RuntimeError):
            pass
        if self._current_content is not None:
            self._render_current()
            QTimer.singleShot(0, self._restore_scroll)

    # ------------------------------------------------------------------
    def _clear(self) -> None:
        self._refresh_buttons = []
        self._rendered_view = None
        self._builtin_text_kind = ''
        self._builtin_text_label = None
        while self.container_layout.count():
            item = self.container_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.container_layout.addStretch(0)

    def _on_content(self, content: HomeContent, request_id: str) -> None:
        if request_id != self._request_id:
            return
        if self._rendering:
            # 渲染期间 processEvents 可能又收到新内容；先排队，避免重入
            # 构建两套控件树。
            self._pending_content = (content, request_id)
            return
        self._current_content = content
        self.content_changed.emit(content)
        self._render_current()
        try:
            if content.error and not content.text.strip():
                self._refresh_buttons = []
                self._loading_overlay.stop()
            else:
                self._loading_overlay.finish()
        except RuntimeError:
            pass

    def _render_tick(self) -> None:
        self._render_steps += 1
        now = time.monotonic()
        if now - self._last_render_pump < 0.045:
            return
        self._last_render_pump = now
        # 按时间合并事件泵，避免几千个控件渲染时反复进事件循环造成卡顿。
        pump_window_events(self)

    def _render_current(self) -> None:
        content = self._current_content
        self._clear()
        if content is None:
            return
        if content.error and not content.text.strip():
            self._show_error(content.error)
            return
        if not content.text.strip():
            self._show_empty()
            return
        # 旧缓存/镜像可能把 Cloudflare、访问验证 HTML 当成正文缓存下来；
        # 这种内容不是 PCL XAML，渲染出来只会是一页黑字。直接降级为
        # 可读的“源返回验证页”提示，而不是继续 parse_xaml。
        head = content.text.lstrip("\ufeff \t\r\n").lower()
        if (head.startswith(("<!doctype", "<html", "<head", "<body", "<script"))
                or "cf-chl" in head[:1200]
                or "challenge-platform" in head[:1200]
                or "enable javascript and cookies" in head[:1200]):
            self._show_error(content.error or "主页源返回了人机验证/网页内容，不是 PCL 主页 XAML")
            return
        self._rendering = True
        self._render_steps = 0
        self._last_render_pump = time.monotonic()
        try:
            import datetime
            now = datetime.datetime.now()
            root = parse_xaml(content.text)
            theme = HomeTheme.for_light(self._light)
            self._apply_page_surface(theme)
            self.container_layout.setContentsMargins(*theme.page_margin)
            builtin_key = self._builtin_preset_key(content)
            document_context = {
                "date": now.strftime("%Y/%m/%d"),
                "time": now.strftime("%H:%M"),
                "path": str(self.launcher_dir),
            }
            if builtin_key:
                current_text = self._builtin_text_current.get(builtin_key)
                if current_text:
                    document_context[builtin_key] = current_text
            ctx = RenderContext(
                theme=theme,
                image_loader=self._image_loader,
                base_dir=self.launcher_dir,
                cache_dir=self.cache_dir,
                variables=dict(self._variables or self.settings.variables),
                setup=self.settings.setup,
                document_context=document_context,
                reload_callback=self.refresh,
                text_refresh_callback=self._refresh_builtin_text,
                variable_changed=self._on_variable_changed,
                tick_callback=self._render_tick,
                page_callback=self._handle_page_event,
                launch_callback=self._handle_launch_event,
            )
            self._render_ctx = ctx
            view = render_document(root, ctx)
            _mark_theme_ignore(view)
            self._bind_refresh_buttons(view)
            self._rendered_view = view
            if builtin_key:
                labels = view.findChildren(PclLabel)
                if labels:
                    self._builtin_text_kind = builtin_key
                    self._builtin_text_label = labels[0]
                    self._builtin_text_current[builtin_key] = labels[0].text()
            self.container_layout.insertWidget(0, view)
            if content.error:
                friendly = self._friendly_error(content.error)
                prefix = (
                    "已显示缓存"
                    if (content.from_cache or "缓存" in str(content.error))
                    else "提示"
                )
                warning = QLabel(f"{prefix}：{friendly}")
                warning.setWordWrap(True)
                warning.setToolTip(friendly)
                warning.setStyleSheet(
                    "QLabel { color: palette(text);"
                    " background: rgba(240,160,48,0.18);"
                    " border-left: 3px solid #f0a030;"
                    " border-radius: 6px; padding: 7px 10px; }"
                )
                _mark_theme_ignore(warning)
                self.container_layout.insertWidget(0, warning)
            self.container.adjustSize()
            self._set_refresh_busy(False)
            QTimer.singleShot(0, self._restore_scroll)
        except Exception as exc:
            self._show_error(f"主页 XAML 渲染失败：{exc}")
        finally:
            self._rendering = False
            pending = self._pending_content
            self._pending_content = None
            if pending is not None:
                QTimer.singleShot(
                    0, lambda p=pending: self._on_content(p[0], p[1])
                )

    def _builtin_preset_key(self, content=None) -> str:
        content = content if content is not None else self._current_content
        if content is not None:
            source = str(content.source or '')
            if source.startswith('preset:'):
                key = source.split(':', 1)[1].strip().lower()
                if key == 'cave':
                    try:
                        if by_key_or_pcl(key).is_builtin:
                            return key
                    except Exception:
                        pass
        try:
            if self.settings.mode != HomeMode.PRESET:
                return ''
            preset = by_key_or_pcl(self.settings.preset)
            if preset.is_builtin and preset.key == 'cave':
                return preset.key
        except Exception:
            pass
        return ''

    def _refresh_builtin_text(self, kind: str = '', source=None) -> None:
        """内置「回声洞」右上角刷新：只换正文文字，不刷新页面。"""

        key = str(kind or self._builtin_text_kind or '').strip().lower()
        if key != 'cave':
            return
        label = self._builtin_text_label
        if label is None:
            return
        try:
            current = self._builtin_text_current.get(key) or label.text()
        except RuntimeError:
            return
        choices = list(DEFAULT_CAVES)
        if not choices:
            return
        pool = [item for item in choices if item != current] or choices
        new_text = random.choice(pool)
        self._builtin_text_current[key] = new_text
        self._builtin_text_kind = key
        try:
            label.setTextFormat(Qt.PlainText)
            label.setText(new_text)
            label.updateGeometry()
            parent = label.parentWidget()
            card = None
            while parent is not None:
                layout = parent.layout()
                if layout is not None:
                    try:
                        layout.invalidate()
                        layout.activate()
                    except RuntimeError:
                        pass
                schedule = getattr(parent, '_schedule_sync_min_height', None)
                if callable(schedule):
                    card = parent
                parent = parent.parentWidget()
            if card is not None:
                card._sync_min_height()
            root = self._rendered_view
            if root is not None:
                if hasattr(root, '_sync_content_height'):
                    root._sync_content_height()
                root.updateGeometry()
            self.container_layout.invalidate()
            self.container_layout.activate()
            self.container.adjustSize()
        except RuntimeError:
            pass

    def _restore_scroll(self) -> None:
        bar = self.scroll.verticalScrollBar()
        if self._last_scroll and bar.maximum() > 0:
            bar.setValue(min(self._last_scroll, bar.maximum()))

    def _show_empty(self) -> None:
        # 空白模式只保留 SCL 背景，不显示占位标题或内容。
        self.container_layout.addStretch(1)

    @staticmethod
    def _friendly_error(message):
        from core.net import summarize_network_error
        text = str(message or '').strip()
        prefixes = (
            '联网失败，已显示缓存：', '联网失败，已显示缓存:',
            '已显示缓存：', '已显示缓存:',
            '联网失败：', '联网失败:',
        )
        changed = True
        while changed:
            changed = False
            for prefix in prefixes:
                if text.startswith(prefix):
                    text = text[len(prefix):].strip()
                    changed = True
        if not text:
            return '当前显示的是上次缓存内容。'
        low = text.lower()
        summary = summarize_network_error(text)
        if summary:
            return summary
        if '403' in low:
            return '主页源拒绝了访问（403），该预设地址可能需要更新。'
        if '404' in low:
            return '预设地址已失效（404），请切换其他主页预设。'
        if any(token in low for token in ('521', '502', '503', 'timeout', 'timed out')):
            return '主页源暂时不可用，请稍后重试或切换其他预设。'
        if any(token in low for token in ('name resolution', 'failed to resolve', 'nodename nor servname', 'getaddrinfo')):
            return '主页源域名无法解析，请稍后重试或切换其他预设。'
        if '人机验证' in text or '验证页' in text or 'challenge' in low:
            return '主页源返回了人机验证页，不是 PCL 主页；请稍后重试或切换其他预设。'
        if '主页 xaml 渲染失败' in low:
            return text
        return text[:180] + ('…' if len(text) > 180 else '')

    def _show_error(self, message: str) -> None:
        if self._light:
            card_style = (
                "QFrame { background: rgba(220,80,80,0.08);"
                " border: 1px solid rgba(220,80,80,0.30); border-radius: 8px; }"
                "QLabel { color: #7a2020; background: transparent; }"
            )
            title_color = "#a02a2a"
            body_color = "rgba(100,30,30,0.82)"
        else:
            card_style = (
                "QFrame { background: rgba(220,80,80,0.12);"
                " border: 1px solid rgba(220,80,80,0.35); border-radius: 8px; }"
                "QLabel { color: #f0d0d0; background: transparent; }"
            )
            title_color = "#ffb3b3"
            body_color = "rgba(255,220,220,0.85)"
        card = QFrame()
        card.setStyleSheet(card_style)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 14)
        title = QLabel("主页加载失败")
        title.setStyleSheet(
            f"font-size: 14px; font-weight: 700; color: {title_color};"
        )
        lay.addWidget(title)
        body = QLabel(self._friendly_error(message))
        body.setWordWrap(True)
        body.setToolTip(str(message or ''))
        body.setStyleSheet(
            f"font-size: 12px; color: {body_color}; background: transparent;"
        )
        lay.addWidget(body)
        row = QHBoxLayout()
        retry = QPushButton("重试")
        retry.clicked.connect(self.refresh)
        open_btn = QPushButton("打开主页文件夹")
        open_btn.clicked.connect(self.open_home_folder)
        row.addWidget(retry)
        row.addWidget(open_btn)
        row.addStretch(1)
        lay.addLayout(row)
        _mark_theme_ignore(card)
        self.container_layout.insertWidget(0, card)

    def open_home_folder(self) -> None:
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        folder = self.launcher_dir / "PCL"
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
