"""PCL preset/custom page translucent surfaces, theme and custom XAML features."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from ui.pcl_home.renderer import (
    HomeTheme, PclCard, RenderContext, SvgPathWidget, _to_qcolor,
    render_document,
)
from ui.pcl_home.service import HomeContent, HomeMode
from ui.pcl_home.view import PclHomeView
from ui.pcl_home.xaml import parse_xaml
from ui.widgets.height_animation import HeightAnimation
from ui.widgets.rotating_chevron import RotatingChevronButton


class _NullImages:
    def load(self, source, callback, fallback='', base_dir=None):
        callback(QPixmap())

    def __getattr__(self, _name):
        return lambda *_args, **_kwargs: None


class PclHomeTranslucentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _ctx(self, root, light=False):
        return RenderContext(
            theme=HomeTheme.for_light(light),
            image_loader=_NullImages(),
            base_dir=root,
            cache_dir=root,
        )

    def test_theme_uses_semitransparent_cards_and_transparent_page(self):
        dark = HomeTheme.for_light(False)
        light = HomeTheme.for_light(True)
        self.assertEqual(dark.background, 'transparent')
        self.assertEqual(light.background, 'transparent')
        for theme in (dark, light):
            color = _to_qcolor(theme.card_bg)
            self.assertTrue(color.isValid())
            self.assertGreater(color.alpha(), 0)
            self.assertLess(color.alpha(), 255)
            brush7 = _to_qcolor(theme.brush7)
            self.assertLess(brush7.alpha(), 255)
        self.assertNotEqual(dark.brush4, light.brush4)

    def test_home_view_has_transparent_background_and_theme_rerender(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            view = PclHomeView(root)
            view._request_id = 'theme-test'
            content = HomeContent(
                '<StackPanel><local:MyCard>'
                '<StackPanel Margin="10"><TextBlock Text="主题测试" /></StackPanel>'
                '</local:MyCard></StackPanel>',
                'https://example.invalid/home.xaml',
                HomeMode.ONLINE,
            )
            view._on_content(content, 'theme-test')
            self.app.processEvents()
            self.assertIn(
                'PclHomeView { background: transparent', view.styleSheet()
            )
            card = view.findChild(PclCard)
            self.assertIsNotNone(card)
            before = QColor(card._card_bg)
            self.assertLess(before.alpha(), 255)
            view.set_light(not view._light)
            self.app.processEvents()
            card2 = view.findChild(PclCard)
            after = QColor(card2._card_bg)
            self.assertNotEqual(before.rgba(), after.rgba())
            self.assertLess(after.alpha(), 255)
            view.shutdown()
            view.deleteLater()

    def test_custom_card_background_and_container_backgrounds_apply(self):
        text = (
            '<StackPanel Background="#401E2929">'
            '<Grid Background="#33112233">'
            '<local:MyCard Background="#801E2929" CornerRadius="14">'
            '<StackPanel Margin="10"><TextBlock Text="自定义背景" /></StackPanel>'
            '</local:MyCard></Grid></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            view = render_document(parse_xaml(text), self._ctx(root))
        card = view.findChild(PclCard)
        self.assertIsNotNone(card)
        self.assertEqual(QColor(card._card_bg).alpha(), 128)
        styles = [w.styleSheet() for w in view.findChildren(QWidget)]
        self.assertTrue(any('#401E2929' in s for s in styles))
        self.assertTrue(any('#33112233' in s for s in styles))
        view.deleteLater()

    def test_custom_card_uses_rotating_chevron_and_height_animation(self):
        text = (
            '<local:MyCard Title="折叠卡片" CanSwap="True">'
            '<StackPanel Margin="10"><TextBlock Text="内容" /></StackPanel>'
            '</local:MyCard>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            view = render_document(parse_xaml(text), self._ctx(root))
            view.resize(520, 400)
            view.show()
            self.app.processEvents()
            card = view.findChild(PclCard)
            self.assertIsInstance(card._arrow, RotatingChevronButton)
            card._sync_min_height()
            self.app.processEvents()
            card.toggle()
            self.assertIsInstance(card._height_anim, HeightAnimation)
            card._stop_height_anim()
            view.close()
            view.deleteLater()

    def test_cache_warning_is_friendly_and_not_duplicated(self):
        raw = (
            "联网失败，已显示缓存：HTTPSConnectionPool("
            "host='wallpaper.p.kaphia.top', port=443): Max retries exceeded "
            "with url: / (Caused by NewConnectionError("
            "'<urllib3.connection.HTTPSConnection object at 0x1>'))"
        )
        with tempfile.TemporaryDirectory() as tmp:
            view = PclHomeView(Path(tmp))
            content = HomeContent(
                '<StackPanel><TextBlock Text="缓存内容" /></StackPanel>',
                'https://wallpaper.p.kaphia.top',
                HomeMode.PRESET,
                error=raw,
                from_cache=True,
            )
            view._request_id = 'cache-warning'
            view._on_content(content, 'cache-warning')
            self.app.processEvents()
            labels = [
                label.text() for label in view.findChildren(QLabel)
                if '已显示缓存' in label.text()
            ]
            self.assertEqual(len(labels), 1)
            text = labels[0]
            self.assertEqual(text.count('已显示缓存'), 1)
            self.assertNotIn('HTTPSConnectionPool', text)
            self.assertNotIn('urllib3', text)
            self.assertIn('无法连接到服务器', text)
            self.assertIn('wallpaper.p.kaphia.top', text)
            view.shutdown()
            view.deleteLater()

    def test_refresh_clears_stale_cache_warning_and_buttons(self):
        with tempfile.TemporaryDirectory() as tmp:
            view = PclHomeView(Path(tmp))
            cached = HomeContent(
                '<StackPanel><local:MyCard><StackPanel Margin="10">'
                '<TextBlock Text="旧缓存" /></StackPanel></local:MyCard>'
                '</StackPanel>',
                'https://example.invalid/home.xaml',
                HomeMode.ONLINE,
                error='联网失败，已显示缓存：无法连接到主页服务器',
                from_cache=True,
            )
            view._request_id = 'old'
            view._on_content(cached, 'old')
            self.app.processEvents()
            self.assertTrue(
                any('已显示缓存' in label.text()
                    for label in view.findChildren(QLabel))
            )
            view._service.load = lambda *_args, **_kwargs: None
            view.refresh()
            self.app.processEvents()
            self.assertEqual(view.findChildren(PclCard), [])
            self.assertFalse(
                any('已显示缓存' in label.text()
                    for label in view.findChildren(QLabel))
            )
            self.assertEqual(view._refresh_buttons, [])
            self.assertTrue(view._loading_overlay.is_loading())
            view.shutdown()
            view.deleteLater()

    def test_images_load_lazily_only_when_visible(self):
        class _TrackingLoader:
            def __init__(self):
                self.calls = []

            def load(self, source, callback, fallback='', base_dir=None):
                self.calls.append(source)
                callback(QPixmap())

            def __getattr__(self, _name):
                return lambda *_args, **_kwargs: None

        loader = _TrackingLoader()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = RenderContext(
                theme=HomeTheme.for_light(False),
                image_loader=loader,
                base_dir=root,
                cache_dir=root,
            )
            from ui.pcl_home.renderer import AsyncImageLabel
            parent = QWidget()
            from PySide6.QtWidgets import QVBoxLayout
            layout = QVBoxLayout(parent)
            label = AsyncImageLabel(
                ctx,
                parse_xaml(
                    '<local:MyImage '
                    'Source="https://example.invalid/lazy.png" />'
                ).content_children()[0],
            )
            layout.addWidget(label)
            self.assertEqual(loader.calls, [])
            parent.show()
            self.app.processEvents()
            self.assertIn('https://example.invalid/lazy.png', loader.calls)
            parent.close()
            parent.deleteLater()

    def test_page_switch_event_routes_to_download_sections(self):
        class _Host(QWidget):
            def __init__(self):
                super().__init__()
                self.sections = []

            def show_download_section(self, section):
                self.sections.append(section)

        with tempfile.TemporaryDirectory() as tmp:
            host = _Host()
            view = PclHomeView(Path(tmp), host)
            view._handle_page_event('1', 'mod')
            view._handle_page_event('1', '1')
            self.assertEqual(host.sections, ['mod', 'available'])
            view.shutdown()
            view.deleteLater()
            host.deleteLater()

    def test_buttons_have_subtle_visual_hierarchy(self):
        text = (
            '<StackPanel>'
            '<local:MyButton Text="普通" />'
            '<local:MyButton Text="主要" ColorType="Highlight" />'
            '<local:MyIconTextButton Text="图标" '
            'Logo="M2 2 L22 2 L22 22 Z" />'
            '<local:MyTextButton Text="链接" />'
            '</StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            view = render_document(parse_xaml(text), self._ctx(root))
        buttons = {b.text(): b.styleSheet() for b in view.findChildren(QPushButton)}
        self.assertIn('background: rgba(255, 255, 255, 0.07)', buttons['普通'])
        self.assertIn('border: 1px solid', buttons['普通'])
        self.assertIn('background: rgba(136, 221, 221, 0.18)', buttons['主要'])
        self.assertIn('border: 1px solid', buttons['图标'])
        self.assertIn('background: transparent', buttons['链接'])
        self.assertNotEqual(buttons['普通'], buttons['主要'])
        view.deleteLater()

    def test_svg_logo_and_path_render_without_qtsvg(self):
        text = (
            '<StackPanel>'
            '<local:MyIconTextButton Text="刷新" '
            'Logo="M2 2 L22 2 L22 22 L2 22 Z" EventType="刷新页面" />'
            '<Path Data="M1 1 L10 1 L10 10 Z" Width="12" Height="12" '
            'Fill="{DynamicResource ColorBrush8}" />'
            '</StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            view = render_document(parse_xaml(text), self._ctx(root))
        button = next(
            b for b in view.findChildren(QPushButton) if b.text() == '刷新'
        )
        self.assertFalse(button.icon().isNull())
        paths = view.findChildren(SvgPathWidget)
        self.assertEqual(len(paths), 1)
        self.assertFalse(paths[0]._path.isEmpty())
        view.deleteLater()


if __name__ == '__main__':
    unittest.main()
