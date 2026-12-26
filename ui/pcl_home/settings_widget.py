"""设置页「主页」分组：空白 / 预设 / 本地 / 联网四种来源。"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QButtonGroup, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QPushButton, QRadioButton, QSizePolicy, QVBoxLayout, QWidget,
)

from ui.widgets.form_styles import RADIO_BUTTON_STYLE
from ui.widgets.rounded_combo import RoundedComboBox

from .presets import by_key_or_pcl, visible_presets
from .service import HomeMode, HomeSettings, custom_xaml_path


_TUTORIAL_XAML = """<!-- SCL 主页自定义教学文件
     修改后保存，然后在 设置 → 主页 中点击“刷新主页”。
     这里只使用 PCL 主页支持的标签；不要放入任何脚本。
     卡片和页面默认半透明；可在 MyCard / StackPanel / Grid / Border 上
     写 Background="#801E2929"（#AARRGGBB，前两位为透明度）自定义背景。 -->

<local:MyCard Title="欢迎使用自定义主页" Margin="0,0,0,15" CanSwap="True" IsSwapped="False">
    <StackPanel Margin="25,40,23,15">
        <TextBlock TextWrapping="Wrap" FontSize="14"
                   Text="这是一段可以修改的文本。你可以在 Text 里写任何内容。" />
        <TextBlock TextWrapping="Wrap" FontSize="11" Margin="0,6,0,0"
                   Text="卡片、提示条、图片、按钮和列表都可以用。" />
        <local:MyHint Margin="0,10,0,0" Theme="Blue"
                      Text="提示条：把 Theme 改成 Blue、Yellow 或 Red 可以换颜色。" />
    </StackPanel>
</local:MyCard>

<local:MyCard Title="快捷入口" Margin="0,0,0,15" CanSwap="True" IsSwapped="False">
    <StackPanel Margin="25,40,23,15">
        <local:MyButton Text="打开 Minecraft Wiki" Height="35"
                        EventType="打开网页" EventData="https://zh.minecraft.wiki/" />
        <local:MyListItem Margin="0,8,0,0" Title="打开 B 站"
                          Info="点击打开哔哩哔哩" Type="Clickable"
                          EventType="打开网页" EventData="https://www.bilibili.com/" />
    </StackPanel>
