"""Cape translations (GitHub), refresh flow, cache and worker lifetime tests."""

from __future__ import annotations

import json
import os
import types
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication, QAbstractItemView

from core.cape_translations import (
    CapeTranslations,
    fetch_cape_translations,
    parse_cape_translations,
)
from core.auth import AuthManager
from ui.pages import account_page as account_mod
from ui.pages.account_page import AccountPage, CapeDialog


class CapeTranslationParsingTests(unittest.TestCase):
    def test_repository_translation_file_is_partial_and_has_fallback(self):
        data = json.loads(
            Path('data/cape_translations.json').read_text(encoding='utf-8')
        )
        translations = parse_cape_translations(data)
        self.assertTrue(translations)
        self.assertEqual(
            translations.lookup('e22327fef7324090', 'Cherry Blossom'),
            '樱花披风',
        )
        self.assertEqual(
            translations.lookup('aab5a23c7495fc70', 'Snowman'),
            '雪傀儡披风',
        )
        # 未翻译的披风（示例列表中的 Moonlight Trail / Pounce）返回空，
        # 由调用方使用 MC 返回的英文 alias。
        self.assertEqual(
            translations.lookup('910674a2d3964724', 'Moonlight Trail'), ''
        )
        self.assertEqual(translations.lookup('', 'Pounce'), '')
        # alias 匹配不区分大小写。
        self.assertEqual(
            translations.lookup('', 'cherry blossom'), '樱花披风'
        )

    def test_parse_alternate_json_shapes(self):
        translations = parse_cape_translations({
            'capes': [
                {'id': '12345678-1234-5678-9abc-def012345678',
                 'alias': 'New Cape', 'zh': '新披风'},
                {'alias': 'Another Cape', 'name': '另一披风'},
            ]
        })
        self.assertEqual(
            translations.lookup('12345678123456789abcdef012345678', ''),
            '新披风',
        )
        self.assertEqual(translations.lookup('', 'another cape'), '另一披风')

        flat = parse_cape_translations({'Example Cape': '示例披风'})
        self.assertEqual(flat.lookup('', 'example cape'), '示例披风')

    def test_fetch_uses_remote_json_and_falls_back_on_failure(self):
        payload = {
            'uuid_names': {'e22327fef7324090': '樱花披风'},
            'alias_names': {'Snowman': '雪傀儡披风'},
        }

        class _Client:
            def __init__(self, timeout=3.0, retries=1):
                self.closed = False
                self.calls = []

            def get_json(self, url, timeout=None):
                self.calls.append(url)
                if 'cdn.jsdelivr' in url:
                    raise RuntimeError('offline')
                return payload

            def close(self):
                self.closed = True

        with patch('core.cape_translations.HttpClient', _Client):
            result = fetch_cape_translations()
        self.assertEqual(result.lookup('e22327fef7324090'), '樱花披风')
        self.assertEqual(result.lookup('', 'snowman'), '雪傀儡披风')

        class _Broken(_Client):
            def get_json(self, url, timeout=None):
                self.calls.append(url)
                raise RuntimeError('offline')

        with patch('core.cape_translations.HttpClient', _Broken):
            empty = fetch_cape_translations()
        self.assertFalse(empty)
        self.assertEqual(empty.lookup('e22327fef7324090', 'Snowman'), '')


class AuthCapeListTests(unittest.TestCase):
    class _Resp:
        status_code = 200

        def json(self):
            return {
                'capes': [
                    {'id': '910674a2-d396-4724-8000-000000000001',
                     'alias': 'Moonlight Trail', 'state': 'INACTIVE',
                     'url': 'https://example.invalid/a.png'},
                    {'id': 'aab5a23c-7495-fc70-8000-000000000002',
                     'alias': 'Snowman', 'state': 'ACTIVE',
                     'url': 'https://example.invalid/b.png'},
                    {'id': '11111111-2222-3333-4444-555555555555',
                     'alias': 'Pounce', 'state': 'INACTIVE',
                     'url': 'https://example.invalid/c.png'},
                ]
            }

    def _auth(self):
        auth = object.__new__(AuthManager)
        auth._minecraft_authorized_request = (
            lambda method, url, payload=None, timeout=30: self._Resp()
        )
        return auth

    def test_github_translations_and_english_fallback(self):
        translations = CapeTranslations(alias_names={'snowman': '雪傀儡披风'})
        capes = self._auth().get_minecraft_capes(translations=translations)
        names = [cape['name'] for cape in capes]
        self.assertEqual(
            names, ['Moonlight Trail', '雪傀儡披风', 'Pounce']
        )
        self.assertEqual(capes[1]['english_name'], 'Snowman')
        self.assertEqual(capes[1]['state'], 'ACTIVE')
        # 保留 MC 列表顺序，不依赖本地写死的 UUID 排序表。
        self.assertEqual(
            [cape['alias'] for cape in capes],
            ['Moonlight Trail', 'Snowman', 'Pounce'],
        )

    def test_fetch_failure_uses_original_english_names(self):
        with patch('core.auth.fetch_cape_translations', return_value=CapeTranslations()):
            capes = self._auth().get_minecraft_capes()
        self.assertEqual(
            [cape['name'] for cape in capes],
            ['Moonlight Trail', 'Snowman', 'Pounce'],
        )


class _Signal:
    def __init__(self):
        self.slots = []

    def connect(self, slot):
        self.slots.append(slot)

    def emit(self, *args):
        for slot in list(self.slots):
            slot(*args)


