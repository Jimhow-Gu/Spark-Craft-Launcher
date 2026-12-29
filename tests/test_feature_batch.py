"""Tests for update flow, account sidebar state, drag/minimize and speed stats."""

from __future__ import annotations

import os
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QWidget

from core.account_state import resolve_current_account
from core.download_manager import DownloadManager
from core.transfer_stats import SpeedTracker, format_speed
import core.update as update
from ui.main_window import MainWindow
from ui.pages.about_page import AboutPage
from ui.widgets.title_bar import WindowTitleBar
from ui.widgets.update_log_dialog import UpdateLogDialog, format_release_notes


class _FakeSignal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class _FakeConfig:
    def __init__(self, data=None):
        self.data = dict(data or {})
        self.saved = 0

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value, auto_save=True):
        self.data[key] = value

    def save(self):
        self.saved += 1


class _FakePage:
    def __init__(self):
        self.calls = []

    def set_update_button_state(self, text, enabled=True, tooltip=''):
        self.calls.append((text, bool(enabled), tooltip))


class _FakeWorker:
    instances = []

    def __init__(self, info, parent=None):
        self.info = dict(info or {})
        self.status = _FakeSignal()
        self.progress = _FakeSignal()
        self.done = _FakeSignal()
        self.failed = _FakeSignal()
        self.finished = _FakeSignal()
        self.started = False
        self.cancelled = False
        self.deleted = False
        _FakeWorker.instances.append(self)

    def start(self):
        self.started = True

    def cancel(self):
        self.cancelled = True

    def deleteLater(self):
        self.deleted = True


