from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QListWidgetItem, QLabel, QMessageBox, QApplication, QPushButton, QGraphicsOpacityEffect, QFrame, QDialog, QMenu)
from PySide6.QtCore import (Qt, QPoint, Property, QPropertyAnimation, QVariantAnimation, QEasingCurve, QTimer, QSize, QEvent, QRect, QRectF, Slot)
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPainterPath, QPixmap, QRegion
import os
import time
from datetime import datetime, time as datetime_time, timedelta
from pathlib import Path
from core.app_font import ui_font
from core.background import get_settings
from ui.widgets.account_card import AccountCard
from ui.widgets.download_status_bar import DownloadStatusBar
from ui.widgets.painted_icons import set_button_icon
from ui.widgets.media_button import MediaButton
from ui.widgets.title_bar import WindowTitleBar
from ui.widgets.no_wheel import WheelGuard
from ui.widgets.background_widget import BackgroundWidget
from ui.widgets.snow_effect import FestivalDecorOverlay, SnowOverlay
from ui.widgets.fireworks_effect import TitleFireworksOverlay
from ui.widgets.window_border import WindowBorderOverlay
from ui.widgets.window_resize import WindowResizeOverlay
from ui.widgets.window_pump import _WindowInputGuard
from ui.widgets.side_panel import SidePanel
from ui.widgets.side_nav import SideNavList, NAV_HEADER_ROLE, NAV_ICON_ROLE
from ui.widgets.brand_logo import BrandLogo
from ui.theme import ThemeManager
from core.build_info import BUILD_LABEL, RELEASE_BUILD, RESOURCE_PACK_SEQUENCE, EXECUTABLE_BUILD
from core.release_info import CURRENT_VERSION
from core.seasonal import (
    fireworks_season_id, is_christmas, is_fireworks_period,
    is_snow_period, is_spring_festival_period, next_season_boundary,
    snow_season_id,
)
from core.taskbar_progress import taskbar_progress
from core import hotload
from ui.widgets.page_host import PageHost
from ui.scaling import apply_control_scale, apply_widget_scale, control_scale

_WINDOW_FILTER_EVENTS = frozenset((
    QEvent.Enter, QEvent.Leave, QEvent.DragEnter, QEvent.DragMove, QEvent.Drop,
    QEvent.ApplicationDeactivate, QEvent.ApplicationActivate, QEvent.Show,
))


def _seasonal_effect_default_enabled(effect: str, available: bool) -> bool:
    """节日期间默认开启对应特效；用户在当前周期手动关闭才保持关闭。

    每个节日周期记录单独标记：进入新周期时重置为开启，避免上一次关闭
    状态或旧配置残留导致“到了时间却没有特效”。
    """

    if not available:
        return False
    if effect == 'snow':
        enabled_key = 'lidong_snow_enabled'
        season_key = 'lidong_snow_season'
        current_season = snow_season_id()
    else:
        enabled_key = 'newyear_fireworks_enabled'
        season_key = 'newyear_fireworks_season'
        current_season = fireworks_season_id()
    try:
        from core.config import ConfigManager
        config = ConfigManager()
        stored_season = str(config.get(season_key, '') or '')
        if current_season and stored_season != current_season:
            config.set(enabled_key, True, auto_save=False)
            config.set(season_key, current_season, auto_save=False)
            config.save()
            return True
        return bool(config.get(enabled_key, True))
    except Exception:
        return True


def _ms_until_season_boundary(now: datetime | None = None) -> int:
    """距离下一个节日特效边界（0 点、18 点、次日 6 点）的毫秒数。"""

    now = now or datetime.now()
    try:
        boundary = next_season_boundary(now)
    except Exception:
        next_day = (now + timedelta(days=1)).date()
        boundary = datetime.combine(next_day, datetime_time.min)
    return max(1000, int((boundary - now).total_seconds() * 1000) + 1200)


class _DepthOverlay(QWidget):
    '''轻量压暗遮罩；替代会整棵控件树离屏重绘的 QGraphicsColorizeEffect。'''

    def __init__(self, parent=None):
        super().__init__(parent)
        self._alpha = 0
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet('background: transparent;')
        self.hide()

    def set_depth(self, depth):
        try:
            value = max(0, min(100, int(depth)))
        except (TypeError, ValueError):
            value = 0
        self._alpha = int(round(value / 100.0 * 0.6 * 255))
        self.setVisible(value > 0)
        self.update()

    def paintEvent(self, event):
        if self._alpha <= 0:
            return
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, self._alpha))
        painter.end()