class _CapeWorker:
    instances = []

    def __init__(self):
        self.success = _Signal()
        self.error = _Signal()
        self.finished = _Signal()
        self.started = False
        self.running = False
        self.deleted = False
        _CapeWorker.instances.append(self)

    def start(self):
        self.started = True
        self.running = True

    def isRunning(self):
        return self.running

    def deleteLater(self):
        self.deleted = True


class _Config:
    def __init__(self, **data):
        self.data = dict(data)
        self.saved = 0

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value, auto_save=True):
        self.data[key] = value

    def save(self):
        self.saved += 1


class _Label:
    def __init__(self):
        self.text = ''
        self.style = ''

    def setText(self, text):
        self.text = text

    def setStyleSheet(self, style):
        self.style = style


class CapeRefreshFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _CapeWorker.instances = []
        self.toasts = []
        patcher = patch.object(
            account_mod, 'show_toast',
            lambda text, level='info', parent=None, *a, **k: self.toasts.append(
                (text, level)
            ),
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.worker_patcher = patch.object(
            account_mod, 'CapeListWorker', _CapeWorker
        )
        self.worker_patcher.start()
        self.addCleanup(self.worker_patcher.stop)

    def _account(self, cached=None):
        config_data = {
            'login_type': 'microsoft',
            'microsoft_account': {'uuid': 'player-uuid', 'name': 'Player'},
        }
        if cached is not None:
            config_data['microsoft_capes_cache'] = cached
        account = types.SimpleNamespace(
            config=_Config(**config_data),
            ms_status_label=_Label(),
            _cape_worker=None,
            _cape_apply_worker=None,
            _cape_fetch_mode='',
            _cape_fetch_pending_open=False,
            _cape_apply_target=None,
            dialog_calls=[],
        )
        for name in (
            '_cape_account_key', '_load_cached_capes', '_store_cached_capes',
            '_set_cape_status', '_start_cape_fetch', '_on_cape_worker_finished',
            '_choose_cape', '_on_capes_loaded', '_on_cape_error',
            '_refresh_cape_list',
        ):
            setattr(
                account, name,
                types.MethodType(getattr(AccountPage, name), account),
            )
        account._show_cape_list_dialog = (
            lambda capes: account.dialog_calls.append(list(capes))
        )
        return account

    def test_refresh_keeps_worker_alive_and_does_not_open_dialog(self):
        account = self._account()
        AccountPage._refresh_cape_list(account)
        self.assertEqual(account.ms_status_label.text, '正在刷新披风列表...')
        self.assertEqual(len(_CapeWorker.instances), 1)
        worker = _CapeWorker.instances[0]
        self.assertTrue(worker.started)
        self.assertIs(account._cape_worker, worker)
        # 模拟 QThread 发射 success 后线程很快结束：worker 引用必须保留到 finished。
        worker.running = False
        worker.success.emit([
            {'id': 'cape-1', 'alias': 'Snowman', 'name': '雪傀儡披风',
             'state': 'ACTIVE'},
        ])
        self.assertEqual(account.ms_status_label.text, '刷新成功！')
        self.assertEqual(account.dialog_calls, [])
        self.assertIs(account._cape_worker, worker)
        self.assertFalse(worker.deleted)
        cached = account.config.get('microsoft_capes_cache')
        self.assertEqual(cached['account'], 'player-uuid')
        self.assertEqual(cached['capes'][0]['name'], '雪傀儡披风')
        worker.finished.emit()
        self.assertIsNone(account._cape_worker)
        self.assertTrue(worker.deleted)

        # 修改披风直接使用缓存列表，不再发网络请求或新建 worker。
        AccountPage._choose_cape(account)
        self.assertEqual(len(_CapeWorker.instances), 1)
        self.assertEqual(len(account.dialog_calls), 1)
        self.assertEqual(account.dialog_calls[0][0]['name'], '雪傀儡披风')

    def test_refresh_failure_reports_reason_and_cleans_worker(self):
        account = self._account()
        AccountPage._refresh_cape_list(account)
        worker = _CapeWorker.instances[0]
        worker.running = False
        worker.error.emit('网络不可用')
        self.assertEqual(
            account.ms_status_label.text, '刷新失败！原因：网络不可用'
        )
        self.assertIs(account._cape_worker, worker)
        worker.finished.emit()
        self.assertIsNone(account._cape_worker)
        self.assertTrue(worker.deleted)

    def test_choose_without_cache_fetches_then_shows_dialog(self):
        account = self._account()
        AccountPage._choose_cape(account)
        self.assertEqual(len(_CapeWorker.instances), 1)
        worker = _CapeWorker.instances[0]
        self.assertTrue(worker.started)
        worker.running = False
        worker.success.emit([
            {'id': 'cape-1', 'alias': 'Pounce', 'name': 'Pounce',
             'state': 'INACTIVE'},
        ])
        self.assertEqual(len(account.dialog_calls), 1)
        self.assertEqual(account.dialog_calls[0][0]['name'], 'Pounce')
        worker.finished.emit()

    def test_cape_dialog_uses_per_pixel_smooth_scroll(self):
        dialog = CapeDialog([], '', None)
        try:
            self.assertEqual(
                dialog.list.verticalScrollMode(),
                QAbstractItemView.ScrollPerPixel,
            )
            self.assertTrue(dialog.list.uniformItemSizes())
        finally:
            dialog.deleteLater()


if __name__ == '__main__':
    unittest.main()