class AccountStateTests(unittest.TestCase):
    def test_empty_thirdparty_recovers_saved_account(self):
        saved = {
            'id': 'thirdparty:https://littleskin.cn/api/yggdrasil:u1',
            'type': 'thirdparty', 'name': 'Player', 'uuid': 'u1',
            'api': 'https://littleskin.cn/api/yggdrasil',
            'server_name': 'LittleSkin',
        }
        config = _FakeConfig({
            'login_type': 'thirdparty',
            'thirdparty_account': None,
            'saved_accounts': [saved],
        })
        mode, account = resolve_current_account(config)
        self.assertEqual(mode, 'thirdparty')
        self.assertEqual(account.get('name'), 'Player')
        self.assertEqual(config.get('thirdparty_account').get('name'), 'Player')
        self.assertGreaterEqual(config.saved, 1)

    def test_empty_thirdparty_without_saved_falls_back_offline(self):
        config = _FakeConfig({
            'login_type': 'thirdparty',
            'thirdparty_account': None,
            'saved_accounts': [],
            'player_name': 'Steve',
        })
        mode, account = resolve_current_account(config)
        self.assertEqual(mode, 'offline')
        self.assertEqual(account, {})
        self.assertEqual(config.get('login_type'), 'offline')

    def test_sidebar_uses_resolved_account_not_empty_thirdparty(self):
        saved = {
            'id': 'thirdparty:https://littleskin.cn/api/yggdrasil:u1',
            'type': 'thirdparty', 'name': 'Player', 'uuid': 'u1',
            'api': 'https://littleskin.cn/api/yggdrasil',
            'server_name': 'LittleSkin',
        }
        config = _FakeConfig({
            'login_type': 'thirdparty',
            'thirdparty_account': None,
            'saved_accounts': [saved],
        })
        stub = types.SimpleNamespace(
            config=config,
            account_page=types.SimpleNamespace(config=config),
            account_card=types.SimpleNamespace(
                calls=[],
                set_account=lambda *a, **k: stub.account_card.calls.append((a, k)),
            ),
        )
        with patch(
            'core.skin.thirdparty_skin_cache_path',
            return_value=Path('/nonexistent/skin.png'),
        ), patch(
            'core.skin.avatar_urls_for_account',
            return_value=[],
        ):
            MainWindow.refresh_account_card(stub)
        self.assertEqual(len(stub.account_card.calls), 1)
        args, _kwargs = stub.account_card.calls[0]
        self.assertEqual(args[0], 'Player')
        self.assertIn('LittleSkin', args[1])


    def test_resolve_without_offline_fallback_preserves_login_intent(self):
        config = _FakeConfig({
            'login_type': 'thirdparty',
            'thirdparty_account': None,
            'saved_accounts': [],
        })
        mode, account = resolve_current_account(
            config, allow_offline_fallback=False
        )
        self.assertEqual(mode, 'thirdparty')
        self.assertEqual(account, {})
        self.assertEqual(config.get('login_type'), 'thirdparty')
        self.assertEqual(config.saved, 0)

    def test_sidebar_refresh_does_not_revert_thirdparty_click(self):
        config = _FakeConfig({
            'login_type': 'thirdparty',
            'thirdparty_account': None,
            'saved_accounts': [],
        })
        stub = types.SimpleNamespace(
            config=config,
            account_page=types.SimpleNamespace(config=config),
            account_card=types.SimpleNamespace(
                calls=[],
                set_account=lambda *a, **k: stub.account_card.calls.append((a, k)),
            ),
        )
        MainWindow.refresh_account_card(stub)
        self.assertEqual(config.get('login_type'), 'thirdparty')
        self.assertEqual(len(stub.account_card.calls), 1)
        args, _kwargs = stub.account_card.calls[0]
        self.assertEqual(args[0], '未登录')
        self.assertEqual(args[1], '第三方登录')


    def test_switch_account_mode_thirdparty_not_reverted_by_sidebar(self):
        from ui.pages.account_page import AccountPage

        config = _FakeConfig({
            'login_type': 'offline',
            'thirdparty_account': None,
            'saved_accounts': [],
        })
        account_changed = _FakeSignal()
        account_page = types.SimpleNamespace(
            config=config,
            auth=types.SimpleNamespace(get_saved_accounts=lambda: []),
            _tp_force_refresh=False,
            _refresh_account_info=lambda: None,
            _refresh_microsoft_profile_async=lambda **_k: None,
            _apply_login_section_order=lambda: None,
            account_changed=account_changed,
        )
        sidebar = types.SimpleNamespace(
            config=config,
            account_page=account_page,
            account_card=types.SimpleNamespace(
                calls=[],
                set_account=lambda *a, **k: sidebar.account_card.calls.append((a, k)),
            ),
        )
        account_changed.connect(lambda: MainWindow.refresh_account_card(sidebar))
        AccountPage._switch_account_mode(account_page, 'thirdparty')
        self.assertEqual(config.get('login_type'), 'thirdparty')
        self.assertIsNone(config.get('thirdparty_account'))
        self.assertEqual(len(sidebar.account_card.calls), 1)
        self.assertEqual(sidebar.account_card.calls[0][0][1], '第三方登录')


class TransferStatsTests(unittest.TestCase):
    def test_tracker_reports_speed_and_never_falls_to_zero(self):
        start = 100.0
        tracker = SpeedTracker(start_time=start)
        self.assertEqual(tracker.update(0, now=start + 0.1), '')
        first = tracker.update(4096, now=start + 0.5)
        self.assertTrue(first)
        self.assertNotIn('0 B/s', first)
        # 进度回调重复且字节数不变时保留原速度，不能覆盖成 0 B/s。
        again = tracker.update(4096, now=start + 2.5)
        self.assertEqual(again, first)
        self.assertNotIn('0 B/s', again)
        # 字节增长后更新速度。
        later = tracker.update(8192, now=start + 3.0)
        self.assertTrue(later)
        self.assertNotIn('0 B/s', later)
        self.assertEqual(format_speed(0), '')
        self.assertTrue(tracker.remaining_text(8192, 16384))

    def test_download_manager_unknown_speed_is_not_zero(self):
        manager = DownloadManager()
        manager.start_task('speed-test', '测试任务')
        snapshot = manager.snapshot()
        self.assertTrue(snapshot['active'])
        self.assertEqual(snapshot['speed'], '—')
        manager.update_task('speed-test', speed='1.5 MB/s', percent=42)
        snapshot = manager.snapshot()
        self.assertEqual(snapshot['speed'], '1.5 MB/s')
        self.assertAlmostEqual(snapshot['percent'], 42.0)
        manager.cancel_task('speed-test')


class UpdateFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _stub(self):
        stub = types.SimpleNamespace(
            _closing=False,
            _update_checking=False,
            _pending_update_log_open=False,
            _update_log_dialog=None,
            _latest_update_info=None,
            _available_update_info=None,
            _available_update_kind='',
            _pending_update_info=None,
            _pending_update_kind='version',
            _update_worker=None,
            _update_downloading=False,
            _update_task_id='launcher_update_test',
            _update_download_percent=0,
            _update_download_path='',
            _update_download_version='',
            _update_speed=None,
            _update_notified_tag='',
            about_page=_FakePage(),
        )
        for name in (
            '_sync_update_button', '_on_about_update_clicked',
            '_on_about_changelog_clicked', '_check_updates',
            '_on_update_checked', '_show_update_toast',
            '_open_pending_update', '_show_update_log',
            '_open_update_log_dialog', '_cached_update_asset',
            '_start_update_download', '_on_update_download_status',
            '_on_update_download_progress', '_mark_update_downloaded',
            '_on_update_download_done', '_on_update_download_failed',
            '_on_update_download_finished', '_restart_for_downloaded_update',
        ):
            setattr(stub, name, types.MethodType(
                getattr(MainWindow, name), stub
            ))
        return stub

    def test_check_update_switches_button_to_immediate_update(self):
        stub = self._stub()
        info = {
            'tag': 'V1.11.5', 'version': '1.11.5', 'name': 'V1.11.5',
            'body': 'DLL BUILD: 99\n- 新内容', 'dll_build': 99,
            'asset_name': 'Spark.Craft.Launcher.exe',
            'asset_url': 'https://example.invalid/a.exe',
            'asset_size': 10,
        }
        with patch('ui.widgets.toast.show_toast') as toast:
            MainWindow._on_update_checked(stub, info, '', True)
        self.assertEqual(stub._available_update_info['tag'], 'V1.11.5')
        self.assertEqual(stub.about_page.calls[-1][0], '立即更新')
        self.assertTrue(stub.about_page.calls[-1][1])
        self.assertTrue(toast.called)
        called = []
        stub._start_update_download = lambda info, kind='version': called.append(
            (dict(info), kind)
        )
        MainWindow._on_about_update_clicked(stub)
        self.assertEqual(len(called), 1)
        self.assertEqual(called[0][0]['tag'], 'V1.11.5')

    def test_update_download_uses_download_manager_and_restart_prompt(self):
        _FakeWorker.instances = []
        stub = self._stub()
        info = {
            'tag': 'V1.11.5', 'version': '1.11.5', 'name': 'V1.11.5',
            'dll_build': 99, 'asset_name': 'Spark.Craft.Launcher.exe',
            'asset_url': 'https://example.invalid/a.exe',
            'asset_size': 1000,
        }
        manager = DownloadManager.instance()
        manager.remove_task(stub._update_task_id)
        with tempfile.TemporaryDirectory() as tmp, patch(
            'core.update.UpdateDownloadWorker', _FakeWorker
        ), patch('core.update.write_update_log'), patch(
            'ui.widgets.toast.show_toast'
        ) as toast:
            path = Path(tmp) / 'update.exe'
            path.write_bytes(b'MZ' + b'x' * 10)
            MainWindow._start_update_download(stub, info, 'dll')
            worker = _FakeWorker.instances[0]
            self.assertTrue(worker.started)
            task = manager.task(stub._update_task_id)
            self.assertIsNotNone(task)
            self.assertFalse(task['done'])
            self.assertIn('启动器更新', task['title'])
            self.assertEqual(stub.about_page.calls[-1][0], '下载中 0%')
            self.assertFalse(stub.about_page.calls[-1][1])

            # 初次进度不能显示 0 B/s；模拟已运行 0.6 秒后收到 500 字节。
            stub._update_speed = SpeedTracker(start_time=time.monotonic() - 0.6)
            MainWindow._on_update_download_progress(stub, 500, 1000)
            task = manager.task(stub._update_task_id)
            self.assertAlmostEqual(task['percent'], 50.0)
            self.assertIn('B/s', task['speed'])
            self.assertNotIn('0 B/s', task['speed'])
            self.assertEqual(task['remaining'], '1 秒')
            self.assertEqual(stub.about_page.calls[-1][0], '下载中 50%')

            stub._available_update_info = dict(info)
            MainWindow._on_update_download_done(stub, str(path))
            self.assertIsNone(manager.task(stub._update_task_id))
            self.assertEqual(stub.about_page.calls[-1][0], '点击重启')
            self.assertTrue(stub.about_page.calls[-1][1])
            self.assertEqual(stub._update_download_path, str(path))
            self.assertTrue(toast.called)
            toast_args = toast.call_args.args
            self.assertEqual(toast_args[0], '新版本下载完成！点击重启。')
            self.assertTrue(callable(toast.call_args.kwargs.get('on_click') or toast_args[-1]))
        manager.remove_task(stub._update_task_id)

    def test_update_worker_does_not_auto_exit_or_prepare(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(update, 'scl_dir', return_value=root), patch.object(
                update, '_download_candidates',
                return_value=[('https://example.invalid/update.exe', {})],
            ), patch.object(update, 'prepare_update') as prepare, patch.object(
                update, 'write_update_log'
            ), patch.object(update.os, '_exit') as exit_mock:
                class _Http:
                    def __init__(self, *a, **k):
                        pass

                    def download(self, url, dest, **kwargs):
                        data = b'MZ' + b'new' * 20
                        Path(dest).write_bytes(data)
                        cb = kwargs.get('progress')
                        if cb:
                            cb(len(data), len(data))

                    def close(self):
                        pass

                with patch.object(update, 'HttpClient', _Http):
                    worker = update.UpdateDownloadWorker({
                        'asset_name': 'Spark.Craft.Launcher.exe',
                        'asset_url': 'https://example.invalid/update.exe',
                        'asset_size': 63,
                        'version': '1.11.5',
                    })
                    done = []
                    failed = []
                    worker.done.connect(done.append)
                    worker.failed.connect(failed.append)
                    worker.run()
            self.assertFalse(prepare.called)
            self.assertFalse(exit_mock.called)
            self.assertEqual(failed, [])
            self.assertEqual(len(done), 1)
            self.assertTrue(Path(done[0]).is_file())
            marker = root / 'update' / 'downloaded_update.json'
            self.assertTrue(marker.is_file())

    def test_about_page_has_changelog_left_of_check_update(self):
        with patch.object(AboutPage, '_load_deepseek'), \
             patch.object(AboutPage, '_load_zhipu'), \
             patch.object(AboutPage, '_load_gubwon'):
            page = AboutPage()
        try:
            self.assertTrue(hasattr(page, 'changelog_btn'))
            layout = page.check_update_btn.parentWidget().layout()
            self.assertLess(
                layout.indexOf(page.changelog_btn),
                layout.indexOf(page.check_update_btn),
            )
            page.set_update_button_state('立即更新', True, 'tip')
            self.assertEqual(page.check_update_btn.text(), '立即更新')
        finally:
            page.deleteLater()

    def test_update_log_dialog_shows_release_notes(self):
        info = {
            'name': 'V1.11.5（正式版）',
            'body': 'DLL BUILD: 10\n- 修复更新问题\n- 优化拖动',
            'published_at': '2026-12-27T00:00:00Z',
        }
        self.assertNotIn('DLL BUILD', format_release_notes(info))
        dialog = UpdateLogDialog(None, info)
        try:
            text = dialog.body.toPlainText()
            self.assertIn('修复更新问题', text)
            self.assertNotIn('DLL BUILD', text)
            self.assertIn('2026-12-27', dialog.date_label.text())
        finally:
            dialog.deleteLater()


class WindowInteractionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_title_bar_drag_applies_immediately_when_frame_due(self):
        class _Window(QWidget):
            def showMinimized(self):
                pass

            def close(self):
                pass

        window = _Window()
        bar = WindowTitleBar(window)
        moved = []
        bar._set_window_position = lambda pos: moved.append(QPoint(pos))
        bar._dragging = True
        bar._drag_target = QPoint(120, 80)
        bar._drag_applied = QPoint(100, 60)
        bar._last_drag_apply = 0.0
        bar._schedule_drag_apply()
        self.assertEqual(moved, [QPoint(120, 80)])
        self.assertGreater(bar._last_drag_apply, 0.0)
        bar._dragging = False
        bar._drag_release_timer.stop()
        bar.deleteLater()
        window.deleteLater()

    def test_pill_tab_button_paints_rounded_capsule(self):
        from PySide6.QtGui import QColor, QImage
        from ui.widgets.pill_tab_button import PillTabButton

        button = PillTabButton('LittleSkin 登录')
        button.setChecked(True)
        button.resize(160, 34)
        image = QImage(160, 34, QImage.Format_ARGB32)
        image.fill(QColor('#202020'))
        button.render(image)
        # 胶囊四角应保留背景色，说明背景不是矩形；中心应是选中态薄荷青。
        self.assertEqual(image.pixelColor(1, 1).name(), '#202020')
        self.assertEqual(image.pixelColor(158, 1).name(), '#202020')
        self.assertEqual(image.pixelColor(1, 32).name(), '#202020')
        self.assertEqual(image.pixelColor(80, 17).name(), '#90d9d9')
        button.deleteLater()

    def test_restart_launcher_cleans_pyinstaller_env(self):
        fake = types.SimpleNamespace(
            _closing=False,
            _cancel_minimize_animation=lambda: None,
            hide=lambda: None,
            _flush_exit_state=lambda: None,
            shutdown_media=lambda: None,
            show=lambda: None,
        )
        with patch.dict(os.environ, {
            '_PYI_APPLICATION_HOME_DIR': r'C:\Temp\_MEI123',
            '_PYI_ARCHIVE_FILE': r'C:\Temp\_MEI123',
            '_MEIPASS2': r'C:\Temp\_MEI123',
            'SCL_TEST_KEEP': '1',
        }, clear=False), patch(
            'core.single_instance.stop_activation_server'
        ), patch(
            'core.single_instance.release_single_instance'
        ), patch('subprocess.Popen') as popen, patch(
            'ui.main_window.taskbar_progress.shutdown'
        ), patch('os._exit') as exit_mock:
            MainWindow.restart_launcher(fake)
        env = popen.call_args.kwargs.get('env') or {}
        self.assertNotIn('_PYI_APPLICATION_HOME_DIR', env)
        self.assertNotIn('_PYI_ARCHIVE_FILE', env)
        self.assertNotIn('_MEIPASS2', env)
        self.assertEqual(env.get('SCL_TEST_KEEP'), '1')
        exit_mock.assert_called_once_with(0)

    def test_system_minimize_animation_fallback(self):
        from ui.widgets import minimize_animation as anim_mod

        window = QWidget()
        window.resize(240, 160)
        window.show()
        self.app.processEvents()
        animator = anim_mod.MinimizeAnimator(window)
        events = []

        class _Overlay:
            def __init__(self, pixmap, start_rect):
                self._opacity = 1.0

            def set_frame(self, rect, opacity):
                pass

            def show(self):
                events.append('show')

            def raise_(self):
                pass

            def update(self):
                pass

            def hide(self):
                pass

            def close(self):
                pass

            def deleteLater(self):
                pass

        with patch.object(
            anim_mod.MinimizeAnimator, '_disabled',
            staticmethod(lambda: False),
        ), patch.object(anim_mod, 'MinimizeOverlay', _Overlay):
            started = animator.start_system_minimize_animation()
            self.assertTrue(started)
            self.assertTrue(animator.is_active())
            self.assertIn('show', events)
            animator.cancel()
            self.assertFalse(animator.is_active())
        window.close()
        window.deleteLater()


if __name__ == '__main__':
    unittest.main()
