'''
设置页面 - 游戏目录、Java列表、内存（自定义/自动配置）、镜像等
所有更改自动保存
'''

import os
import subprocess
import re
import sys
import threading
import time
from pathlib import Path
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QFileDialog, QScrollArea, QListWidget, QListWidgetItem, QMessageBox, QApplication, QRadioButton, QButtonGroup, QSlider, QCheckBox, QLineEdit, QSpinBox, QTabWidget, QGraphicsOpacityEffect, QProgressBar)
from ui.widgets.themed_checkbox import ThemedCheckBox
from ui.widgets.persistent_combo import PersistentComboBox
from PySide6.QtCore import (Qt, Signal, QUrl, QTimer, QEasingCurve, QPropertyAnimation, QEventLoop)
from PySide6.QtGui import (QFont, QDesktopServices, QColor, QPainter, QPalette, QPainterPath, QPixmap)
from PySide6.QtCore import QRectF
from ui.widgets.rounded_combo import RoundedComboBox
from core.app_font import ui_font
from core.config import ConfigManager
from core.paths import launcher_base_dir
from core.memory import safe_memory_limit_mb
from core import launch
from core.java_scan import JavaScanService
from core.logging_setup import LOG_DIR, clear_logs
from core.background import (FIT_OPTIONS, LOOP_MODES, DEFAULT_LOOP_MODE, get_settings as get_background_settings, list_background_images, next_image, pictures_dir, save_setting as save_background_setting)
from core.music import (BackgroundMusicPlayer, list_music_files, music_dir)
from ui.widgets.advanced_options import AdvancedOptionsPanel
from ui.widgets.dark_dialog import DarkQuestionDialog
from ui.widgets.form_styles import RADIO_BUTTON_STYLE, SLIDER_STYLE
from ui.widgets.form_slider import PrimarySlider
from ui.design import MUTED_DARK, MUTED_LIGHT, ON_ACCENT
from ui.widgets.painted_icons import painted_icon
from ui.widgets.collapsible_section import CollapsibleSection
from ui.widgets.rounded_surface import RoundedGroupBox
from ui.widgets.offline_skin_settings import OfflineSkinSettings
from ui.widgets.settings_widgets import MemoryUsageBar
from ui.widgets.media_pack_panel import MediaPackPanel
from ui.widgets.loading_overlay import LoadingOverlay
from ui.widgets.window_pump import pump_window_events
from ui.pcl_home.settings_widget import HomeSettingsWidget

