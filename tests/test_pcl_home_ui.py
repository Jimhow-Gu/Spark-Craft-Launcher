"""PCL homepage renderer and settings widget tests."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import (
    QApplication, QFrame, QGridLayout, QLabel, QTabWidget, QTextBrowser,
    QWidget,
)
from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QColor, QPixmap

from ui.pcl_home.images import (
    MAX_CONCURRENT_IMAGE_DOWNLOADS, ImageLoader,
)
from ui.pcl_home.renderer import (
    AsyncImageLabel, HomeTheme, PclCard, PclLabel, PclViewbox, RenderContext,
    _all_events, _child_alignment, _thickness, render_document,
)
from ui.pcl_home.service import HomeContent, HomeMode, HomeSettings
from ui.pcl_home.settings_widget import HomeSettingsWidget
from ui.pcl_home.view import PclHomeView
from ui.pcl_home.xaml import XNode, parse_xaml


SAMPLE = '''
<local:MyCard Title="卡片" CanSwap="True">
  <StackPanel Margin="25,40,23,15">
    <TextBlock Text="第一行" FontSize="13" />
    <Grid>
      <Grid.ColumnDefinitions>
        <ColumnDefinition Width="*" />
        <ColumnDefinition Width="2*" />
      </Grid.ColumnDefinitions>
      <TextBlock Grid.Column="0" Text="左" />
      <local:MyButton Grid.Column="1" Text="按钮"
                      EventType="打开网页"
                      EventData="https://example.com" />
    </Grid>
  </StackPanel>
</local:MyCard>
'''


class _Config:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value, auto_save=True):
        self.data[key] = value

    def save(self):
        pass


class RendererTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_render_document_and_collapsed_card(self):
        root = parse_xaml(SAMPLE)
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp),
                cache_dir=Path(tmp),
            )
            view = render_document(root, ctx)
        cards = view.findChildren(PclCard)
        self.assertEqual(len(cards), 1)
        card = cards[0]
        self.assertTrue(card._can_swap)
        card.toggle()
        self.assertEqual(card.maximumHeight(), 40)
        card.toggle()
        self.assertEqual(card.maximumHeight(), 16777215)
        view.deleteLater()

    def test_light_theme_has_dark_text(self):
        dark = HomeTheme.for_light(False)
        light = HomeTheme.for_light(True)
        self.assertGreater(
            QColor(dark.text).lightness(),
            QColor(light.text).lightness(),
        )
        self.assertNotEqual(light.card_bg, dark.card_bg)

    def test_tabcontrol_renders_single_active_tab(self):
        text = '''
        <StackPanel>
          <TabControl SelectedIndex="1">
            <TabItem Header="A"><TextBlock Text="AAA" /></TabItem>
            <TabItem Header="B"><TextBlock Text="BBB" /></TabItem>
          </TabControl>
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        tab = view.findChild(QTabWidget)
        self.assertIsNotNone(tab)
        self.assertEqual(tab.count(), 2)
        self.assertEqual(tab.currentIndex(), 1)
        first = [x.text() for x in tab.widget(0).findChildren(QLabel)]
        second = [x.text() for x in tab.widget(1).findChildren(QLabel)]
        self.assertIn('AAA', first)
        self.assertIn('BBB', second)
        view.deleteLater()

    def test_uniform_grid_uses_fixed_columns(self):
        text = '''
        <StackPanel>
          <UniformGrid Columns="2" Margin="0,0,0,8">
            <TextBlock Text="甲" />
            <TextBlock Text="乙" />
            <TextBlock Text="丙" />
            <TextBlock Text="丁" />
          </UniformGrid>
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        grids = [
            layout for layout in view.findChildren(QGridLayout)
            if layout.count() == 4
        ]
        self.assertEqual(len(grids), 1)
        grid = grids[0]
        for row, column in ((0, 0), (0, 1), (1, 0), (1, 1)):
            self.assertIsNotNone(grid.itemAtPosition(row, column))
        view.deleteLater()

    def test_two_value_thickness_is_horizontal_vertical(self):
        self.assertEqual(_thickness('4,2'), (4, 2, 4, 2))
        self.assertEqual(_thickness('1'), (1, 1, 1, 1))
        self.assertEqual(_thickness('0,10,0,5'), (0, 10, 0, 5))
        # 负 Margin 只用于判断覆盖方向，实际布局仍按 0 处理。
        self.assertEqual(_thickness('-6,451,0,-0'), (0, 451, 0, 0))

    def test_textblock_defaults_to_top_alignment(self):
        text = '''
        <StackPanel>
          <TextBlock Text="默认顶部" />
          <TextBlock Text="显式居中" VerticalAlignment="Center" />
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        labels = {label.text(): label for label in view.findChildren(QLabel)}
        self.assertTrue(
            labels['默认顶部'].alignment() & Qt.AlignTop
        )
        self.assertFalse(
            labels['默认顶部'].alignment() & Qt.AlignVCenter
        )
        self.assertTrue(
            labels['显式居中'].alignment() & Qt.AlignVCenter
        )
        view.deleteLater()

    def test_textblock_wraps_only_when_requested(self):
        text = '''
        <StackPanel>
          <TextBlock Text="默认不换行" />
          <TextBlock Text="显式换行" TextWrapping="Wrap" />
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        labels = {label.text(): label for label in view.findChildren(QLabel)}
        self.assertFalse(labels['默认不换行'].wordWrap())
        self.assertTrue(labels['显式换行'].wordWrap())
        self.assertEqual(
            labels['默认不换行'].minimumSizeHint().width(), 0
        )
        view.deleteLater()

    def test_long_nowrap_text_does_not_expand_page_width(self):
        text = (
            '<StackPanel><TextBlock Text="'
            + '这是一段很长而且没有设置换行的文字。' * 20
            + '" /></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(360, 300)
            view.layout().activate()
            self.app.processEvents()
            self.assertLessEqual(view.width(), 360)
        view.deleteLater()

    def test_long_wrap_description_shrinks_with_wrap_panel(self):
        text = (
            '<StackPanel><WrapPanel>'
            '<StackPanel><TextBlock TextWrapping="Wrap" Text="'
            + '很长的介绍文字，用来验证换行与宽度自适应。' * 80
            + '"/></StackPanel>'
            '<WrapPanel><local:MyButton Text="下载图片"/></WrapPanel>'
            '</WrapPanel></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(1100, 800)
            view.show()
            self.app.processEvents()
            view.layout().activate()
            self.app.processEvents()
            label = next(
                item for item in view.findChildren(PclLabel)
                if getattr(item, '_clamp_source', '')
            )
            wide = label.width()
            self.assertGreater(wide, 800)
            view.resize(760, 800)
            self.app.processEvents()
            view.layout().activate()
            self.app.processEvents()
            self.assertLess(label.width(), wide)
            self.assertLessEqual(
                label.mapTo(view, label.rect().topRight()).x(),
                view.width(),
            )
            self.assertLessEqual(view.minimumSizeHint().width(), 760)
            view.hide()
        view.deleteLater()

    def test_wrapped_text_size_hint_uses_natural_width_not_20_chars(self):
        from PySide6.QtGui import QFont
        label = PclLabel()
        label.setWordWrap(True)
        label.setTextFormat(Qt.PlainText)
        font = QFont()
        font.setPixelSize(14)
        label.setFont(font)
        text = '再按一次刷新，也许会有不同的回声。'
        label.setText(text)
        hint = label.sizeHint()
        natural = label.fontMetrics().horizontalAdvance(text)
        # QLabel 默认会把换行 sizeHint 宽度限制在约 20 个字符宽，导致
        # 实际能单行显示的回声洞文本被算成两行并在下方留白。
        self.assertEqual(hint.width(), natural)
        self.assertEqual(hint.height(), label.heightForWidth(hint.width()))
        self.assertLessEqual(hint.height(), label.fontMetrics().height() + 2)
        label.deleteLater()

    def test_border_padding_is_applied(self):
        text = '''
        <Border Padding="12,8">
          <TextBlock Text="内边距" />
        </Border>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        frame = view.findChild(QFrame)
        self.assertIsNotNone(frame)
        margins = frame.layout().contentsMargins()
        self.assertEqual(
            (margins.left(), margins.top(), margins.right(), margins.bottom()),
            (12, 8, 12, 8),
        )
        view.deleteLater()

    def test_nested_custom_events_are_parsed(self):
        text = """
        <local:MyButton Text="上一张">
          <local:CustomEventService.Events>
            <local:CustomEventCollection>
              <local:CustomEvent Type="修改变量" Data="Page|Collapsed|-" />
              <local:CustomEvent Type="刷新页面" Data="-" />
            </local:CustomEventCollection>
          </local:CustomEventService.Events>
        </local:MyButton>
        """
        root = parse_xaml(text)
        button = next(
            node for node in root.children if node.name == 'MyButton'
        )
        self.assertEqual(
            _all_events(button),
            [('修改变量', 'Page|Collapsed|-'), ('刷新页面', '-')],
        )

    def test_variable_alignment_resolves_for_grid_children(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            node = XNode(
                'Grid',
                {'HorizontalAlignment': '{variable:Align:Stretch}'},
            )
            align = _child_alignment(node, ctx)
            self.assertFalse(bool(align & Qt.AlignLeft))
        loader = ctx.image_loader
        loader.nam.deleteLater()

    def test_variable_visibility_hides_margin_wrapper(self):
        text = '''
        <StackPanel>
          <StackPanel Visibility="{variable:HidePanel:Collapsed}" Margin="5">
            <TextBlock Text="不应显示" />
          </StackPanel>
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        label = next(
            label for label in view.findChildren(QLabel)
            if label.text() == '不应显示'
        )
        self.assertTrue(label.parentWidget().isHidden())
        self.assertFalse(label.isVisible())
        view.deleteLater()

    def test_multichild_card_uses_overlay_grid(self):
        text = '''
        <local:MyCard>
          <Border Height="40" Background="#FF0000" />
          <TextBlock Text="叠在卡片上的标题" Margin="10,5,0,0" />
        </local:MyCard>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        card = view.findChild(PclCard)
        self.assertIsNotNone(card)
        self.assertIsInstance(card._content.layout(), QGridLayout)
        self.assertTrue(
            any(
                label.text() == '叠在卡片上的标题'
                for label in card.findChildren(QLabel)
            )
        )
        view.deleteLater()

    def test_viewbox_scales_content_to_available_width(self):
        text = '''
        <Viewbox>
          <Border Width="600" Height="100" Background="#FF0000" />
        </Viewbox>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(300, 300)
            view.show()
            self.app.processEvents()
            box = view.findChild(PclViewbox)
            self.assertIsNotNone(box)
            self.assertLess(box._proxy.scale(), 1.0)
            self.assertLess(box.height(), 100)
        view.deleteLater()

    def test_root_height_uses_current_width_not_narrow_size_hint(self):
        boxes = ''.join(
            f'<Border Width="100" Height="100" Background="#FF0000" />'
            for _ in range(9)
        )
        text = f'<StackPanel><WrapPanel>{boxes}</WrapPanel></StackPanel>'
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(330, 500)
            view.layout().activate()
            self.app.processEvents()
            expected = view.layout().heightForWidth(view.width())
            self.assertEqual(view.minimumHeight(), expected)
            self.assertGreaterEqual(expected, 300)
        view.deleteLater()

    def test_named_static_resource_style_is_applied(self):
        text = '''
        <StackPanel>
          <StackPanel.Resources>
            <Style x:Key="H2" TargetType="TextBlock">
              <Setter Property="FontSize" Value="30" />
              <Setter Property="Foreground" Value="#FF0000" />
            </Style>
          </StackPanel.Resources>
          <TextBlock Style="{StaticResource H2}" Text="标题" />
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        labels = view.findChildren(QLabel)
        styled = [x for x in labels if x.text() == '标题']
        self.assertTrue(styled)
        self.assertEqual(styled[0].font().pixelSize(), 30)
        view.deleteLater()

    def test_static_resource_values_resolve_in_attributes(self):
        text = '''
        <StackPanel>
          <StackPanel.Resources>
            <sys:String x:Key="Pic">https://example.invalid/p.png</sys:String>
            <sys:String x:Key="Words">资源文本</sys:String>
          </StackPanel.Resources>
          <local:MyImage Source="{StaticResource Pic}" />
          <TextBlock Text="{StaticResource Words}" />
        </StackPanel>
        '''
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        images = view.findChildren(AsyncImageLabel)
        self.assertTrue(images)
        self.assertEqual(
            images[0].node.attr('Source'),
            'https://example.invalid/p.png',
        )
        self.assertIn(
            '资源文本',
            [label.text() for label in view.findChildren(QLabel)],
        )
        view.deleteLater()

    def test_rich_text_link_event_payload_keeps_ampersand(self):
        text = '''
        <FlowDocument><Paragraph>
          <local:MyTextButton Text="Wiki" EventType="打开网页"
              EventData="https://example.com/?a=1&amp;b=2" />
        </Paragraph></FlowDocument>
        '''
        events = []
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
                event_handler=lambda t, d, _s: events.append((t, d)),
            )
            view = render_document(parse_xaml(text), ctx)
            browser = view.findChild(QTextBrowser)
            import re
            href = re.search(
                r'scl-event://event/[A-Za-z0-9_\-=]+',
                browser.document().toHtml(),
            ).group(0)
            browser._on_anchor(QUrl(href))
        self.assertEqual(
            events,
            [('打开网页', 'https://example.com/?a=1&b=2')],
        )
        view.deleteLater()

    def test_image_has_placeholder_before_load(self):
        class _IdleLoader:
            def load(self, *_args, **_kwargs):
                return None

            def __getattr__(self, _name):
                return lambda *_args, **_kwargs: None

        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=_IdleLoader(),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            label = AsyncImageLabel(
                ctx, XNode('Image', {'Source': 'https://example.invalid/x.jpg'})
            )
            label.resize(200, 100)
            image = label.grab().toImage()
            self.assertEqual(image.width(), 200)
            self.assertGreaterEqual(image.height(), 100)
            center = image.pixelColor(100, 50)
            self.assertGreater(center.alpha(), 0)
            label.deleteLater()

    def test_sync_image_load_does_not_create_top_level_flash(self):
        with tempfile.TemporaryDirectory() as tmp:
            loader = ImageLoader(Path(tmp) / 'images')
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=loader,
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            label = AsyncImageLabel(
                ctx,
                XNode(
                    'Image',
                    {'Source': 'pack://application:,,,/images/Blocks/Grass.png'},
                ),
            )
            # 内置图片会同步回调；控件尚未加入布局时不能 show()，否则
            # 会闪出一个独立的空白顶层窗口。
            self.assertFalse(label.isVisible())
            self.assertIsNone(label.parentWidget())
            label.deleteLater()
            loader.nam.deleteLater()

    def test_builtin_block_assets_are_resolved_case_insensitively(self):
        with tempfile.TemporaryDirectory() as tmp:
            loader = ImageLoader(Path(tmp) / 'images')
            self.assertIsNotNone(loader._asset('Cobblestone.png'))
            self.assertIsNotNone(loader._asset('Grass.png'))
            self.assertIsNone(loader._asset('NoSuchBlock.png'))
            loader.nam.deleteLater()

    def test_refresh_shows_busy_button_and_refresh_overlay(self):
        text = (
            '<StackPanel><local:MyButton Text="刷新" '
            'EventType="刷新页面" EventData="-"/></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            view = PclHomeView(Path(tmp))
            view._request_id = 'refresh-test'
            view._on_content(
                HomeContent(text, 'https://example.invalid/x.xaml',
                            HomeMode.ONLINE),
                'refresh-test',
            )
            self.app.processEvents()
            self.assertEqual(len(view._refresh_buttons), 1)
            load_calls = []
            view._service.load = (
                lambda *_args, **kwargs: load_calls.append(kwargs)
            )
            view.refresh()
            self.app.processEvents()
            self.assertEqual(load_calls[0].get('force'), True)
            # 刷新时清空旧页面，避免旧按钮卡在“刷新中…”和旧缓存提示残留。
            self.assertEqual(view._refresh_buttons, [])
            self.assertEqual(view.findChildren(PclCard), [])
            self.assertEqual(view._loading_overlay._mode, 'loading')
            self.assertIn(
                '正在刷新主页', view._loading_overlay.status_label.text()
            )
            view.shutdown()
            view.deleteLater()

    def test_container_margin_is_applied_once(self):
        text = (
            '<StackPanel Margin="12,20,12,6">'
            '<TextBlock Text="单次边距" /></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(500, 200)
            view.show()
            self.app.processEvents()
            label = next(
                x for x in view.findChildren(PclLabel)
                if x.text() == '单次边距'
            )
            pos = label.mapTo(view, label.rect().topLeft())
            self.assertEqual((pos.x(), pos.y()), (12, 20))
            view.deleteLater()

    def test_builtin_cave_refresh_button_only_updates_body_text(self):
        from PySide6.QtWidgets import QPushButton
        from ui.pcl_home.presets import by_key
        from ui.pcl_home.xaml import DEFAULT_CAVES
        with tempfile.TemporaryDirectory() as tmp:
            view = PclHomeView(Path(tmp))
            view.resize(900, 360)
            view.show()
            self.app.processEvents()
            content = HomeContent(
                by_key('cave').builtin_xaml, 'preset:cave',
                HomeMode.PRESET,
            )
            view._request_id = 'cave'
            view._on_content(content, 'cave')
            self.app.processEvents()
            card = view.findChild(PclCard)
            self.assertIsNotNone(card)
            body = next(
                label for label in view.findChildren(PclLabel)
                if label.text() in DEFAULT_CAVES
            )
            self.assertIs(view._builtin_text_label, body)
            pos = body.mapTo(card, body.rect().topLeft())
            self.assertEqual((pos.x(), pos.y()), (25, 38))
            # 标题与正文不再出现成倍叠加的空白间距。
            self.assertLessEqual(card.height(), 80)
            button = next(
                btn for btn in view.findChildren(QPushButton)
                if btn.toolTip() == '换一条回声'
            )
            button_pos = button.mapTo(card, button.rect().topLeft())
            self.assertGreater(button_pos.x(), card.width() - 60)
            self.assertLess(button_pos.y(), 20)
            # 刷新按钮不应带显眼的方块底板/边框。
            self.assertIn('background: transparent', button.styleSheet())
            self.assertIn('border: none', button.styleSheet())
            before = body.text()
            load_calls = []
            view._service.load = (
                lambda *_args, **kwargs: load_calls.append(kwargs)
            )
            mode_before = view._loading_overlay._mode
            button.click()
            self.app.processEvents()
            after = view._builtin_text_label.text()
            self.assertNotEqual(before, after)
            self.assertIn(after, DEFAULT_CAVES)
            self.assertEqual(load_calls, [])
            self.assertEqual(view._loading_overlay._mode, mode_before)
            self.assertNotEqual(view._loading_overlay._mode, 'loading')
            # 主题切换重绘时保留当前刷出来的正文。
            view.set_light(not view._light)
            self.app.processEvents()
            self.assertEqual(view._builtin_text_label.text(), after)
            view.shutdown()
            view.deleteLater()

    def test_clamped_text_collapse_reclaims_card_and_root_height(self):
        from PySide6.QtCore import Qt
        from PySide6.QtTest import QTest
        text = (
            '<StackPanel><local:MyCard Title="长文本卡片"><WrapPanel>'
            '<StackPanel><TextBlock TextWrapping="Wrap" Text="'
            + '很长的介绍文字，用来自动折叠并在收起后回收空白。' * 80
            + '"/></StackPanel></WrapPanel></local:MyCard></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(900, 500)
            view.show()
            self.app.processEvents()
            self.app.processEvents()
            card = view.findChild(PclCard)
            label = next(
                item for item in view.findChildren(PclLabel)
                if getattr(item, '_clamp_source', '')
            )
            expanded_min = card.minimumHeight()
            self.assertGreater(expanded_min, 150)
            QTest.mouseClick(label, Qt.LeftButton)
            self.app.processEvents()
            self.app.processEvents()
            self.assertFalse(label._clamp_expanded)
            self.assertLessEqual(label.height(), 60)
            # 收起后卡片最小高度与根容器高度都必须回收，不能保留展开时的空白。
            self.assertLess(card.minimumHeight(), 120)
            self.assertLess(card.height(), 120)
            self.assertLess(view.minimumHeight(), expanded_min)
            view.hide()
        view.deleteLater()

    def test_swap_card_collapse_animation_reclaims_root_height(self):
        import time
        text = (
            '<StackPanel><local:MyCard Title="动画卡片" CanSwap="True">'
            '<StackPanel><TextBlock Text="正文" Height="220" /></StackPanel>'
            '</local:MyCard></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=ImageLoader(Path(tmp) / 'images'),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
            view.resize(600, 500)
            view.show()
            self.app.processEvents()
            self.app.processEvents()
            card = view.findChild(PclCard)
            expanded_root = view.minimumHeight()
            self.assertGreaterEqual(expanded_root, 220)
            card.toggle()
            end = time.time() + 0.35
            while time.time() < end:
                self.app.processEvents()
                time.sleep(0.01)
            self.assertTrue(card._collapsed)
            self.assertEqual(card.height(), PclCard.COLLAPSED_HEIGHT)
            self.assertEqual(card.minimumHeight(), PclCard.COLLAPSED_HEIGHT)
            self.assertLess(view.minimumHeight(), expanded_root)
            view.hide()
        view.deleteLater()

    def test_cached_content_is_rendered_with_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            view = PclHomeView(Path(tmp))
            content = HomeContent(
                SAMPLE, 'https://example.invalid/home.xaml',
                HomeMode.ONLINE, error='联网失败，已显示缓存',
                from_cache=True,
            )
            view._request_id = 'test'
            view._on_content(content, 'test')
            self.assertEqual(len(view.findChildren(PclCard)), 1)
            self.app.processEvents()
            view.shutdown()
            view.deleteLater()


class ImageLoaderQueueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _loader(self, tmp):
        # 不注册 cleanup：loader 被回收时会连同 QNetworkAccessManager
        # 一起销毁，延迟到 cleanup 再访问会得到已删除的 C++ 对象。
        return ImageLoader(Path(tmp) / 'images')

    def test_duplicate_urls_share_one_download(self):
        with tempfile.TemporaryDirectory() as tmp:
            loader = self._loader(tmp)
            started = []
            loader._download = (
                lambda url, fallback, base_dir: started.append(url)
            )
            results = []
            url = 'https://example.invalid/icon.png'
            for _ in range(4):
                loader.load(url, results.append)
            self.assertEqual(started, [url])
            self.assertEqual(loader._active, 1)
            self.assertEqual(len(loader._pending[url]), 4)
            self.assertEqual(results, [])

    def test_download_queue_is_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            loader = self._loader(tmp)
            started = []
            loader._download = (
                lambda url, fallback, base_dir: started.append(url)
            )
            for index in range(8):
                loader.load(
                    f'https://example.invalid/{index}.png', lambda _pm: None
                )
            self.assertEqual(
                len(started), MAX_CONCURRENT_IMAGE_DOWNLOADS
            )
            self.assertEqual(
                len(loader._queue),
                8 - MAX_CONCURRENT_IMAGE_DOWNLOADS,
            )
            self.assertEqual(loader._active, MAX_CONCURRENT_IMAGE_DOWNLOADS)

    def test_cached_image_skips_network(self):
        with tempfile.TemporaryDirectory() as tmp:
            loader = self._loader(tmp)
            url = 'https://example.invalid/cached.png'
            pixmap = QPixmap(8, 8)
            pixmap.fill(QColor('#123456'))
            cache = loader._cache_path(url)
            self.assertTrue(pixmap.save(str(cache), 'PNG'))

            def fail(*_args):
                raise AssertionError('cache hit must not download')

            loader._download = fail
            results = []
            loader.load(url, results.append)
            self.assertEqual(len(results), 1)
            self.assertFalse(results[0].isNull())


class SettingsWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_four_modes_and_preset_list(self):
        config = _Config({
            'homepage_mode': 'preset',
            'homepage_preset': 'minecraft_news',
            'homepage_online_url': 'https://example.com/home.xaml',
        })
        widget = HomeSettingsWidget('.', config)
        self.assertEqual(len(widget._mode_buttons), 4)
        self.assertEqual(widget.preset_combo.count(), 18)
        widget._mode_buttons[HomeMode.LOCAL].setChecked(True)
        self.assertTrue(widget.local_panel.isVisibleTo(widget))
        self.assertFalse(widget.preset_panel.isVisibleTo(widget))
        settings = widget.settings()
        self.assertEqual(settings.mode, HomeMode.LOCAL)
        self.assertEqual(config.data['homepage_mode'], 'local')
        widget._mode_buttons[HomeMode.ONLINE].setChecked(True)
        widget.url_edit.setText('https://example.org/a.xaml')
        widget._emit_changed()
        self.assertEqual(
            config.data['homepage_online_url'],
            'https://example.org/a.xaml',
        )
        refreshes = []
        widget.refresh_requested.connect(lambda: refreshes.append(True))
        self.assertTrue(widget.online_refresh_btn.isVisibleTo(widget))
        widget.online_refresh_btn.click()
        widget._mode_buttons[HomeMode.PRESET].setChecked(True)
        self.assertTrue(widget.preset_refresh_btn.isVisibleTo(widget))
        widget.preset_refresh_btn.click()
        self.assertEqual(refreshes, [True, True])
        widget.deleteLater()

    def test_legacy_preset_alias_maps_to_mcnews(self):
        config = _Config({'homepage_preset': 'minecraft_news'})
        widget = HomeSettingsWidget('.', config)
        self.assertEqual(widget.preset_combo.currentData(), 'mcnews')
        widget.deleteLater()


class _FakeNews(QWidget):
    def __init__(self):
        super().__init__()
        self.mode = ''
        self.show_calls = []

    def apply_homepage_mode(self, mode):
        self.mode = mode

    def show_news_home(self, force=False):
        self.show_calls.append(bool(force))

    def set_light(self, _light):
        pass

    def shutdown(self):
        pass


class _FakePcl(QWidget):
    def __init__(self):
        super().__init__()
        self.loaded = None

    def load(self, settings):
        self.loaded = settings

    def refresh(self):
        pass

    def set_light(self, _light):
        pass

    def shutdown(self):
        pass


class HostRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_mcnews_uses_news_and_other_modes_use_pcl_view(self):
        from ui.pages.pcl_home_host import PclHomeHost
        host = PclHomeHost()
        news = _FakeNews()
        pcl = _FakePcl()
        host._stack.addWidget(news)
        host._stack.addWidget(pcl)
        host._news_page = news
        host._pcl_view = pcl

        host.apply_homepage_settings(
            HomeSettings(mode=HomeMode.PRESET, preset='mcnews')
        )
        self.assertIs(host._stack.currentWidget(), news)
        self.assertEqual(news.mode, 'preset')

        host.apply_homepage_settings(
            HomeSettings(mode=HomeMode.PRESET, preset='cave')
        )
        self.assertIs(host._stack.currentWidget(), pcl)
        self.assertEqual(pcl.loaded.preset, 'cave')

        host.apply_homepage_settings(HomeSettings(mode=HomeMode.BLANK))
        self.assertIs(host._stack.currentWidget(), host._blank)
        host.shutdown()
        host.deleteLater()

    def test_refresh_current_forces_news_and_pcl_refresh(self):
        from ui.pages.pcl_home_host import PclHomeHost
        host = PclHomeHost()
        news = _FakeNews()
        pcl = _FakePcl()
        refreshed = []
        pcl.refresh = lambda: refreshed.append(True)
        host._stack.addWidget(news)
        host._stack.addWidget(pcl)
        host._news_page = news
        host._pcl_view = pcl

        host.apply_homepage_settings(
            HomeSettings(mode=HomeMode.PRESET, preset='mcnews')
        )
        host.refresh_current()
        self.assertEqual(news.show_calls[-1], True)

        # 普通导航回主页不应强制重新联网。
        from unittest.mock import patch
        with patch(
            'ui.pages.pcl_home_host.settings_from_config',
            return_value=HomeSettings(
                mode=HomeMode.PRESET, preset='mcnews'
            ),
        ):
            host.show_news_home()
        self.assertEqual(news.show_calls[-1], False)

        host.apply_homepage_settings(
            HomeSettings(mode=HomeMode.PRESET, preset='cave')
        )
        host.refresh_current()
        self.assertEqual(refreshed, [True])
        host.shutdown()
        host.deleteLater()

    def test_refresh_current_builds_homepage_when_not_created_yet(self):
        from unittest.mock import patch
        from ui.pages.pcl_home_host import PclHomeHost
        host = PclHomeHost()
        news = _FakeNews()
        pcl = _FakePcl()
        refreshed = []
        pcl.refresh = lambda: refreshed.append(True)
        host._stack.addWidget(news)
        host._stack.addWidget(pcl)
        host._news_page = news
        host._pcl_view = pcl
        # 当前仍是初始 blank 页时，设置里的“刷新主页”也要按配置加载。
        self.assertIs(host._stack.currentWidget(), host._blank)
        with patch(
            'ui.pages.pcl_home_host.settings_from_config',
            return_value=HomeSettings(
                mode=HomeMode.PRESET, preset='cave'
            ),
        ):
            host.refresh_current()
        self.assertEqual(pcl.loaded.preset, 'cave')
        self.assertEqual(refreshed, [True])
        host.shutdown()
        host.deleteLater()


if __name__ == '__main__':
    unittest.main()
