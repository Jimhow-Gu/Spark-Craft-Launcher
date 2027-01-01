"""Launcher smoothness: cached image scaling, baked opacity and paused overlays."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QBuffer, QIODevice, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QStackedWidget, QWidget

from ui.pcl_home.images import ImageLoader
from ui.pcl_home.renderer import (
    AsyncImageLabel, HomeTheme, ImageBackgroundFrame, RenderContext,
    render_document,
)
from ui.pcl_home.xaml import XNode, parse_xaml
from ui.widgets.background_widget import BackgroundWidget
from ui.widgets.fireworks_effect import TitleFireworksOverlay
from ui.widgets.news_visuals import NewsImageLabel
from ui.widgets.snow_effect import SnowOverlay


class _NullImages:
    def load(self, source, callback, fallback='', base_dir=None):
        callback(QPixmap())

    def __getattr__(self, _name):
        return lambda *_args, **_kwargs: None


class SmoothnessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_border_background_opacity_is_baked_without_graphics_effect(self):
        text = (
            '<StackPanel><Border Background="Black" Opacity="0.4" '
            'Height="50" /></StackPanel>'
        )
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(), image_loader=_NullImages(),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            view = render_document(parse_xaml(text), ctx)
        frame = view.findChild(QFrame)
        self.assertIsNotNone(frame)
        self.assertTrue(frame.property('_opacity_baked'))
        self.assertIsNone(frame.graphicsEffect())
        self.assertIn('rgba(0,0,0,0.400)', frame.styleSheet())
        view.deleteLater()

    def test_async_image_uses_cached_scaled_pixmap(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(), image_loader=_NullImages(),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            label = AsyncImageLabel(
                ctx, XNode('Image', {'Source': 'x.png'})
            )
            label.resize(200, 100)
            source = QPixmap(400, 200)
            source.fill(QColor('#336699'))
            label._on_image(source)
            label.grab()
            first_key = label._scaled_key
            first_pixmap = label._scaled_pixmap
            self.assertIsNotNone(first_key)
            self.assertFalse(first_pixmap.isNull())
            label.grab()
            self.assertEqual(label._scaled_key, first_key)
            self.assertEqual(
                label._scaled_pixmap.cacheKey(), first_pixmap.cacheKey()
            )
            label.resize(300, 150)
            label.grab()
            self.assertNotEqual(label._scaled_key, first_key)
            label.deleteLater()

    def test_background_image_frame_caches_scaled_background(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = RenderContext(
                theme=HomeTheme(), image_loader=_NullImages(),
                base_dir=Path(tmp), cache_dir=Path(tmp),
            )
            frame = ImageBackgroundFrame(
                ctx, 'x.png', 8, '#ffffff', 1
            )
            frame.resize(200, 100)
            source = QPixmap(400, 200)
            source.fill(QColor('#224466'))
            frame._on_image(source)
            frame.grab()
            key = frame._scaled_key
            self.assertIsNotNone(key)
            frame.grab()
            self.assertEqual(frame._scaled_key, key)
            frame.resize(260, 130)
            frame.grab()
            self.assertNotEqual(frame._scaled_key, key)
            frame.deleteLater()

    def test_news_image_label_caches_painted_pixmap(self):
        label = NewsImageLabel()
        label.resize(240, 120)
        source = QPixmap(600, 300)
        source.fill(QColor('#445566'))
        label.set_source(source)
        label.grab()
        first_key = label._paint_key
        first_cache = label._paint_cache
        self.assertIsNotNone(first_key)
        self.assertFalse(first_cache.isNull())
        label.grab()
        self.assertEqual(label._paint_key, first_key)
        self.assertEqual(
            label._paint_cache.cacheKey(), first_cache.cacheKey()
        )
        label.deleteLater()

    def test_static_background_auto_scaling_is_cached(self):
        widget = BackgroundWidget()
        widget.resize(240, 160)
        source = QPixmap(480, 320)
        source.fill(QColor('#112233'))
        first = widget._static_auto_pixmap(source, QSize(240, 160))
        second = widget._static_auto_pixmap(source, QSize(240, 160))
        self.assertFalse(first.isNull())
        self.assertEqual(first.cacheKey(), second.cacheKey())
        self.assertEqual(
            widget._auto_key, (source.cacheKey(), 240, 160)
        )
        widget.deleteLater()

    def test_snow_and_fireworks_interaction_pause_api(self):
        for overlay_cls in (SnowOverlay, TitleFireworksOverlay):
            overlay = overlay_cls()
            overlay.resize(320, 200)
            overlay.show()
            overlay.set_active(True)
            self.app.processEvents()
            self.assertTrue(overlay._timer.isActive())
            overlay.set_interaction_paused(True)
            self.assertFalse(overlay._timer.isActive())
            overlay.set_interaction_paused(False)
            self.assertTrue(overlay._timer.isActive())
            overlay.set_active(False)
            overlay.close()
            overlay.deleteLater()

    def test_background_pause_lets_existing_particles_finish(self):
        import time
        from ui.widgets.fireworks_effect import TitleFireworksOverlay
        from ui.widgets.snow_effect import SnowOverlay

        snow = SnowOverlay()
        snow.resize(420, 300)
        snow.show()
        snow.set_active(True)
        self.app.processEvents()
        flake = snow._flakes[0]
        flake.y = 80.0
        flake.speed = 30.0
        snow._flakes = [flake]
        snow.set_paused(True)
        # 后台暂停后不再生成新雪花，但已落下的继续。
        self.assertTrue(snow._timer.isActive())
        snow._last_time = time.monotonic() - 0.05
        snow._tick()
        self.assertGreater(flake.y, 80.0)
        flake.y = snow.height() + 80.0
        snow._tick()
        self.assertEqual(snow._flakes, [])
        self.assertFalse(snow._timer.isActive())
        self.assertFalse(snow.isVisible())
        self.assertTrue(snow.is_active())
        snow.set_paused(False)
        self.assertTrue(snow.isVisible())
        self.assertTrue(snow._timer.isActive())
        self.assertTrue(snow._flakes)
        snow.set_active(False)
        snow.set_christmas(True)
        self.assertTrue(snow.is_christmas_mode())
        snow.resize(640, 400)
        snow._ensure_christmas_layer(640, 400, False)
        layer = snow._christmas_layer
        self.assertIsNotNone(layer)
        self.assertFalse(layer.isNull())
        key = snow._christmas_key
        snow._ensure_christmas_layer(640, 400, False)
        self.assertEqual(snow._christmas_key, key)
        snow.set_christmas(False)
        self.assertFalse(snow.is_christmas_mode())
        self.assertIsNone(snow._christmas_layer)
        snow.close()
        snow.deleteLater()

        from ui.widgets.snow_effect import FestivalDecorOverlay
        decor = FestivalDecorOverlay()
        decor.resize(640, 400)
        self.assertTrue(decor.testAttribute(Qt.WA_TransparentForMouseEvents))
        decor.set_mode('christmas')
        self.assertTrue(decor.is_christmas_mode())
        self.assertFalse(decor.isHidden())
        decor._ensure_layer(640, 400, False)
        christmas_layer = decor._layer
        self.assertIsNotNone(christmas_layer)
        self.assertFalse(christmas_layer.isNull())
        decor.set_mode('spring')
        self.assertTrue(decor.is_spring_mode())
        decor._ensure_layer(640, 400, False)
        self.assertIsNotNone(decor._layer)
        self.assertFalse(decor._layer.isNull())
        self.assertNotEqual(decor._layer_key[0], 'christmas')
        pixmap = decor.grab()
        self.assertFalse(pixmap.isNull())
        decor.set_mode('')
        self.assertEqual(decor.mode(), '')
        decor.close()
        decor.deleteLater()

        from ui.widgets.snow_effect import _decor_bounds
        left, right, bottom = _decor_bounds(1393, 700)
        # 装饰避开左侧 90px 菜单栏和底部圆角，不会被裁切。
        self.assertGreaterEqual(left, 104.0)
        self.assertLessEqual(right, 1393 - 16.0)
        self.assertLessEqual(bottom, 700 - 16.0)

        fireworks = TitleFireworksOverlay()
        fireworks.resize(420, 64)
        fireworks.show()
        fireworks.set_active(True)
        self.app.processEvents()
        fireworks._add_burst()
        self.assertTrue(fireworks._sparks)
        sparks = list(fireworks._sparks)
        for spark in sparks:
            spark.life = 0.5
            spark.max_life = 0.5
        fireworks.set_paused(1)
        self.assertTrue(fireworks._timer.isActive())
        fireworks._last_time = time.monotonic() - 0.05
        fireworks._tick()
        self.assertTrue(any(spark.life < 0.5 for spark in fireworks._sparks))
        for spark in fireworks._sparks:
            spark.life = 0.0001
        fireworks._last_time = time.monotonic() - 0.05
        fireworks._tick()
        self.assertEqual(fireworks._sparks, [])
        self.assertFalse(fireworks._timer.isActive())
        self.assertFalse(fireworks.isVisible())
        self.assertTrue(fireworks.is_active())
        fireworks.set_paused(False)
        self.assertTrue(fireworks.isVisible())
        self.assertTrue(fireworks._timer.isActive())
        fireworks.set_active(False)
        fireworks.close()
        fireworks.deleteLater()

    def test_page_fade_overlay_uses_custom_paint_not_graphics_effect(self):
        from ui.main_window import _PageFadeOverlay
        overlay = _PageFadeOverlay()
        overlay.resize(200, 120)
        overlay.set_opacity(0.5)
        self.assertIsNone(overlay.graphicsEffect())
        image = overlay.grab().toImage()
        center = image.pixelColor(100, 60)
        self.assertGreaterEqual(center.alpha(), 100)
        self.assertLessEqual(center.alpha(), 125)
        overlay.deleteLater()

    def test_settings_build_is_postponed_when_switched_away(self):
        import time
        from ui.pages.settings_page import SettingsPage

        class _LazySettings(SettingsPage):
            built = False

            def _init_ui(self):
                type(self).built = True

            def _load_settings(self):
                pass

        stack = QStackedWidget()
        other = QWidget()
        stack.addWidget(other)
        page = _LazySettings(None)
        stack.addWidget(page)
        stack.setCurrentWidget(other)
        stack.show()
        deadline = time.monotonic() + 0.35
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(_LazySettings.built)
        stack.setCurrentWidget(page)
        deadline = time.monotonic() + 0.25
        while (
            not _LazySettings.built and time.monotonic() < deadline
        ):
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(_LazySettings.built)
        page.shutdown()
        stack.close()
        stack.deleteLater()

    def test_settings_build_pauses_during_sidebar_animation(self):
        import time
        from ui.pages.settings_page import SettingsPage

        class _LazySettings(SettingsPage):
            built = False

            def _init_ui(self):
                type(self).built = True

            def _load_settings(self):
                pass

        class _SidebarTimer:
            active = True

            def isActive(self):
                return self.active

        stack = QStackedWidget()
        other = QWidget()
        stack.addWidget(other)
        page = _LazySettings(None)
        stack.addWidget(page)
        stack._sidebar_collapse_timer = _SidebarTimer()
        stack.setCurrentWidget(page)
        stack.show()
        deadline = time.monotonic() + 0.34
        while time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertFalse(_LazySettings.built)
        stack._sidebar_collapse_timer.active = False
        deadline = time.monotonic() + 0.3
        while not _LazySettings.built and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.01)
        self.assertTrue(_LazySettings.built)
        page.shutdown()
        stack.close()
        stack.deleteLater()

    def test_large_homepage_image_decode_is_bounded(self):
        image = QImage(2400, 1200, QImage.Format_RGB32)
        image.fill(QColor('#336699'))
        buffer = QBuffer()
        buffer.open(QIODevice.WriteOnly)
        image.save(buffer, 'PNG')
        data = bytes(buffer.data())
        buffer.close()
        pixmap = ImageLoader._decode_pixmap(data)
        self.assertFalse(pixmap.isNull())
        self.assertEqual(max(pixmap.width(), pixmap.height()), 1920)
        self.assertEqual(pixmap.width(), 1920)
        self.assertEqual(pixmap.height(), 960)


if __name__ == '__main__':
    unittest.main()