class _PageFadeOverlay(QWidget):
    '''页面切换暗色淡出遮罩：自绘透明度，替代整页离屏纹理。'''

    def __init__(self, parent=None):
        super().__init__(parent)
        self._opacity = 0.0
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setStyleSheet('background: transparent;')
        self.hide()

    def get_opacity(self):
        return self._opacity

    def set_opacity(self, value):
        self._opacity = max(0.0, min(1.0, float(value)))
        self.update()

    opacity = Property(float, get_opacity, set_opacity)

    def paintEvent(self, event):
        if self._opacity <= 0.001:
            return
        rect = self.rect()
        width, height = rect.width(), rect.height()
        if width <= 0 or height <= 0:
            return
        radius = 14.0
        path = QPainterPath()
        path.moveTo(0, 0)
        path.lineTo(max(0.0, width - radius), 0)
        path.quadTo(width, 0, width, min(radius, height / 2.0))
        path.lineTo(width, max(radius, height - radius))
        path.quadTo(width, height, max(0.0, width - radius), height)
        path.lineTo(0, height)
        path.closeSubpath()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.fillPath(
            path,
            QColor(18, 23, 23, int(round(225 * self._opacity))),
        )
        painter.end()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        try:
            from ui.widgets.tab_animation import install_tab_animations
            install_tab_animations(QApplication.instance())
        except Exception:
            pass
        try:
            from core.thread_guard import install_thread_guard
            install_thread_guard(QApplication.instance())
        except Exception:
            pass
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAutoFillBackground(False)
        self.setStyleSheet('QMainWindow { background: transparent; border: none; }')
        self.setWindowState(Qt.WindowNoState)
        self._native_taskbar_styles_applied = False
        self._apply_native_taskbar_styles()
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen is not None else None
        min_width = WindowResizeOverlay.MIN_WIDTH
        min_height = WindowResizeOverlay.MIN_HEIGHT
        width = 1500
        height = 844
        if available is not None:
            width = min(
                width,
                max(min_width, int(available.width() * 0.86)),
            )
            height = min(
                height,
                max(min_height, int(available.height() * 0.86)),
            )
        try:
            from core.config import ConfigManager
            config = ConfigManager()
            saved_width = int(
                config.get('launcher_window_width', 0) or 0
            )
            saved_height = int(
                config.get('launcher_window_height', 0) or 0
            )
        except Exception:
            saved_width = 0
            saved_height = 0
        if saved_width > 0 and saved_height > 0:
            # 宽高独立恢复，不再按 16:9 强制锁定。
            width = max(min_width, saved_width)
            height = max(min_height, saved_height)
        if available is not None:
            width = min(width, max(min_width, available.width()))
            height = min(height, max(min_height, available.height()))
        self._ui_scale = 0.0
        self._ui_scale_initialized = False
        self._ui_load_mode = False
        self._pump_depth = 0
        self._window_input_guard = None
        self._window_interaction_count = 0
        self._was_minimized = False
        self._restore_animation_pending = False
        self._minimize_animator = None
        self._close_animator = None
        self._perf_timer = None
        self._perf_last = 0.0
        self._perf_started_at = 0.0
        self._perf_late = 0
        self._perf_healthy = 0
        self._depth_overlay = None
        self.resize(width, height)
        self.setMinimumSize(min_width, min_height)
        self.setWindowTitle('Spark Craft Launcher')
        app = QApplication.instance()
        if app is not None and not app.windowIcon().isNull():
            self.setWindowIcon(app.windowIcon())
        self._download_manager = None
        try:
            from core.download_manager import DownloadManager
            DownloadManager.add_creation_listener(self._bind_download_manager)
        except Exception:
            pass
        self._music_player = None
        self._music_initial_pause = False
        self._music_started = False
        self._account_card_started = False
        self._media_backgrounded = False
        self._game_running = False
        self._running_versions = set()
        self._game_media_paused = False
        self._game_video_was_playing = False
        self._game_music_was_playing = False
        self._update_checker = None
        self._update_dialog = None
        self._pending_update_info = None
        self._pending_update_kind = 'version'
        self._latest_update_info = None
        self._available_update_info = None
        self._available_update_kind = ''
        self._update_checking = False
        self._pending_update_log_open = False
        self._update_log_dialog = None
        self._update_worker = None
        self._update_downloading = False
        self._update_task_id = 'launcher_update'
        self._update_download_percent = 0
        self._update_download_path = ''
        self._update_download_version = ''
        self._update_channel = 'kernel'
        self._update_speed = None
        self._update_notified_tag = ''
        self._unpublished_notified_tag = ''
        self._update_prepared = False
        self._update_prepared_tag = ''
        self._update_prepare_error = ''
        self._video_resume_pending = False
        self._music_resume_pending = False
        self._music_auto_started = False
        try:
            self._snow_available = bool(is_snow_period())
        except Exception:
            self._snow_available = False
        try:
            self._fireworks_available = bool(is_fireworks_period())
        except Exception:
            self._fireworks_available = False
        self._snow_enabled = True
        self._fireworks_enabled = True
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)
        self.central = BackgroundWidget()
        self.central.setStyleSheet('background: transparent; border: none;')
        self.central.setAcceptDrops(True)
        self.setAcceptDrops(True)
        self.setCentralWidget(self.central)
        self.border_overlay = WindowBorderOverlay(self)
        self.root_layout = QVBoxLayout(self.central)
        self.root_layout.setContentsMargins(0, 0, 0, 0)
        self.root_layout.setSpacing(0)
        self.title_bar = WindowTitleBar(self)
        self.root_layout.addWidget(self.title_bar)
        self.body = QWidget()
        self.body.setStyleSheet('background:transparent; border:none;')
        self.main_layout = QHBoxLayout(self.body)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        self.root_layout.addWidget(self.body, 1)
        self.resize_overlay = WindowResizeOverlay(self)
        self._sidebar_collapsed_width = 90
        self._sidebar_expanded_width = 180
        self.title_bar.set_left_margin(self._sidebar_collapsed_width + 12)
        self._sidebar_expanded = False
        self._sidebar_anim = None
        self._sidebar_spacer_anim = None
        self._media_button_anims = []
        self._sidebar_collapse_timer = QTimer(self)
        self._sidebar_collapse_timer.setSingleShot(True)
        self._sidebar_collapse_timer.setInterval(140)
        self._sidebar_collapse_timer.timeout.connect(self._collapse_sidebar)

        # 侧栏默认是图标轨道；鼠标进入时以覆盖层方式展开，
        # 不改变右侧页面宽度，避免展开动画触发布局抖动。
        self.left_panel = SidePanel(self.central)
        self.left_panel.setStyleSheet('background: transparent;')
        self.left_panel.setGeometry(
            0, 0, self._sidebar_collapsed_width, self.central.height()
        )
        left_layout = QVBoxLayout(self.left_panel)
        left_layout.setContentsMargins(0, 0, 0, 4)
        left_layout.setSpacing(0)
        self._sidebar_header = QWidget()
        self._sidebar_header.setFixedHeight(56)
        self._sidebar_header.setStyleSheet('background:transparent;')
        self._sidebar_header_layout = QHBoxLayout(self._sidebar_header)
        self._sidebar_header_layout.setContentsMargins(31, 0, 0, 0)
        self._sidebar_header_layout.setSpacing(8)
        self.brand_logo = BrandLogo(28)
        self._sidebar_header_layout.addWidget(self.brand_logo)
        self.brand_label = QLabel('Spark Craft Launcher')
        self.brand_label.setFont(ui_font(12, QFont.DemiBold))
        self.brand_label.setStyleSheet('color:#88DDDD; background:transparent;')
        self.brand_label.setWordWrap(True)
        self.brand_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.brand_label.setMaximumWidth(162)
        self.brand_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._sidebar_brand_effect = QGraphicsOpacityEffect(self.brand_label)
        self._sidebar_brand_effect.setOpacity(0.0)
        self.brand_label.setGraphicsEffect(self._sidebar_brand_effect)
        self._sidebar_brand_anim = None
        self.brand_label.hide()
        self._sidebar_header_layout.addWidget(self.brand_label, 1)
        self._sidebar_header_layout.addStretch(0)
        left_layout.addWidget(self._sidebar_header)
        self.account_card = AccountCard()
        self.account_card.set_avatar_only(True)
        self.account_card.clicked.connect((lambda: self._switch_page(2)))
        self._avatar_fail_toast_shown = False
        self.account_card.avatar_failed.connect(self._on_avatar_failed)
        left_layout.addWidget(self.account_card, 0, Qt.AlignHCenter)
        self.nav_list = SideNavList()
        from core.resources import tr as _tr
        self._add_nav_item(_tr('nav.home', '主页'), 6, None, 'home')
        self._add_nav_item(_tr('nav.launch', '启动'), 0, None, 'play')
        self._add_nav_header(_tr('nav.group.games', '游戏版本'))
        self._add_nav_item(_tr('nav.download', '下载'), 1, 'available', 'download')
        self._add_nav_header(_tr('nav.group.community', '社区资源'))
        self._add_nav_item(_tr('nav.mods', '模组'), 1, 'mod', 'components')
        self._add_nav_item(_tr('nav.modpacks', '整合包'), 1, 'modpack', 'package')
        self._add_nav_item(_tr('nav.datapacks', '数据包'), 1, 'datapack', 'database')
        self._add_nav_item(_tr('nav.resourcepacks', '资源包'), 1, 'resourcepack', 'palette')
        self._add_nav_item(_tr('nav.shaders', '光影包'), 1, 'shader', 'sun')
        self._add_nav_header(_tr('nav.group.general', '通用'))
        self._add_nav_item(_tr('nav.settings', '设置'), 3, None, 'gear')
        self._add_nav_item(_tr('nav.about', '关于'), 4, None, 'info')
        left_layout.addWidget(self.nav_list, 1)
        media_row = QWidget()
        media_row.setFixedHeight(28)
        media_row.setStyleSheet('background:transparent;')
        self.video_toggle_btn = MediaButton(media_row)
        self.video_toggle_btn.setFixedSize(28, 28)
        self.video_toggle_btn.setIconSize(QSize(16, 16))
        self.video_toggle_btn.setToolTip('播放/暂停背景视频')
        self.video_toggle_btn.clicked.connect(self._toggle_background_video)
        self.music_toggle_btn = MediaButton(media_row)
        self.music_toggle_btn.setFixedSize(28, 28)
        self.music_toggle_btn.setIconSize(QSize(16, 16))
        self.music_toggle_btn.setToolTip('播放/暂停背景音乐')
        self.music_toggle_btn.clicked.connect(self._toggle_background_music)
        self.snow_toggle_btn = MediaButton(media_row)
        self.snow_toggle_btn.setFixedSize(28, 28)
        self.snow_toggle_btn.setIconSize(QSize(16, 16))
        self.snow_toggle_btn.clicked.connect(self._toggle_snow_effect)
        self.snow_toggle_btn.hide()
        self.fireworks_toggle_btn = MediaButton(media_row)
        self.fireworks_toggle_btn.setFixedSize(28, 28)
        self.fireworks_toggle_btn.setIconSize(QSize(16, 16))
        self.fireworks_toggle_btn.clicked.connect(self._toggle_fireworks_effect)
        self.fireworks_toggle_btn.hide()
        self._snow_enabled = _seasonal_effect_default_enabled(
            'snow', self._snow_available
        )
        self._fireworks_enabled = _seasonal_effect_default_enabled(
            'fireworks', self._fireworks_available
        )
        self._update_snow_button()
        self._update_fireworks_button()
        self.media_row = media_row
        self._festival_menu = None
        for menu_host in (self.left_panel, self.nav_list, media_row):
            try:
                menu_host.setContextMenuPolicy(Qt.CustomContextMenu)
                menu_host.customContextMenuRequested.connect(
                    lambda pos, host=menu_host: self._show_festival_menu(
                        host.mapToGlobal(pos)
                    )
                )
            except Exception:
                pass
        left_layout.addWidget(media_row)
        self.status_label = QLabel(f'V{CURRENT_VERSION}')
        self.status_label.setStyleSheet('color:#A8C8C8; font-weight:500; background:transparent;')
        self.status_label.setFont(ui_font(9))
        self.status_label.setAlignment(Qt.AlignCenter)
        self.status_label.setFixedWidth(self._sidebar_collapsed_width)
        self.status_label.setFixedHeight(14)
        self.status_label.setToolTip(
            f'{BUILD_LABEL}' + chr(10) +
            f'Release 构建号：{RELEASE_BUILD}' + chr(10) +
            f'资源包序号：{RESOURCE_PACK_SEQUENCE}' + chr(10) +
            f'可执行程序/DLL 构建号：{EXECUTABLE_BUILD}'
        )
        left_layout.addWidget(self.status_label)
        self.central.video_state_changed.connect((lambda _playing: self._update_media_buttons()))
        QTimer.singleShot(0, self._update_media_buttons)
        self.page_stack = QStackedWidget()
        self.page_stack.setFrameShape(QFrame.NoFrame)
        self.page_stack.setStyleSheet('QStackedWidget { border: none; background: transparent; }')
        self.download_bar = DownloadStatusBar()
        self.download_bar.clicked.connect(self.show_download_manager_page)
        self.right_panel = QWidget()
        self.right_panel.setStyleSheet('background:transparent; border:none;')
        self.right_layout = QVBoxLayout(self.right_panel)
        self.right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_layout.setSpacing(0)
        self.right_layout.addWidget(self.page_stack, 1)
        self.right_layout.addWidget(self.download_bar)
        self.sidebar_spacer = QWidget()
        self.sidebar_spacer.setFixedWidth(self._sidebar_collapsed_width)
        self.sidebar_spacer.setStyleSheet('background: transparent;')
        self.main_layout.addWidget(self.sidebar_spacer)
        self.main_layout.addWidget(self.right_panel, 1)
        self.left_panel.raise_()
        self._set_sidebar_expanded(False, animate=False)
        QTimer.singleShot(0, self._update_sidebar_geometry)
        self._download_return_widget = None
        self.game_settings_page = None
        self._wheel_guard = WheelGuard(self)
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self._wheel_guard)
        # 先建立主题、调色板和全局样式，再创建页面。页面构造时即可拿到
        # 正确主题，避免启动后再遍历成千上万个控件重刷样式。
        self.theme_manager = ThemeManager(self)
        try:
            from core.config import ConfigManager
            self.theme_manager.apply(
                ConfigManager().get('theme', 'system'), animate=False
            )
            # BrandLogo 在 ThemeManager 之前创建；主题应用后立即同步初始素材。
            self.brand_logo.set_light(self.theme_manager.is_light())
        except Exception:
            pass
        self.init_all_pages()
        # 只保留 currentItemChanged：鼠标点击、键盘导航和程序化选中都走同一
        # 入口，避免 itemClicked 再触发一次页面切换/扫描。
        self.nav_list.currentItemChanged.connect(self._on_page_changed)
        self.festival_decor = FestivalDecorOverlay(self.central)
        self.festival_decor.setGeometry(self.central.rect())
        self.festival_decor.lower()
        self.snow_overlay = SnowOverlay(self.central)
        self.snow_overlay.setGeometry(self.central.rect())
        self.snow_overlay.set_active(self._snow_available and self._snow_enabled)
        self.fireworks_overlay = TitleFireworksOverlay(self.title_bar)
        self.title_bar.attach_fireworks(self.fireworks_overlay)
        self._update_fireworks_button()
        self.fireworks_overlay.set_active(self._fireworks_available and self._fireworks_enabled)
        self._refresh_festival_decor()
        self._snow_check_timer = QTimer(self)
        self._snow_check_timer.setSingleShot(True)
        self._snow_check_timer.timeout.connect(self._on_snow_check_timer)
        self._schedule_snow_check()
        self._schedule_startup_tasks()
        self._sync_safe_mode_banner()
        try:
            hotload.register_window(self)
        except Exception:
            pass
        QTimer.singleShot(800, self._apply_window_mask)

    def _refresh_account_card_startup(self):
        if getattr(self, '_closing', False):
            return
        if self._defer_heavy_task(self._refresh_account_card_startup):
            return
        try:
            self.refresh_account_card()
        except Exception:
            pass

    def _defer_heavy_task(self, callback, delay=250):
        '''加载遮罩显示或用户正在拖动/缩放窗口时，推迟媒体初始化。'''

        if getattr(self, '_closing', False):
            return False
        busy = getattr(self, '_window_interaction_count', 0) > 0
        overlay = getattr(self, '_page_loading_overlay', None)
        if overlay is not None:
            try:
                busy = busy or (
                    overlay.isVisible()
                    and getattr(overlay, '_mode', '') in ('loading', 'finishing')
                )
            except RuntimeError:
                pass
        if busy:
            QTimer.singleShot(int(delay), callback)
            return True
        return False

    def _init_music_player(self):
        if getattr(self, '_closing', False):
            return
        if self._defer_heavy_task(self._init_music_player):
            return
        try:
            from core.music import list_music_files
            if not list_music_files():
                self._update_media_buttons()
                return
        except Exception:
            pass
        try:
            self.music_player
        except Exception:
            pass
        self._update_media_buttons()

    def _bind_download_manager(self, manager):
        if getattr(self, '_download_manager', None) is manager:
            return
        old = getattr(self, '_download_manager', None)
        if old is not None:
            try:
                old.changed.disconnect(self._refresh_download_bar)
            except (RuntimeError, TypeError):
                pass
        manager.changed.connect(self._refresh_download_bar)
        self._download_manager = manager
        try:
            self._refresh_download_bar()
        except Exception:
            pass

    @property
    def download_manager(self):
        # 状态栏只是占位：第一次真正需要下载/查看下载页时才创建管理器。
        manager = self._download_manager
        if manager is None:
            from core.download_manager import DownloadManager
            manager = DownloadManager.instance()
            if self._download_manager is not manager:
                self._bind_download_manager(manager)
        return self._download_manager

    @property
    def music_player(self):
        player = self._music_player
        if player is None:
            from core.music import BackgroundMusicPlayer
            player = BackgroundMusicPlayer.instance()
            self._music_player = player
            player.state_changed.connect(self._update_media_buttons)
            if getattr(self, '_music_initial_pause', False):
                player.pause(remember=False)
        return player

    def _add_nav_header(self, text):
        item = QListWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
        item.setData(NAV_HEADER_ROLE, True)
        self.nav_list.addItem(item)

    def _add_nav_item(self, text, page_index, section, icon_name=None):
        item = QListWidgetItem(text)
        item.setData(Qt.UserRole, (page_index, section))
        item.setData(NAV_ICON_ROLE, icon_name or '')
        self.nav_list.addItem(item)

    def _is_sidebar_widget(self, widget):
        try:
            return bool(
                isinstance(widget, QWidget)
                and (
                    widget is self.left_panel
                    or self.left_panel.isAncestorOf(widget)
                )
            )
        except RuntimeError:
            return False

    def _set_sidebar_brand_visible(self, visible: bool, animate: bool=True):
        label = getattr(self, 'brand_label', None)
        effect = getattr(self, '_sidebar_brand_effect', None)
        if label is None or effect is None:
            return
        if self._sidebar_brand_anim is not None:
            try:
                self._sidebar_brand_anim.stop()
            except RuntimeError:
                pass
            self._sidebar_brand_anim = None
        if not animate:
            effect.setOpacity(1.0 if visible else 0.0)
            label.setVisible(visible)
            return
        if visible:
            label.show()
        animation = QPropertyAnimation(effect, b'opacity', self)
        animation.setDuration(120 if visible else 90)
        animation.setStartValue(effect.opacity())
        animation.setEndValue(1.0 if visible else 0.0)
        animation.setEasingCurve(QEasingCurve.OutCubic)
        if not visible:
            animation.finished.connect(label.hide)
        else:
            animation.finished.connect(lambda: effect.setOpacity(1.0))
        self._sidebar_brand_anim = animation
        animation.start()

    def _expand_sidebar(self):
        self._sidebar_collapse_timer.stop()
        if self._sidebar_expanded:
            return
        self._set_sidebar_expanded(True)

    def _collapse_sidebar(self):
        if not self._sidebar_expanded:
            return
        try:
            if self.left_panel.rect().contains(
                self.left_panel.mapFromGlobal(QCursor.pos())
            ):
                return
        except RuntimeError:
            return
        self._set_sidebar_expanded(False)

    def _animate_sidebar_spacer(self, target_width: int, animate: bool=True, duration: int=190):
        # 侧栏展开采用覆盖层方式，固定右侧内容的左边距，避免每一帧都
        # 触发整页 reflow/重绘（页面刚加载完或复杂列表时会明显卡一下）。
        if self._sidebar_spacer_anim is not None:
            try:
                self._sidebar_spacer_anim.stop()
            except RuntimeError:
                pass
            self._sidebar_spacer_anim = None
        self.sidebar_spacer.setFixedWidth(self._sidebar_collapsed_width)

    def _set_version_label(self, expanded: bool, animate: bool=True):
        self.status_label.setFixedWidth(
            self._sidebar_expanded_width if expanded
            else self._sidebar_collapsed_width
        )

        def apply_text():
            if expanded:
                # 展开侧栏显示完整三层版本：DLL<内核>.h<热更>.c<冷更>。
                self.status_label.setFont(ui_font(8.5))
                self.status_label.setText(hotload.version_label())
            else:
                self.status_label.setFont(ui_font(9))
                self.status_label.setText(f'V{CURRENT_VERSION}')

        anim = getattr(self, '_status_label_anim', None)
        if anim is not None:
            try:
                anim.stop()
            except RuntimeError:
                pass
            self._status_label_anim = None
        try:
            effect = getattr(self, '_status_label_effect', None)
            if effect is not None:
                self.status_label.setGraphicsEffect(None)
                self._status_label_effect = None
        except RuntimeError:
            pass
        if not animate or not self.isVisible():
            apply_text()
            return
        try:
            effect = QGraphicsOpacityEffect(self.status_label)
            effect.setOpacity(1.0)
            self.status_label.setGraphicsEffect(effect)
            animation = QVariantAnimation(self)
            animation.setDuration(150)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.OutCubic)
            swapped = [False]

            def apply(value):
                t = max(0.0, min(1.0, float(value)))
                if t < 0.5:
                    effect.setOpacity(1.0 - t / 0.5)
                else:
                    if not swapped[0]:
                        apply_text()
                        swapped[0] = True
                    effect.setOpacity((t - 0.5) / 0.5)

            def finish():
                self._status_label_anim = None
                self._status_label_effect = None
                try:
                    if self.status_label.graphicsEffect() is effect:
                        self.status_label.setGraphicsEffect(None)
                except RuntimeError:
                    pass

            animation.valueChanged.connect(apply)
            animation.finished.connect(finish)
            self._status_label_anim = animation
            self._status_label_effect = effect
            animation.start()
        except Exception:
            apply_text()

    def _set_sidebar_expanded(self, expanded: bool, animate: bool=True):
        expanded = bool(expanded)
        animate = bool(animate and self.isVisible())
        if self._sidebar_anim is not None:
            try:
                self._sidebar_anim.stop()
            except RuntimeError:
                pass
            self._sidebar_anim = None
        self._sidebar_expanded = expanded
        try:
            self.left_panel.set_expanded(expanded)
        except AttributeError:
            pass
        target_width = (
            self._sidebar_expanded_width
            if expanded else self._sidebar_collapsed_width
        )
        self._animate_sidebar_spacer(
            target_width, animate,
            190 if expanded else 160,
        )
        self._animate_media_buttons(
            target_width,
            190 if expanded else 160,
            animate,
        )
        self.nav_list.set_collapsed(not expanded)
        self._set_version_label(expanded, animate)
        self.account_card.set_compact(
            not expanded, self._sidebar_expanded_width - 20,
            animate,
        )
        # 侧栏移动过程中先隐藏标题，等面板完全停稳后再淡入，避免拖影。
        self._set_sidebar_brand_visible(False, animate=False)
        if expanded:
            self.title_bar.set_title_visible(False, animate=False)
        if not animate:
            self.left_panel.setGeometry(
                0, 0, target_width, self.central.height()
            )
            self.left_panel.raise_()
            self._position_media_buttons(target_width)
            if expanded:
                self._set_sidebar_brand_visible(
                    bool(getattr(self, '_title_available', True)),
                    animate=False,
                )
            else:
                self.title_bar.set_title_visible(
                    getattr(self, '_title_available', True)
                )
            return
        animation = QPropertyAnimation(self.left_panel, b'geometry', self)
        animation.setDuration(190 if expanded else 160)
        animation.setStartValue(self.left_panel.geometry())
        animation.setEndValue(
            QRect(0, 0, target_width, self.central.height())
        )
        animation.setEasingCurve(QEasingCurve.OutCubic)
        animation.valueChanged.connect(self._on_sidebar_geometry_frame)
        animation.finished.connect(
            lambda value=expanded: self._on_sidebar_anim_finished(value)
        )
        self._sidebar_anim = animation
        animation.start()

    def _on_sidebar_geometry_frame(self, rect):
        try:
            width = rect.width()
        except AttributeError:
            width = self.left_panel.width()
        self.left_panel.update()
        try:
            self.media_row.update()
        except RuntimeError:
            pass
        # 收起时旧侧栏区域会重新露出，主动刷新页面区域，避免残影。
        self.body.update(QRect(0, 0, max(width, self._sidebar_expanded_width), self.central.height()))

    def _on_sidebar_anim_finished(self, expanded: bool):
        self._sidebar_anim = None
        target_width = (
            self._sidebar_expanded_width
            if expanded else self._sidebar_collapsed_width
        )
        self.left_panel.setGeometry(
            0, 0, target_width, self.central.height()
        )
        self.left_panel.raise_()
        self._position_media_buttons(target_width)
        self.left_panel.update()
        self.body.update()
        if expanded:
            self._set_sidebar_brand_visible(
                bool(getattr(self, '_title_available', True)),
                animate=True,
            )
        else:
            self.title_bar.set_title_visible(
                getattr(self, '_title_available', True), animate=True
            )

    def _media_button_targets(self, width):
        total = max(0, int(width))

        def _visible(*buttons):
            return [
                button for button in buttons
                if button is not None and button.isVisible()
            ]

        # 固定 2×2 田字布局：上排雪花/烟花，下排视频/音乐；
        # 侧栏展开和收起都保持同样的两行对齐，不再横排。
        top_buttons = _visible(
            getattr(self, 'snow_toggle_btn', None),
            getattr(self, 'fireworks_toggle_btn', None),
        )[:2]
        bottom_buttons = _visible(
            self.video_toggle_btn, self.music_toggle_btn
        )[:2]
        if not top_buttons and not bottom_buttons:
            return []
        button_w = max(1, int(self.video_toggle_btn.width()))
        button_h = max(1, int(self.video_toggle_btn.height()))
        total_visible = len(top_buttons) + len(bottom_buttons)
        gap = 2 if total_visible >= 3 else 6
        targets = []
        y = 0
        for row_buttons in (top_buttons, bottom_buttons):
            if not row_buttons:
                continue
            row_width = (
                button_w * len(row_buttons)
                + gap * (len(row_buttons) - 1)
            )
            start = max(0, (total - row_width) // 2)
            for col, button in enumerate(row_buttons):
                targets.append((button, start + col * (button_w + gap), y))
            y += button_h + gap
        return targets

    @staticmethod
    def _media_targets_height(targets):
        return max(
            (int(y) + max(1, int(button.height())) for button, _x, y in targets),
            default=0,
        )

    def _position_media_buttons(self, width=None):
        if not hasattr(self, 'media_row'):
            return
        total = width if width is not None else self.left_panel.width()
        targets = self._media_button_targets(total)
        for button, x, y in targets:
            button.move(x, y)
        height = self._media_targets_height(targets)
        try:
            if height > 0:
                self.media_row.setFixedHeight(height)
            self.media_row.update()
            self.left_panel.update()
        except RuntimeError:
            pass

    def _animate_media_buttons(self, target_width, duration=190, animate=True):
        if not hasattr(self, 'media_row'):
            return
        for animation in self._media_button_anims:
            try:
                animation.stop()
            except RuntimeError:
                pass
        self._media_button_anims = []
        targets = self._media_button_targets(target_width)
        target_height = self._media_targets_height(targets)
        try:
            if target_height > 0:
                current_height = self.media_row.height()
                if animate and self.isVisible():
                    # 展开/收起过程中保留较高高度，避免第二行按钮被裁切；
                    # 动画结束后的 _position_media_buttons 会收回最终高度。
                    self.media_row.setFixedHeight(
                        max(current_height, target_height)
                    )
                else:
                    self.media_row.setFixedHeight(target_height)
        except RuntimeError:
            pass
        if not animate or not self.isVisible():
            for button, x, y in targets:
                button.move(x, y)
            return
        for button, x, y in targets:
            animation = QPropertyAnimation(button, b'pos', self)
            animation.setDuration(int(duration))
            animation.setStartValue(button.pos())
            animation.setEndValue(QPoint(x, y))
            animation.setEasingCurve(QEasingCurve.OutCubic)
            animation.valueChanged.connect(
                lambda _value: (self.media_row.update(), self.left_panel.update())
            )
            animation.finished.connect(
                lambda: (self.media_row.update(), self.left_panel.update())
            )
            animation.start()
            self._media_button_anims.append(animation)

    def _update_sidebar_geometry(self):
        try:
            if self._sidebar_anim is not None:
                self._sidebar_anim.stop()
                self._sidebar_anim = None
            width = (
                self._sidebar_expanded_width
                if self._sidebar_expanded
                else self._sidebar_collapsed_width
            )
            self.left_panel.setGeometry(0, 0, width, self.central.height())
            self.left_panel.raise_()
            self._position_media_buttons(width)
            if self._sidebar_spacer_anim is None:
                self.sidebar_spacer.setFixedWidth(width)
        except RuntimeError:
            pass

    def _select_nav(self, page_index, section=None):
        if page_index == 2:
            self.nav_list.blockSignals(True)
            self.nav_list.setCurrentRow(-1)
            self.nav_list.clearSelection()
            self.nav_list.blockSignals(False)
            return
        for i in range(self.nav_list.count()):
            item = self.nav_list.item(i)
            data = item.data(Qt.UserRole)
            if data == (page_index, section):
                self.nav_list.setCurrentItem(item)
                break
        else:
            for i in range(self.nav_list.count()):
                item = self.nav_list.item(i)
                data = item.data(Qt.UserRole)
                if data and data[0] == page_index:
                    self.nav_list.setCurrentItem(item)
                    break

    def show_download_section(self, section):
        self._select_nav(1, section)
        self._open_page(1, section)

    def _apply_title(self, title=None):
        try:
            from core.config import ConfigManager
            config = ConfigManager()
        except Exception:
            config = None
        if title is None:
            try:
                title = config.get('global_window_title', 'Spark Craft Launcher') if config else 'Spark Craft Launcher'
            except Exception:
                title = 'Spark Craft Launcher'
        title = str(title or 'Spark Craft Launcher').strip() or 'Spark Craft Launcher'
        try:
            color = config.get('global_title_color', '#88DDDD') if config else '#88DDDD'
            color = color or '#88DDDD'
        except Exception:
            color = '#88DDDD'
        self.setWindowTitle('Spark Craft Launcher')
        try:
            mode = config.get('title_bar_mode', 'text') if config else 'text'
            image = config.get('global_title_image', '') if config else ''
            mode = mode or 'text'
            image = image or ''
        except Exception:
            mode = 'text'
            image = ''
        try:
            self._title_available = mode != 'none'
            if mode == 'none':
                self.brand_label.clear()
                self.brand_label.hide()
                self.title_bar.set_title_visible(False)
                return
            if mode == 'image' and image:
                pixmap = QPixmap(image)
                if not pixmap.isNull():
                    self.brand_label.setText('')
                    self.brand_label.setPixmap(
                        pixmap.scaledToHeight(20, Qt.SmoothTransformation)
                    )
                    self.brand_label.setStyleSheet('background:transparent;')
                    self.title_bar.set_title_image(image)
                    self.title_bar.set_title_visible(
                        not self._sidebar_expanded
                    )
                    if self._sidebar_expanded:
                        self._set_sidebar_brand_visible(True, animate=False)
                    return
                brand_text = 'Spark Craft Launcher'
            else:
                brand_text = 'Spark Craft Launcher' if mode == 'default' else title
            self.brand_label.setPixmap(QPixmap())
            self.brand_label.setText(brand_text)
            self.brand_label.setStyleSheet(
                f'color:{color}; background:transparent;'
            )
            self.title_bar.set_title(brand_text, color)
            self.title_bar.set_title_visible(not self._sidebar_expanded)
            if self._sidebar_expanded:
                self._set_sidebar_brand_visible(True, animate=False)
        except Exception:
            pass

    def init_all_pages(self):
        # 首帧只搭导航壳；主页在窗口显示后首轮事件循环创建，由开场淡入遮罩。
        self._home_page_placeholder = QWidget()
        self._home_page_placeholder.setStyleSheet('background:transparent;')
        self.page_stack.addWidget(self._home_page_placeholder)
        self._building_home_page = False
        self._page_attrs = {
            1: 'version_page',
            2: 'account_page',
            3: 'settings_page',
            4: 'about_page',
            5: 'download_manager_page',
            6: 'news_page',
        }
        self._page_placeholders = {}
        for index in range(1, 7):
            placeholder = QWidget()
            placeholder.setStyleSheet('background:transparent;')
            self.page_stack.addWidget(placeholder)
            self._page_placeholders[index] = placeholder
        self._page_animation = None
        self._page_fade_overlay = None
        self._page_loading_overlay = None
        self._page_open_token = 0
        self._page_build_index = None
        self._first_show_done = False
        self._delayed_background_started = False
        self._last_page_data = None
        self.page_stack.currentChanged.connect(self._animate_page_change)
        self.page_stack.currentChanged.connect(self._style_current_page)
        self.page_stack.currentChanged.connect(
            lambda _index: QTimer.singleShot(0, self._raise_page_loading)
        )
        # 首页改为按需构建，启动时不再预先创建隐藏页面造成卡顿。
        self._apply_ui_depth()
        self._apply_title()
        # 默认导航页延后到首帧之后，避免启动阶段同步创建新闻页。
        QTimer.singleShot(150, self._apply_default_nav_page)
        try:
            from core.config import ConfigManager
            video_music = bool(
                ConfigManager().get('background_video_audio', False)
            )
            self.central.set_video_audio_enabled(video_music)
            if video_music:
                self._music_initial_pause = True
                if self._music_player is not None:
                    self._music_player.pause(remember=False)
            self.central.set_video_volume(
                int(ConfigManager().get('background_video_volume', 70) or 70)
            )
        except Exception:
            pass
        QTimer.singleShot(0, self._update_media_buttons)

    def _apply_native_taskbar_styles(self):
        """给无边框窗口补上原生最小化/最大化/系统菜单样式位，修复任务栏点不动。"""
        if os.name != 'nt' or getattr(self, '_native_taskbar_styles_applied', False):
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [
                ctypes.c_void_p, ctypes.c_int, ctypes.c_long,
            ]
            user32.SetWindowLongW.restype = ctypes.c_long
            handle = ctypes.c_void_p(hwnd)
            style = int(user32.GetWindowLongW(handle, -16))
            user32.SetWindowLongW(
                handle, -16,
                style | 0x00020000 | 0x00010000 | 0x00080000,
            )
            self._native_taskbar_styles_applied = True
        except Exception:
            pass

    def _sync_safe_mode_banner(self):
        if not hotload.is_safe_mode():
            return
        banner = getattr(self, 'safe_mode_banner', None)
        if banner is not None:
            banner.show()
            return
        try:
            banner = QLabel('安全模式：已禁用外部补丁')
            banner.setProperty('_theme_ignore', True)
            banner.setAlignment(Qt.AlignCenter)
            banner.setFixedHeight(26)
            banner.setStyleSheet(
                'background:rgba(240,160,48,0.92); color:#241400;'
                'font-weight:900; font-size:12px; border:none;'
            )
            self.root_layout.insertWidget(1, banner)
            self.safe_mode_banner = banner
            self.safe_mode_label = banner
        except Exception:
            pass

    def _shutdown_for_rebuild(self):
        """rebuild_ui 前停止窗口副作用而不触发正常退出确认。"""
        try:
            self._closing = True
        except Exception:
            pass
        try:
            self.hide()
        except Exception:
            pass
        try:
            self.shutdown_media()
        except Exception:
            pass
        try:
            self._flush_exit_state()
        except Exception:
            pass

    def _restore_ui_state(self, state):
        try:
            data = state.get('last') if isinstance(state, dict) else None
            if isinstance(data, (tuple, list)) and data:
                index = int(data[0])
                section = data[1] if len(data) > 1 else None
            else:
                index = state.get('index') if isinstance(state, dict) else None
                section = None
            if index is None:
                return
            index = int(index)
            self._select_nav(index, section)
            if index == 0:
                self._ensure_home_page()
            else:
                self._ensure_page_index(index)
            self._last_page_data = (index, section)
            try:
                hotload.set_current_page(str(self._page_attrs.get(index, index)))
            except Exception:
                pass
            self.page_stack.setCurrentIndex(index)
            self._after_page_opened(index, section)
        except Exception:
            pass

    def _wire_page_signal(self, page, signal_name, slot):
        try:
            hotload.wire(page, signal_name, slot)
        except Exception:
            pass

    def __getattr__(self, name):
        if name == 'home_page' and '_home_page_placeholder' in self.__dict__:
            return self._ensure_home_page()
        attrs = self.__dict__.get('_page_attrs')
        if attrs and name in attrs.values():
            return self._ensure_page(name)
        raise AttributeError(name)

    def _build_home_page(self):
        if getattr(self, '_closing', False):
            return
        try:
            self._ensure_home_page()
        except Exception:
            import logging
            logging.getLogger('Startup').exception('主页延迟初始化失败')

    def _ensure_home_page(self):
        page = self.__dict__.get('home_page')
        if page is not None:
            return page
        if getattr(self, '_building_home_page', False):
            raise RuntimeError('主页正在初始化')
        self._building_home_page = True
        try:
            page = PageHost(hotload.PAGES['home'], {'parent': self}, self)
            self._wire_page_signal(page, 'request_switch_page', self._switch_page)
            self._wire_page_signal(page, 'request_offline_login', lambda: self._switch_page(2))
            self._wire_page_signal(page, 'open_game_settings', self.open_game_settings)
            self._wire_page_signal(page, 'game_dir_changed', self._on_home_game_dir_changed)
            placeholder = self.__dict__.get('_home_page_placeholder')
            current_widget = self.page_stack.currentWidget()
            # 后台刷新/账号信号可能顺带触发主页延迟构建；只有当前确实显示
            # 主页占位页时才切到主页，避免把用户刚打开的账户页顶回启动页。
            select_home = (
                current_widget is None
                or current_widget is placeholder
            )
            self.page_stack.blockSignals(True)
            try:
                self.page_stack.insertWidget(0, page)
                if placeholder is not None:
                    self.page_stack.removeWidget(placeholder)
                    placeholder.deleteLater()
                if select_home:
                    self.page_stack.setCurrentIndex(0)
            finally:
                self.page_stack.blockSignals(False)
            self.__dict__['home_page'] = page
            self.__dict__.pop('_home_page_placeholder', None)
            return page
        finally:
            self._building_home_page = False

    def _ensure_page_index(self, index):
        attr = self._page_attrs.get(index) if hasattr(self, '_page_attrs') else None
        if attr:
            self._ensure_page(attr)
        return self.page_stack.widget(index)

    def _ensure_page(self, name):
        page = self.__dict__.get(name)
        if page is not None:
            return page
        index = next(
            (idx for idx, attr in self._page_attrs.items() if attr == name),
            None,
        )
        if index is None:
            raise AttributeError(name)
        factory = getattr(self, '_create_' + name)
        page = factory()
        placeholder = self._page_placeholders.pop(index, None)
        if placeholder is not None:
            self.page_stack.removeWidget(placeholder)
            placeholder.deleteLater()
        self.page_stack.insertWidget(index, page)
        self.__dict__[name] = page
        if name == 'account_page':
            self._wire_page_signal(page, 'account_changed', self.refresh_account_card)
            self._wire_page_signal(
                page, 'account_changed', lambda *_a: self.home_page.refresh_versions()
            )
            self.refresh_account_card()
        elif name == 'about_page':
            self._sync_update_button()
        return page

    def _page_widget_for_index(self, index):
        if index == 0:
            return self.__dict__.get('home_page')
        attr = self._page_attrs.get(index) if hasattr(self, '_page_attrs') else None
        return self.__dict__.get(attr) if attr else None

    def _page_placeholder_for_index(self, index):
        if index == 0:
            return self.__dict__.get('_home_page_placeholder')
        return self._page_placeholders.get(index)

    def _show_page_loading(self, text='正在加载页面'):
        if self._page_loading_overlay is None:
            from ui.widgets.loading_overlay import LoadingOverlay
            self._page_loading_overlay = LoadingOverlay(self.page_stack)
            self._page_loading_overlay.attach_to(self.page_stack)
        try:
            self._page_loading_overlay.start_auto(text)
        except RuntimeError:
            pass

    def _raise_page_loading(self):
        overlay = getattr(self, '_page_loading_overlay', None)
        if overlay is None:
            return
        try:
            if overlay.isVisible():
                overlay.raise_()
        except RuntimeError:
            pass

    def _finish_page_loading(self):
        overlay = getattr(self, '_page_loading_overlay', None)
        if overlay is None:
            return
        try:
            overlay.finish()
        except RuntimeError:
            pass

    def _open_page(self, index, section=None, *, focus_account=False):
        '''切换导航项：已建页面立即显示；未建页面先显示加载模块再构建。'''

        self._page_open_token += 1
        token = self._page_open_token
        self._last_page_data = (index, section)
        try:
            hotload.set_current_page(str(self._page_attrs.get(index, index)))
        except Exception:
            pass
        page = self._page_widget_for_index(index)
        if page is not None:
            self._page_build_index = None
            self.page_stack.setCurrentIndex(index)
            self._after_page_opened(index, section, focus_account)
            self._finish_page_loading()
            return
        placeholder = self._page_placeholder_for_index(index)
        if placeholder is not None:
            self.page_stack.setCurrentWidget(placeholder)
        self._page_build_index = index
        self._show_page_loading('正在加载页面')
        # 先让加载卡片完成一次绘制，再开始同步构建页面。
        QTimer.singleShot(
            45,
            lambda: self._build_page_deferred(
                index, section, focus_account, token
            ),
        )

    def _build_page_deferred(self, index, section, focus_account, token):
        if token != self._page_open_token or getattr(self, '_closing', False):
            return
        try:
            if index == 0:
                self._ensure_home_page()
            else:
                self._ensure_page_index(index)
            self._last_page_data = (index, section)
            self.page_stack.setCurrentIndex(index)
            self._raise_page_loading()
            self._after_page_opened(index, section, focus_account)
        except Exception:
            import logging
            logging.getLogger('Navigation').exception('页面创建失败')
            self._last_page_data = None
            try:
                from ui.widgets.toast import show_toast
                show_toast('页面加载失败，请重试', 'error', self, 4200)
            except Exception:
                pass
        finally:
            if token == self._page_open_token:
                self._page_build_index = None
                self._finish_page_loading()

    def _after_page_opened(self, index, section=None, focus_account=False):
        self._style_current_page(index)
        try:
            if index == 6:
                self.news_page.show_news_home()
            elif index == 0:
                self.home_page.refresh_versions()
            elif index == 1 and section:
                self.version_page.show_section(section)
            elif index == 2 and focus_account:
                login_type = self.account_page.config.get('login_type', 'offline')
                if login_type == 'offline':
                    self.account_page.focus_offline_name()
        except Exception:
            import logging
            logging.getLogger('Navigation').exception('页面初始化动作失败')

    def _create_version_page(self):
        page = PageHost(hotload.PAGES['versions'], {'parent': self}, self)
        self._wire_page_signal(
            page, 'version_installed',
            lambda *_args: self.home_page.refresh_versions(),
        )
        self._wire_page_signal(page, 'version_selected', self._on_version_selected)
        self._wire_page_signal(page, 'game_dir_changed', self._on_game_dir_changed)
        return page

    def _create_account_page(self):
        return PageHost(hotload.PAGES['account'], {'parent': self}, self)

    def _create_settings_page(self):
        page = PageHost(hotload.PAGES['settings'], {'parent': self}, self)
        self._wire_page_signal(page, 'background_changed', self._refresh_background)
        self._wire_page_signal(
            page, 'background_refresh', lambda: self._refresh_background(force=True)
        )
        self._wire_page_signal(page, 'title_changed', self._apply_title)
        self._wire_page_signal(page, 'settings_changed', self._on_settings_changed)
        self._wire_page_signal(page, 'homepage_changed', self._on_homepage_changed)
        self._wire_page_signal(
            page, 'homepage_refresh_requested', self._on_homepage_refresh_requested
        )
        self._wire_page_signal(page, 'video_music_changed', self._on_video_music_changed)
        self._wire_page_signal(page, 'video_volume_changed', self.central.set_video_volume)
        self._wire_page_signal(page, 'theme_changed', self._on_theme_changed)
        return page

    def _create_about_page(self):
        page = PageHost(hotload.PAGES['about'], {'parent': self}, self)
        self._wire_page_signal(page, 'check_update', self._on_about_update_clicked)
        self._wire_page_signal(page, 'show_changelog', self._on_about_changelog_clicked)
        self._sync_update_button()
        return page

    def _create_download_manager_page(self):
        page = PageHost(hotload.PAGES['download_manager'], {'parent': self}, self)
        self._wire_page_signal(page, 'back_requested', self.close_download_manager_page)
        return page

    def _create_news_page(self):
        return PageHost(hotload.PAGE_ALIASES['pcl_home_host'], {'parent': self}, self)

    def _on_theme_changed(self, theme):
        try:
            self.theme_manager.apply(theme, QCursor.pos(), animate=True)
        except Exception:
            pass
        try:
            self.border_overlay.update()
        except Exception:
            pass

    def _delayed_background_reload(self):
        '''首帧显示后再解码背景，避免启动时同步解码大图阻塞主线程。'''

        if getattr(self, '_closing', False):
            return
        if self._defer_heavy_task(self._delayed_background_reload):
            return
        try:
            self.central.reload()
            self._apply_ui_depth()
            self._update_media_buttons()
        except Exception:
            pass

    def _refresh_background(self, force: bool=False):
        self.central.reload(force)
        self._apply_ui_depth()
        QTimer.singleShot(0, self._update_media_buttons)

    def _update_media_buttons(self):
        if not hasattr(self, 'video_toggle_btn'):
            return
        try:
            video_available = self.central.video_available()
            video_playing = self.central.video_playing()
        except Exception:
            video_available, video_playing = False, False
        self.video_toggle_btn.setVisible(video_available)
        self.video_toggle_btn.setEnabled(video_available)
        set_button_icon(self.video_toggle_btn, 'pause' if video_playing else 'play', 16, '#e6edf3')
        self.video_toggle_btn.setToolTip('暂停背景视频' if video_playing else '播放背景视频')
        player = self._music_player
        try:
            if player is None:
                music_playing, music_muted, has_music = False, False, False
            else:
                music_playing = player.is_playing()
                music_muted = player.is_muted()
                try:
                    has_music = bool(player.has_tracks())
                except AttributeError:
                    has_music = bool(player.current_name())
        except Exception:
            music_playing, music_muted, has_music = False, False, False
        audible = music_playing and not music_muted
        self.music_toggle_btn.setVisible(has_music)
        self.music_toggle_btn.setEnabled(has_music)
        set_button_icon(
            self.music_toggle_btn,
            'music' if audible else 'music_off',
            16,
            '#e6edf3',
        )
        self.music_toggle_btn.setToolTip('暂停背景音乐' if audible else '播放背景音乐')
        snow_visible = bool(getattr(self, '_snow_available', False))
        fireworks_visible = bool(getattr(self, '_fireworks_available', False))
        if hasattr(self, 'snow_toggle_btn'):
            self.snow_toggle_btn.setVisible(snow_visible)
            self._update_snow_button()
        if hasattr(self, 'fireworks_toggle_btn'):
            self.fireworks_toggle_btn.setVisible(fireworks_visible)
            self._update_fireworks_button()
        if hasattr(self, 'media_row'):
            self.media_row.setVisible(video_available or has_music or snow_visible or fireworks_visible)
            self._position_media_buttons()

    def _update_snow_button(self):
        button = getattr(self, 'snow_toggle_btn', None)
        if button is None:
            return
        available = bool(getattr(self, '_snow_available', False))
        button.setVisible(available)
        enabled = bool(getattr(self, '_snow_enabled', True))
        set_button_icon(button, 'snow' if enabled else 'snow_off', 16, '#e6edf3')
        button.setToolTip(
            '关闭节日雪花粒子' if enabled else '开启节日雪花粒子'
        )
        sync_menu = getattr(self, '_sync_festival_menu', None)
        if callable(sync_menu):
            sync_menu()

    def _update_fireworks_button(self):
        button = getattr(self, 'fireworks_toggle_btn', None)
        if button is None:
            return
        available = bool(getattr(self, '_fireworks_available', False))
        button.setVisible(available)
        enabled = bool(getattr(self, '_fireworks_enabled', True))
        set_button_icon(button, 'firework' if enabled else 'firework_off', 16, '#e6edf3')
        button.setToolTip(
            '关闭节日烟花' if enabled else '开启节日烟花'
        )
        sync_menu = getattr(self, '_sync_festival_menu', None)
        if callable(sync_menu):
            sync_menu()

    def _refresh_festival_decor(self):
        decor = getattr(self, 'festival_decor', None)
        if decor is None:
            return
        snow_on = bool(
            getattr(self, '_snow_enabled', False)
            and getattr(self, '_snow_available', False)
        )
        fireworks_on = bool(
            getattr(self, '_fireworks_enabled', False)
            and getattr(self, '_fireworks_available', False)
        )
        mode = ''
        try:
            if is_christmas():
                # 雪花开关同步圣诞彩蛋装饰
                if snow_on:
                    mode = 'christmas'
            elif is_spring_festival_period():
                # 春节彩蛋覆盖整个春节假期；雪花或烟花开启时都显示。
                if snow_on or fireworks_on:
                    mode = 'spring'
        except Exception:
            mode = ''
        try:
            if hasattr(self, 'title_bar') and hasattr(decor, 'set_top_inset'):
                decor.set_top_inset(self.title_bar.height())
            decor.set_mode(mode)
            decor.setGeometry(self.central.rect())
            decor.lower()
        except Exception:
            pass

    def _build_festival_menu(self, parent=None):
        '''节日彩蛋菜单；两个复选开关与底部按钮/装饰状态保持同步。'''

        menu = QMenu(parent if isinstance(parent, QWidget) else None)
        menu.setTitle('节日彩蛋')
        menu.setProperty('_theme_default_menu', True)
        try:
            menu.addSection('节日彩蛋')
        except Exception:
            pass
        snow_available = bool(getattr(self, '_snow_available', False))
        snow_action = menu.addAction('雪花（圣诞彩蛋）')
        snow_action.setCheckable(True)
        snow_action.setVisible(snow_available)
        snow_action.setEnabled(snow_available)
        snow_action.setChecked(
            bool(getattr(self, '_snow_enabled', False)) and snow_available
        )
        snow_action.triggered.connect(
            lambda checked: self._set_snow_effect_enabled(bool(checked))
        )
        fireworks_available = bool(
            getattr(self, '_fireworks_available', False)
        )
        fireworks_action = menu.addAction('烟花（春节彩蛋）')
        fireworks_action.setCheckable(True)
        fireworks_action.setVisible(fireworks_available)
        fireworks_action.setEnabled(fireworks_available)
        fireworks_action.setChecked(
            bool(getattr(self, '_fireworks_enabled', False))
            and fireworks_available
        )
        fireworks_action.triggered.connect(
            lambda checked: self._set_fireworks_effect_enabled(bool(checked))
        )
        menu._snow_action = snow_action
        menu._fireworks_action = fireworks_action
        return menu

    def _sync_festival_menu(self):
        menu = getattr(self, '_festival_menu', None)
        if menu is None:
            return
        try:
            snow_available = bool(getattr(self, '_snow_available', False))
            snow_action = getattr(menu, '_snow_action', None)
            if snow_action is not None:
                snow_action.setVisible(snow_available)
                snow_action.setEnabled(snow_available)
                snow_action.setChecked(
                    bool(getattr(self, '_snow_enabled', False))
                    and snow_available
                )
            fireworks_available = bool(
                getattr(self, '_fireworks_available', False)
            )
            fireworks_action = getattr(menu, '_fireworks_action', None)
            if fireworks_action is not None:
                fireworks_action.setVisible(fireworks_available)
                fireworks_action.setEnabled(fireworks_available)
                fireworks_action.setChecked(
                    bool(getattr(self, '_fireworks_enabled', False))
                    and fireworks_available
                )
        except RuntimeError:
            self._festival_menu = None

    def _show_festival_menu(self, global_pos=None):
        try:
            if self._festival_menu is not None:
                try:
                    self._festival_menu.close()
                except RuntimeError:
                    pass
            menu = self._build_festival_menu(self)
            self._festival_menu = menu
            menu.aboutToHide.connect(
                lambda m=menu: setattr(
                    self, '_festival_menu',
                    None if getattr(self, '_festival_menu', None) is m else self._festival_menu,
                )
            )
            if global_pos is None:
                global_pos = QCursor.pos()
            menu.exec(global_pos)
        except Exception:
            pass

    def _set_snow_effect_enabled(self, enabled):
        if bool(enabled) != bool(getattr(self, '_snow_enabled', False)):
            self._toggle_snow_effect()

    def _set_fireworks_effect_enabled(self, enabled):
        if bool(enabled) != bool(getattr(self, '_fireworks_enabled', False)):
            self._toggle_fireworks_effect()

    def _toggle_snow_effect(self):
        if not getattr(self, '_snow_available', False):
            return
        enabled = not bool(getattr(self, '_snow_enabled', True))
        self._snow_enabled = enabled
        try:
            from core.config import ConfigManager
            config = ConfigManager()
            config.set('lidong_snow_enabled', self._snow_enabled, auto_save=False)
            config.set('lidong_snow_season', snow_season_id(), auto_save=False)
            config.save()
        except Exception:
            pass
        if hasattr(self, 'snow_overlay'):
            self.snow_overlay.set_enabled(self._snow_enabled)
        self._update_snow_button()
        self._refresh_festival_decor()

    def _schedule_snow_check(self):
        '''在日期零点后立即复查节日特效；最多 5 分钟兜底一次。'''

        try:
            delay = _ms_until_season_boundary()
        except Exception:
            delay = 5 * 60 * 1000
        delay = max(1000, min(int(delay), 5 * 60 * 1000))
        try:
            self._snow_check_timer.start(delay)
        except (AttributeError, RuntimeError):
            pass

    def _on_snow_check_timer(self):
        self._refresh_snow_season()
        self._schedule_snow_check()

    def _refresh_snow_season(self):
        try:
            snow_available = bool(is_snow_period())
            fireworks_available = bool(is_fireworks_period())
        except Exception:
            return
        snow_changed = snow_available != getattr(
            self, '_snow_available', False
        )
        fireworks_changed = fireworks_available != getattr(
            self, '_fireworks_available', False
        )
        refresh_decor = getattr(self, '_refresh_festival_decor', None)
        if not snow_changed and not fireworks_changed:
            if callable(refresh_decor):
                refresh_decor()
            return
        if snow_changed:
            self._snow_available = snow_available
            if snow_available:
                self._snow_enabled = _seasonal_effect_default_enabled(
                    'snow', True
                )
            else:
                self._snow_enabled = False
            self._update_snow_button()
            if hasattr(self, 'snow_overlay'):
                self.snow_overlay.set_active(
                    snow_available and self._snow_enabled
                )
        if fireworks_changed:
            self._fireworks_available = fireworks_available
            if fireworks_available:
                self._fireworks_enabled = _seasonal_effect_default_enabled(
                    'fireworks', True
                )
            else:
                self._fireworks_enabled = False
            self._update_fireworks_button()
            if hasattr(self, 'fireworks_overlay'):
                self.fireworks_overlay.set_active(
                    fireworks_available and self._fireworks_enabled
                )
        if callable(refresh_decor):
            refresh_decor()
        refresh_buttons = getattr(self, '_position_media_buttons', None)
        if callable(refresh_buttons):
            refresh_buttons()
        self._update_media_buttons()

    def _toggle_fireworks_effect(self):
        if not getattr(self, '_fireworks_available', False):
            return
        enabled = not bool(getattr(self, '_fireworks_enabled', True))
        self._fireworks_enabled = enabled
        try:
            from core.config import ConfigManager
            config = ConfigManager()
            config.set(
                'newyear_fireworks_enabled', self._fireworks_enabled,
                auto_save=False,
            )
            config.set(
                'newyear_fireworks_season', fireworks_season_id(),
                auto_save=False,
            )
            config.save()
        except Exception:
            pass
        if hasattr(self, 'fireworks_overlay'):
            self.fireworks_overlay.set_enabled(self._fireworks_enabled)
        self._update_fireworks_button()
        self._refresh_festival_decor()

    def _toggle_background_video(self):
        self.central.toggle_video()
        self._update_media_buttons()

    def _toggle_background_music(self):
        if self.music_player.is_playing() and not self.music_player.is_muted():
            self.music_player.pause()
            self._update_media_buttons()
            return
        try:
            if (
                self.central.video_audio_enabled()
                or self.settings_page.bg_video_music_check.isChecked()
            ):
                self.settings_page.set_video_music_checked(False)
                self.central.set_video_audio_enabled(False)
        except Exception:
            pass
        self.music_player.set_muted(False)
        self.music_player.play()
        self._update_media_buttons()

    def _on_video_music_changed(self, enabled: bool):
        try:
            self.central.set_video_audio_enabled(bool(enabled))
            self.music_player.set_video_music_enabled(bool(enabled))
            if enabled:
                self.central.play_video()
        except Exception:
            pass
        self._update_media_buttons()

    def _pause_background_media(self):
        '''启动器进入后台时按设置暂停视频/音乐，记录原本正在播放的状态。'''

        if self._media_backgrounded:
            return
        self._media_backgrounded = True
        try:
            from core.config import ConfigManager
            config = ConfigManager()
            pause_music = bool(config.get('background_music_pause_on_background', True))
        except Exception:
            pause_music = True
        pause_video = bool(get_settings().get('pause_video_on_background', True))
        self._video_resume_pending = self.central.video_playing() if pause_video else False
        if self._video_resume_pending:
            self.central.pause_video()
        try:
            self._music_resume_pending = self.music_player.is_playing() if pause_music else False
            if self._music_resume_pending:
                self.music_player.pause(remember=False)
        except Exception:
            self._music_resume_pending = False
        if hasattr(self, 'snow_overlay'):
            self.snow_overlay.set_paused(True)
        if hasattr(self, 'fireworks_overlay'):
            self.fireworks_overlay.set_paused(True)
        self._update_media_buttons()

    def mark_version_running(self, version_id: str, running: bool):
        value = str(version_id or '').strip()
        if not value:
            return
        if running:
            self._running_versions.add(value)
        else:
            self._running_versions.discard(value)

    def is_version_running(self, version_id: str) -> bool:
        return str(version_id or '').strip() in self._running_versions

    def set_game_running(self, running: bool):
        '''游戏运行时强制暂停启动器背景视频/音乐，避免和游戏抢 CPU/GPU。'''

        running = bool(running)
        if running == getattr(self, '_game_running', False):
            return
        self._game_running = running
        if running:
            if self._game_media_paused:
                return
            self._game_media_paused = True
            self._game_video_was_playing = self.central.video_playing()
            if self._game_video_was_playing:
                self.central.pause_video()
            try:
                self._game_music_was_playing = self.music_player.is_playing()
                if self._game_music_was_playing:
                    self.music_player.pause(remember=False)
            except Exception:
                self._game_music_was_playing = False
            if hasattr(self, 'snow_overlay'):
                self.snow_overlay.set_paused(True)
            if hasattr(self, 'fireworks_overlay'):
                self.fireworks_overlay.set_paused(True)
            self._update_media_buttons()
            return
        if not self._game_media_paused:
            return
        self._game_media_paused = False
        active = (
            QApplication.applicationState() == Qt.ApplicationActive
            and not self.isMinimized()
        )
        if active:
            self._media_backgrounded = False
            self._video_resume_pending = False
            self._music_resume_pending = False
            if self._game_video_was_playing:
                self.central.play_video()
            if self._game_music_was_playing:
                try:
                    self.music_player.play(remember=False)
                except Exception:
                    pass
            if hasattr(self, 'snow_overlay'):
                self.snow_overlay.set_paused(False)
            if hasattr(self, 'fireworks_overlay'):
                self.fireworks_overlay.set_paused(False)
            self._update_media_buttons()
        else:
            # 启动器仍在后台：等切回前台时再由 _resume_background_media 恢复。
            self._media_backgrounded = True
            self._video_resume_pending = self._game_video_was_playing
            self._music_resume_pending = self._game_music_was_playing

    def _resume_background_media(self):
        '''切回前台时恢复之前正在播放的视频和音乐。'''

        if getattr(self, '_game_running', False):
            return
        if not self._media_backgrounded or self.isMinimized():
            return
        self._media_backgrounded = False
        # 视频和音乐可以同时处于“后台暂停”状态，视频恢复不能依赖音乐状态。
        if self._video_resume_pending:
            self.central.play_video()
        if self._music_resume_pending and not self.central.video_audio_enabled():
            try:
                self.music_player.play(remember=False)
            except Exception:
                pass
        self._video_resume_pending = False
        self._music_resume_pending = False
        if hasattr(self, 'snow_overlay'):
            self.snow_overlay.set_paused(False)
        if hasattr(self, 'fireworks_overlay'):
            self.fireworks_overlay.set_paused(False)
        self._update_media_buttons()

    @staticmethod
    def _modpack_paths_from_mime(mime):
        if mime is None or not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() in ('.mrpack', '.zip'):
                paths.append(str(path))
        return paths

    @staticmethod
    def _xaml_paths_from_mime(mime):
        if mime is None or not mime.hasUrls():
            return []
        paths = []
        for url in mime.urls():
            if not url.isLocalFile():
                continue
            path = Path(url.toLocalFile())
            if path.is_file() and path.suffix.lower() == '.xaml':
                paths.append(str(path))
        return paths

    def _import_dropped_homepage(self, source):
        from core.config import ConfigManager
        from core.paths import scl_dir
        source = Path(source)
        target = scl_dir() / 'Custom.xaml'
        if target.exists() and source.resolve() != target.resolve():
            answer = QMessageBox.question(
                self, '覆盖主页文件',
                'SCL/Custom.xaml 已存在，是否用拖入的文件覆盖？',
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        if source.resolve() != target.resolve():
            try:
                target.write_bytes(source.read_bytes())
            except OSError as exc:
                QMessageBox.warning(
                    self, '导入主页失败', f'无法写入 {target}：{exc}'
                )
                return
        config = ConfigManager()
        config.set('homepage_mode', 'local', auto_save=False)
        config.set('homepage_custom_path', str(target), auto_save=False)
        config.save()
        try:
            self.settings_page.home_settings_widget.reload_from_config()
        except Exception:
            pass
        try:
            from ui.pages.pcl_home_host import settings_from_config
            self.news_page.apply_homepage_settings(
                settings_from_config(), force=True
            )
        except Exception:
            pass
        self._switch_page(6)
        try:
            from ui.widgets.toast import show_toast
            show_toast('已切换到本地 Custom.xaml 主页', 'success', self, 3500)
        except Exception:
            pass

    def _import_dropped_modpack(self, path):
        try:
            self.show_download_section('modpack')
            self.version_page._start_modpack_import(path, '')
        except Exception as exc:
            QMessageBox.warning(self, '导入整合包失败', str(exc))

    def eventFilter(self, obj, event):
        event_type = event.type()
        if event_type not in _WINDOW_FILTER_EVENTS:
            return False
        if event_type == QEvent.Enter:
            if self._is_sidebar_widget(obj):
                self._expand_sidebar()
        elif event_type == QEvent.Leave:
            if self._is_sidebar_widget(obj):
                self._sidebar_collapse_timer.start()
        elif event_type in (QEvent.DragEnter, QEvent.DragMove):
            if (
                self._modpack_paths_from_mime(event.mimeData())
                or self._xaml_paths_from_mime(event.mimeData())
            ):
                event.acceptProposedAction()
                return True
        elif event_type == QEvent.Drop:
            xaml_paths = self._xaml_paths_from_mime(event.mimeData())
            if xaml_paths:
                event.acceptProposedAction()
                self._import_dropped_homepage(xaml_paths[0])
                return True
            paths = self._modpack_paths_from_mime(event.mimeData())
            if paths:
                event.acceptProposedAction()
                self._import_dropped_modpack(paths[0])
                return True
        elif event_type == QEvent.ApplicationDeactivate:
            self._pause_background_media()
        elif event_type == QEvent.ApplicationActivate:
            if not getattr(self, '_closing', False):
                try:
                    self._refresh_snow_season()
                except Exception:
                    pass
            self._resume_background_media()
        elif event_type == QEvent.Show and 0.0 < getattr(self, '_ui_scale', 0.0) < 0.999:
            try:
                if (
                    isinstance(obj, QWidget)
                    and hasattr(self, 'central')
                    and obj is not self.central
                    and self.central.isAncestorOf(obj)
                ):
                    apply_widget_scale(obj, self._ui_scale)
            except RuntimeError:
                pass
        return False

    def _cancel_minimize_animation(self, keep_hidden=False):
        animator = getattr(self, '_minimize_animator', None)
        if animator is not None:
            try:
                animator.cancel(keep_hidden=keep_hidden)
            except Exception:
                pass

    def _begin_restore_transition(self):
        if not getattr(self, '_was_minimized', False):
            return
        self._was_minimized = False
        if getattr(self, '_closing', False) or self.isMinimized():
            return
        # 恢复瞬间真实窗口仍保持透明，直到覆盖层动画接管，避免 flashed。
        self._cancel_minimize_animation(keep_hidden=True)
        self._restore_animation_pending = True
        if self.isVisible():
            self._start_restore_animation()
        if getattr(self, '_restore_animation_pending', False):
            QTimer.singleShot(0, self._start_restore_animation)

    def _start_restore_animation(self):
        if not getattr(self, '_restore_animation_pending', False):
            return
        self._restore_animation_pending = False
        started = False
        if (
            not getattr(self, '_closing', False)
            and not self.isMinimized()
            and self.isVisible()
        ):
            try:
                from ui.widgets.minimize_animation import MinimizeAnimator
                animator = getattr(self, '_minimize_animator', None)
                if animator is None:
                    animator = MinimizeAnimator(self)
                    self._minimize_animator = animator
                started = animator.start_restore()
            except Exception:
                started = False
        if not started:
            try:
                self.setWindowOpacity(1.0)
            except Exception:
                pass

    def changeEvent(self, event):
        if event.type() == QEvent.WindowStateChange:
            if self.isMinimized():
                newly_minimized = not bool(getattr(self, '_was_minimized', False))
                self._was_minimized = True
                self._restore_animation_pending = False
                animator = getattr(self, '_minimize_animator', None)
                animating = False
                if animator is not None:
                    try:
                        if animator.is_restoring():
                            self._cancel_minimize_animation()
                        animating = bool(animator.is_active())
                    except Exception:
                        pass
                if (
                    newly_minimized
                    and not animating
                    and not getattr(self, '_closing', False)
                ):
                    # Win+D/系统直接最小化绕过了 showMinimized 覆盖方法：
                    # 补播缩向任务栏的动画，并缓存截图供恢复动画使用。
                    try:
                        from ui.widgets.minimize_animation import MinimizeAnimator
                        if animator is None:
                            animator = MinimizeAnimator(self)
                            self._minimize_animator = animator
                        animator.start_system_minimize_animation()
                    except Exception:
                        pass
                # 直接通过系统/任务栏最小化时也保持透明，恢复时由覆盖层
                # 动画接管，不会先在桌面闪出完整窗口。
                try:
                    if abs(float(self.windowOpacity())) > 0.001:
                        self.setWindowOpacity(0.0)
                except Exception:
                    pass
                self._pause_background_media()
            else:
                was_minimized = bool(getattr(self, '_was_minimized', False))
                if was_minimized:
                    self._begin_restore_transition()
                else:
                    animator = getattr(self, '_minimize_animator', None)
                    restoring = animator is not None and animator.is_restoring()
                    if (
                        not restoring
                        and not getattr(self, '_restore_animation_pending', False)
                    ):
                        self._cancel_minimize_animation()
                if QApplication.applicationState() == Qt.ApplicationActive:
                    # 等窗口状态真正切换完成后再恢复，避免 isMinimized 仍为 True。
                    QTimer.singleShot(0, self._resume_background_media)
        super().changeEvent(event)

    def _apply_ui_depth(self):
        '''GUI 深度只压暗界面控件，不改变最底层背景图片。

        使用静态透明遮罩，避免 QGraphicsColorizeEffect 把整个 body 渲染到
        离屏纹理；否则任意子控件重绘都会触发整页重绘，在电脑繁忙时严重卡顿。
        '''

        try:
            depth = max(0, min(100, int(get_settings().get('ui_depth', 0))))
        except Exception:
            depth = 0
        overlay = getattr(self, '_depth_overlay', None)
        if overlay is None:
            parent = getattr(self, 'right_panel', None)
            if parent is None:
                return
            overlay = _DepthOverlay(parent)
            self._depth_overlay = overlay
        try:
            overlay.setGeometry(self.right_panel.rect())
            overlay.set_depth(depth)
            if depth > 0:
                overlay.show()
                overlay.raise_()
        except RuntimeError:
            pass

    def begin_window_interaction(self):
        '''记录窗口拖动/缩放状态；只用于临时降低重绘成本，不暂停视频和动画。'''

        self._window_interaction_count = max(
            0, int(getattr(self, '_window_interaction_count', 0))
        ) + 1

    def end_window_interaction(self):
        self._window_interaction_count = max(
            0, int(getattr(self, '_window_interaction_count', 0)) - 1
        )
        if self._window_interaction_count == 0:
            # 交互期间的快速缩放绘制结束后，用正常质量重绘一次当前页面。
            try:
                self.central.update()
            except RuntimeError:
                pass

    def pump_window_events(self):
        '''加载阻塞期间短暂让出事件循环，只保留标题栏移动和窗口缩放。'''

        if getattr(self, '_closing', False):
            return
        app = QApplication.instance()
        if app is None:
            return
        if getattr(self, '_pump_depth', 0) > 0:
            try:
                app.processEvents()
            except Exception:
                pass
            return
        guard = getattr(self, '_window_input_guard', None)
        if guard is None:
            guard = _WindowInputGuard(self)
            self._window_input_guard = guard
        self._pump_depth = 1
        app.installEventFilter(guard)
        try:
            app.processEvents()
        except Exception:
            pass
        finally:
            try:
                app.removeEventFilter(guard)
            except Exception:
                pass
            self._pump_depth = 0

    def _start_ui_load_monitor(self):
        if self._perf_timer is not None:
            return
        self._perf_timer = QTimer(self)
        self._perf_timer.setInterval(150)
        self._perf_timer.timeout.connect(self._monitor_ui_lag)
        self._perf_last = time.monotonic()
        self._perf_started_at = self._perf_last
        self._perf_timer.start()

    def _monitor_ui_lag(self):
        '''检测主线程卡顿；电脑繁忙时主动降低背景视频/粒子效果负载。'''

        if getattr(self, '_closing', False):
            return
        now = time.monotonic()
        last = float(getattr(self, '_perf_last', 0.0) or now)
        self._perf_last = now
        try:
            active = (
                self.isVisible()
                and not self.isMinimized()
                and QApplication.applicationState() == Qt.ApplicationActive
            )
        except RuntimeError:
            return
        if not active:
            self._perf_late = 0
            self._perf_healthy = 0
            return
        if now - float(getattr(self, '_perf_started_at', now)) < 2.5:
            self._perf_late = 0
            return
        expected = 0.15
        lag = (now - last) - expected
        if lag > 0.16:
            self._perf_late = min(12, self._perf_late + 1)
        else:
            self._perf_late = max(0, self._perf_late - 1)
        if not self._ui_load_mode and self._perf_late >= 3:
            self._set_ui_load_mode(True)
            self._perf_healthy = 0
        elif self._ui_load_mode:
            if lag < 0.06 and self._perf_late == 0:
                self._perf_healthy += 1
            else:
                self._perf_healthy = 0
            if self._perf_healthy >= 22:
                self._set_ui_load_mode(False)

    def _set_ui_load_mode(self, active):
        active = bool(active)
        if active == self._ui_load_mode:
            return
        self._ui_load_mode = active
        try:
            self.central.set_load_throttled(active)
        except Exception:
            pass
        for name in ('snow_overlay', 'fireworks_overlay'):
            overlay = getattr(self, name, None)
            if overlay is not None and hasattr(overlay, 'set_load_throttled'):
                try:
                    overlay.set_load_throttled(active)
                except Exception:
                    pass

    def _on_avatar_failed(self):
        '''头像加载失败：启动后延迟几秒再提示，避免打断进入流程。'''

        if self._avatar_fail_toast_shown:
            return
        self._avatar_fail_toast_shown = True

        def notify():
            try:
                from ui.widgets.toast import show_toast
                show_toast('头像加载失败，请检查网络连接', 'error', self)
            except Exception:
                pass

        QTimer.singleShot(3000, notify)

    def refresh_account_card(self):
        if 'account_page' in self.__dict__:
            config = self.account_page.config
        else:
            try:
                from core.config import ConfigManager
                config = ConfigManager()
            except Exception:
                return
        from core.account_state import resolve_current_account
        # 账号页已经在显示时，用户可能正在“点击第三方/正版登录”准备输入账号；
        # 此时不能把尚无账号的登录模式强制改回离线，否则会瞬间跳回离线页。
        # 仅在没有构建账号页的启动阶段允许回退离线以修复侧栏异常状态。
        account_page_built = 'account_page' in self.__dict__
        login_type, resolved_account = resolve_current_account(
            config, allow_offline_fallback=not account_page_built
        )
        name = ''
        mode = ''
        mode_kind = 'offline'
        urls = []
        skin_path = None
        head_path = None
        if login_type == 'microsoft':
            account = resolved_account or config.get('microsoft_account') or {}
            name = account.get('name') or ''
            mode = '正版登录'
            mode_kind = 'microsoft'
            if name:
                try:
                    from core.skin import microsoft_skin_cache_path
                    cached = microsoft_skin_cache_path(account.get('uuid', ''), name)
                    if cached.is_file():
                        skin_path = str(cached)
                except Exception:
                    skin_path = None
                if not skin_path:
                    try:
                        from core.skin import avatar_urls_for_account
                        urls = avatar_urls_for_account(account)
                    except Exception:
                        urls = [account.get('skin_url') or '', account.get('avatar_url') or '']
                        urls = [url for url in urls if url]
        elif login_type == 'thirdparty':
            account = resolved_account or config.get('thirdparty_account') or {}
            name = account.get('name') or ''
            server_name = str(account.get('server_name') or '')
            account_api = str(account.get('api') or '')
            if 'littleskin.cn' in account_api.lower() or 'littleskin' in server_name.lower():
                mode = 'LittleSkin 登录'
                mode_kind = 'littleskin'
            else:
                mode = server_name or '第三方登录'
                mode_kind = 'thirdparty'
            try:
                from core.skin import thirdparty_skin_cache_path
                cached = thirdparty_skin_cache_path(account.get('uuid', ''), name)
                if cached.is_file():
                    skin_path = str(cached)
            except Exception:
                skin_path = None
            if not skin_path:
                try:
                    from core.skin import avatar_urls_for_account
                    urls = avatar_urls_for_account(account)
                except Exception:
                    avatar_url = account.get('avatar_url') or ''
                    if avatar_url:
                        urls.append(avatar_url)
        else:
            name = config.get('player_name', '') or ''
            mode = '离线登录' if name else ''
            mode_kind = 'offline'
            head_path = None
            if name:
                try:
                    from core.skin import SkinManager
                    preview = SkinManager().preview_path(name)
                    if preview and preview.is_file():
                        skin_path = str(preview)
                except Exception:
                    skin_path = None
                if not skin_path:
                    urls = [f'https://mc-heads.net/avatar/{name}/96', f'https://minotar.net/helm/{name}/96.png']
            else:
                from core.resources import asset_path as _asset_path
                steve_head = _asset_path('steve_head.png')
                if steve_head.is_file():
                    head_path = str(steve_head)
                else:
                    urls = ['https://mc-heads.net/avatar/MHF_Steve/96', 'https://minotar.net/helm/MHF_Steve/96.png']
        avatar_cache = None
        try:
            if login_type in ('microsoft', 'thirdparty'):
                from core.paths import scl_dir
                key = str(account.get('uuid') or name or 'unknown')
                avatar_cache = scl_dir() / 'icon_cache' / f'{login_type}_avatar_{key}.png'
        except Exception:
            avatar_cache = None
        avatar_source = None
        avatar_unavailable = False
        if 'account_page' in self.__dict__:
            try:
                avatar_source = self.account_page.current_avatar_source()
                avatar_unavailable = self.account_page.avatar.is_person_placeholder()
            except Exception:
                avatar_source = None
                avatar_unavailable = False
        self.account_card.set_account(
            name or '未登录', mode, urls, skin_path, head_path, avatar_cache,
            mode_kind=mode_kind, avatar_source=avatar_source,
            unavailable=avatar_unavailable,
        )

    def _on_version_selected(self, version_id):
        self.home_page.refresh_versions()
        self._select_nav(0)
        self.page_stack.setCurrentWidget(self.home_page)

    def _on_home_game_dir_changed(self, path):
        try:
            self.version_page.sync_game_dir()
        except Exception:
            pass

    def _apply_default_nav_page(self):
        if getattr(self, '_closing', False):
            return
        # 用户在启动后的 150ms 内已经点击账户卡片/侧栏时，不让延后的
        # 默认导航页覆盖用户刚选择的页面。
        if (
            getattr(self, '_page_open_token', 0) > 0
            or getattr(self, '_last_page_data', None) is not None
        ):
            return
        try:
            from core.config import ConfigManager
            page = str(ConfigManager().get('default_nav_page', 'home') or 'home')
        except Exception:
            page = 'home'
        if page == 'launch':
            self._select_nav(0)
            self._open_page(0)
        else:
            self._select_nav(6)
            self._open_page(6)

    def _on_homepage_mode_changed(self, mode):
        try:
            self.news_page.apply_homepage_mode(mode)
        except Exception:
            pass

    def _on_homepage_changed(self, settings):
        try:
            self.news_page.apply_homepage_settings(settings)
        except Exception:
            pass

    def _on_homepage_refresh_requested(self):
        try:
            self.news_page.refresh_current()
        except Exception:
            pass

    def _on_settings_changed(self):
        '''全局设置里切换了游戏目录等：同步首页与版本页的版本列表。'''

        page = self.__dict__.get('settings_page')
        if page is not None and getattr(page, '_initializing', False):
            # 首次打开设置时正在回填控件；此时同步会顺手创建版本页，
            # 造成明显的首次打开卡顿。
            return
        try:
            mc_dir = self.settings_page.config.get_mc_dir()
        except Exception:
            return

        def sync():
            try:
                self.home_page.reload_game_dir(mc_dir)
            except Exception:
                pass
            try:
                self.version_page.sync_game_dir()
            except Exception:
                pass

        # 延后执行，避免在设置页下拉框事件处理中重建列表
        QTimer.singleShot(0, sync)

    def _on_game_dir_changed(self, path):
        try:
            self.home_page.reload_game_dir(path)
        except Exception:
            pass
        try:
            if hasattr(self.settings_page, '_refresh_dir_list'):
                self.settings_page._refresh_dir_list()
            return
        except Exception:
            pass

    def open_game_settings(self, version_id):
        if self.game_settings_page:
            self.page_stack.removeWidget(self.game_settings_page)
            self.game_settings_page.deleteLater()
            self.game_settings_page = None
        self.game_settings_page = PageHost(
            hotload.PAGES['game_settings'],
            {'version_id': version_id, 'parent': self},
            self,
        )
        self._wire_page_signal(
            self.game_settings_page, 'back_requested', self.close_game_settings
        )
        self._wire_page_signal(
            self.game_settings_page, 'version_meta_changed',
            lambda _vid: self.home_page.refresh_versions(),
        )
        self._wire_page_signal(
            self.game_settings_page, 'global_settings_requested',
            self._open_global_settings_from_version,
        )
        self.page_stack.addWidget(self.game_settings_page)
        self.page_stack.setCurrentWidget(self.game_settings_page)

    def _open_global_settings_from_version(self):
        self.close_game_settings()
        self._switch_page(3)

    def close_game_settings(self):
        if self.game_settings_page:
            try:
                self.game_settings_page.shutdown()
            except Exception:
                pass
            self.page_stack.removeWidget(self.game_settings_page)
            self.game_settings_page.deleteLater()
            self.game_settings_page = None
            try:
                self.version_page._load_installed_versions()
            except Exception:
                pass
            try:
                self.home_page.refresh_versions()
            except Exception:
                pass
            self._select_nav(0)
            self.page_stack.setCurrentWidget(self.home_page)

    def _refresh_download_bar(self):
        snapshot = self.download_manager.snapshot()
        self.download_bar.set_snapshot(snapshot)
        taskbar_progress.sync_download(snapshot)

    def show_download_manager_page(self):
        if not hasattr(self, 'download_manager_page'):
            return
        current = self.page_stack.currentWidget()
        if current is self.download_manager_page:
            return
        self._download_return_widget = current
        self.page_stack.setCurrentWidget(self.download_manager_page)

    def close_download_manager_page(self):
        target = self._download_return_widget
        self._download_return_widget = None
        if target is not None and self.page_stack.indexOf(target) >= 0:
            self.page_stack.setCurrentWidget(target)
            return
        # 返回页面已被移除时按侧边栏当前选中项恢复，避免跳到主页但
        # 侧边栏仍高亮“下载”的页面/导航不一致。
        item = self.nav_list.currentItem()
        data = item.data(Qt.UserRole) if item is not None else None
        page_index = None
        section = None
        if isinstance(data, (tuple, list)) and data:
            page_index = int(data[0])
            if len(data) > 1:
                section = data[1]
        if page_index is None:
            page_index = 0
            self._select_nav(0)
        self._open_page(page_index, section, focus_account=(page_index == 2))

    def _on_page_changed(self, current, previous=None):
        if current is None:
            return
        data = current.data(Qt.UserRole)
        if not data:
            return
        page_index, section = data
        if (
            data == getattr(self, '_last_page_data', None)
            and self.page_stack.currentIndex() == page_index
        ):
            # 重复点击/重复选中同一导航项：不重建页面，也不触发版本扫描。
            return
        self._open_page(page_index, section)

    def _style_current_page(self, _index=None):
        manager = getattr(self, 'theme_manager', None)
        if manager is None:
            return
        widget = self.page_stack.currentWidget()
        if widget is None:
            return
        QTimer.singleShot(0, lambda w=widget: manager.style_widget_tree(w))

    def _ensure_page_fade_overlay(self):
        if self._page_fade_overlay is not None:
            return
        overlay = _PageFadeOverlay(self.page_stack)
        anim = QPropertyAnimation(overlay, b'opacity', self)
        anim.setDuration(180)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.finished.connect(overlay.hide)
        self._page_fade_overlay = overlay
        self._page_animation = anim

    def _animate_page_change(self, index: int):
        '''页面切换时用暗色遮罩淡出，避免页面半透明时透出背景视频。'''

        if not self.isVisible():
            return
        # 启动阶段默认导航页切换不播暗色遮罩：此时主页/页面仍在构造，
        # 动画会卡在起始帧，把整个窗口压暗并拖慢首帧。
        if not getattr(self, '_page_fade_ready', False):
            return
        if self.page_stack.widget(index) is None:
            return
        self._ensure_page_fade_overlay()
        overlay = self._page_fade_overlay
        anim = self._page_animation
        if overlay is None or anim is None:
            return
        overlay.setGeometry(self.page_stack.rect())
        overlay.set_opacity(1.0)
        overlay.show()
        overlay.raise_()
        anim.stop()
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.start()

    def _switch_page(self, index):
        if index == 1:
            self.show_download_section('available')
            return
        self._select_nav(index)
        self._open_page(index, focus_account=(index == 2))

    def _schedule_startup_tasks(self):
        # 启动不做整窗透明渐显，避免透出其他应用并减少 DWM 合成卡顿。
        QTimer.singleShot(1500, self._on_startup_update_notice)
        QTimer.singleShot(1200, self._enable_page_fade)
        # 不再在启动时用后台线程预热模块：import 会持有 GIL，反而让刚显示
        # 的首帧/页面预加载出现明显卡顿；各页面按需加载即可。

    def _enable_page_fade(self):
        self._page_fade_ready = True

    def _apply_window_mask(self):
        '''给无边框窗口加圆角裁切，避免四角露出方形底色。'''

        try:
            path = QPainterPath()
            # 使用完整像素边界，避免 QRect.right()/bottom() 少 1px 导致
            # 外圈被 QRegion 二值裁剪切掉半像素。
            path.addRoundedRect(
                QRectF(0.0, 0.0, float(self.width()), float(self.height())),
                14.0,
                14.0,
            )
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        except Exception:
            pass

    def _apply_ui_scale(self, force=False):
        '''窗口缩小时压缩控件尺寸，布局间距保持不变。'''

        if not hasattr(self, 'title_bar') or not hasattr(self, 'nav_list'):
            return
        if not hasattr(self, 'media_row'):
            return
        scale = control_scale(self.width())
        if not force and abs(scale - getattr(self, '_ui_scale', 0.0)) < 0.001:
            return
        self._ui_scale = scale
        try:
            self.title_bar.apply_control_scale(scale)
        except Exception:
            pass
        try:
            self._sidebar_header.setFixedHeight(self.title_bar.height())
        except Exception:
            pass
        try:
            self.nav_list.apply_control_scale(scale)
        except Exception:
            pass
        try:
            button_h = max(20, int(round(28 * scale)))
            self.media_row.setFixedHeight(button_h)
        except Exception:
            pass
        apply_control_scale(self.central, scale)
        try:
            self._update_sidebar_geometry()
        except Exception:
            pass
        try:
            self._position_media_buttons()
        except Exception:
            pass
        try:
            if self.snow_overlay.isVisible():
                self.snow_overlay.raise_()
            if hasattr(self, 'festival_decor'):
                self.festival_decor.setGeometry(self.central.rect())
                self.festival_decor.set_top_inset(self.title_bar.height())
                self.festival_decor.lower()
            if hasattr(self, 'resize_overlay'):
                self.resize_overlay.raise_()
        except Exception:
            pass

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_window_mask()
        QTimer.singleShot(0, self._apply_window_mask)
        try:
            self.title_bar.setFixedWidth(self.central.width())
        except Exception:
            pass
        try:
            self.border_overlay.setGeometry(self.rect())
            self.border_overlay.raise_()
        except Exception:
            pass
        try:
            self.snow_overlay.setGeometry(self.central.rect())
            if self.snow_overlay.isVisible():
                self.snow_overlay.raise_()
            if hasattr(self, 'festival_decor'):
                self.festival_decor.setGeometry(self.central.rect())
                self.festival_decor.lower()
        except Exception:
            pass
        self._update_sidebar_geometry()
        try:
            self.resize_overlay.update_geometry()
        except Exception:
            pass
        try:
            self._apply_ui_scale()
        except Exception:
            pass
        self._sync_depth_overlay()
        QTimer.singleShot(0, self._sync_depth_overlay)

    def _sync_depth_overlay(self):
        overlay = getattr(self, '_depth_overlay', None)
        if overlay is None:
            return
        try:
            overlay.setGeometry(self.right_panel.rect())
            if overlay.isVisible():
                overlay.raise_()
        except RuntimeError:
            pass

    def restart_launcher(self):
        '''保存状态后启动新进程并退出当前启动器（解码组件安装后使用）。'''

        if getattr(self, '_closing', False):
            return
        self._closing = True
        self._restore_animation_pending = False
        try:
            self._cancel_minimize_animation()
        except Exception:
            pass
        try:
            self.hide()
        except Exception:
            pass
        try:
            self._flush_exit_state()
        except Exception:
            pass
        try:
            from core.single_instance import (
                release_single_instance, stop_activation_server,
            )
            stop_activation_server()
            release_single_instance()
        except Exception:
            pass
        spawned = False
        try:
            import subprocess
            import sys
            frozen = bool(getattr(sys, 'frozen', False))
            if frozen:
                program = sys.executable
                args = [program] + list(sys.argv[1:])
                cwd = str(Path(program).resolve().parent)
            else:
                main_py = Path(__file__).resolve().parent.parent / 'main.py'
                program = sys.executable
                args = [program, str(main_py)] + list(sys.argv[1:])
                cwd = str(main_py.parent)
            flags = 0
            if sys.platform == 'win32':
                flags = (
                    getattr(subprocess, 'DETACHED_PROCESS', 0)
                    | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
                )
            # onefile 子进程自带 _PYI_*/_MEI* 环境变量；若直接继承给新进程，
            # PyInstaller 新实例会误用当前即将清理的 _MEI 临时目录，导致
            # “Failed to start embedded python interpreter!” 与临时目录删除失败。
            from core.update import _clean_child_environment
            try:
                child_env = _clean_child_environment()
            except Exception:
                child_env = os.environ.copy()
                for key in list(child_env):
                    upper = str(key).upper()
                    if (
                        upper.startswith('_PYI_')
                        or upper.startswith('_MEIPASS')
                        or upper.startswith('PYINSTALLER_')
                    ):
                        child_env.pop(key, None)
            subprocess.Popen(
                args,
                cwd=cwd,
                env=child_env,
                close_fds=True,
                creationflags=flags,
            )
            spawned = True
        except Exception:
            spawned = False
        if not spawned:
            self._closing = False
            try:
                from core.single_instance import (
                    acquire_single_instance, start_activation_server,
                )
                acquire_single_instance()
                start_activation_server()
            except Exception:
                pass
            try:
                self.show()
            except Exception:
                pass
            QMessageBox.warning(
                self, '重启失败',
                '无法启动新的启动器进程，请手动重新打开启动器。',
            )
            return
        try:
            self.shutdown_media()
        except Exception:
            pass
        try:
            taskbar_progress.shutdown()
        except Exception:
            pass
        try:
            self._flush_exit_state()
        except Exception:
            pass
        os._exit(0)

    def showMinimized(self):
        self._restore_animation_pending = False
        if (
            getattr(self, '_closing', False)
            or self.isMinimized()
            or not self.isVisible()
        ):
            super().showMinimized()
            return
        try:
            if abs(float(self.windowOpacity()) - 1.0) > 0.001:
                self.setWindowOpacity(1.0)
        except Exception:
            pass
        try:
            from ui.widgets.minimize_animation import MinimizeAnimator
            animator = getattr(self, '_minimize_animator', None)
            if animator is None:
                animator = MinimizeAnimator(self)
                self._minimize_animator = animator
            if animator.is_active():
                animator.cancel()
            if animator.start(lambda: QWidget.showMinimized(self)):
                return
        except Exception:
            pass
        super().showMinimized()

    def showEvent(self, event):
        super().showEvent(event)
        self._apply_native_taskbar_styles()
        self._sync_safe_mode_banner()
        activate_on_show = bool(
            not getattr(self, '_first_show_done', False)
            or getattr(self, '_was_minimized', False)
        )
        if getattr(self, '_was_minimized', False) and not self.isMinimized():
            self._begin_restore_transition()
        animator = getattr(self, '_minimize_animator', None)
        restoring = animator is not None and animator.is_restoring()
        if not getattr(self, '_restore_animation_pending', False) and not restoring:
            self._cancel_minimize_animation()
        if not getattr(self, '_taskbar_progress_attached', False):
            if taskbar_progress.attach(self):
                self._taskbar_progress_attached = True
        # 仅首次显示或从最小化恢复时置前，避免遮挡其他窗口。
        try:
            if activate_on_show:
                self.raise_()
                self.activateWindow()
        except Exception:
            pass
        self._apply_window_mask()
        QTimer.singleShot(0, self._apply_window_mask)
        QTimer.singleShot(120, self._apply_window_mask)
        try:
            self.resize_overlay.update_geometry()
        except Exception:
            pass
        self._start_ui_load_monitor()
        # 激活/重复显示不再做缩放、背景解码和页面构建；只执行一次首帧初始化。
        if getattr(self, '_first_show_done', False):
            return
        self._first_show_done = True
        if not getattr(self, '_ui_scale_initialized', False):
            try:
                self._apply_ui_scale(force=True)
                self._ui_scale_initialized = True
            except Exception:
                pass
        try:
            self.border_overlay.setGeometry(self.rect())
            self.border_overlay.raise_()
        except Exception:
            pass
        try:
            self.snow_overlay.setGeometry(self.central.rect())
            if self.snow_overlay.isVisible():
                self.snow_overlay.raise_()
            if hasattr(self, 'festival_decor'):
                self.festival_decor.setGeometry(self.central.rect())
                self.festival_decor.lower()
        except Exception:
            pass
        self._update_sidebar_geometry()
        if hasattr(self, 'theme_manager'):
            QTimer.singleShot(0, self.theme_manager.style_visible_widgets)
        # 背景图在首帧之后解码，避免启动同步读取/缩放大图。
        if not getattr(self, '_delayed_background_started', False):
            self._delayed_background_started = True
            QTimer.singleShot(220, self._delayed_background_reload)
        if not getattr(self, '_music_started', False):
            self._music_started = True
            QTimer.singleShot(300, self._init_music_player)
        if not getattr(self, '_account_card_started', False):
            self._account_card_started = True
            QTimer.singleShot(300, self._refresh_account_card_startup)
        if not self._music_auto_started:
            self._music_auto_started = True
            QTimer.singleShot(800, self._auto_start_music)
        try:
            # 不使用整窗透明度渐显：它会让其他应用文字透出，并触发 DWM
            # 每帧整窗重组的卡顿。窗口直接以完全不透明状态显示。
            self.setWindowOpacity(1.0)
            if activate_on_show:
                self.raise_()
                self.activateWindow()
        except Exception:
            pass

    def _auto_start_music(self):
        '''进入启动器后自动播放背景音乐；视频音乐开启时让位给视频。'''

        if getattr(self, '_closing', False):
            return
        if getattr(self, '_window_interaction_count', 0) > 0:
            QTimer.singleShot(300, self._auto_start_music)
            return
        try:
            from core.music import list_music_files
            if not list_music_files():
                return
            if not self.music_player.autoplay_enabled():
                return
            if not self.music_player.has_tracks():
                return
            if self.central.video_audio_enabled():
                return
            if self.music_player.is_playing() or self.music_player.user_paused():
                return
            self.music_player.set_muted(False)
            self.music_player.play()
            self._update_media_buttons()
            QTimer.singleShot(350, self._update_media_buttons)
        except Exception:
            pass

    def _on_startup_update_notice(self):
        try:
            from core.update import consume_updated_marker
            version = consume_updated_marker()
        except Exception:
            version = ''
        if version:
            from ui.widgets.toast import show_toast
            show_toast(f'已成功更新到: {version}', 'success', self, 5000)
        QTimer.singleShot(2500, (lambda: self._check_updates(manual=False)))

    def _sync_update_button(self):
        page = self.__dict__.get('about_page')
        if page is None or not hasattr(page, 'set_update_button_state'):
            return
        if getattr(self, '_closing', False):
            return
        if self._update_checking:
            page.set_update_button_state('检查中...', False, '正在检查更新')
            return
        if self._update_downloading:
            percent = max(0, min(100, int(self._update_download_percent or 0)))
            page.set_update_button_state(
                f'下载中 {percent}%', False,
                '正在下载启动器更新，可在下载管理中查看进度',
            )
            return
        path = str(self._update_download_path or '')
        if path and Path(path).is_file():
            page.set_update_button_state(
                '点击重启', True, '新版本下载完成！点击重启。',
            )
            return
        info = self._available_update_info
        if info:
            version = str(
                info.get('version') or info.get('tag') or ''
            ).lstrip('vV')
            page.set_update_button_state(
                '立即更新', True, f'点击下载并安装新版本 {version}',
            )
            return
        page.set_update_button_state('检查更新', True, '检查启动器更新')

    def _on_about_update_clicked(self):
        if getattr(self, '_closing', False) or self._update_downloading:
            return
        path = str(self._update_download_path or '')
        if path and Path(path).is_file():
            self._restart_for_downloaded_update()
            return
        if self._available_update_info:
            self._start_update_download(
                dict(self._available_update_info),
                self._available_update_kind,
            )
            return
        self._check_updates(manual=True)

    def _on_about_changelog_clicked(self):
        self._show_update_log()

    def _check_updates(self, manual=False):
        if getattr(self, '_closing', False):
            return
        if self._update_downloading:
            return
        from core.update import CheckUpdateWorker
        if self._update_checker is not None and self._update_checker.isRunning():
            return
        if self._update_checking:
            return
        self._update_checking = True
        page = self.__dict__.get('about_page')
        if manual and page is not None and hasattr(page, 'set_update_button_state'):
            page.set_update_button_state('检查中...', False, '正在检查更新')
        worker = CheckUpdateWorker(manual=manual, parent=self)
        self._update_checker = worker
        worker.done.connect(self._on_update_checked)
        worker.finished.connect((lambda w=worker: self._on_update_checker_finished(w)))
        worker.start()

    def _on_update_checker_finished(self, worker):
        if self._update_checker is worker:
            self._update_checker = None
            self._update_checking = False
            self._sync_update_button()
        worker.deleteLater()

    def _on_update_checked(self, info, error, manual):
        self._update_checking = False
        pending_log = bool(self._pending_update_log_open)
        self._pending_update_log_open = False
        if error:
            self._sync_update_button()
            if pending_log:
                QMessageBox.warning(
                    self, '更新日志',
                    '无法获取更新日志：' + chr(10) + str(error),
                )
            elif manual:
                QMessageBox.warning(
                    self, '检查更新失败',
                    '无法获取最新版本信息：' + chr(10) + str(error),
                )
            return
        from core.update import CURRENT_VERSION, is_unpublished_build, update_kind
        if not info:
            self._sync_update_button()
            if pending_log:
                QMessageBox.information(self, '更新日志', '暂无可用 Release。')
            elif manual:
                QMessageBox.information(self, '检查更新', '暂无可用 Release。')
            return
        info = dict(info)
        self._latest_update_info = info
        if is_unpublished_build(info):
            self._sync_update_button()
            self._schedule_unpublished_notice(info, 600 if manual else 1500)
            if pending_log:
                self._open_update_log_dialog(info)
            return
        kind = update_kind(info)
        if kind == 'none':
            self._available_update_info = None
            self._available_update_kind = ''
            self._sync_update_button()
            if pending_log:
                self._open_update_log_dialog(info)
            elif manual:
                QMessageBox.information(
                    self, '检查更新',
                    f'当前已经是最新版本：V{CURRENT_VERSION}（正式版）',
                )
            return
        self._available_update_info = dict(info)
        self._available_update_kind = kind
        self._pending_update_info = dict(info)
        self._pending_update_kind = kind
        self._sync_update_button()
        if pending_log:
            self._open_update_log_dialog(info)
            return
        version = str(info.get('version') or info.get('tag') or '').strip().lstrip('vV')
        if manual:
            from ui.widgets.toast import show_toast
            show_toast(
                '检测到新版本，点击立即开始下载安装更新！',
                'update', self, 15000, self._open_pending_update,
            )
            return
        QTimer.singleShot(1200, (lambda i=dict(info), k=kind: self._show_update_toast(i, k)))

    def _schedule_unpublished_notice(self, info, delay=1500):
        tag = str(info.get('tag') or info.get('version') or '')
        if tag and tag == self._unpublished_notified_tag:
            return
        QTimer.singleShot(
            delay,
            lambda i=dict(info): self._show_unpublished_notice(i),
        )

    def _show_unpublished_notice(self, info):
        '''当前运行版本高于已发布正式版时，用主题适配通知提示意外流出的构建。'''

        if getattr(self, '_closing', False):
            return
        tag = str(info.get('tag') or info.get('version') or '')
        if tag and tag == self._unpublished_notified_tag:
            return
        self._unpublished_notified_tag = tag
        url = str(info.get('html_url') or info.get('asset_url') or '').strip()
        from ui.widgets.toast import show_toast
        show_toast(
            '当前版本并非公布正式版本，可能为意外发出的错误版本！'
            '可点击下载最新发布的正式版！',
            'plain',
            self,
            15000,
            (lambda u=url: self._open_release_page(u)) if url else None,
        )

    @staticmethod
    def _open_release_page(url):
        url = str(url or '').strip()
        if not url.lower().startswith(('https://', 'http://')):
            return
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(url))

    def _show_update_toast(self, info, kind='version'):
        """自动检查到新版本时显示可点击通知；点击后直接开始下载更新。"""

        if not info or not info.get('asset_url'):
            return
        if self._update_downloading or self._update_download_path:
            return
        tag = str(info.get('tag') or info.get('version') or '')
        if tag and tag == self._update_notified_tag:
            return
        self._update_notified_tag = tag
        self._pending_update_info = dict(info)
        self._pending_update_kind = kind
        from ui.widgets.toast import show_toast
        show_toast(
            '检测到新版本，点击立即开始下载安装更新！',
            'update',
            self,
            15000,
            self._open_pending_update,
        )

    def _open_pending_update(self):
        info = self._available_update_info or self._pending_update_info
        if not info or self._update_downloading:
            return
        kind = self._available_update_kind or self._pending_update_kind
        self._start_update_download(dict(info), kind)

    def _show_update_log(self):
        info = self._latest_update_info or self._available_update_info
        if info:
            self._open_update_log_dialog(dict(info))
            return
        if self._update_checking or (
            self._update_checker is not None and self._update_checker.isRunning()
        ):
            self._pending_update_log_open = True
            return
        if self._update_downloading:
            return
        self._pending_update_log_open = True
        self._check_updates(manual=False)

    def _open_update_log_dialog(self, info):
        dialog = self._update_log_dialog
        if dialog is not None:
            try:
                if dialog.isVisible():
                    dialog.raise_()
                    dialog.activateWindow()
                    return
            except RuntimeError:
                pass
        from ui.widgets.update_log_dialog import UpdateLogDialog
        dialog = UpdateLogDialog(self, info)
        self._update_log_dialog = dialog
        try:
            dialog.exec()
        finally:
            if self._update_log_dialog is dialog:
                self._update_log_dialog = None
            try:
                dialog.deleteLater()
            except RuntimeError:
                pass

    def _cached_update_asset(self, info):
        import re
        name = str((info or {}).get('asset_name') or '').strip()
        if not name:
            return ''
        filename = re.sub(r'[^A-Za-z0-9._-]', '_', name)
        try:
            from core.paths import scl_dir
            path = scl_dir() / 'update' / 'downloads' / filename
        except Exception:
            return ''
        if not path.is_file():
            return ''
        expected = int((info or {}).get('asset_size') or 0)
        if expected and path.stat().st_size != expected:
            return ''
        return str(path)

    def _start_update_download(self, info, kind='version'):
        if getattr(self, '_closing', False) or self._update_downloading:
            return
        previous = self._update_worker
        if previous is not None:
            try:
                if previous.isRunning():
                    return
            except AttributeError:
                return
        info = dict(info or {})
        channel = 'kernel'
        try:
            from core.update import select_update_channel
            selected = select_update_channel(info)
            if isinstance(selected, dict):
                channel = str(selected.get('channel') or 'kernel')
        except Exception:
            channel = 'kernel'
        self._update_channel = channel
        if not info.get('asset_url') and channel not in ('hotfix', 'modules'):
            QMessageBox.warning(self, '更新失败', '该 Release 没有可下载的更新文件。')
            return
        cached = self._cached_update_asset(info)
        if cached:
            try:
                from core.update import write_downloaded_update
                write_downloaded_update(info, cached)
            except Exception:
                pass
            self._mark_update_downloaded(cached, info)
            return
        self._available_update_info = info
        self._available_update_kind = str(kind or self._available_update_kind or 'version')
        self._update_downloading = True
        self._update_download_percent = 0
        self._update_download_path = ''
        self._update_channel = channel
        from core.transfer_stats import SpeedTracker
        self._update_speed = SpeedTracker()
        from core.update import UpdateDownloadWorker
        from core.download_manager import DownloadManager
        worker = UpdateDownloadWorker(info, self)
        self._update_worker = worker
        task_id = self._update_task_id
        manager = DownloadManager.instance()
        if manager.task(task_id):
            manager.remove_task(task_id)
        version = str(info.get('version') or info.get('tag') or '').strip().lstrip('vV')
        asset_name = str(info.get('asset_name') or '更新文件')
        manager.start_task(
            task_id,
            f'启动器更新 V{version}' if version else '启动器更新',
            steps=[{
                'text': f'下载 {asset_name}',
                'state': 'active', 'percent': 0.0,
            }],
            cancel_callback=worker.cancel,
        )
        manager.update_task(
            task_id, percent=0.0, status='正在连接更新源...',
            speed='计算中...',
        )
        worker.status.connect(self._on_update_download_status)
        worker.progress.connect(self._on_update_download_progress)
        worker.done.connect(self._on_update_download_done)
        worker.failed.connect(self._on_update_download_failed)
        worker.finished.connect(
            (lambda w=worker: self._on_update_download_finished(w))
        )
        self._sync_update_button()
        worker.start()

    def _on_update_download_status(self, text):
        from core.download_manager import DownloadManager
        manager = DownloadManager.instance()
        if manager.task(self._update_task_id):
            manager.update_task(self._update_task_id, status=str(text or ''))

    def _on_update_download_progress(self, done, total):
        try:
            done = max(0, int(done or 0))
            total = max(0, int(total or 0))
        except (TypeError, ValueError):
            return
        if total <= 0:
            total = int((self._available_update_info or {}).get('asset_size') or 0)
        percent = min(100.0, done * 100.0 / total) if total > 0 else 0.0
        tracker = self._update_speed
        if tracker is None:
            from core.transfer_stats import SpeedTracker
            tracker = SpeedTracker()
            self._update_speed = tracker
        speed_text = tracker.update(done)
        updates = {
            'percent': percent,
            'speed': speed_text or '计算中...',
        }
        remaining = tracker.remaining_text(done, total)
        if remaining:
            updates['remaining'] = remaining
        from core.download_manager import DownloadManager
        manager = DownloadManager.instance()
        if manager.task(self._update_task_id):
            manager.update_task(self._update_task_id, **updates)
            manager.update_step(
                self._update_task_id, 0,
                state='active', percent=percent,
            )
        percent_int = int(percent)
        if percent_int != self._update_download_percent:
            self._update_download_percent = percent_int
            self._sync_update_button()

    def _mark_update_downloaded(self, path, info):
        path = str(path or '')
        info = dict(info or self._available_update_info or {})
        if not getattr(self, '_update_channel', ''):
            self._update_channel = 'kernel'
        version = str(info.get('version') or info.get('tag') or '').strip().lstrip('vV')
        self._update_downloading = False
        self._update_download_percent = 100
        self._update_download_path = path
        self._update_download_version = version
        if info:
            self._available_update_info = info
            self._latest_update_info = info
        self._sync_update_button()
        try:
            from core.update import write_update_log
            write_update_log(
                f'ui: update downloaded, waiting for restart '
                f'asset={path} version={version}'
            )
        except Exception:
            pass
        try:
            from ui.widgets.toast import show_toast
            show_toast(
                '新版本下载完成！点击重启。',
                'success', self, 15000,
                self._restart_for_downloaded_update,
            )
        except Exception:
            pass

    def _on_update_download_done(self, path):
        from core.download_manager import DownloadManager
        manager = DownloadManager.instance()
        if manager.task(self._update_task_id):
            manager.finish_task(
                self._update_task_id, True, '启动器更新下载完成'
            )
        if not path or not Path(str(path)).is_file():
            self._on_update_download_failed('更新下载完成但文件不存在')
            return
        self._mark_update_downloaded(
            path, self._available_update_info or self._pending_update_info or {}
        )

    def _on_update_download_failed(self, message):
        message = str(message or '更新下载失败')
        from core.download_manager import DownloadManager
        manager = DownloadManager.instance()
        if manager.task(self._update_task_id):
            manager.finish_task(self._update_task_id, False, message)
        self._update_downloading = False
        self._update_download_percent = 0
        self._update_speed = None
        self._update_channel = 'kernel'
        self._sync_update_button()
        if '取消' not in message:
            try:
                from ui.widgets.toast import show_toast
                show_toast(message, 'error', self, 8000)
            except Exception:
                pass

    def _on_update_download_finished(self, worker):
        current = self._update_worker is worker
        if current:
            self._update_worker = None
        try:
            worker.deleteLater()
        except RuntimeError:
            pass
        if current:
            if self._update_downloading:
                # 线程未发出 done/failed 就退出时，恢复启动期翻译下载。
                try:
                    from core.cape_translations import resume_cape_translation_download
                    resume_cape_translation_download()
                except Exception:
                    pass
            self._update_downloading = False
            self._sync_update_button()

    def _restart_for_downloaded_update(self):
        if getattr(self, '_closing', False):
            return
        path = str(self._update_download_path or '')
        if not path or not Path(path).is_file():
            self._update_download_path = ''
            self._update_download_version = ''
            self._sync_update_button()
            QMessageBox.warning(self, '更新失败', '更新安装包不存在，请重新下载更新。')
            return
        channel = str(getattr(self, '_update_channel', 'kernel') or 'kernel')
        if channel in ('hotfix', 'modules'):
            self._update_download_path = ''
            self._update_download_version = ''
            self.restart_launcher()
            return
        self._quit_for_update(path, self._update_download_version)

    def _on_update_downloaded(self, asset_path, version):
        """兼容旧回调：仅标记已下载，不再自动退出。"""

        if asset_path:
            self._mark_update_downloaded(
                asset_path,
                self._available_update_info or {'version': version},
            )

    def _auto_install_update(self, asset_path, version):
        '''兼容旧入口；下载线程已经启动更新器时直接退出，避免重复替换。'''

        if getattr(self, '_closing', False):
            return
        try:
            from core.update import write_update_log
            write_update_log(
                f'ui: auto install requested asset={asset_path} version={version}'
            )
        except Exception:
            pass
        self._quit_for_update(asset_path, version)

    @Slot()
    def shutdown_media(self):
        """停止并释放背景视频/音乐，避免 os._exit 时仍持有 D3D/WASAPI 设备。"""

        if getattr(self, '_media_shutdown_done', False):
            return
        self._media_shutdown_done = True
        self._game_running = False
        self._game_media_paused = False
        try:
            self.central.shutdown()
        except Exception:
            pass
        player = self._music_player
        if player is not None:
            try:
                player.shutdown()
            except Exception:
                pass
        home = self.__dict__.get('news_page')
        if home is not None:
            try:
                home.shutdown()
            except Exception:
                pass

    def _flush_exit_state(self):
        try:
            from core.config import ConfigManager
            ConfigManager().save()
        except Exception:
            pass
        try:
            import logging
            for handler in logging.getLogger().handlers:
                try:
                    handler.flush()
                except Exception:
                    pass
        except Exception:
            pass

    def _quit_for_update(self, asset_path='', version=''):
        '''onefile 在当前进程内替换 exe，onedir 交给目录更新器；最后退出。'''

        self._closing = True
        try:
            from core.single_instance import release_single_instance
            release_single_instance()
        except Exception:
            pass
        if asset_path:
            try:
                from core.update import update_install_pending, write_update_log
                if update_install_pending(version):
                    # 下载线程已经启动更新器。此时再复制 .exe.new 会因
                    # helper 正在运行而 Permission denied，并在更新实际
                    # 成功后又弹出“无法启动更新程序”。直接退出等 helper
                    # 接管即可。
                    write_update_log(
                        f'ui: updater already armed version={version}; '
                        f'skip duplicate install'
                    )
                    self._update_prepared = True
                    self._update_prepared_tag = str(version)
                    self._update_prepare_error = ''
                    self._flush_exit_state()
                    os._exit(0)
            except Exception:
                pass
            try:
                from core.update import apply_update_inplace, is_onedir_install
                if not is_onedir_install() and apply_update_inplace(asset_path, version):
                    # 新进程已经创建；落盘后立即退出，避免旧进程继续占用
                    # exe / 单实例锁，也避免 Qt/WMF 析构卡住更新流程。
                    self._flush_exit_state()
                    os._exit(0)
            except Exception as exc:
                self._update_prepare_error = str(exc)
                self._update_prepared = False
                try:
                    from core.update import update_install_pending, write_update_log
                    write_update_log(f'ui: inplace failed, trying external updater: {exc}')
                    if update_install_pending(version):
                        write_update_log(
                            'ui: updater already active after inplace lock; '
                            'skip external fallback'
                        )
                        self._update_prepared = True
                        self._update_prepared_tag = str(version)
                        self._update_prepare_error = ''
                        self._flush_exit_state()
                        os._exit(0)
                except Exception:
                    pass
            try:
                from core.update import prepare_update
                prepare_update(asset_path, version)
                self._update_prepared = True
                self._update_prepared_tag = str(version)
                self._update_prepare_error = ''
            except Exception as exc:
                self._update_prepare_error = str(exc)
                self._closing = False
                try:
                    from core.single_instance import acquire_single_instance
                    acquire_single_instance()
                except Exception:
                    pass
                QMessageBox.critical(self, '更新失败', f'无法启动更新程序：{exc}')
                return False
        # 外部更新脚本正在等待本进程退出；只落盘状态后结束进程，
        # 避免配置/日志缓冲被截断，也避免媒体析构阻塞更新。
        self._flush_exit_state()
        os._exit(0)

    def _finalize_close(self):
        '''关闭动画结束后真正退出：释放单实例、媒体设备并落盘。'''

        try:
            from core.single_instance import release_single_instance
            release_single_instance()
        except Exception:
            pass
        # 先停止并释放背景视频/音乐设备，再落盘退出。这里只做
        # stop/deleteLater，不再走 app.quit/processEvents/线程 terminate，
        # 避免 Qt/WMF 析构在部分驱动上卡住整个进程。
        try:
            self.shutdown_media()
        except Exception:
            pass
        try:
            taskbar_progress.shutdown()
        except Exception:
            pass
        try:
            self._flush_exit_state()
        except Exception:
            pass
        os._exit(0)

    def hideEvent(self, event):
        # Win+D/Show Desktop 有时直接隐藏窗口而不进入最小化状态；
        # 同样补播缩向任务栏的隐藏动画，并在恢复显示时使用展开动画。
        if (
            not getattr(self, '_closing', False)
            and not getattr(self, '_restore_animation_pending', False)
            and getattr(self, '_first_show_done', False)
        ):
            try:
                minimized = bool(self.isMinimized())
            except Exception:
                minimized = False
            animator = getattr(self, '_minimize_animator', None)
            animating = False
            if animator is not None:
                try:
                    animating = bool(animator.is_active())
                except Exception:
                    pass
            if not minimized and not animating:
                try:
                    from ui.widgets.minimize_animation import MinimizeAnimator
                    if animator is None:
                        animator = MinimizeAnimator(self)
                        self._minimize_animator = animator
                    if animator.start_system_minimize_animation():
                        self._was_minimized = True
                        try:
                            self.setWindowOpacity(0.0)
                        except Exception:
                            pass
                except Exception:
                    pass
        super().hideEvent(event)

    def nativeEvent(self, eventType, message):
        # 拦截系统最小化/关闭消息，确保 Win+D 与任务管理器结束任务也走动画。
        if os.name == 'nt':
            try:
                event_name = bytes(eventType)
            except Exception:
                event_name = b''
            if event_name in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
                try:
                    from ctypes import wintypes
                    msg = wintypes.MSG.from_address(int(message))
                    if msg.message == 0x0010:  # WM_CLOSE
                        if not getattr(self, '_closing', False):
                            self.close()
                        return True, 0
                    if msg.message == 0x0112:  # WM_SYSCOMMAND
                        command = int(msg.wParam) & 0xFFF0
                        if command == 0xF020:  # SC_MINIMIZE
                            if not getattr(self, '_closing', False):
                                self.showMinimized()
                            return True, 0
                        if command == 0xF120:  # SC_RESTORE
                            if not getattr(self, '_closing', False):
                                self.showNormal()
                                self._begin_restore_transition()
                            return True, 0
                        if command == 0xF060:  # SC_CLOSE
                            if not getattr(self, '_closing', False):
                                self.close()
                            return True, 0
                except Exception:
                    pass
        try:
            return super().nativeEvent(eventType, message)
        except Exception:
            return False, 0

    def closeEvent(self, event):
        if getattr(self, '_closing', False):
            event.ignore()
            return
        self._cancel_minimize_animation()
        try:
            active = []
            version_page = self.__dict__.get('version_page')
            if version_page is not None and version_page.has_active_tasks():
                active.append('资源/版本下载或整合包导入')
            repair_active = False
            if self.game_settings_page:
                repair_active = self.game_settings_page.has_active_repair()
            if not repair_active:
                from ui.pages.game_settings_page import has_active_repairs
                repair_active = has_active_repairs()
            if repair_active:
                active.append('游戏文件修复')
            if active:
                reply = QMessageBox.question(self, '确定退出？', '以下任务尚未完成：\n- ' + '\n- '.join(active) + '\n\n确定要退出启动器吗？', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
                if reply != QMessageBox.Yes:
                    event.ignore()
                    return
        except Exception:
            pass
        self._closing = True
        self._restore_animation_pending = False
        try:
            from core.config import ConfigManager
            config = ConfigManager()
            config.set('launcher_window_width', int(self.width()), auto_save=False)
            config.set('launcher_window_height', int(self.height()), auto_save=False)
            config.save()
        except Exception:
            pass
        # 关闭动画期间就释放单实例锁，用户立即重新打开启动器不会被
        # 已进入关闭流程的旧进程拦住。
        try:
            from core.single_instance import release_single_instance
            release_single_instance()
        except Exception:
            pass
        started = False
        try:
            from ui.widgets.close_animation import CloseWindowAnimator
            animator = getattr(self, '_close_animator', None)
            if animator is None:
                animator = CloseWindowAnimator(self)
                self._close_animator = animator
            started = animator.start(self._finalize_close)
        except Exception:
            started = False
        if started:
            event.ignore()
            return
        # 动画不可用（隐藏/最小化/远程桌面等）时直接完成关闭流程。
        self._finalize_close()


