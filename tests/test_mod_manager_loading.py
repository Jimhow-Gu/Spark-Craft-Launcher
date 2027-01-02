"""Mod manager list loading should stream rows without blocking the UI thread."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import QApplication

from ui.pages import mod_manager_dialog as mod_manager


class _DummyScanWorker(QThread):
    done = Signal(list)
    summary = Signal(int)
    progress = Signal(int)
    error = Signal(str)

    def __init__(self, mods_dir):
        super().__init__()
        self.mods_dir = mods_dir

    def run(self):
        pass

    def cancel(self):
        pass


class ModManagerLoadingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _make_page(self, tmp):
        with patch.object(mod_manager, 'ModScanWorker', _DummyScanWorker):
            page = mod_manager.ModManagerPage(
                '1.20.1', mods_dir=tmp, embedded=True
            )
        self.app.processEvents()
        return page

    def _mods(self, count):
        result = []
        for i in range(count):
            result.append({
                'path': Path(f'C:/fake/mod_{i}.jar'),
                'name': f'Mod Number {i}',
                'version': '1.2.3',
                'modid': f'mod{i}',
                'description': 'test description ' * 8,
                'loader': 'Fabric',
                'homepage': '',
                'icon': b'',
                'enabled': True,
                'filename': f'mod_{i}.jar',
                'translated_name': f'模组 {i}',
                'english_name': f'Mod Number {i}',
                'nested': i % 5 == 0,
                'system': False,
                'update_available': False,
            })
        return result

    def _wait_count(self, page, expected, timeout=5.0):
        deadline = time.monotonic() + timeout
        while page.list.count() != expected and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(0.002)
        return page.list.count()

    def test_populate_is_incremental_and_does_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = self._make_page(tmp)
            try:
                mods = self._mods(80)
                page._all_mods = mods
                page._total_mod_count = len(mods)
                started = time.perf_counter()
                page._populate()
                elapsed_ms = (time.perf_counter() - started) * 1000.0
                # 只同步填第一行，其余交给事件循环分片，避免首次加载卡死。
                self.assertEqual(page.list.count(), 1)
                self.assertLess(elapsed_ms, 100.0)
                self.assertEqual(self._wait_count(page, len(mods)), len(mods))
                self.assertIn('共 80 个 Mod', page.status_label.text())
                self.assertTrue(
                    all(m.get('_icon_pixmap') is not None for m in mods)
                )
                # 第二次填充复用缓存图标。
                first_key = mods[0]['_icon_pixmap'].cacheKey()
                widget = mod_manager.ModRowWidget(mods[0])
                self.assertEqual(widget._make_icon().cacheKey(), first_key)
                widget.deleteLater()
            finally:
                page.shutdown()
                page.deleteLater()
                self.app.processEvents()

    def test_filter_change_cancels_pending_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = self._make_page(tmp)
            try:
                mods = self._mods(60)
                page._all_mods = mods
                page._total_mod_count = len(mods)
                page._populate()
                self.assertEqual(page.list.count(), 1)
                page.search_input.setText('Mod Number 7')
                expected = sum(
                    1 for m in mods
                    if 'Mod Number 7' in m['name']
                )
                self.assertGreater(expected, 0)
                self.assertEqual(
                    self._wait_count(page, expected), expected
                )
            finally:
                page.shutdown()
                page.deleteLater()
                self.app.processEvents()


if __name__ == '__main__':
    unittest.main()
