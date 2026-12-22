"""Navigation consistency fixes for detail page and download manager."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QStackedWidget, QWidget

from ui.main_window import MainWindow
from ui.pages.version_page import VersionPage


class _Detail(QWidget):
    def __init__(self):
        super().__init__()
        self.shutdown_called = False

    def shutdown(self):
        self.shutdown_called = True


class NavigationFixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_closing_current_detail_restores_download_page(self):
        stack = QStackedWidget()
        home = QWidget()
        version = QWidget()
        detail = _Detail()
        stack.addWidget(home)
        stack.addWidget(version)
        stack.addWidget(detail)
        stack.setCurrentWidget(detail)
        page = VersionPage.__new__(VersionPage)
        page._detail_page_indexes = [2]
        page._current_detail_page = detail
        switched = []
        page._switch_to_version_page = lambda: switched.append(True)
        VersionPage._close_detail_page(
            page, detail, stack, switch_to_version=False
        )
        self.assertTrue(detail.shutdown_called)
        self.assertIsNone(page._current_detail_page)
        self.assertEqual(switched, [True])
        self.assertEqual(page._detail_page_indexes, [])

    def test_close_download_manager_falls_back_to_selected_nav(self):
        stack = QStackedWidget()
        home = QWidget()
        version = QWidget()
        stack.addWidget(home)
        stack.addWidget(version)
        stack.setCurrentWidget(home)

        class _Item:
            def data(self, _role):
                return (1, 'available')

        class _Nav:
            def currentItem(self):
                return _Item()

        opened = []
        fake = SimpleNamespace(
            _download_return_widget=None,
            page_stack=stack,
            nav_list=_Nav(),
            home_page=home,
            _open_page=lambda index, section, focus_account=False: opened.append(
                (index, section, focus_account)
            ),
        )
        MainWindow.close_download_manager_page(fake)
        self.assertEqual(opened, [(1, 'available', False)])

    def test_restart_launcher_spawns_new_process_then_exits(self):
        from unittest.mock import patch
        fake = SimpleNamespace(
            _closing=False,
            _cancel_minimize_animation=lambda: None,
            hide=lambda: None,
            _flush_exit_state=lambda: None,
            shutdown_media=lambda: None,
            show=lambda: None,
        )
        with patch(
            'core.single_instance.stop_activation_server'
        ), patch(
            'core.single_instance.release_single_instance'
        ), patch('subprocess.Popen') as popen, patch(
            'ui.main_window.taskbar_progress.shutdown'
        ), patch('os._exit') as exit_mock:
            MainWindow.restart_launcher(fake)
        self.assertTrue(fake._closing)
        self.assertTrue(popen.called)
        command = popen.call_args.args[0]
        self.assertEqual(command[0], __import__('sys').executable)
        self.assertTrue(command[1].endswith('main.py'))
        exit_mock.assert_called_once_with(0)


if __name__ == '__main__':
    unittest.main()