from ui.widgets.config_feedback import save_config_or_notify
class SettingsPage(QWidget):
    settings_changed = Signal()
    background_changed = Signal()
    background_refresh = Signal()
    title_changed = Signal(str)
    theme_changed = Signal(str)
    homepage_mode_changed = Signal(str)
    homepage_changed = Signal(object)
    homepage_refresh_requested = Signal()
    video_music_changed = Signal(bool)
    video_volume_changed = Signal(int)
    memory_calculated = Signal(int, int, int)  # token, 建议内存 MB, Mod 数

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('SettingsPage')
        self.config = ConfigManager()
        self.launch_mgr = launch.LaunchManager()
        self._cached_java_list = []
        self._settings_tab_animation = None
        self._settings_tab_effect = None
        self._settings_tab_effect_widget = None
        self._suppress_settings_emit = True
        self._initializing = True
        self._build_started = False
        self._build_timer_elapsed = False
        self._build_gen = None
        self._build_done = False
        self._build_step_pending = False
        self._loading_overlay = LoadingOverlay(self)
        self._loading_overlay.attach_to(self)
        self._loading_overlay.start_auto('正在加载设置')
        # 先把设置页本身（含加载卡片）挂到页面栈，等页面切换/侧栏动画
        # 走完再构建分组；不能用上一页做背景，否则看起来像启动器卡住。
        QTimer.singleShot(220, self._on_build_timer)
        self._bg_timer = QTimer(self)
        self._bg_timer.setSingleShot(True)
        self._bg_timer.setInterval(140)
        self._bg_timer.timeout.connect(self._apply_background_settings)
        self._bg_preview_timer = QTimer(self)
        self._bg_preview_timer.setSingleShot(True)
        self._bg_preview_timer.setInterval(40)
        self._bg_preview_timer.timeout.connect(self._preview_background_settings)
        self._title_timer = QTimer(self)
        self._title_timer.setSingleShot(True)
        self._title_timer.setInterval(150)
        self._title_timer.timeout.connect(self._apply_window_title)
        self._download_save_timer = QTimer(self)
        self._download_save_timer.setSingleShot(True)
        self._download_save_timer.setInterval(250)
        self._download_save_timer.timeout.connect(self.config.save)
        self._mem_live_timer = QTimer(self)
        self._mem_live_timer.setInterval(2000)
        self._mem_live_timer.timeout.connect(self._update_live_memory)
        self._manual_java_detect = False
        self._last_iso_value = 'off'
        self._mem_calc_token = 0
        self._mem_calc_running = False
        self._mem_calc_last_request = 0.0
        self._mem_calc_value = None
        self._personal_tab_loaded = False
        self.memory_calculated.connect(self._on_memory_calculated)
        self.java_scan = JavaScanService.instance()
        self.java_scan.finished.connect(self._on_java_scan_finished)

    def _on_build_timer(self):
        self._build_timer_elapsed = True
        self._build_ui_deferred()

    def _build_ui_deferred(self):
        if self._build_done or self._build_gen is not None:
            return
        if self.parentWidget() is not None and not self.isVisible():
            # 用户在设置页首帧出现前已经切走：不要在后台构建隐藏的
            # 设置页，否则会拖慢当前页面；等再次显示时再构建。
            return
        self._build_started = True
        try:
            self._build_gen = self._build_generator()
        except Exception as exc:
            self._finish_build_error(exc)
            return
        self._schedule_build_step(0)

    def _build_generator(self):
        """把设置页初始化拆成可让出事件循环的步骤。"""
        if type(self)._init_ui is SettingsPage._init_ui:
            yield from self._init_ui_steps()
        else:
            # 兼容测试/子类中同步覆盖的 _init_ui。
            self._init_ui()
        yield
        if type(self)._load_settings is SettingsPage._load_settings:
            yield from self._load_settings_steps()
        else:
            self._load_settings()

    @staticmethod
    def _is_ui_animating(window):
        """侧栏收展动画/收起定时器或窗口拖拽期间暂停构建，保证动画与视频帧。"""
        if window is None:
            return False
        try:
            timer = getattr(window, '_sidebar_collapse_timer', None)
            if timer is not None and timer.isActive():
                return True
            anim = getattr(window, '_sidebar_anim', None)
            if anim is not None:
                try:
                    from PySide6.QtCore import QAbstractAnimation
                    if anim.state() != QAbstractAnimation.Stopped:
                        return True
                except Exception:
                    return True
            if int(getattr(window, '_window_interaction_count', 0) or 0) > 0:
                return True
        except RuntimeError:
            return False
        return False

    def _schedule_build_step(self, delay=0):
        if self._build_gen is None or self._build_done:
            return
        if getattr(self, '_build_step_pending', False):
            return
        self._build_step_pending = True
        QTimer.singleShot(max(0, int(delay)), self._run_build_step)

    def _run_build_step(self):
        self._build_step_pending = False
        gen = self._build_gen
        if gen is None or self._build_done:
            return
        try:
            try:
                if self.parentWidget() is not None and not self.isVisible():
                    return
                window = self.window()
                if self._is_ui_animating(window):
                    self._schedule_build_step(24)
                    return
                started = time.perf_counter()
                try:
                    next(gen)
                except StopIteration:
                    self._finish_build_success()
                    return
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                delay = 12 if elapsed_ms >= 14 else (6 if elapsed_ms >= 6 else 2)
                self._schedule_build_step(delay)
            except Exception as exc:
                self._finish_build_error(exc)
        except RuntimeError:
            # 页面对象已被销毁（例如快速切换/退出）。
            return

    def _finish_build_success(self):
        self._build_gen = None
        self._build_done = True
        try:
            self._loading_overlay.finish()
        except RuntimeError:
            pass

    def _finish_build_error(self, exc):
        self._build_gen = None
        self._build_done = True
        self._initializing = False
        self._suppress_settings_emit = False
        try:
            self._loading_overlay.stop()
        except RuntimeError:
            pass
        import logging
        logging.getLogger('SettingsPage').error(
            '设置页构建失败: %s', exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )

    def _refresh_settings_tab_icons(self, *_args):
        names = getattr(self, '_settings_tab_icon_names', None)
        tabs = getattr(self, 'settings_tabs', None)
        if not names or tabs is None:
            return
        light = QApplication.palette().color(QPalette.Window).lightness() > 128
        current = tabs.currentIndex()
        for index, name in enumerate(names):
            if index >= tabs.count():
                continue
            color = ON_ACCENT if index == current else (MUTED_LIGHT if light else MUTED_DARK)
            tabs.setTabIcon(index, painted_icon(name, 16, color, light_safe=True))

    def set_light(self, light):
        self._refresh_settings_tab_icons()
        panel = getattr(self, 'media_pack_panel', None)
        if panel is not None:
            panel.set_light(light)

    def _yield_ui(self):
        """构建设置分组时让加载遮罩继续动画，并允许移动/缩放窗口。"""

        pump_window_events(self)

    def _init_ui(self):
        """兼容同步调用：完整执行设置页 UI 构建步骤。"""
        for _ in self._init_ui_steps():
            pass

    def _load_settings(self):
        """兼容同步调用：完整执行设置值回填步骤。"""
        for _ in self._load_settings_steps():
            pass

    def _init_ui_steps(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(40, 30, 40, 30)
        layout.setSpacing(20)
        title = QLabel('设置')
        title.setFont(ui_font(24, QFont.DemiBold))
        title.setStyleSheet('color: palette(text);')
        layout.addWidget(title)
        yield
        def make_page():
            page_scroll = QScrollArea()
            page_scroll.setWidgetResizable(True)
            page_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            page_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            page_scroll.setStyleSheet('QScrollArea { background:transparent; border:none; }')
            page_content = QWidget()
            page_layout = QVBoxLayout(page_content)
            page_layout.setContentsMargins(0, 24, 40, 30)
            page_layout.setSpacing(16)
            page_scroll.setWidget(page_content)
            return page_scroll, page_layout

        self.startup_scroll, startup_layout = make_page()
        self.personal_scroll, personal_layout = make_page()
        self.other_scroll, other_layout = make_page()
        self.settings_tabs = QTabWidget()
        self.settings_tabs.setDocumentMode(False)
        self.settings_tabs.setStyleSheet(
            'QTabWidget { border:none; background:transparent; }'
            'QTabWidget::pane { border:none; background:transparent; top:0px; }'
            'QTabWidget::tab-bar { border:none; background:transparent; left:0px; }'
            'QTabBar { border:none; background:transparent; }'
            'QTabBar::tab { background:rgba(255,255,255,0.16); color:#f0f0f0;'
            ' border:1px solid rgba(255,255,255,0.24); padding:8px 22px; margin-right:6px; margin-bottom:0px;'
            ' border-radius:8px; font-size:11pt; }'
            'QTabBar::tab:selected { background:#88DDDD; color:white; border-color:#88DDDD; }'
            'QTabBar::tab:hover { background:rgba(255,255,255,0.24); }'
        )
        self.settings_tabs.addTab(self.startup_scroll, '启动')
        self.settings_tabs.setTabIcon(0, painted_icon('play', 16, '#aab4c0'))
        self.settings_tabs.addTab(self.personal_scroll, '个性化')
        self.settings_tabs.setTabIcon(1, painted_icon('shirt', 16, '#aab4c0'))
        self.settings_tabs.addTab(self.other_scroll, '其他')
        self.settings_tabs.setTabIcon(2, painted_icon('grid', 16, '#aab4c0'))
        self._settings_tab_icon_names = ['play', 'shirt', 'grid']
        self.settings_tabs.currentChanged.connect(self._refresh_settings_tab_icons)
        self._refresh_settings_tab_icons()
        yield

        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(40, 24, 40, 8)
        header_layout.addWidget(title)
        header_layout.addStretch(1)
        main_layout.addWidget(header)
        yield
        tab_host = QWidget()
        tab_host_layout = QVBoxLayout(tab_host)
        tab_host_layout.setContentsMargins(40, 0, 0, 0)
        tab_host_layout.setSpacing(0)
        tab_host_layout.addWidget(self.settings_tabs)
        main_layout.addWidget(tab_host, 1)
        yield
        theme_group = self._create_group('主题')
        theme_layout = theme_group.layout()
        theme_row = QHBoxLayout()
        theme_label = QLabel('界面主题')
        theme_label.setFixedWidth(90)
        theme_label.setStyleSheet('color: rgba(255,255,255,0.7);')
        self.theme_group = QButtonGroup(self)
        self.theme_group.setExclusive(True)
        self.theme_buttons = {}
        theme_button_style = (
            'QPushButton { background:rgba(255,255,255,0.06); color:#f0f0f0;'
            ' border:1px solid rgba(255,255,255,0.14); border-radius:6px;'
            ' padding:6px 16px; }'
            'QPushButton:hover { background:rgba(255,255,255,0.12); }'
            'QPushButton:checked { background:#88DDDD; color:white;'
            ' border-color:#88DDDD; }'
        )
        theme_row.addWidget(theme_label)
        for key, label in (
            ('dark', '深色模式'),
            ('light', '浅色模式'),
            ('system', '跟随系统'),
        ):
            button = QPushButton(label)
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet(theme_button_style)
            button.clicked.connect(
                lambda checked, value=key: self._on_theme_selected(value)
            )
            self.theme_group.addButton(button)
            self.theme_buttons[key] = button
            theme_row.addWidget(button)
        theme_row.addStretch(1)
        theme_layout.addLayout(theme_row)
        layout.addWidget(theme_group)
        yield

        nav_group = self._create_group('默认导航页')
        nav_layout = nav_group.layout()
        nav_row = QHBoxLayout()
        nav_row.setSpacing(20)
        self.default_nav_group = QButtonGroup(self)
        self.default_nav_group.setExclusive(True)
        self.default_nav_buttons = {}
        for value, label in (('home', '主页'), ('launch', '启动')):
            radio = QRadioButton(label)
            radio.setStyleSheet(RADIO_BUTTON_STYLE)
            radio.toggled.connect(
                lambda checked, key=value: self._on_default_nav_changed(key, checked)
            )
            self.default_nav_group.addButton(radio)
            self.default_nav_buttons[value] = radio
            nav_row.addWidget(radio)
        nav_row.addStretch(1)
        nav_layout.addLayout(nav_row)
        layout.addWidget(nav_group)
        yield

        home_group = self._create_group('主页')
        home_layout = home_group.layout()
        self.home_settings_widget = HomeSettingsWidget(
            launcher_base_dir(), self.config
        )
        self.home_settings_widget.changed.connect(
            self._on_homepage_settings_changed
        )
        self.home_settings_widget.refresh_requested.connect(
            self.homepage_refresh_requested.emit
        )
        home_layout.addWidget(self.home_settings_widget)
        layout.addWidget(home_group)
        yield

        java_group = self._create_group('Java 列表')
        java_group_layout = java_group.layout()
        java_row = QHBoxLayout()
        self.java_combo = RoundedComboBox()
        self.java_combo.setMinimumHeight(36)
        self.java_combo.setPlaceholderText('请点击「检测Java」扫描系统')
        self.java_combo.setStyleSheet('\n            QComboBox {\n                background: rgba(255,255,255,0.05);\n                border: 1px solid rgba(255,255,255,0.1);\n                border-radius: 6px;\n                color: #f0f0f0;\n                padding: 4px 8px;\n            }\n            QComboBox::drop-down { border: none; }\n            \n        ')
        self.java_combo.currentIndexChanged.connect(self._on_java_selected)
        java_row.addWidget(self.java_combo, 1)
        detect_btn = QPushButton('检测Java')
        detect_btn.clicked.connect(self._on_detect_java)
        detect_btn.setStyleSheet('QPushButton { background: #3a3a3a; color: white; border: none; border-radius: 6px; padding: 6px 12px; } QPushButton:hover { background: #4a4a4a; }')
        import_btn = QPushButton('导入')
        import_btn.clicked.connect(self._on_import_java)
        import_btn.setStyleSheet('QPushButton { background: #3a3a3a; color: white; border: none; border-radius: 6px; padding: 6px 16px; } QPushButton:hover { background: #4a4a4a; }')
        java_row.addWidget(detect_btn)
        java_row.addWidget(import_btn)
        java_group_layout.addLayout(java_row)
        self.java_status = QLabel('')
        self.java_status.setStyleSheet('color: rgba(255,255,255,0.5); font-size: 12px;')
        self.java_status.setWordWrap(True)
        java_group_layout.addWidget(self.java_status)
        layout.addWidget(java_group)
        yield
        mem_group = self._create_group('内存分配')
        mem_group_layout = mem_group.layout()
        self.mem_mode_group = QButtonGroup()
        self.custom_radio = QRadioButton('自定义')
        self.auto_radio = QRadioButton('自动配置')
        self.custom_radio.setStyleSheet(RADIO_BUTTON_STYLE)
        self.auto_radio.setStyleSheet(RADIO_BUTTON_STYLE)
        self.mem_mode_group.addButton(self.custom_radio)
        self.mem_mode_group.addButton(self.auto_radio)
        self.custom_radio.toggled.connect(self._on_mem_mode_toggled)
        self.auto_radio.toggled.connect(self._on_mem_mode_toggled)
        mode_row = QHBoxLayout()
        mode_row.addWidget(self.custom_radio)
        mode_row.addWidget(self.auto_radio)
        mode_row.addStretch(1)
        mem_group_layout.addLayout(mode_row)
        self.memory_optimize_check = ThemedCheckBox('启动游戏前进行内存优化')
        self.memory_optimize_check.toggled.connect(self._on_memory_optimize_toggled)
        mem_group_layout.addWidget(self.memory_optimize_check)
        slider_row = QHBoxLayout()
        self.mem_slider = PrimarySlider(Qt.Horizontal)
        self.mem_slider.setRange(512, safe_memory_limit_mb())
        self.mem_slider.setTickInterval(512)
        self.mem_slider.setTickPosition(QSlider.TicksBelow)
        self.mem_slider.setStyleSheet(SLIDER_STYLE)
        self.mem_slider.valueChanged.connect(self._on_mem_slider_changed)
        self.mem_value_label = QLabel('2G')
        self.mem_value_label.setFixedWidth(60)
        self.mem_value_label.setStyleSheet('color: #f0f0f0; font-weight:900;')
        slider_row.addWidget(self.mem_slider, 1)
        slider_row.addWidget(self.mem_value_label)
        mem_group_layout.addLayout(slider_row)
        self.auto_info_label = QLabel('')
        self.auto_info_label.setStyleSheet('color: #4ade80; font-size: 12px;')
        mem_group_layout.addWidget(self.auto_info_label)
        mem_labels_row = QHBoxLayout()
        self.memory_usage_label = QLabel('已使用内存 -- / --')
        self.memory_usage_label.setStyleSheet('color:rgba(255,255,255,0.55); font-size:12px;')
        mem_labels_row.addWidget(self.memory_usage_label)
        mem_labels_row.addStretch(1)
        self.memory_alloc_label = QLabel('游戏分配 --')
        self.memory_alloc_label.setStyleSheet('color:rgba(255,255,255,0.55); font-size:12px;')
        mem_labels_row.addWidget(self.memory_alloc_label)
        mem_group_layout.addLayout(mem_labels_row)
        self.memory_usage_bar = MemoryUsageBar()
        mem_group_layout.addWidget(self.memory_usage_bar)
        layout.addWidget(mem_group)
        yield
        thread_group = self._create_group('最大线程数')
        thread_layout = thread_group.layout()
        thread_tip = QLabel('最大线程数：默认 64，和 PCL 一致。这是并发上限，不是固定开启 64 个线程；实际并发会按任务数量自动调整。')
        thread_tip.setWordWrap(True)
        thread_tip.setStyleSheet('color: rgba(255,255,255,0.6); font-size: 12px;')
        thread_layout.addWidget(thread_tip)
        thread_row = QHBoxLayout()
        self.thread_slider = PrimarySlider(Qt.Horizontal)
        self.thread_slider.setRange(1, 256)
        self.thread_slider.setValue(64)
        self.thread_slider.setTickInterval(16)
        self.thread_slider.setTickPosition(QSlider.TicksBelow)
        self.thread_slider.setStyleSheet(SLIDER_STYLE)
        self.thread_value_label = QLabel('64')
        self.thread_value_label.setFixedWidth(50)
        self.thread_value_label.setStyleSheet('color: #f0f0f0; font-weight:900;')
        self.thread_slider.valueChanged.connect(self._on_threads_changed)
        thread_row.addWidget(self.thread_slider, 1)
        thread_row.addWidget(self.thread_value_label)
        thread_layout.addLayout(thread_row)
        speed_row = QHBoxLayout()
        speed_label = QLabel('速度限制')
        speed_label.setFixedWidth(70)
        speed_label.setStyleSheet('color: rgba(255,255,255,0.7);')
        self.speed_limit_slider = PrimarySlider(Qt.Horizontal)
        self.speed_limit_slider.setRange(0, 1000)
        self.speed_limit_slider.setValue(1000)
        self.speed_limit_slider.setTickInterval(100)
        self.speed_limit_slider.setTickPosition(QSlider.TicksBelow)
        self.speed_limit_slider.setStyleSheet(SLIDER_STYLE)
        self.speed_limit_label = QLabel('不限速')
        self.speed_limit_label.setMinimumWidth(90)
        self.speed_limit_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.speed_limit_label.setStyleSheet('color:#f0f0f0; font-weight:900;')
        self.speed_limit_slider.valueChanged.connect(self._on_speed_limit_changed)
        speed_row.addWidget(speed_label)
        speed_row.addWidget(self.speed_limit_slider, 1)
        speed_row.addWidget(self.speed_limit_label)
        thread_layout.addLayout(speed_row)
        speed_tip = QLabel('最低 0.1 MB/s，向右拖动提高上限；最右侧为无限制（默认）。')
        speed_tip.setWordWrap(True)
        speed_tip.setStyleSheet('color: rgba(255,255,255,0.5); font-size: 12px;')
        thread_layout.addWidget(speed_tip)
        self._threads_warned = False
        layout.addWidget(thread_group)
        yield
        launch_group = self._create_group('启动选项')
        launch_layout = launch_group.layout()
        def add_launch_row(label, widget):
            row = QHBoxLayout()
            text = QLabel(label)
            text.setFixedWidth(120)
            text.setStyleSheet('color: rgba(255,255,255,0.72);')
            row.addWidget(text)
            row.addWidget(widget, 1)
            launch_layout.addLayout(row)
            return row

        self.default_iso_combo = RoundedComboBox()
        for text, value in (('关闭', 'off'), ('隔离可安装 Mod 的版本', 'modded'), ('隔离非正式版', 'non_release'), ('隔离可安装 Mod 的版本与非正式版', 'modded_non_release'), ('隔离所有版本', 'all')):
            self.default_iso_combo.addItem(text, value)
        self.default_iso_combo.setStyleSheet(self.java_combo.styleSheet())
        self.default_iso_combo.currentIndexChanged.connect(self._on_default_iso_changed)
        add_launch_row('默认版本隔离', self.default_iso_combo)
        self.game_title_edit = QLineEdit()
        self.game_title_edit.setPlaceholderText('默认')
        self.game_title_edit.setStyleSheet('QLineEdit { background:rgba(255,255,255,0.05); border:1px solid rgba(255,255,255,0.1); border-radius:6px; color:#f0f0f0; padding:5px 8px; }')
        self.game_title_edit.editingFinished.connect(self._save_launch_options)
        add_launch_row('游戏窗口标题', self.game_title_edit)
        self.custom_info_edit = QLineEdit()
        self.custom_info_edit.setPlaceholderText('可选，写入启动器显示的自定义信息')
        self.custom_info_edit.setStyleSheet('QLineEdit { background:rgba(255,255,255,0.05); border:1px solid rgba(255,255,255,0.1); border-radius:6px; color:#f0f0f0; padding:5px 8px; }')
        self.custom_info_edit.editingFinished.connect(self._save_launch_options)
        add_launch_row('自定义信息', self.custom_info_edit)
        self.launcher_visibility_combo = RoundedComboBox()
        for text, value in (('游戏启动后仍保持不变', 'keep'), ('游戏启动后立即关闭', 'close'), ('游戏启动后隐藏，游戏退出后自动关闭', 'hide_close'), ('游戏启动后隐藏，游戏退出后重新打开', 'hide_restore'), ('游戏启动后最小化', 'minimize')):
            self.launcher_visibility_combo.addItem(text, value)
        self.launcher_visibility_combo.setStyleSheet(self.java_combo.styleSheet())
        self.launcher_visibility_combo.currentIndexChanged.connect(self._save_launch_options)
        add_launch_row('启动器可见性', self.launcher_visibility_combo)
        self.process_priority_combo = RoundedComboBox()
        for text, value in (('高（优先保证游戏运行，游戏性能更佳，但可能造成其他程序卡顿）', 'high'), ('中（平衡）', 'normal'), ('低（优先保证其他程序运行，但可能让游戏卡顿，适合挂机时使用）', 'low')):
            self.process_priority_combo.addItem(text, value)
        self.process_priority_combo.setStyleSheet(self.java_combo.styleSheet())
        self.process_priority_combo.currentIndexChanged.connect(self._save_launch_options)
        add_launch_row('进程优先级', self.process_priority_combo)
        self.game_window_size_combo = RoundedComboBox()
        for text, value in (('全屏', 'fullscreen'), ('默认', 'default'), ('与启动器尺寸一致', 'launcher'), ('自定义尺寸', 'custom'), ('最大化', 'maximized')):
            self.game_window_size_combo.addItem(text, value)
        self.game_window_size_combo.setStyleSheet(self.java_combo.styleSheet())
        self.game_window_size_combo.currentIndexChanged.connect(self._on_game_window_size_changed)
        add_launch_row('窗口大小', self.game_window_size_combo)
        self.custom_size_widget = QWidget()
        custom_row = QHBoxLayout(self.custom_size_widget)
        custom_row.setContentsMargins(0, 0, 0, 0)
        self.game_width_spin = QSpinBox()
        self.game_width_spin.setRange(320, 7680)
        self.game_width_spin.setValue(854)
        self.game_height_spin = QSpinBox()
        self.game_height_spin.setRange(240, 4320)
        self.game_height_spin.setValue(480)
        for spin in self.game_width_spin, self.game_height_spin:
            spin.setStyleSheet('QSpinBox { background:rgba(255,255,255,0.05); border:1px solid rgba(255,255,255,0.1); border-radius:6px; color:#f0f0f0; padding:4px 8px; }')
            spin.valueChanged.connect(self._save_launch_options)
        custom_row.addWidget(QLabel('宽'))
        custom_row.addWidget(self.game_width_spin)
        custom_row.addWidget(QLabel('高'))
        custom_row.addWidget(self.game_height_spin)
        custom_row.addStretch(1)
        self.custom_size_widget.hide()
        launch_layout.addWidget(self.custom_size_widget)
        layout.addWidget(launch_group)
        yield
        advanced_group = CollapsibleSection('高级选项', expanded=False)
        self.advanced_panel = AdvancedOptionsPanel(self._get_advanced_value, self._set_advanced_value, show_java=True)
        advanced_group.content_layout.addWidget(self.advanced_panel)
        adv_note = QLabel('版本独立设置中还有更多高级选项可供调整。')
        adv_note.setWordWrap(True)
        adv_note.setStyleSheet('QLabel { background: rgba(136,221,221,0.18); color: #A8E6E6; padding: 7px 10px; border-radius: 4px; font-size: 12px; }')
        advanced_group.content_layout.addWidget(adv_note)
        layout.addWidget(advanced_group)
        yield
        title_group = self._create_group('标题栏')
        title_layout = title_group.layout()
        self.title_mode_group = QButtonGroup(self)
        self.title_mode_values = ['none', 'default', 'text', 'image']
        self.title_mode_radios = []
        title_mode_row = QHBoxLayout()
        for index, (text, _value) in enumerate(
            (('无', 'none'), ('默认', 'default'), ('文本', 'text'), ('图片', 'image'))
        ):
            radio = QRadioButton(text)
            radio.setStyleSheet(RADIO_BUTTON_STYLE)
            self.title_mode_group.addButton(radio, index)
            radio.toggled.connect(self._on_title_mode_changed)
            title_mode_row.addWidget(radio)
            self.title_mode_radios.append(radio)
        title_mode_row.addStretch(1)
        title_layout.addLayout(title_mode_row)

        self.title_text_widget = QWidget()
        title_text_layout = QVBoxLayout(self.title_text_widget)
        title_text_layout.setContentsMargins(0, 0, 0, 0)
        title_text_layout.setSpacing(8)
        title_row = QHBoxLayout()
        title_text_label = QLabel('标题栏文本')
        title_text_label.setFixedWidth(120)
        title_text_label.setStyleSheet('color: palette(text);')
        title_row.addWidget(title_text_label)
        self.window_title_edit = QLineEdit()
        self.window_title_edit.setPlaceholderText('Spark Craft Launcher')
        self.window_title_edit.setStyleSheet(
            'QLineEdit {'
            ' border:1px solid palette(mid); border-radius:6px;'
            ' color:palette(text); background:palette(base); padding:5px 8px; }'
        )
        title_row.addWidget(self.window_title_edit, 1)
        self.window_title_edit.textChanged.connect(self._schedule_title_update)
        delete_title_btn = QPushButton('删除')
        delete_title_btn.setStyleSheet('QPushButton { background:transparent; color:#ff7777; border:1px solid #ff7777; border-radius:6px; padding:6px 12px; } QPushButton:hover { background: rgba(255,100,100,0.12); }')
        delete_title_btn.clicked.connect(self._reset_window_title)
        title_row.addWidget(delete_title_btn)
        title_text_layout.addLayout(title_row)
        color_row = QHBoxLayout()
        color_label = QLabel('标题颜色')
        color_label.setFixedWidth(120)
        color_label.setStyleSheet('color: palette(text);')
        self.window_title_color_edit = QLineEdit()
        self.window_title_color_edit.setPlaceholderText('#88DDDD')
        self.window_title_color_edit.setFixedWidth(120)
        self.window_title_color_edit.setStyleSheet(self.window_title_edit.styleSheet())
        self.window_title_color_edit.editingFinished.connect(self._apply_window_title)
        self.title_color_preview = QLabel('')
        self.title_color_preview.setFixedSize(60, 26)
        self.title_color_preview.setStyleSheet('background:#88DDDD; border-radius:6px; border:1px solid palette(mid);')
        color_row.addWidget(color_label)
        color_row.addWidget(self.window_title_color_edit)
        color_row.addWidget(self.title_color_preview)
        color_row.addStretch(1)
        title_text_layout.addLayout(color_row)
        title_layout.addWidget(self.title_text_widget)

        self.title_image_widget = QWidget()
        image_row = QHBoxLayout(self.title_image_widget)
        image_row.setContentsMargins(0, 0, 0, 0)
        image_label = QLabel('标题栏图片')
        image_label.setFixedWidth(120)
        image_label.setStyleSheet('color: palette(text);')
        self.title_image_edit = QLineEdit()
        self.title_image_edit.setPlaceholderText('选择标题栏图片')
        self.title_image_edit.setStyleSheet(self.window_title_edit.styleSheet())
        self.title_image_edit.textChanged.connect(self._on_title_image_changed)
        choose_title_image_btn = QPushButton('选择图片')
        choose_title_image_btn.setStyleSheet(self._secondary_button_style())
        choose_title_image_btn.clicked.connect(self._choose_title_image)
        image_row.addWidget(image_label)
        image_row.addWidget(self.title_image_edit, 1)
        image_row.addWidget(choose_title_image_btn)
        title_layout.addWidget(self.title_image_widget)
        layout.addWidget(title_group)
        yield
        bg_group = self._create_group('背景图片')
        bg_layout = bg_group.layout()
        self.bg_count_label = QLabel('背景图片/视频（0 个）')
        self.bg_count_label.setStyleSheet('color: rgba(255,255,255,0.8); font-size: 13px;')
        bg_layout.addWidget(self.bg_count_label)
        fit_row = QHBoxLayout()
        fit_row.addWidget(QLabel('自适应方式'))
        self.bg_fit_combo = RoundedComboBox()
        for key, label in FIT_OPTIONS:
            self.bg_fit_combo.addItem(label, key)
        self.bg_fit_combo.setStyleSheet(self.java_combo.styleSheet())
        self.bg_fit_combo.currentIndexChanged.connect(self._on_background_setting_changed)
        fit_row.addWidget(self.bg_fit_combo, 1)
        bg_layout.addLayout(fit_row)
        loop_row = QHBoxLayout()
        loop_row.addWidget(QLabel('循环模式'))
        self.bg_loop_combo = RoundedComboBox()
        for key, label in LOOP_MODES:
            self.bg_loop_combo.addItem(label, key)
        self.bg_loop_combo.setToolTip('顺序/随机在当前媒体类型内切换；全部顺序/全部随机包含图片和视频')
        self.bg_loop_combo.setStyleSheet(self.java_combo.styleSheet())
        self.bg_loop_combo.currentIndexChanged.connect(self._on_background_loop_mode_changed)
        loop_row.addWidget(self.bg_loop_combo, 1)
        bg_layout.addLayout(loop_row)
        opacity_row = QHBoxLayout()
        opacity_row.addWidget(QLabel('不透明度'))
        self.bg_opacity_slider = PrimarySlider(Qt.Horizontal)
        self.bg_opacity_slider.setRange(0, 100)
        self.bg_opacity_slider.setValue(80)
        self.bg_opacity_slider.setStyleSheet(self._slider_style())
        self.bg_opacity_slider.valueChanged.connect(self._on_background_setting_changed)
        self.bg_opacity_label = QLabel('80%')
        self.bg_opacity_label.setFixedWidth(45)
        opacity_row.addWidget(self.bg_opacity_slider, 1)
        opacity_row.addWidget(self.bg_opacity_label)
        bg_layout.addLayout(opacity_row)
        blur_row = QHBoxLayout()
        blur_row.addWidget(QLabel('背景模糊'))
        self.bg_blur_slider = PrimarySlider(Qt.Horizontal)
        self.bg_blur_slider.setRange(0, 30)
        self.bg_blur_slider.setValue(0)
        self.bg_blur_slider.setStyleSheet(self._slider_style())
        self.bg_blur_slider.valueChanged.connect(self._on_background_setting_changed)
        self.bg_blur_label = QLabel('0')
        self.bg_blur_label.setFixedWidth(45)
        blur_row.addWidget(self.bg_blur_slider, 1)
        blur_row.addWidget(self.bg_blur_label)
        bg_layout.addLayout(blur_row)
        depth_row = QHBoxLayout()
        depth_row.addWidget(QLabel('GUI 背景深度'))
        self.bg_depth_slider = PrimarySlider(Qt.Horizontal)
        self.bg_depth_slider.setRange(0, 100)
        self.bg_depth_slider.setValue(0)
        self.bg_depth_slider.setToolTip('只加深界面控件，不改变背景图片；背景明暗由不透明度控制')
        self.bg_depth_slider.setStyleSheet(self._slider_style())
        self.bg_depth_slider.valueChanged.connect(self._on_background_setting_changed)
        self.bg_depth_label = QLabel('0')
        self.bg_depth_label.setFixedWidth(45)
        depth_row.addWidget(self.bg_depth_slider, 1)
        depth_row.addWidget(self.bg_depth_label)
        bg_layout.addLayout(depth_row)
        volume_row = QHBoxLayout()
        volume_label = QLabel('背景音量')
        self.bg_volume_slider = PrimarySlider(Qt.Horizontal)
        self.bg_volume_slider.setRange(0, 100)
        self.bg_volume_slider.setValue(70)
        self.bg_volume_slider.setStyleSheet(self._slider_style())
        self.bg_volume_slider.valueChanged.connect(self._on_video_volume_changed)
        self.bg_volume_label = QLabel('70%')
        self.bg_volume_label.setFixedWidth(45)
        volume_row.addWidget(volume_label)
        volume_row.addWidget(self.bg_volume_slider, 1)
        volume_row.addWidget(self.bg_volume_label)
        bg_layout.addLayout(volume_row)
        self.bg_overlay_check = ThemedCheckBox('叠加彩色背景')
        self.bg_overlay_check.toggled.connect(self._on_background_setting_changed)
        bg_layout.addWidget(self.bg_overlay_check)
        self.bg_video_music_check = ThemedCheckBox('播放视频音乐')
        self.bg_video_music_check.setToolTip('勾选后播放视频自带的音乐，并停止自定义背景音乐；播放自定义背景音乐时会自动取消勾选')
        self.bg_video_music_check.toggled.connect(self._on_video_music_toggled)
        bg_layout.addWidget(self.bg_video_music_check)
        self.bg_pause_check = ThemedCheckBox('后台自动暂停')
        self.bg_pause_check.setToolTip('勾选后，启动器最小化或失去焦点时自动暂停背景视频；回到前台后恢复播放')
        self.bg_pause_check.toggled.connect(self._on_video_pause_toggled)
        bg_layout.addWidget(self.bg_pause_check)
        bg_btn_row = QHBoxLayout()
        open_bg_btn = QPushButton('打开文件夹')
        open_bg_btn.clicked.connect(self._open_background_folder)
        open_bg_btn.setStyleSheet(self._secondary_button_style())
        refresh_bg_btn = QPushButton('刷新背景')
        refresh_bg_btn.clicked.connect(self._refresh_background_image)
        refresh_bg_btn.setStyleSheet(self._secondary_button_style())
        clear_bg_btn = QPushButton('清空背景图片')
        clear_bg_btn.clicked.connect(self._clear_background_images)
        clear_bg_btn.setStyleSheet('\n            QPushButton { background: transparent; color:#ff7777;\n                          border:1px solid #ff7777; border-radius:6px; padding:6px 12px; }\n            QPushButton:hover { background: rgba(255,100,100,0.12); }\n        ')
        bg_btn_row.addWidget(open_bg_btn)
        bg_btn_row.addWidget(refresh_bg_btn)
        bg_btn_row.addWidget(clear_bg_btn)
        bg_btn_row.addStretch(1)
        bg_layout.addLayout(bg_btn_row)
        layout.addWidget(bg_group)
        yield
        music_group = self._create_group('背景音乐')
        music_layout = music_group.layout()
        self.music_count_label = QLabel('音乐文件（0 首）')
        self.music_count_label.setStyleSheet('color: rgba(255,255,255,0.78); font-size: 13px;')
        music_layout.addWidget(self.music_count_label)
        music_btn_row = QHBoxLayout()
        open_music_btn = QPushButton('打开文件夹')
        open_music_btn.clicked.connect(self._open_music_folder)
        open_music_btn.setStyleSheet(self._secondary_button_style())
        refresh_music_btn = QPushButton('刷新背景音乐')
        refresh_music_btn.clicked.connect(self._refresh_music_files)
        refresh_music_btn.setStyleSheet(self._secondary_button_style())
        clear_music_btn = QPushButton('清空播放')
        clear_music_btn.clicked.connect(self._clear_music_playback)
        clear_music_btn.setStyleSheet('\n            QPushButton { background: transparent; color:#ff7777;\n                          border:1px solid #ff7777; border-radius:6px; padding:6px 12px; }\n            QPushButton:hover { background: rgba(255,100,100,0.12); }\n        ')
        music_btn_row.addWidget(open_music_btn)
        music_btn_row.addWidget(refresh_music_btn)
        music_btn_row.addWidget(clear_music_btn)
        music_btn_row.addStretch(1)
        music_layout.addLayout(music_btn_row)
        volume_row = QHBoxLayout()
        volume_row.addWidget(QLabel('音乐音量'))
        self.music_volume_slider = PrimarySlider(Qt.Horizontal)
        self.music_volume_slider.setRange(0, 100)
        self.music_volume_slider.setValue(60)
        self.music_volume_slider.setStyleSheet(self._slider_style())
        self.music_volume_slider.valueChanged.connect(self._on_music_volume_changed)
        self.music_volume_label = QLabel('60%')
        self.music_volume_label.setFixedWidth(45)
        volume_row.addWidget(self.music_volume_slider, 1)
        volume_row.addWidget(self.music_volume_label)
        music_layout.addLayout(volume_row)
        music_hint = QLabel('把音乐文件放入 SCL/music 文件夹，支持 MP3、WAV、OGG、M4A、FLAC。')
        music_hint.setWordWrap(True)
        music_hint.setStyleSheet('color: rgba(255,255,255,0.48); font-size: 12px;')
        music_layout.addWidget(music_hint)
        self.music_autoplay_check = ThemedCheckBox('启动自动播放')
        self.music_autoplay_check.setToolTip('勾选后，启动器启动时自动播放 SCL/music 中的背景音乐')
        self.music_autoplay_check.toggled.connect(self._on_music_autoplay_toggled)
        music_layout.addWidget(self.music_autoplay_check)
        self.music_pause_check = ThemedCheckBox('后台自动暂停')
        self.music_pause_check.setToolTip('勾选后，启动器最小化或失去焦点时自动暂停背景音乐；回到前台后恢复播放')
        self.music_pause_check.toggled.connect(self._on_music_pause_toggled)
        music_layout.addWidget(self.music_pause_check)
        layout.addWidget(music_group)
        media_group = self._create_group('视频与音乐解码组件（可选）')
        self.media_pack_panel = MediaPackPanel()
        media_group.layout().addWidget(self.media_pack_panel)
        layout.addWidget(media_group)
        try:
            from core import media_pack
            if not media_pack.needs_media_pack():
                media_group.hide()
        except Exception:
            pass
        yield
        community_group = self._create_group('社区资源')
        community_layout = community_group.layout()
        source_row = QHBoxLayout()
        source_row.addWidget(QLabel('来源'))
        self.community_source_combo = RoundedComboBox()
        self.community_source_combo.addItem('尽量使用官方源', 'official')
        self.community_source_combo.addItem('尽量使用镜像源（可能缺少刚刚更新的版本）', 'mirror')
        self.community_source_combo.addItem('仅在官方源加载缓慢时改用镜像源', 'auto')
        self.community_source_combo.setStyleSheet(self.java_combo.styleSheet())
        self.community_source_combo.currentIndexChanged.connect(self._save_community_settings)
        source_row.addWidget(self.community_source_combo, 1)
        community_layout.addLayout(source_row)
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel('文件名格式'))
        self.mod_filename_combo = RoundedComboBox()
        self.mod_filename_combo.addItem('[机械动力] create-1.21.1-6.0.4', 'bracket_title')
        self.mod_filename_combo.addItem('【机械动力】 create-1.21.1-6.0.4', 'bracket_title_cn')
        self.mod_filename_combo.addItem('[机械动力]create-1.21.1-6.0.4', 'bracket_title_compact')
        self.mod_filename_combo.addItem('机械动力-create-1.21.1-6.0.4', 'title_filename')
        self.mod_filename_combo.addItem('create-1.21.1-6.0.4-机械动力', 'filename_title')
        self.mod_filename_combo.addItem('create-1.21.1-6.0.4', 'filename')
        self.mod_filename_combo.setStyleSheet(self.java_combo.styleSheet())
        self.mod_filename_combo.currentIndexChanged.connect(self._save_community_settings)
        name_row.addWidget(self.mod_filename_combo, 1)
        community_layout.addLayout(name_row)
        manage_row = QHBoxLayout()
        manage_row.addWidget(QLabel('Mod 管理样式'))
        self.mod_manage_combo = RoundedComboBox()
        self.mod_manage_combo.addItem('标题显示译名，详情显示文件名', 'title_translated')
        self.mod_manage_combo.addItem('标题显示文件名，详情显示译名', 'title_filename')
        self.mod_manage_combo.setStyleSheet(self.java_combo.styleSheet())
        self.mod_manage_combo.currentIndexChanged.connect(self._save_community_settings)
        manage_row.addWidget(self.mod_manage_combo, 1)
        community_layout.addLayout(manage_row)
        layout.addWidget(community_group)
        yield
        mirror_group = self._create_group('下载镜像')
        mirror_layout = mirror_group.layout()
        source_options = [('优先使用官方源，在加载缓慢时换用镜像源', 'auto'), ('优先使用 BMCLAPI 镜像源', 'bmclapi'), ('仅使用官方源', 'official')]
        file_row = QHBoxLayout()
        file_label = QLabel('文件下载源')
        file_label.setFixedWidth(90)
        file_label.setStyleSheet('color: rgba(255,255,255,0.7);')
        self.file_source_combo = RoundedComboBox()
        for text, value in source_options:
            self.file_source_combo.addItem(text, value)
        self.file_source_combo.setMinimumWidth(300)
        self.file_source_combo.setStyleSheet(self.java_combo.styleSheet())
        self.file_source_combo.currentIndexChanged.connect(self._auto_save)
        file_row.addWidget(file_label)
        file_row.addWidget(self.file_source_combo, 1)
        mirror_layout.addLayout(file_row)
        version_row = QHBoxLayout()
        version_label = QLabel('版本列表源')
        version_label.setFixedWidth(90)
        version_label.setStyleSheet('color: rgba(255,255,255,0.7);')
        self.version_source_combo = RoundedComboBox()
        for text, value in source_options:
            self.version_source_combo.addItem(text, value)
        self.version_source_combo.setMinimumWidth(300)
        self.version_source_combo.setStyleSheet(self.java_combo.styleSheet())
        self.version_source_combo.currentIndexChanged.connect(self._auto_save)
        version_row.addWidget(version_label)
        version_row.addWidget(self.version_source_combo, 1)
        mirror_layout.addLayout(version_row)
        layout.addWidget(mirror_group)
        yield
        lang_group = self._create_group('语言设置')
        lang_layout = QHBoxLayout()
        self.chinese_checkbox = ThemedCheckBox('启动时自动设置游戏语言为简体中文')
        self.chinese_checkbox.stateChanged.connect(self._save_chinese_opt)
        lang_layout.addWidget(self.chinese_checkbox)
        lang_layout.addStretch(1)
        lang_group.layout().addLayout(lang_layout)
        layout.addWidget(lang_group)
        yield
        log_group = self._create_group('日志')
        log_layout = QVBoxLayout()
        log_desc = QLabel(f'所有启动器、安装器和游戏输出日志统一保存在：\n{LOG_DIR}')
        log_desc.setWordWrap(True)
        log_desc.setTextInteractionFlags(Qt.TextSelectableByMouse)
        log_desc.setStyleSheet('color: rgba(255,255,255,0.6); font-size: 12px;')
        log_layout.addWidget(log_desc)
        log_btn_row = QHBoxLayout()
        open_log_btn = QPushButton('打开日志文件夹')
        open_log_btn.clicked.connect((lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(LOG_DIR)))))
        open_log_btn.setStyleSheet(self._secondary_button_style())
        clear_log_btn = QPushButton('清空日志')
        clear_log_btn.clicked.connect(self._on_clear_logs)
        clear_log_btn.setStyleSheet('\n            QPushButton { background:#6c2a2a; color:white; border:none;\n                          border-radius:6px; padding:6px 16px; }\n            QPushButton:hover { background:#8a3a3a; }\n        ')
        log_btn_row.addWidget(open_log_btn)
        log_btn_row.addWidget(clear_log_btn)
        log_btn_row.addStretch(1)
        log_layout.addLayout(log_btn_row)
        log_group.layout().addLayout(log_layout)
        layout.addWidget(log_group)
        yield
        reset_group = self._create_group('恢复默认设置')
        reset_layout = QVBoxLayout()
        reset_hint = QLabel('将启动器设置恢复为默认值；账号、登录凭据、游戏目录和本地背景文件会保留。')
        reset_hint.setWordWrap(True)
        reset_hint.setStyleSheet('color: rgba(255,255,255,0.6); font-size: 12px;')
        reset_layout.addWidget(reset_hint)
        reset_row = QHBoxLayout()
        reset_btn = QPushButton('恢复默认设置')
        reset_btn.clicked.connect(self._on_reset_settings)
        reset_btn.setStyleSheet('\n            QPushButton { background:transparent; color:#ff8888;\n                          border:1px solid #ff7777; border-radius:6px; padding:7px 16px; }\n            QPushButton:hover { background:rgba(255,100,100,0.12); }\n        ')
        reset_row.addWidget(reset_btn)
        reset_row.addStretch(1)
        reset_layout.addLayout(reset_row)
        reset_group.layout().addLayout(reset_layout)
        layout.addWidget(reset_group)
        yield

        self.offline_skin = OfflineSkinSettings(self)
        self.offline_skin_section = CollapsibleSection('离线皮肤', expanded=False)
        self.offline_skin_section.content_layout.addWidget(self.offline_skin)

        self.version_settings_btn = QPushButton('→  版本独立设置')
        self.version_settings_btn.setMinimumHeight(40)
        self.version_settings_btn.setCursor(Qt.PointingHandCursor)
        self.version_settings_btn.setStyleSheet(
            'QPushButton { background:#90D9D9; color:#122828; border:none;'
            ' border-radius:8px; padding:8px 32px; font-size:13px; font-weight:900; }'
            'QPushButton:hover { background:#78CACA; }'
            'QPushButton:pressed { background:#5FAFAF; }'
        )
        self.version_settings_btn.clicked.connect(self._open_selected_version_settings)


        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None and widget is not title:
                widget.setParent(None)
            yield
        title.setStyleSheet('color:#f0f0f0;')
        for group in (launch_group, mem_group, self.offline_skin_section, advanced_group):
            startup_layout.addWidget(group)
            yield
        startup_layout.addStretch(1)
        startup_layout.addWidget(self.version_settings_btn, 0, Qt.AlignHCenter)
        for group in (theme_group, nav_group, home_group, bg_group, music_group, media_group, title_group):
            personal_layout.addWidget(group)
            yield
        personal_layout.addStretch(1)
        for group in (java_group, thread_group, community_group, mirror_group, lang_group, log_group, reset_group):
            other_layout.addWidget(group)
            yield
        other_layout.addStretch(1)
        content.deleteLater()
        self.settings_tabs.currentChanged.connect(self._animate_settings_tab_switch)
        self._update_version_settings_button()

    def _selected_installed_version(self):
        version_id = str(self.config.get('selected_version', '') or '').strip()
        if not version_id:
            return ''
        try:
            version_dir = (
                Path(self.config.get_mc_dir()) / 'versions' / version_id
            )
            return version_id if version_dir.is_dir() else ''
        except Exception:
            return ''

    def _update_version_settings_button(self):
        if not hasattr(self, 'version_settings_btn'):
            return
        version_id = self._selected_installed_version()
        self.version_settings_btn.setVisible(bool(version_id))
        if version_id:
            self.version_settings_btn.setToolTip(
                f'打开 {version_id} 的版本独立设置'
            )

    def _open_selected_version_settings(self):
        version_id = self._selected_installed_version()
        if not version_id:
            self._update_version_settings_button()
            return
        window = self.window()
        opener = getattr(window, 'open_game_settings', None)
        if callable(opener):
            opener(version_id)

    def open_offline_skin(self):
        try:
            self.settings_tabs.setCurrentIndex(0)
            self.offline_skin_section.set_expanded(True)
            self.offline_skin.load_settings()
            QTimer.singleShot(
                80,
                lambda: self.startup_scroll.ensureWidgetVisible(
                    self.offline_skin_section, 20, 20
                ),
            )
        except Exception:
            pass

    def _animate_settings_tab_switch(self, index):
        widget = self.settings_tabs.widget(index)
        if widget is None:
            return
        self._stop_settings_tab_animation()
        QTimer.singleShot(0, lambda w=widget: self._fade_settings_tab(w))
        if index == 1:
            # 等切换淡入动画开始后再加载背景/音乐数据，避免首帧掉帧。
            QTimer.singleShot(120, self._load_personal_tab_data)

    def _stop_settings_tab_animation(self):
        animation = self._settings_tab_animation
        effect = self._settings_tab_effect
        widget = self._settings_tab_effect_widget
        self._settings_tab_animation = None
        self._settings_tab_effect = None
        self._settings_tab_effect_widget = None
        if animation is not None:
            try:
                animation.stop()
            except RuntimeError:
                pass
        if widget is not None and effect is not None:
            try:
                widget.setGraphicsEffect(None)
            except RuntimeError:
                pass

    def _fade_settings_tab(self, widget):
        if self._settings_tab_animation is not None:
            return
        try:
            if widget is not self.settings_tabs.currentWidget() or not widget.isVisible():
                return
        except RuntimeError:
            return
        effect = QGraphicsOpacityEffect(widget)
        effect.setOpacity(0.0)
        widget.setGraphicsEffect(effect)
        animation = QPropertyAnimation(effect, b'opacity', self)
        animation.setDuration(180)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QEasingCurve.OutCubic)

        def finish():
            if self._settings_tab_effect is not effect:
                return
            self._settings_tab_animation = None
            self._settings_tab_effect = None
            self._settings_tab_effect_widget = None
            try:
                widget.setGraphicsEffect(None)
            except RuntimeError:
                pass

        animation.finished.connect(finish)
        self._settings_tab_animation = animation
        self._settings_tab_effect = effect
        self._settings_tab_effect_widget = widget
        animation.start()

    def showEvent(self, event):
        super().showEvent(event)
        if (
            getattr(self, '_build_timer_elapsed', False)
            and not getattr(self, '_build_started', False)
        ):
            # 上次因切走而推迟的首次构建，重新显示后立即补上。
            QTimer.singleShot(30, self._build_ui_deferred)
        elif getattr(self, '_build_gen', None) is not None and not getattr(self, '_build_done', False):
            # 构建途中切走再切回：继续未完成的分片构建。
            self._schedule_build_step(0)
        self._update_version_settings_button()
        # Java 扫描会遍历安装目录并运行 java -version。等设置页切换
        # 动画和首帧稳定后再在后台检测，避免和侧栏/视频抢资源。
        QTimer.singleShot(1200, self._start_java_scan_if_needed)
        self._mem_live_timer.start()
        # 首次内存建议放到后台计算，且等页面切换动画稳定后再启动，
        # 避免 Mod 扫描和侧栏/背景视频抢主线程。
        QTimer.singleShot(900, self._update_live_memory)

    def _start_java_scan_if_needed(self):
        if not self.isVisible():
            return
        try:
            if (self.launch_mgr.peek_cached_java_list() is None
                    and not self.java_scan.is_running()):
                self.java_scan.start()
        except Exception:
            pass

    def hideEvent(self, event):
        self._mem_live_timer.stop()
        super().hideEvent(event)

    def shutdown(self):
        self._mem_live_timer.stop()
        self._stop_settings_tab_animation()
        try:
            self.offline_skin.shutdown()
        except Exception:
            pass

    def closeEvent(self, event):
        self.shutdown()
        super().closeEvent(event)

    def _create_group(self, title):
        group = RoundedGroupBox(radius=12)
        group_layout = QVBoxLayout(group)
        group_layout.setContentsMargins(24, 16, 24, 18)
        group_layout.setSpacing(12)
        title_label = QLabel(title)
        title_label.setStyleSheet('color: palette(text); font-size: 15px; font-weight:900;')
        group_layout.addWidget(title_label)
        return group

    def _parse_mem(self, mem_str):
        try:
            text = str(mem_str or '').strip().upper()
        except Exception:
            return 2048
        match = re.fullmatch(r'([0-9]+(?:\.[0-9]+)?)\s*([GMK]?)', text)
        if not match:
            return 2048
        try:
            amount = float(match.group(1))
        except (TypeError, ValueError):
            return 2048
        if amount <= 0:
            return 2048
        unit = match.group(2)
        if unit == 'G':
            mb = amount * 1024
        elif unit == 'K':
            mb = amount / 1024
        elif unit == 'M' or not unit:
            mb = amount
        else:
            mb = amount
        if mb < 512:
            return 512
        return min(20 * 1024, int(round(mb)))

    def _format_mem(self, mb):
        if mb >= 1024:
            return f'{mb / 1024:.1f}G'
        return f'{mb}M'

    def _update_mem_label(self):
        val = self.mem_slider.value()
        self.mem_value_label.setText(self._format_mem(val))
        self._update_memory_usage()

    def _on_memory_optimize_toggled(self, checked):
        self.config.set('memory_optimize_before_launch', bool(checked))
        save_config_or_notify(self.config, self)

    def _update_memory_usage(self):
        if not hasattr(self, 'memory_usage_label'):
            return
        try:
            # 走 core.memory 的 Windows 原生查询，避免首次打开设置时同步
            # 导入 psutil（约 15ms 主线程阻塞，会卡住侧栏/背景视频）。
            from core.memory import memory_info_gb
            total_gb, available_gb = memory_info_gb()
            total_mb = max(0.0, float(total_gb) * 1024.0)
            used_mb = max(0.0, total_mb - float(available_gb) * 1024.0)
            self.memory_usage_label.setText(
                f'已使用内存 {self._format_mem(used_mb)} / {self._format_mem(total_mb)}'
            )
        except Exception:
            used_mb = 0.0
            total_mb = 0.0
            self.memory_usage_label.setText('已使用内存 -- / --')
        total_mb = max(1.0, total_mb)
        used_mb = max(0.0, min(total_mb, used_mb))
        alloc_mb = max(0.0, float(self.mem_slider.value()))
        self.memory_usage_bar.set_values(used_mb / total_mb, alloc_mb / total_mb)
        self.memory_alloc_label.setText(
            f'游戏分配 {self._format_mem(alloc_mb)}'
        )

    @staticmethod
    def _calculate_memory(mc_dir, version_id):
        """按 PCL 的动态内存算法计算；纯数据计算，可安全放到后台线程。"""

        try:
            from core.memory import count_mods, recommended_ram_mb
            version_id = str(version_id or '')
            # 只从版本名做轻量判断；不要在这里导入 version_meta/core.version，
            # 那会连带加载 requests。
            lowered = version_id.lower()
            loader = next(
                (
                    name for name in (
                        'neoforge', 'forge', 'fabric', 'quilt',
                        'optifine', 'liteloader',
                    )
                    if name in lowered
                ),
                '',
            )
            mod_count = count_mods(mc_dir, version_id)
            recommended = recommended_ram_mb(
                mc_dir, version_id, loader, mod_count
            )
            return int(recommended), int(mod_count)
        except Exception:
            return 2048, 0

    def _auto_calculate_mem(self):
        return self._calculate_memory(
            self.config.get_mc_dir(),
            str(self.config.get('selected_version') or ''),
        )

    def _request_memory_calculation(self, force=False):
        """在后台计算自动内存，避免扫描 Mod 时卡住侧栏/背景视频动画。"""

        if not hasattr(self, 'mem_slider'):
            return
        now = time.monotonic()
        if self._mem_calc_running and not force:
            return
        if (
            not force
            and self._mem_calc_value is not None
            and now - self._mem_calc_last_request < 60.0
        ):
            return
        self._mem_calc_running = True
        self._mem_calc_last_request = now
        self._mem_calc_token += 1
        token = self._mem_calc_token
        if self._mem_calc_value is None:
            try:
                self.auto_info_label.setText(
                    'PCL 动态分配：正在计算建议内存…'
                )
            except RuntimeError:
                return
        mc_dir = self.config.get_mc_dir()
        version_id = str(self.config.get('selected_version') or '')

        def work():
            recommended, mod_count = self._calculate_memory(mc_dir, version_id)
            try:
                self.memory_calculated.emit(token, recommended, mod_count)
            except RuntimeError:
                pass

        threading.Thread(
            target=work, name='SettingsMemoryCalc', daemon=True
        ).start()

    def _on_memory_calculated(self, token, recommended, mod_count):
        if token != self._mem_calc_token:
            return
        self._mem_calc_running = False
        self._mem_calc_value = (recommended, mod_count)
        if not hasattr(self, 'mem_slider'):
            return
        try:
            if not self.auto_radio.isChecked():
                return
            changed = abs(recommended - self.mem_slider.value()) >= 256
            if changed:
                self.mem_slider.blockSignals(True)
                self.mem_slider.setValue(recommended)
                self.mem_slider.blockSignals(False)
                self._update_mem_label()
                self.config.set(
                    'memory_max', self._format_mem(recommended),
                    auto_save=False,
                )
            self.auto_info_label.setText(
                f'PCL 动态分配：检测到 {mod_count} 个 Mod，'
                f'建议 {self._format_mem(recommended)}'
            )
            if (
                changed
                and not getattr(self, '_suppress_settings_emit', False)
            ):
                save_config_or_notify(self.config, self)
                self.settings_changed.emit()
        except RuntimeError:
            pass

    def _update_live_memory(self):
        if not self.isVisible():
            return
        if not hasattr(self, 'mem_slider'):
            return
        try:
            if not self.auto_radio.isChecked():
                return
            if self._mem_calc_value is None:
                self._request_memory_calculation()
            elif not self._mem_calc_running:
                self._request_memory_calculation()
        except RuntimeError:
            pass
        except Exception:
            pass

    def _on_mem_mode_toggled(self):
        if self.custom_radio.isChecked():
            self.mem_slider.setEnabled(True)
            self.auto_info_label.setText('')
            self.config.set('mem_mode', 'custom', auto_save=False)
            self.config.set('memory_max', self._format_mem(self.mem_slider.value()), auto_save=False)
        else:
            self.mem_slider.setEnabled(False)
            self._update_mem_label()
            self.config.set('mem_mode', 'auto', auto_save=False)
            if not getattr(self, '_suppress_settings_emit', False):
                self._request_memory_calculation(force=True)
        if getattr(self, '_suppress_settings_emit', False):
            return
        save_config_or_notify(self.config, self)
        self.settings_changed.emit()

    def _on_mem_slider_changed(self, value):
        self._update_mem_label()
        if self.custom_radio.isChecked():
            self.config.set('memory_max', self._format_mem(value), auto_save=False)
            save_config_or_notify(self.config, self)
            self.settings_changed.emit()

    def _on_threads_changed(self, value):
        self.thread_value_label.setText(str(value))
        self.config.set('download_threads', value, auto_save=False)
        self._download_save_timer.start()
        net = sys.modules.get('core.net')
        if net is not None:
            net.DownloadGate.configure(value)
        if value > 64:
            if not getattr(self, '_threads_warned', False):
                self._threads_warned = True
                from ui.widgets.toast import show_toast
                show_toast('最大线程数过高可能造成网络拥塞；实际并发仍会按任务数量自动控制。', 'warning', self)
                return
            return
        self._threads_warned = False

    def _on_game_window_size_changed(self):
        is_custom = self.game_window_size_combo.currentData() == 'custom'
        self.custom_size_widget.setVisible(is_custom)
        self._save_launch_options()

    def _on_default_iso_changed(self, index=0):
        value = str(self.default_iso_combo.currentData() or 'off')
        self._save_launch_options()
        if value != 'off':
            if str(getattr(self, '_last_iso_value', 'off') or 'off') == 'off':
                dialog = DarkQuestionDialog(self, '提示', '本设置仅会对之后新安装的版本生效。\n如果要修改已安装的版本的隔离方式，请在它的版本独立设置中调整。', actions=[('确定', 'ok', True)])
                dialog.exec()
        self._last_iso_value = value

    def _save_launch_options(self):
        if not hasattr(self, 'default_iso_combo'):
            return
        self.config.set('default_isolation', self.default_iso_combo.currentData(), auto_save=False)
        self.config.set('game_window_title', self.game_title_edit.text().strip(), auto_save=False)
        self.config.set('launch_custom_info', self.custom_info_edit.text().strip(), auto_save=False)
        self.config.set('launcher_visibility', self.launcher_visibility_combo.currentData(), auto_save=False)
        self.config.set('game_process_priority', self.process_priority_combo.currentData(), auto_save=False)
        self.config.set('game_window_size', self.game_window_size_combo.currentData(), auto_save=False)
        self.config.set('game_window_width', self.game_width_spin.value(), auto_save=False)
        self.config.set('game_window_height', self.game_height_spin.value(), auto_save=False)
        save_config_or_notify(self.config, self)

    def _on_speed_limit_changed(self, value):
        mb = 0.0 if value >= 1000 else max(0.1, value / 10.0)
        self.speed_limit_label.setText('无限制' if mb <= 0 else f'{mb:.1f} MB/s')
        self.config.set('download_speed_limit', mb, auto_save=False)
        self._download_save_timer.start()
        from core.net import DownloadSpeedLimiter
        DownloadSpeedLimiter.configure(mb)

    def _refresh_dir_list(self):
        if getattr(self, 'dir_list', None) is None:
            return
        self.dir_list.blockSignals(True)
        self.dir_list.clear()
        dirs = self.config.get('game_dirs', [])
        valid = [d for d in dirs if Path(d).exists()]
        if not valid:
            if getattr(sys, 'frozen', False):
                launcher_mc = Path(sys.executable).resolve().parent / '.minecraft'
            else:
                launcher_mc = Path(__file__).resolve().parent / '.minecraft'
            if launcher_mc.exists():
                valid = [str(launcher_mc)]
            else:
                launcher_mc.mkdir(parents=True, exist_ok=True)
                valid = [str(launcher_mc)]
            self.config.set('game_dirs', valid, auto_save=False)
        selected = self.config.get('selected_game_dir', '')
        for d in valid:
            item = QListWidgetItem(d)
            if d == selected:
                item.setForeground(Qt.green)
                item.setText(f'✓ {d}')
            self.dir_list.addItem(item)
        if selected and Path(selected).exists():
            self.dir_status.setText(f'当前游戏目录：{selected}')
        else:
            if self.dir_list.count() > 0:
                first = self.dir_list.item(0).text()
                if first.startswith('✓ '):
                    first = first[2:]
                self.config.set('selected_game_dir', first, auto_save=False)
                self.config.set('mc_dir', first, auto_save=False)
                save_config_or_notify(self.config, self)
                self.dir_list.blockSignals(False)
                self.settings_changed.emit()
                return
            self.dir_status.setText('未选择有效游戏目录')
        self.dir_list.blockSignals(False)

    def _on_dir_selection_changed(self):
        if getattr(self, 'dir_list', None) is None:
            return
        item = self.dir_list.currentItem()
        if item is None:
            return
        path = item.text()
        if path.startswith('✓ '):
            path = path[2:]
        if not path or not Path(path).exists():
            return
        current = self.config.get('selected_game_dir', '')
        if path == current:
            return
        self.config.set('selected_game_dir', path, auto_save=False)
        self.config.set('mc_dir', path, auto_save=False)
        save_config_or_notify(self.config, self)
        self._refresh_dir_list()
        self.settings_changed.emit()

    def _on_add_directory(self):
        if getattr(self, 'dir_list', None) is None:
            return
        path = QFileDialog.getExistingDirectory(self, '选择 .minecraft 目录')
        if not path:
            return
        p = Path(path)
        if not ((p / 'versions').exists() or (p / 'launcher_profiles.json').exists()):
            reply = QMessageBox.question(self, '确认', '该目录似乎不是有效的 .minecraft 文件夹，是否继续添加？', QMessageBox.Yes | QMessageBox.No)
            if reply != QMessageBox.Yes:
                return
        dirs = self.config.get('game_dirs', [])
        if path in dirs:
            QMessageBox.warning(self, '重复', '该目录已在列表中')
            return
        dirs.append(path)
        self.config.set('game_dirs', dirs, auto_save=False)
        save_config_or_notify(self.config, self)
        self._refresh_dir_list()
        self.settings_changed.emit()

    def _on_remove_directory(self):
        if getattr(self, 'dir_list', None) is None:
            return
        item = self.dir_list.currentItem()
        if not item:
            return
        path = item.text()
        if path.startswith('✓ '):
            path = path[2:]
        current = self.config.get('selected_game_dir', '')
        if path == current:
            QMessageBox.warning(self, '无法移除', '不能移除当前正在使用的游戏目录')
            return
        dirs = self.config.get('game_dirs', [])
        if path in dirs:
            dirs.remove(path)
            self.config.set('game_dirs', dirs, auto_save=False)
            save_config_or_notify(self.config, self)
            self._refresh_dir_list()
            self.settings_changed.emit()

    def _get_java_version(self, java_path):
        '''复用 launch.LaunchManager 的版本解析'''

        return self.launch_mgr._get_java_version(java_path)

    def _refresh_java_combo(self, java_list):
        self.java_combo.blockSignals(True)
        try:
            raw_current = str(self.config.get('java_path', '') or '').strip()
            current_path = launch.normalize_java_executable(raw_current)
            if raw_current and current_path != raw_current and Path(current_path).is_file():
                self.config.set('java_path', current_path, auto_save=False)
                save_config_or_notify(self.config, self)
            self.java_combo.clear()
            entries = launch.unique_java_entries(java_list)
            current_valid = (
                bool(current_path)
                and Path(current_path).is_file()
                and Path(current_path).name.lower() == 'java.exe'
            )
            # 手工导入的 Java 永久保留，不因重新检测或扫描结果为空而消失
            if current_valid:
                current_key = os.path.normcase(os.path.abspath(current_path))
                if not any(
                    os.path.normcase(os.path.abspath(str(path))) == current_key
                    for _ver, path in entries
                ):
                    ver = self._get_java_version(current_path) or '自定义'
                    entries.append((ver, current_path))
            self._cached_java_list = list(entries)
            self.java_combo.addItem('自动选择最佳版本', '')
            if not entries:
                self.java_combo.addItem('未检测到Java', None)
                self.java_combo.setCurrentIndex(0)
                self.java_status.setText('未检测到 Java 环境，请手动安装或点击「导入」选择')
                self.java_status.setStyleSheet('color: #fbbf24; font-size: 12px;')
                return
            found_index = -1
            current_key = (
                os.path.normcase(os.path.abspath(current_path))
                if current_valid else ''
            )
            for i, (ver, path) in enumerate(entries):
                self.java_combo.addItem(launch.format_java_label(ver, path), path)
                if current_key and os.path.normcase(os.path.abspath(path)) == current_key:
                    found_index = i + 1
            if found_index >= 0:
                self.java_combo.setCurrentIndex(found_index)
                version_text = launch.pretty_java_version(entries[found_index - 1][0])
                self.java_status.setText(f'✅ 当前使用: Java {version_text}')
                self.java_status.setStyleSheet('color: #4ade80; font-size: 12px;')
            else:
                self.java_combo.setCurrentIndex(0)
                self.java_status.setText('✅ 将自动选择最佳 Java 版本')
                self.java_status.setStyleSheet('color: #4ade80; font-size: 12px;')
                if current_path:
                    self.config.set('java_path', '', auto_save=False)
                    save_config_or_notify(self.config, self)
        finally:
            self.java_combo.blockSignals(False)

    def _on_detect_java(self):
        if self.java_scan.is_running():
            return
        self._manual_java_detect = True
        self.java_status.setText('正在检测 Java 环境...')
        self.java_status.setStyleSheet('color: rgba(255,255,255,0.5); font-size: 12px;')
        self.java_scan.start(force=True)

    def _on_java_scan_finished(self, java_list):
        self._refresh_java_combo(java_list)
        if self._manual_java_detect:
            self._manual_java_detect = False
            count = len(launch.unique_java_entries(java_list))
            self.java_status.setText(f'✅ 更新完成，当前有 {count} 个 Java')
            self.java_status.setStyleSheet('color: #4ade80; font-size: 12px;')
            self.settings_changed.emit()

    def _on_java_selected(self, index):
        if index < 0:
            return
        if index == 0:
            self.config.set('java_path', '', auto_save=False)
            save_config_or_notify(self.config, self)
            self.java_status.setText('✅ 将自动选择最佳 Java 版本')
            self.java_status.setStyleSheet('color: #4ade80; font-size: 12px;')
            self._sync_advanced_java()
            self.settings_changed.emit()
            return
        path = launch.normalize_java_executable(self.java_combo.itemData(index))
        if path and Path(path).is_file():
            self.config.set('java_path', path, auto_save=False)
            save_config_or_notify(self.config, self)
            ver = ''
            try:
                path_key = os.path.normcase(os.path.abspath(path))
                for v, p in self._cached_java_list:
                    if os.path.normcase(os.path.abspath(str(p))) == path_key:
                        ver = v
                        break
            except Exception:
                pass
            if not ver:
                try:
                    ver = launch.LaunchManager()._get_java_version(path) or ''
                except Exception:
                    ver = ''
            if ver:
                text = f'✅ 已选择: Java {launch.pretty_java_version(ver)}'
            else:
                text = '✅ 已选择自定义 Java'
            self.java_status.setText(text)
            self.java_status.setStyleSheet('color: #4ade80; font-size: 12px;')
            self._sync_advanced_java()
            self.settings_changed.emit()
            return
        self.java_status.setText('❌ 该 Java 路径不存在或已移动，请点击「检测Java」刷新')
        self.java_status.setStyleSheet('color: #f87171; font-size: 12px;')

    def _sync_advanced_java(self):
        try:
            if hasattr(self, 'advanced_panel'):
                self.advanced_panel._reload_java()
            return
        except Exception:
            pass

    def _on_import_java(self):
        file_filter = 'Java 可执行文件 (java.exe);;所有文件 (*.*)'
        path, _ = QFileDialog.getOpenFileName(self, '选择 java.exe', '', file_filter)
        if not path:
            return
        path = launch.normalize_java_executable(path)
        if (Path(path).name.lower() != 'java.exe'
                or not Path(path).is_file()):
            QMessageBox.warning(
                self, '无法导入',
                '只能导入 Java 可执行文件 java.exe。\n'
                '请进入 Java 安装目录的 bin 文件夹选择 java.exe。',
            )
            return
        normalized = os.path.normcase(os.path.abspath(path))
        existing = -1
        for i in range(self.java_combo.count()):
            data = self.java_combo.itemData(i)
            if data and os.path.normcase(os.path.abspath(str(data))) == normalized:
                existing = i
                break
        if existing >= 0:
            self.java_combo.setCurrentIndex(existing)
        else:
            ver = self._get_java_version(path) or '自定义'
            self.java_combo.addItem(launch.format_java_label(ver, path), path)
            self.java_combo.setCurrentIndex(self.java_combo.count() - 1)
            self.config.set('java_path', path, auto_save=False)
            save_config_or_notify(self.config, self)
            self.java_status.setText(
                f'✅ 已导入 Java: {launch.pretty_java_version(ver)}'
            )
            self.java_status.setStyleSheet('color: #4ade80; font-size: 12px;')
        # 同步到全局扫描结果并广播，游戏设置里的 Java 列表会立即刷新。
        try:
            self.java_scan.add_imported(path)
        except Exception:
            pass
        self._sync_advanced_java()
        self.settings_changed.emit()

    def _apply_network_limits(self, threads, speed):
        # core.net 首次导入会连带加载 requests/urllib3（约 0.3–0.4 秒）。
        # 设置页只需要把值写进配置；等真正开始下载、core.net 被导入时，
        # HttpClient 会按最新配置初始化下载闸门和限速器。
        net = sys.modules.get('core.net')
        if net is None:
            return
        try:
            net.DownloadGate.configure(int(threads))
            net.DownloadSpeedLimiter.configure(float(speed))
        except Exception:
            pass

    def _load_settings_steps(self):
        self._refresh_dir_list()
        yield
        theme = str(self.config.get('theme', 'dark') or 'dark')
        if theme not in self.theme_buttons:
            theme = 'system'
        for key, button in self.theme_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == theme)
            button.blockSignals(False)
        default_nav = str(self.config.get('default_nav_page', 'home') or 'home')
        if default_nav not in self.default_nav_buttons:
            default_nav = 'home'
        for key, button in self.default_nav_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == default_nav)
            button.blockSignals(False)
        self.home_settings_widget.reload_from_config()
        yield
        java_list = self.launch_mgr.peek_cached_java_list()
        if java_list is None:
            self.java_combo.blockSignals(True)
            self.java_combo.clear()
            self.java_combo.addItem('自动选择最佳版本', '')
            self.java_combo.blockSignals(False)
        else:
            self._refresh_java_combo(java_list)
        mem_mode = self.config.get('mem_mode', 'auto')
        mem_max = self.config.get('memory_max', '4G')
        self.auto_radio.blockSignals(True)
        self.custom_radio.blockSignals(True)
        if mem_mode == 'auto':
            self.auto_radio.setChecked(True)
        else:
            self.custom_radio.setChecked(True)
        self.auto_radio.blockSignals(False)
        self.custom_radio.blockSignals(False)
        size = max(512, min(self._parse_mem(mem_max), self.mem_slider.maximum()))
        self.mem_slider.setValue(size)
        optimize = bool(self.config.get('memory_optimize_before_launch', False))
        self.memory_optimize_check.blockSignals(True)
        self.memory_optimize_check.setChecked(optimize)
        self.memory_optimize_check.blockSignals(False)
        self._update_mem_label()
        yield
        threads = int(self.config.get('download_threads', 64) or 64)
        threads = max(1, min(256, threads))
        self.thread_slider.blockSignals(True)
        self.thread_slider.setValue(threads)
        self.thread_value_label.setText(str(threads))
        self.thread_slider.blockSignals(False)
        speed = float(self.config.get('download_speed_limit', 0) or 0)
        speed = max(0.0, min(100.0, speed))
        self.speed_limit_slider.blockSignals(True)
        self.speed_limit_slider.setValue(1000 if speed <= 0 else min(999, int(round(speed * 10))))
        self.speed_limit_slider.blockSignals(False)
        self.speed_limit_label.setText('无限制' if speed <= 0 else f'{speed:.1f} MB/s')
        # core.net 会连带导入 requests/urllib3；首次打开设置时推迟到页面
        # 完成首帧后再配置，避免 0.3–0.5 秒的同步卡顿。
        QTimer.singleShot(
            120,
            lambda t=threads, s=speed: self._apply_network_limits(t, s),
        )
        for combo, key in (self.file_source_combo, 'file_download_source'), (self.version_source_combo, 'version_list_source'):
            combo.blockSignals(True)
            idx = combo.findData(self.config.get(key, 'auto') or 'auto')
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)
        for combo, key, default in (self.default_iso_combo, 'default_isolation', 'off'), (self.launcher_visibility_combo, 'launcher_visibility', 'keep'), (self.process_priority_combo, 'game_process_priority', 'normal'), (self.game_window_size_combo, 'game_window_size', 'default'):
            combo.blockSignals(True)
            idx = combo.findData(self.config.get(key, default) or default)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)
        self._last_iso_value = str(self.default_iso_combo.currentData() or 'off')
        self.game_title_edit.blockSignals(True)
        self.game_title_edit.setText(self.config.get('game_window_title', '') or '')
        self.game_title_edit.blockSignals(False)
        self.custom_info_edit.blockSignals(True)
        self.custom_info_edit.setText(self.config.get('launch_custom_info', '') or '')
        self.custom_info_edit.blockSignals(False)
        self.game_width_spin.blockSignals(True)
        self.game_width_spin.setValue(int(self.config.get('game_window_width', 854) or 854))
        self.game_width_spin.blockSignals(False)
        self.game_height_spin.blockSignals(True)
        self.game_height_spin.setValue(int(self.config.get('game_window_height', 480) or 480))
        self.game_height_spin.blockSignals(False)
        self.custom_size_widget.setVisible(self.game_window_size_combo.currentData() == 'custom')
        yield
        self.chinese_checkbox.blockSignals(True)
        auto_chinese = self.config.get('auto_set_chinese', True)
        self.chinese_checkbox.setChecked(auto_chinese)
        self.chinese_checkbox.blockSignals(False)
        # 自动内存建议会读取版本 JSON 并导入 version_meta（连带 requests）。
        # 延后到设置页首帧之后再计算，避免第一次打开设置时同步卡顿。
        self._suppress_settings_emit = True

        def finish_memory_load():
            try:
                self._on_mem_mode_toggled()
            finally:
                self._suppress_settings_emit = False
                self._initializing = False
            # Mod 扫描放在首帧和侧栏动画都结束之后，避免后台 Python
            # 线程抢 GIL 导致加载遮罩/视频背景掉帧。
            QTimer.singleShot(650, self._update_live_memory)

        QTimer.singleShot(150, finish_memory_load)
        # 「个性化」页的背景/音乐控件首次显示时再绑定，避免创建
        # QMediaPlayer/扫描背景目录拖慢设置页首帧和背景视频。
        self._personal_tab_loaded = False
        if getattr(self, 'settings_tabs', None) is not None and (
            self.settings_tabs.currentIndex() == 1
        ):
            self._load_personal_tab_data()
        yield
        self._load_community_ui()
        self._update_version_settings_button()

    def _load_personal_tab_data(self):
        if getattr(self, '_personal_tab_loaded', False):
            return
        self._personal_tab_loaded = True
        try:
            self._load_background_ui()
        except Exception:
            import logging
            logging.getLogger('SettingsPage').warning(
                '加载背景设置失败', exc_info=True
            )
        try:
            self._load_music_ui()
        except Exception:
            import logging
            logging.getLogger('SettingsPage').warning(
                '加载背景音乐设置失败', exc_info=True
            )
            self._update_music_count()

    def _save_chinese_opt(self):
        val = self.chinese_checkbox.isChecked()
        self.config.set('auto_set_chinese', val)
        self.settings_changed.emit()

    def _get_advanced_value(self, key, default=None):
        value = self.config.get(key, default)
        if value is None:
            return default
        return value

    def _set_advanced_value(self, key, value):
        if key == 'java_path':
            value = launch.normalize_java_executable(value)
        self.config.set(key, value)
        if key == 'java_path':
            idx = self.java_combo.findData(value)
            if idx < 0 and value:
                version = self._get_java_version(value) or '自定义'
                self.java_combo.addItem(launch.format_java_label(version, value), value)
                idx = self.java_combo.count() - 1
            self.java_combo.blockSignals(True)
            self.java_combo.setCurrentIndex(idx if idx >= 0 else 0)
            self.java_combo.blockSignals(False)

    def _ok_button_style(self):
        return 'QPushButton { background:#90D9D9; color:#122828; border:none; border-radius:6px; padding:6px 14px; } QPushButton:hover { background:#78CACA; }'

    def _on_reset_settings(self):
        reply = QMessageBox.question(self, '恢复默认设置', '确定将所有设置恢复为默认值吗？\n账号、登录凭据、游戏目录和本地背景文件会保留。', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        try:
            self.config.reset_to_defaults()
            self._load_settings()
            try:
                self.advanced_panel.reload()
            except Exception:
                pass
            self.title_changed.emit(self.config.get('global_window_title', ''))
            self.background_changed.emit()
            self.settings_changed.emit()
            QMessageBox.information(self, '恢复完成', '所有设置已恢复默认值。')
        except Exception as exc:
            QMessageBox.critical(self, '恢复失败', str(exc))
            return

    def _on_clear_logs(self):
        reply = QMessageBox.question(self, '清空日志', f'确定清空 {LOG_DIR} 下的所有日志文件吗？\n正在运行的游戏日志如果被占用会跳过。', QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if reply != QMessageBox.Yes:
            return
        removed, errors = clear_logs()
        if errors:
            QMessageBox.warning(self, '部分日志未清空', f'已删除 {removed} 个文件，以下文件无法删除：\n' + '\n'.join(errors[:8]))
            return
        QMessageBox.information(self, '清空完成', f'已删除 {removed} 个日志文件。')

    def _secondary_button_style(self):
        return 'QPushButton { background:#3a3a3a; color:white; border:none; border-radius:6px; padding:6px 14px; } QPushButton:hover { background:#4a4a4a; }'

    def _slider_style(self):
        return SLIDER_STYLE

    def _schedule_title_update(self):
        self._title_timer.start()

    def _apply_window_title(self):
        title = self.window_title_edit.text().strip()
        color = self.window_title_color_edit.text().strip() or '#88DDDD'
        if not (re.fullmatch('#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?', color) and QColor(color).isValid()):
            if self.window_title_color_edit.hasFocus():
                QMessageBox.warning(self, '颜色格式错误', '标题颜色请填写 #RRGGBB 或 #AARRGGBB 格式。')
            color = self.config.get('global_title_color', '#88DDDD') or '#88DDDD'
            self.window_title_color_edit.setText(color)
        self.config.set('global_window_title', title)
        self.config.set('global_title_color', color)
        self.title_color_preview.setStyleSheet(f'background:{color}; border-radius:6px; border:1px solid palette(mid);')
        self.title_changed.emit(title)

    def _reset_window_title(self):
        self.window_title_edit.setText('')
        self.window_title_color_edit.setText('#88DDDD')
        self.config.set('global_window_title', '')
        self.config.set('global_title_color', '#88DDDD')
        self.title_color_preview.setStyleSheet('background:#88DDDD; border-radius:6px; border:1px solid palette(mid);')
        self.title_changed.emit('')

    def _current_title_mode(self):
        index = self.title_mode_group.checkedId()
        if 0 <= index < len(self.title_mode_values):
            return self.title_mode_values[index]
        return 'text'

    def _set_title_mode_radio(self, mode):
        try:
            index = self.title_mode_values.index(str(mode or 'text'))
        except ValueError:
            index = 2
        radio = self.title_mode_group.button(index)
        if radio is not None:
            radio.setChecked(True)

    def _apply_title_mode_visibility(self):
        mode = self._current_title_mode()
        self.title_text_widget.setVisible(mode == 'text')
        self.title_image_widget.setVisible(mode == 'image')

    def _on_title_mode_changed(self, checked):
        if not checked:
            return
        self._apply_title_mode_visibility()
        mode = self._current_title_mode()
        self.config.set('title_bar_mode', mode)
        save_config_or_notify(self.config, self)
        self.title_changed.emit(self.config.get('global_window_title', ''))

    def _on_title_image_changed(self, text):
        path = str(text or '').strip()
        self.config.set('global_title_image', path)
        # 清空路径后立即让主窗口丢掉旧 QPixmap，而不是等下一次选择图片。
        self.title_changed.emit(self.config.get('global_window_title', ''))

    def _choose_title_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, '选择标题栏图片', '', '图片 (*.png *.jpg *.jpeg *.bmp *.ico)'
        )
        if not path:
            return
        self.title_image_edit.setText(path)
        self.config.set('global_title_image', path)
        self.config.set('title_bar_mode', 'image')
        save_config_or_notify(self.config, self)
        for radio in self.title_mode_radios:
            radio.blockSignals(True)
        self._set_title_mode_radio('image')
        for radio in self.title_mode_radios:
            radio.blockSignals(False)
        self._apply_title_mode_visibility()
        self.title_changed.emit(self.config.get('global_window_title', ''))

    def _update_background_count(self):
        images = list_background_images()
        settings = get_background_settings()
        if settings.get('enabled', True):
            self.bg_count_label.setText(f'背景图片/视频（{len(images)} 个）')
            return
        self.bg_count_label.setText(f'背景图片/视频（{len(images)} 个，已关闭）')

    def _load_background_ui(self):
        settings = get_background_settings()
        index = self.bg_fit_combo.findData(settings.get('fit', 'auto'))
        self.bg_fit_combo.blockSignals(True)
        self.bg_fit_combo.setCurrentIndex(index if index >= 0 else 0)
        self.bg_fit_combo.blockSignals(False)
        loop_mode = str(settings.get('loop_mode', DEFAULT_LOOP_MODE) or DEFAULT_LOOP_MODE)
        loop_index = self.bg_loop_combo.findData(loop_mode)
        self.bg_loop_combo.blockSignals(True)
        self.bg_loop_combo.setCurrentIndex(loop_index if loop_index >= 0 else self.bg_loop_combo.findData(DEFAULT_LOOP_MODE))
        self.bg_loop_combo.blockSignals(False)
        self.bg_opacity_slider.blockSignals(True)
        self.bg_opacity_slider.setValue(int(settings.get('opacity', 80)))
        self.bg_opacity_slider.blockSignals(False)
        self.bg_opacity_label.setText(f'{self.bg_opacity_slider.value()}%')
        self.bg_blur_slider.blockSignals(True)
        self.bg_blur_slider.setValue(int(settings.get('blur', 0)))
        self.bg_blur_slider.blockSignals(False)
        self.bg_blur_label.setText(str(self.bg_blur_slider.value()))
        self.bg_depth_slider.blockSignals(True)
        self.bg_depth_slider.setValue(int(settings.get('ui_depth', 0)))
        self.bg_depth_slider.blockSignals(False)
        self.bg_depth_label.setText(str(self.bg_depth_slider.value()))
        volume = max(0, min(100, int(self.config.get('background_video_volume', 70) or 70)))
        self.bg_volume_slider.blockSignals(True)
        self.bg_volume_slider.setValue(volume)
        self.bg_volume_slider.blockSignals(False)
        self.bg_volume_label.setText(f'{volume}%')
        self.bg_overlay_check.blockSignals(True)
        self.bg_overlay_check.setChecked(bool(settings.get('overlay', True)))
        self.bg_overlay_check.blockSignals(False)
        self.bg_video_music_check.blockSignals(True)
        self.bg_video_music_check.setChecked(
            bool(self.config.get('background_video_audio', False))
        )
        self.bg_video_music_check.blockSignals(False)
        self.bg_pause_check.blockSignals(True)
        self.bg_pause_check.setChecked(
            bool(self.config.get('background_video_pause_on_background', True))
        )
        self.bg_pause_check.blockSignals(False)
        self.window_title_edit.blockSignals(True)
        self.window_title_edit.setText(self.config.get('global_window_title', 'Spark Craft Launcher') or '')
        self.window_title_edit.blockSignals(False)
        title_color = self.config.get('global_title_color', '#88DDDD') or '#88DDDD'
        self.window_title_color_edit.setText(title_color)
        self.title_color_preview.setStyleSheet(f'background:{title_color}; border-radius:6px; border:1px solid palette(mid);')
        title_mode = str(self.config.get('title_bar_mode', 'text') or 'text')
        for radio in self.title_mode_radios:
            radio.blockSignals(True)
        self._set_title_mode_radio(title_mode)
        for radio in self.title_mode_radios:
            radio.blockSignals(False)
        self.title_image_edit.setText(str(self.config.get('global_title_image', '') or ''))
        self._apply_title_mode_visibility()
        self._update_background_count()

    def _on_default_nav_changed(self, value, checked):
        if not checked:
            return
        self.config.set('default_nav_page', str(value or 'home'))

    def _on_homepage_settings_changed(self, settings):
        self.homepage_changed.emit(settings)
        try:
            self.homepage_mode_changed.emit(settings.mode.value)
        except Exception:
            pass

    def _on_theme_selected(self, theme):
        theme = str(theme or 'system')
        if theme not in self.theme_buttons:
            theme = 'system'
        for key, button in self.theme_buttons.items():
            button.blockSignals(True)
            button.setChecked(key == theme)
            button.blockSignals(False)
        self.config.set('theme', theme, auto_save=False)
        self.config.set('theme_user_set', True, auto_save=False)
        save_config_or_notify(self.config, self)
        self._theme_apply_token = getattr(self, '_theme_apply_token', 0) + 1
        token = self._theme_apply_token
        QTimer.singleShot(30, lambda t=str(theme), k=token: self._apply_theme_delayed(t, k))

    def _apply_theme_delayed(self, theme, token):
        if token != getattr(self, '_theme_apply_token', 0):
            return
        self.theme_changed.emit(str(theme))

    def _on_video_music_toggled(self, checked):
        self.config.set('background_video_audio', bool(checked))
        save_config_or_notify(self.config, self)
        self.video_music_changed.emit(bool(checked))

    def _on_video_pause_toggled(self, checked):
        self.config.set('background_video_pause_on_background', bool(checked))
        save_config_or_notify(self.config, self)

    def _on_music_pause_toggled(self, checked):
        self.config.set('background_music_pause_on_background', bool(checked))
        save_config_or_notify(self.config, self)

    def _on_music_autoplay_toggled(self, checked):
        self.config.set('background_music_autoplay', bool(checked))
        save_config_or_notify(self.config, self)

    def _on_video_volume_changed(self, value):
        value = max(0, min(100, int(value)))
        self.bg_volume_label.setText(f'{value}%')
        self.config.set('background_video_volume', value)
        save_config_or_notify(self.config, self)
        self.video_volume_changed.emit(value)

    def set_video_music_checked(self, checked):
        self.bg_video_music_check.setChecked(bool(checked))

    def _on_background_setting_changed(self):
        self.bg_opacity_label.setText(f'{self.bg_opacity_slider.value()}%')
        self.bg_blur_label.setText(str(self.bg_blur_slider.value()))
        self.bg_depth_label.setText(str(self.bg_depth_slider.value()))
        self._bg_timer.start()
        if not self._bg_preview_timer.isActive():
            self._bg_preview_timer.start()

    def _on_background_loop_mode_changed(self, _index=None):
        mode = self.bg_loop_combo.currentData() or DEFAULT_LOOP_MODE
        save_background_setting('background_loop_mode', mode)
        save_background_setting('background_enabled', True)
        self._update_background_count()
        self.background_refresh.emit()

    def _background_values(self):
        return {'background_fit': self.bg_fit_combo.currentData() or 'auto', 'background_opacity': self.bg_opacity_slider.value(), 'background_blur': self.bg_blur_slider.value(), 'background_ui_depth': self.bg_depth_slider.value(), 'background_overlay': self.bg_overlay_check.isChecked()}

    def _preview_background_settings(self):
        for key, value in self._background_values().items():
            self.config.set(key, value, auto_save=False)
        self.background_changed.emit()

    def _apply_background_settings(self):
        for key, value in self._background_values().items():
            save_background_setting(key, value)
        save_background_setting('background_enabled', True)
        self._update_background_count()
        self.background_changed.emit()

    def _open_background_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(pictures_dir())))

    def _refresh_background_image(self):
        save_background_setting('background_enabled', True)
        next_image()
        self._update_background_count()
        self.background_refresh.emit()
        self.background_changed.emit()

    def _clear_background_images(self):
        save_background_setting('background_enabled', False)
        save_background_setting('background_index', 0)
        self._update_background_count()
        self.background_changed.emit()

    def _load_music_ui(self):
        player = BackgroundMusicPlayer.instance()
        available = bool(getattr(player, 'is_available', lambda: True)())
        volume = player.volume()
        self.music_volume_slider.blockSignals(True)
        self.music_volume_slider.setValue(volume)
        self.music_volume_slider.blockSignals(False)
        self.music_volume_label.setText(f'{volume}%')
        self.music_autoplay_check.blockSignals(True)
        self.music_autoplay_check.setChecked(
            bool(self.config.get('background_music_autoplay', True))
        )
        self.music_autoplay_check.blockSignals(False)
        self.music_pause_check.blockSignals(True)
        self.music_pause_check.setChecked(
            bool(self.config.get('background_music_pause_on_background', True))
        )
        self.music_pause_check.blockSignals(False)
        for widget in (
            self.music_volume_slider,
            self.music_autoplay_check,
            self.music_pause_check,
        ):
            try:
                widget.setEnabled(available)
            except Exception:
                pass
        if not getattr(self, '_music_state_connected', False):
            player.state_changed.connect(self._update_music_count)
            self._music_state_connected = True
        self._update_music_count()

    def _update_music_count(self):
        if not hasattr(self, 'music_count_label'):
            return
        files = list_music_files()
        text = f'音乐文件（{len(files)} 首）'
        available = True
        try:
            player = BackgroundMusicPlayer.instance()
            available = bool(getattr(player, 'is_available', lambda: True)())
            current = player.current_name()
        except Exception:
            current = ''
        if not available:
            text += ' · 当前版本不支持播放背景音乐'
        elif current:
            text += f' · 当前：{current}'
        self.music_count_label.setText(text)

    def _on_music_volume_changed(self, value: int):
        self.music_volume_label.setText(f'{value}%')
        try:
            BackgroundMusicPlayer.instance().set_volume(value)
        except Exception:
            pass

    def _refresh_music_files(self):
        try:
            player = BackgroundMusicPlayer.instance()
            player.reload(play=not player.user_paused())
        except Exception:
            pass
        self._update_music_count()

    def _clear_music_playback(self):
        try:
            BackgroundMusicPlayer.instance().clear_playback()
        except Exception:
            pass
        self._update_music_count()

    def _open_music_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(music_dir())))

    def _load_community_ui(self):
        for combo, key, default in (self.community_source_combo, 'community_source_pref', 'official'), (self.mod_filename_combo, 'mod_filename_format', 'bracket_title'), (self.mod_manage_combo, 'mod_manage_style', 'title_translated'):
            idx = combo.findData(self.config.get(key, default))
            combo.blockSignals(True)
            combo.setCurrentIndex(idx if idx >= 0 else 0)
            combo.blockSignals(False)

    def _save_community_settings(self):
        self.config.set('community_source_pref', self.community_source_combo.currentData() or 'official')
        self.config.set('mod_filename_format', self.mod_filename_combo.currentData() or 'bracket_title')
        self.config.set('mod_manage_style', self.mod_manage_combo.currentData() or 'title_translated')
        self.settings_changed.emit()

    def _auto_save(self):
        '''保存除语言之外的其它设置（Java、内存、镜像等）'''

        current_index = self.java_combo.currentIndex()
        if current_index == 0:
            self.config.set('java_path', '', auto_save=False)
        else:
            current_path = self.java_combo.currentData()
            if current_path and Path(current_path).exists():
                self.config.set('java_path', current_path, auto_save=False)
        self.config.set('file_download_source', self.file_source_combo.currentData(), auto_save=False)
        self.config.set('version_list_source', self.version_source_combo.currentData(), auto_save=False)
        self.config.set('download_speed_limit', 0.0 if self.speed_limit_slider.value() >= 1000 else max(0.1, self.speed_limit_slider.value() / 10.0), auto_save=False)
        self.config.set('mirror', self.file_source_combo.currentData(), auto_save=False)
        save_config_or_notify(self.config, self)
        self.settings_changed.emit()




def build(ctx=None):
    parent = ctx.get('parent') if isinstance(ctx, dict) else ctx
    return SettingsPage(parent)
