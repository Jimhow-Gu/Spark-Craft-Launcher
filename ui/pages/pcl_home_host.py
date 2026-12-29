"""主页宿主：PCL 通用主页与 Minecraft 新闻增强页共存。

导航栏「主页」始终指向本控件。预设 `mcnews` 继续使用现有 NewsPage，
保留版本详情/历史归档；其余预设、本地 Custom.xaml 和联网地址统一交给
PclHomeView 的 PCL XAML 子集渲染器。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QStackedWidget, QVBoxLayout, QWidget

from core.config import ConfigManager
from core.paths import launcher_base_dir, scl_dir

from ui.pcl_home.presets import by_key_or_pcl
from ui.pcl_home.service import HomeMode, HomeSettings


from ui.widgets.config_feedback import save_config_or_notify
def settings_from_config() -> HomeSettings:
    config = ConfigManager()
    raw_mode = str(config.get("homepage_mode", "preset") or "preset")
    mode = {
        "blank": HomeMode.BLANK,
        "preset": HomeMode.PRESET,
        "local": HomeMode.LOCAL,
        "online": HomeMode.ONLINE,
        "0": HomeMode.BLANK,
        "1": HomeMode.LOCAL,
        "2": HomeMode.ONLINE,
        "3": HomeMode.PRESET,
    }.get(raw_mode, HomeMode.PRESET)
    preset = str(config.get("homepage_preset", "mcnews") or "mcnews")
    return HomeSettings(
        mode=mode,
        preset=preset,
        online_url=str(
            config.get("homepage_online_url", "https://news.bugjump.net")
            or "https://news.bugjump.net"
        ),
        custom_path=str(
            config.get("homepage_custom_path", "")
            or config.get("homepage_local_path", "")
            or ""
        ),
        verify_ssl=bool(config.get("verify_ssl", True)),
    )


class PclHomeHost(QWidget):
    """主页导航的实际页面；按配置在新闻增强页和 PCL 渲染器间切换。"""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        # 主页容器自行把主题传给新闻页/PCL 渲染器；ThemeManager 不再
        # 每次切换页面都扫描整棵主页控件树。
        self.setProperty('_theme_ignore', True)
        self.launcher_dir = launcher_base_dir()
        self.cache_dir = scl_dir() / "cache" / "pcl_home"
        self._stack = QStackedWidget(self)
        self._stack.setStyleSheet("QStackedWidget { background: transparent; }")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._stack)

        self._blank = QWidget()
        self._blank.setStyleSheet("background: transparent;")
        self._stack.addWidget(self._blank)

        self._news_page = None
        self._pcl_view = None
        self._settings: HomeSettings | None = None
        self._settings_key = None
        self._light = self.palette().color(QPalette.Window).lightness() > 128

    # ------------------------------------------------------------------
    def apply_homepage_settings(
        self, settings: HomeSettings | None = None, force: bool = False,
    ) -> None:
        settings = settings or settings_from_config()
        key = (
            settings.mode.value,
            settings.preset,
            settings.online_url,
            settings.custom_path,
            settings.verify_ssl,
        )
        changed = force or key != self._settings_key
        self._settings = settings
        self._settings_key = key
        preset = by_key_or_pcl(settings.preset)
        if (
            settings.mode == HomeMode.PRESET
            and preset.key == "mcnews"
        ):
            page = self._ensure_news_page()
            page.apply_homepage_mode("preset")
            self._stack.setCurrentWidget(page)
            return
        if settings.mode == HomeMode.BLANK:
            self._stack.setCurrentWidget(self._blank)
            return
        view = self._ensure_pcl_view()
        view.set_light(self._light)
        if changed:
            view.load(settings)
        self._stack.setCurrentWidget(view)

    def apply_homepage_mode(self, mode: str) -> None:
        """兼容旧入口：只切换 blank/preset，其余设置从配置读取。"""
        config = ConfigManager()
        config.set(
            "homepage_mode",
            "blank" if str(mode) == "blank" else "preset",
            auto_save=False,
        )
        config.save()
        self._settings_key = None
        self.apply_homepage_settings()

    def show_news_home(self) -> None:
        self.apply_homepage_settings()
        if self._stack.currentWidget() is self._news_page:
            self._news_page.show_news_home()

    def refresh_current(self) -> None:
        current = self._stack.currentWidget()
        if current is self._news_page and self._news_page is not None:
            # 主页刷新是明确的手动操作，必须绕开 15 分钟自动刷新缓存。
            self._news_page.show_news_home(force=True)
            return
        if current is self._pcl_view and self._pcl_view is not None:
            self._pcl_view.refresh()
            return
        # 主页尚未构建（例如默认导航是启动页时在设置里直接点刷新）：
        # 按当前配置构建主页并强制加载一次。
        settings = settings_from_config()
        if settings.mode == HomeMode.BLANK:
            return
        self.apply_homepage_settings(settings, force=True)
        current = self._stack.currentWidget()
        if current is self._news_page and self._news_page is not None:
            self._news_page.show_news_home(force=True)
        elif current is self._pcl_view and self._pcl_view is not None:
            self._pcl_view.refresh()

    def set_light(self, light: bool) -> None:
        self._light = bool(light)
        if self._news_page is not None:
            try:
                self._news_page.set_light(self._light)
            except RuntimeError:
                pass
        if self._pcl_view is not None:
            try:
                self._pcl_view.set_light(self._light)
            except RuntimeError:
                pass

    def shutdown(self) -> None:
        if self._news_page is not None:
            try:
                self._news_page.shutdown()
            except RuntimeError:
                pass
        if self._pcl_view is not None:
            try:
                self._pcl_view.shutdown()
            except RuntimeError:
                pass

    # ------------------------------------------------------------------
    def _ensure_news_page(self):
        if self._news_page is None:
            from core import hotload
            self._news_page = hotload.build(
                hotload.PAGES['news'], {'parent': self._stack},
            )
            self._news_page.set_light(self._light)
            self._stack.addWidget(self._news_page)
        return self._news_page

    def _ensure_pcl_view(self):
        if self._pcl_view is None:
            from ui.pcl_home.view import PclHomeView
            self._pcl_view = PclHomeView(
                self.launcher_dir, self._stack, self.cache_dir
            )
            self._pcl_view.set_light(self._light)
            self._stack.addWidget(self._pcl_view)
        return self._pcl_view


__all__ = ['PclHomeHost', 'settings_from_config']


def build(ctx=None):
    parent = ctx.get('parent') if isinstance(ctx, dict) else ctx
    return PclHomeHost(parent)
