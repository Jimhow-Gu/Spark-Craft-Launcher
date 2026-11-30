"""Render every captured PCL homepage preset fixture.

Fixtures are real XAML captured from the enabled presets. Network variations
are covered by the preset/service tests; these tests keep the renderer
regressions deterministic and offline.
"""

from __future__ import annotations

import gc
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QEvent
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QWidget

from ui.pcl_home.renderer import HomeTheme, RenderContext, render_document
from ui.pcl_home.xaml import parse_xaml


FIXTURE_DIR = Path(__file__).resolve().parent / 'fixtures' / 'pcl_home'


class _NullImages:
    def load(self, source, callback, fallback='', base_dir=None):
        callback(QPixmap())

    def __getattr__(self, _name):
        return lambda *_args, **_kwargs: None


class PclHomePageFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_all_captured_pages_render_without_unknown_tags(self):
        fixtures = sorted(FIXTURE_DIR.glob('*.xaml'))
        self.assertGreaterEqual(len(fixtures), 15)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in fixtures:
                with self.subTest(page=path.stem):
                    text = path.read_text(encoding='utf-8-sig')
                    root_node = parse_xaml(text)
                    ctx = RenderContext(
                        theme=HomeTheme(),
                        image_loader=_NullImages(),
                        base_dir=root,
                        cache_dir=root,
                        document_context={'date': '', 'time': ''},
                    )
                    view = render_document(root_node, ctx)
                    self.assertEqual(ctx.warnings, [], path.stem)
                    self.assertGreater(
                        len(view.findChildren(QWidget)), 10, path.stem
                    )
                    view.deleteLater()
                    self.app.sendPostedEvents(None, QEvent.DeferredDelete)
                    self.app.processEvents()
                    gc.collect()

    def test_today_news_uses_uniform_grid(self):
        path = FIXTURE_DIR / 'today_news.xaml'
        text = path.read_text(encoding='utf-8-sig')
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctx = RenderContext(
                theme=HomeTheme(),
                image_loader=_NullImages(),
                base_dir=root,
                cache_dir=root,
            )
            view = render_document(parse_xaml(text), ctx)
        # UniformGrid 的渲染结果是一个两列网格，而不是纵向堆叠。
        from PySide6.QtWidgets import QGridLayout
        grids = view.findChildren(QGridLayout)
        self.assertTrue(any(layout.count() >= 2 for layout in grids))
        view.deleteLater()


if __name__ == '__main__':
    unittest.main()