</local:MyCard>
"""

_INFO_STYLE = (
    "QLabel { color: palette(text); background: rgba(45,125,145,0.18);"
    " border: 1px solid rgba(64,153,153,0.35); border-radius: 6px;"
    " padding: 8px 10px; }"
)
_WARNING_STYLE = (
    "QLabel { color: palette(text); background: rgba(240,160,48,0.18);"
    " border-left: 3px solid #f0a030; border-radius: 6px;"
    " padding: 7px 10px; }"
)
_BUTTON_STYLE = (
    "QPushButton { background: rgba(127,127,127,0.12); color: palette(text);"
    " border: 1px solid rgba(127,127,127,0.24); border-radius: 6px;"
    " padding: 6px 12px; }"
    "QPushButton:hover { background: rgba(136,221,221,0.18); }"
)
_EDIT_STYLE = (
    "QLineEdit { background: rgba(127,127,127,0.10); color: palette(text);"
    " border: 1px solid rgba(127,127,127,0.24); border-radius: 6px;"
    " padding: 5px 8px; }"
)
_PRESET_COMBO_STYLE = (
    "QComboBox { background: rgba(136,221,221,0.10); color: palette(text);"
    " border: 1px solid rgba(136,221,221,0.55); border-radius: 7px;"
    " padding: 5px 10px; min-height: 22px; }"
    "QComboBox:hover { background: rgba(136,221,221,0.16);"
    " border-color: #88DDDD; }"
    "QComboBox::drop-down { width: 24px; border: none; }"
    "QComboBox::down-arrow { image: none; width: 0px; height: 0px; }"
)


class _PresetComboBox(RoundedComboBox):
    """预设下拉：在字段右侧自绘一个清晰的展开箭头。"""

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        color = self.palette().color(QPalette.Text)
        color.setAlpha(210)
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        x = self.width() - 15
        y = self.height() / 2
        painter.drawLine(x - 4, y - 2, x, y + 2)
        painter.drawLine(x, y + 2, x + 4, y - 2)
        painter.end()


class HomeSettingsWidget(QWidget):
    """可插入 SCL 设置页的「主页」控件。"""

    changed = Signal(object)  # HomeSettings
    refresh_requested = Signal()

    def __init__(self, launcher_dir: str | Path, config=None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.launcher_dir = Path(launcher_dir)
        self.config = config
        self._loading = False
        self._mode_buttons: dict[HomeMode, QRadioButton] = {}
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Maximum)
        self._build()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(18)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        for mode, text in (
            (HomeMode.BLANK, "空白"),
            (HomeMode.PRESET, "预设"),
            (HomeMode.LOCAL, "读取本地文件"),
            (HomeMode.ONLINE, "联网更新"),
        ):
            rb = QRadioButton(text)
            rb.setStyleSheet(RADIO_BUTTON_STYLE)
            rb.toggled.connect(self._on_mode_toggled)
            self._mode_group.addButton(rb)
            self._mode_buttons[mode] = rb
            mode_row.addWidget(rb)
        mode_row.addStretch(1)
        layout.addLayout(mode_row)

        # 预设
        self.preset_panel = QWidget()
        preset_layout = QHBoxLayout(self.preset_panel)
        preset_layout.setContentsMargins(0, 2, 0, 0)
        label = QLabel("主页预设")
        label.setStyleSheet("color: palette(text);")
        self.preset_combo = _PresetComboBox()
        self.preset_combo.setMinimumHeight(34)
        self.preset_combo.setStyleSheet(_PRESET_COMBO_STYLE)
        for preset in visible_presets():
            self.preset_combo.addItem(preset.display_name, preset.key)
        self.preset_combo.currentIndexChanged.connect(self._emit_changed)
        preset_layout.addWidget(label, 0)
        preset_layout.addWidget(self.preset_combo, 1)
        self.preset_refresh_btn = QPushButton("刷新主页")
        self.preset_refresh_btn.setStyleSheet(_BUTTON_STYLE)
        self.preset_refresh_btn.clicked.connect(self.refresh_requested.emit)
        preset_layout.addWidget(self.preset_refresh_btn, 0)
        layout.addWidget(self.preset_panel)

        # 本地
        self.local_panel = QWidget()
        local_layout = QVBoxLayout(self.local_panel)
        local_layout.setContentsMargins(0, 0, 0, 0)
        local_layout.setSpacing(7)
        self._info_local = QLabel(
            "从 PCL 文件夹下的 Custom.xaml 读取主页内容。\n"
            "你可以手动编辑该文件，向主页添加文本、图片、常用网站、快捷启动等功能。"
        )
        self._info_local.setWordWrap(True)
        self._info_local.setStyleSheet(_INFO_STYLE)
        local_layout.addWidget(self._info_local)
        self._warn_local = self._warning_label()
        local_layout.addWidget(self._warn_local)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        for text, slot in (
            ("刷新主页", self.refresh_requested.emit),
            ("生成教学文件", self.generate_tutorial),
            ("查看教程", self.show_tutorial),
            ("打开主页文件夹", self.open_home_folder),
        ):
            button = QPushButton(text)
            button.setStyleSheet(_BUTTON_STYLE)
            button.clicked.connect(slot)
            btn_row.addWidget(button)
        btn_row.addStretch(1)
        local_layout.addLayout(btn_row)
        layout.addWidget(self.local_panel)

        # 联网
        self.online_panel = QWidget()
        online_layout = QVBoxLayout(self.online_panel)
        online_layout.setContentsMargins(0, 0, 0, 0)
        online_layout.setSpacing(7)
        self._info_online = QLabel(
            "从指定网址联网获取主页内容。服主也可以用于动态更新服务器公告。\n"
            "如果你制作了稳定运行的联网主页，可以点击这条提示投稿，若合格即可加入预设！"
        )
        self._info_online.setWordWrap(True)
        self._info_online.setStyleSheet(_INFO_STYLE)
        online_layout.addWidget(self._info_online)
        self._warn_online = self._warning_label()
        online_layout.addWidget(self._warn_online)
        url_row = QHBoxLayout()
        url_row.setSpacing(10)
        url_label = QLabel("下载地址")
        url_label.setStyleSheet("color: palette(text);")
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("https://news.bugjump.net")
        self.url_edit.setStyleSheet(_EDIT_STYLE)
        self.url_edit.editingFinished.connect(self._emit_changed)
        url_row.addWidget(url_label, 0)
        url_row.addWidget(self.url_edit, 1)
        self.online_refresh_btn = QPushButton("刷新主页")
        self.online_refresh_btn.setStyleSheet(_BUTTON_STYLE)
        self.online_refresh_btn.clicked.connect(self.refresh_requested.emit)
        url_row.addWidget(self.online_refresh_btn, 0)
        online_layout.addLayout(url_row)
        layout.addWidget(self.online_panel)

        self.reload_from_config()
        self._apply_mode_visibility()

    def _warning_label(self) -> QLabel:
        lab = QLabel("请谨慎使用陌生人提供的主页，恶意代码可能会造成损害！")
        lab.setWordWrap(True)
        lab.setStyleSheet(_WARNING_STYLE)
        return lab

    # ------------------------------------------------------------------
    def reload_from_config(self) -> None:
        if self.config is None:
            mode = HomeMode.PRESET
            preset = "mcnews"
            url = "https://news.bugjump.net"
        else:
            raw_mode = str(self.config.get("homepage_mode", "preset") or "preset")
            mode = {
                "blank": HomeMode.BLANK, "preset": HomeMode.PRESET,
                "local": HomeMode.LOCAL, "online": HomeMode.ONLINE,
                "0": HomeMode.BLANK, "3": HomeMode.PRESET,
                "1": HomeMode.LOCAL, "2": HomeMode.ONLINE,
            }.get(raw_mode, HomeMode.PRESET)
            preset = str(self.config.get("homepage_preset", "mcnews") or "mcnews")
            url = str(
                self.config.get(
                    "homepage_online_url", "https://news.bugjump.net"
                ) or "https://news.bugjump.net"
            )
        self._loading = True
        try:
            self._mode_buttons[mode].setChecked(True)
            idx = self.preset_combo.findData(by_key_or_pcl(preset).key)
            if idx < 0:
                # 已被隐藏的预设（如旧配置指向带 PCL 字样的预设）回退到
                # 列表中的默认 Minecraft 新闻预设。
                idx = self.preset_combo.findData('mcnews')
            if idx < 0:
                idx = 0
            self.preset_combo.setCurrentIndex(idx)
            self.url_edit.setText(url)
        finally:
            self._loading = False
        self._apply_mode_visibility()

    def _on_mode_toggled(self, _checked: bool) -> None:
        self._apply_mode_visibility()
        self._emit_changed()

    def _apply_mode_visibility(self) -> None:
        mode = self.current_mode()
        self.preset_panel.setVisible(mode == HomeMode.PRESET)
        self.local_panel.setVisible(mode == HomeMode.LOCAL)
        self.online_panel.setVisible(mode == HomeMode.ONLINE)

    def current_mode(self) -> HomeMode:
        for mode, rb in self._mode_buttons.items():
            if rb.isChecked():
                return mode
        return HomeMode.PRESET

    def settings(self) -> HomeSettings:
        key = str(self.preset_combo.currentData() or "mcnews")
        custom = ""
        if self.config is not None:
            custom = str(
                self.config.get("homepage_custom_path", "")
                or self.config.get("homepage_local_path", "")
                or ""
            )
        return HomeSettings(
            mode=self.current_mode(),
            preset=key,
            online_url=self.url_edit.text().strip()
            or "https://news.bugjump.net",
            custom_path=custom,
            verify_ssl=(
                bool(self.config.get("verify_ssl", True))
                if self.config else True
            ),
        )

    def _emit_changed(self) -> None:
        if self._loading:
            return
        settings = self.settings()
        if self.config is not None:
            self.config.set("homepage_mode", settings.mode.value, auto_save=False)
            self.config.set("homepage_preset", settings.preset, auto_save=False)
            self.config.set(
                "homepage_online_url", settings.online_url, auto_save=False
            )
            save = getattr(self.config, "save", None)
            if save:
                save()
        self.changed.emit(settings)

    # ------------------------------------------------------------------
    def _custom_path(self) -> Path:
        configured = ""
        if self.config is not None:
            configured = str(
                self.config.get("homepage_custom_path", "")
                or self.config.get("homepage_local_path", "")
                or ""
            )
        return custom_xaml_path(self.launcher_dir, configured)

    def open_home_folder(self) -> None:
        folder = self._custom_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def generate_tutorial(self) -> None:
        path = self._custom_path()
        if path.exists():
            answer = QMessageBox.question(
                self, "覆盖确认",
                "当前已存在布局文件，继续生成教学文件将会覆盖现有布局文件！",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_TUTORIAL_XAML, encoding="utf-8")
        QMessageBox.information(
            self, "主页自定义", f"教学文件已生成：\n{path}"
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def show_tutorial(self) -> None:
        QMessageBox.information(
            self, "主页自定义教程",
            "1. 点击「生成教学文件」，这会在 PCL 文件夹下生成 Custom.xaml 布局文件。\n"
            "2. 使用记事本等工具打开并修改，保存。\n"
            "3. 点击「刷新主页」，查看主页现在长什么样。\n\n"
            "卡片默认半透明；可在 MyCard、StackPanel、Grid 或 Border 上写\n"
            "Background=\"#801E2929\" 调整半透明背景（#AARRGGBB，前两位为透明度）。\n\n"
            "也可以直接把 .xaml 文件拖进启动器窗口，快捷加载。",
        )


__all__ = ['HomeSettingsWidget']
