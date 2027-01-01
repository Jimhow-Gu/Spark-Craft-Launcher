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
            '雪人披风',
        )
        # Snow Golem、Moonlight Trail、Pounce 与新增冬季披风均已收录。
        self.assertEqual(
            translations.lookup('51349abf1d3e4c5e', 'Snow Golem'),
            '雪傀儡披风',
        )
        self.assertEqual(
            translations.lookup('', 'Winter Wings'), '冬翼披风'
        )
        self.assertEqual(
            translations.lookup('', 'Cold Shoulder'), '冷肩披风'
        )
        self.assertEqual(
            translations.lookup('', 'Avalanche'), '雪崩披风'
        )
        self.assertEqual(
            translations.lookup('77f67f8f9b474964', 'Moonlight Trail'),
            '月光小径披风',
        )
        self.assertEqual(
            translations.lookup('2ca5f522cde24c8b', 'Pounce'),
            '扑跃披风',
        )
        # 未收录的旧示例仍会返回空，由调用方使用 MC 英文原名。
        self.assertEqual(
            translations.lookup('910674a2d3964724', 'Unknown Cape'), ''
        )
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
        # 现在只按英文披风名匹配，不再用 id 匹配。
        self.assertEqual(
            translations.lookup('12345678123456789abcdef012345678', ''),
            '',
        )
        self.assertEqual(
            translations.lookup('wrong-id', 'New Cape'), '新披风'
        )
        self.assertEqual(translations.lookup('', 'another cape'), '另一披风')

        flat = parse_cape_translations({'Example Cape': '示例披风'})
        self.assertEqual(flat.lookup('', 'example cape'), '示例披风')

    def test_fetch_uses_remote_json_and_falls_back_on_failure(self):
        payload = {
            'names': {'Cherry Blossom': '樱花披风'},
            'alias_names': {'Snowman': '雪傀儡披风'},
        }

        created = []

        class _Client:
            def __init__(self, timeout=3.0, retries=1):
                self.closed = False
                self.calls = []
                self.headers = []
                created.append(self)

            def get_json(self, url, headers=None, timeout=None):
                self.calls.append(url)
                self.headers.append(dict(headers or {}))
                if 'cdn.jsdelivr' in url:
                    raise RuntimeError('offline')
                return payload

            def close(self):
                self.closed = True

        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / 'cape_translations.json'
            with patch('core.cape_translations.HttpClient', _Client):
                result = fetch_cape_translations(cache_path=cache)
            self.assertEqual(result.lookup('', 'Cherry Blossom'), '樱花披风')
            self.assertEqual(result.lookup('', 'snowman'), '雪傀儡披风')
            self.assertTrue(cache.is_file())
            self.assertIn('_=', created[0].calls[0])
            self.assertIn('no-cache', created[0].headers[0].get('Cache-Control', ''))

            class _Broken(_Client):
                def get_json(self, url, headers=None, timeout=None):
                    self.calls.append(url)
                    raise RuntimeError('offline')

            # 下载失败时使用上一次成功保存的本地翻译缓存。
            with patch('core.cape_translations.HttpClient', _Broken):
                cached = fetch_cape_translations(cache_path=cache)
            self.assertTrue(cached)
            self.assertEqual(cached.lookup('', 'cherry blossom'), '樱花披风')
            self.assertEqual(cached.lookup('', 'snowman'), '雪傀儡披风')

            # 没有旧缓存且下载失败时才回退英文原名。
            missing = Path(tmp) / 'missing' / 'cape_translations.json'
            with patch('core.cape_translations.HttpClient', _Broken):
                empty = fetch_cape_translations(cache_path=missing)
            self.assertFalse(empty)
            self.assertEqual(empty.lookup('e22327fef7324090', 'Snowman'), '')

            # 每次成功刷新都会覆盖缓存为最新内容。
            payload_latest = {
                'names': {'Cherry Blossom': '樱花披风（新）'},
                'alias_names': {'Pounce': '扑跃披风'},
            }
            with patch('core.cape_translations.HttpClient', _Client):
                created[0].calls.clear()
                with patch.object(
                    _Client, 'get_json',
                    lambda self, url, headers=None, timeout=None: payload_latest,
                ):
                    result2 = fetch_cape_translations(cache_path=cache)
            self.assertEqual(result2.lookup('', 'Cherry Blossom'), '樱花披风（新）')
            self.assertEqual(
                fetch_cape_translations.__globals__['load_cached_cape_translations'](
                    cache
                ).lookup('', 'pounce'),
                '扑跃披风',
            )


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

    def test_no_cached_translation_uses_original_english_names(self):
        with patch(
            'core.auth.load_cached_cape_translations',
            return_value=CapeTranslations(),
        ):
            capes = self._auth().get_minecraft_capes()
        self.assertEqual(
            [cape['name'] for cape in capes],
            ['Moonlight Trail', 'Snowman', 'Pounce'],
        )

    def test_refresh_uses_cached_translations_without_network_download(self):
        loaded = []

        def fake_load():
            loaded.append('cached')
            return CapeTranslations(alias_names={'snowman': '雪傀儡披风'})

        auth = object.__new__(AuthManager)

        def fail_request(method, url, payload=None, timeout=30):
            raise RuntimeError(
                'HTTPSConnectionPool(...): SSLError(SSLCertVerificationError(1, '
                "'[SSL: CERTIFICATE_VERIFY_FAILED]'))"
            )

        auth._minecraft_authorized_request = fail_request
        with patch(
            'core.auth.load_cached_cape_translations', side_effect=fake_load
        ), patch('core.auth.fetch_cape_translations') as fetch:
            with self.assertRaises(RuntimeError):
                auth.get_minecraft_capes()
        self.assertEqual(loaded, ['cached'])
        self.assertFalse(fetch.called)

        # 刷新两次都不会重新下载翻译文件。
        auth._minecraft_authorized_request = (
            lambda method, url, payload=None, timeout=30: self._Resp()
        )
        with patch(
            'core.auth.load_cached_cape_translations', side_effect=fake_load
        ), patch('core.auth.fetch_cape_translations') as fetch:
            auth.get_minecraft_capes()
            auth.get_minecraft_capes()
        self.assertEqual(loaded, ['cached', 'cached', 'cached'])
        self.assertFalse(fetch.called)

    def test_ssl_and_network_errors_are_friendly(self):
        from core.auth import friendly_auth_error
        raw = (
            "连接 Minecraft 服务失败：HTTPSConnectionPool(host="
            "'api.minecraftservices.com', port=443): Max retries exceeded "
            "with url: /minecraft/profile (Caused by SSLError("
            "SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED]')))"
        )
        friendly = friendly_auth_error(raw)
        self.assertIn('证书校验失败', friendly)
        self.assertNotIn('HTTPSConnectionPool', friendly)
        self.assertNotIn('SSLError', friendly)
        self.assertIn(
            '网络连接不稳定', friendly_auth_error('HTTPConnectionPool timeout')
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
        self.assertEqual(account.ms_status_label.text, '正在刷新...')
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
            account.ms_status_label.text, '失败！原因：网络不可用'
        )
        self.assertIs(account._cape_worker, worker)
        worker.finished.emit()
        self.assertIsNone(account._cape_worker)
        self.assertTrue(worker.deleted)

    def test_refresh_shows_friendly_message_instead_of_raw_ssl_error(self):
        account = self._account()
        AccountPage._refresh_cape_list(account)
        worker = _CapeWorker.instances[0]
        worker.running = False
        worker.error.emit(
            "连接 Minecraft 服务失败：HTTPSConnectionPool(host="
            "'api.minecraftservices.com', port=443): Max retries exceeded "
            "with url: /minecraft/profile (Caused by SSLError("
            "SSLCertVerificationError(1, '[SSL: CERTIFICATE_VERIFY_FAILED]')))"
        )
        text = account.ms_status_label.text
        self.assertTrue(text.startswith('失败！原因：'))
        self.assertIn('证书校验失败', text)
        self.assertNotIn('HTTPSConnectionPool', text)
        self.assertNotIn('SSLCertVerificationError', text)
        worker.finished.emit()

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


class _CapeApplyWorkerFake:
    instances = []

    def __init__(self, cape_id, cape_name=''):
        self.cape_id = cape_id
        self.cape_name = cape_name
        self.success = _Signal()
        self.error = _Signal()
        self.finished = _Signal()
        self.running = False
        self.started = False
        self.deleted = False
        _CapeApplyWorkerFake.instances.append(self)

    def start(self):
        self.started = True
        self.running = True

    def isRunning(self):
        return self.running

    def deleteLater(self):
        self.deleted = True


class CapeSwitchFlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        _CapeApplyWorkerFake.instances = []
        patcher = patch.object(
            account_mod, 'show_toast',
            lambda text, level='info', parent=None, *a, **k: None,
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        p = patch.object(
            account_mod, 'CapeApplyWorker', _CapeApplyWorkerFake
        )
        p.start()
        self.addCleanup(p.stop)

    def _account(self):
        account = types.SimpleNamespace(
            config=_Config(login_type='microsoft', microsoft_account={
                'uuid': 'player-uuid', 'name': 'Player'}),
            ms_status_label=_Label(),
            _cape_worker=None,
            _cape_apply_worker=None,
            _cape_apply_target=None,
            _refresh_account_info=lambda: None,
        )
        for name in (
            '_cape_account_key', '_load_cached_capes', '_store_cached_capes',
            '_set_cape_status', '_apply_cape', '_on_cape_apply_worker_finished',
            '_on_cape_applied', '_on_cape_apply_error',
        ):
            setattr(
                account, name,
                types.MethodType(getattr(AccountPage, name), account),
            )
        return account

    def test_switch_cape_status_and_repeated_click_guard(self):
        account = self._account()
        cape = {'id': 'cape-1', 'alias': 'Snowman', 'name': '雪傀儡披风'}
        AccountPage._apply_cape(account, cape)
        self.assertEqual(account.ms_status_label.text, '正在切换披风...')
        self.assertEqual(len(_CapeApplyWorkerFake.instances), 1)
        worker = _CapeApplyWorkerFake.instances[0]
        self.assertTrue(worker.started)

        AccountPage._apply_cape(account, cape)
        self.assertEqual(
            account.ms_status_label.text, '当前正在切换披风...'
        )
        self.assertEqual(len(_CapeApplyWorkerFake.instances), 1)

        worker.running = False
        worker.success.emit('雪傀儡披风')
        self.assertEqual(account.ms_status_label.text, '切换成功！')
        worker.finished.emit()
        self.assertIsNone(account._cape_apply_worker)

        AccountPage._apply_cape(account, cape)
        worker = _CapeApplyWorkerFake.instances[1]
        worker.running = False
        worker.error.emit(
            "连接 Minecraft 服务失败：HTTPSConnectionPool(host="
            "'api.minecraftservices.com', port=443): Caused by SSLError("
            "'[SSL: CERTIFICATE_VERIFY_FAILED]')"
        )
        text = account.ms_status_label.text
        self.assertTrue(text.startswith('切换失败！原因：'))
        self.assertIn('证书校验失败', text)
        worker.finished.emit()
        self.assertIsNone(account._cape_apply_worker)


class StartupCapeDownloadTests(unittest.TestCase):
    def setUp(self):
        from core import cape_translations
        cape_translations.reset_startup_download_state()
        self.addCleanup(cape_translations.reset_startup_download_state)

    def test_startup_download_only_once_and_pauses_before_resume(self):
        import tempfile
        import time
        from core import cape_translations

        calls = []

        class _Client:
            def __init__(self, *args, **kwargs):
                pass

            def get_json(self, url, headers=None, timeout=None):
                calls.append(url)
                return {'Snowman': '雪傀儡披风'}

            def close(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / 'cape_translations.json'
            with patch.object(cape_translations, 'HttpClient', _Client):
                cape_translations.pause_cape_translation_download()
                self.assertTrue(
                    cape_translations.start_startup_cape_translation_download(
                        cache_path=cache, urls=('https://example.invalid/capes.json',)
                    )
                )
                self.assertFalse(
                    cape_translations.start_startup_cape_translation_download(
                        cache_path=cache, urls=('https://example.invalid/capes.json',)
                    )
                )
                time.sleep(0.15)
                self.assertEqual(calls, [])
                self.assertTrue(
                    cape_translations.is_cape_translation_download_paused()
                )
                cape_translations.resume_cape_translation_download()
                self.assertTrue(
                    cape_translations.wait_startup_download(timeout=3.0)
                )
                self.assertEqual(len(calls), 1)
                self.assertEqual(
                    cape_translations.load_cached_cape_translations(
                        cache
                    ).lookup(alias='snowman'),
                    '雪傀儡披风',
                )

    def test_update_failure_resumes_translation_once(self):
        from core import cape_translations
        from core.update import UpdateDownloadWorker
        cape_translations.pause_cape_translation_download()
        self.assertTrue(cape_translations.is_cape_translation_download_paused())
        worker = UpdateDownloadWorker({})
        received = []
        worker.failed.connect(lambda message: received.append(message))
        worker._emit_failed('更新下载已取消')
        self.assertEqual(received, ['更新下载已取消'])
        self.assertFalse(
            cape_translations.is_cape_translation_download_paused()
        )


class NetworkTlsAndRetryTests(unittest.TestCase):
    def test_combined_ca_bundle_contains_certifi_and_windows_roots(self):
        from core import net
        fake_root = (
            '-----BEGIN CERTIFICATE-----\n'
            'RkFLRQ==\n'
            '-----END CERTIFICATE-----\n'
        )
        with patch.object(
            net, '_windows_root_pem_blocks', return_value=[fake_root]
        ):
            payload = net._combined_ca_bundle_bytes()
        self.assertIsNotNone(payload)
        self.assertIn(b'BEGIN CERTIFICATE', payload)
        self.assertIn(b'RkFLRQ==', payload)
        self.assertGreater(len(payload), 100000)

        with patch.object(
            net, '_windows_root_pem_blocks', return_value=[]
        ):
            self.assertIsNone(net._combined_ca_bundle_bytes())

    def test_ssl_verify_value_respects_setting_and_env(self):
        from core import net
        path = 'D:/fake/ca.pem'
        with patch.object(net, 'ca_bundle_path', return_value=path),              patch.dict(os.environ, {}, clear=False):
            os.environ.pop('REQUESTS_CA_BUNDLE', None)
            os.environ.pop('CURL_CA_BUNDLE', None)
            self.assertEqual(net.ssl_verify_value(True), path)
            self.assertIs(net.ssl_verify_value(False), False)
            os.environ['REQUESTS_CA_BUNDLE'] = 'D:/custom/ca.pem'
            self.assertEqual(
                net.ssl_verify_value(True), 'D:/custom/ca.pem'
            )

    def test_configure_ssl_environment_fills_missing_only(self):
        from core import net
        path = 'D:/fake/ca.pem'
        with patch.object(net, 'ca_bundle_path', return_value=path),              patch.dict(os.environ, {}, clear=False):
            for key in (
                'REQUESTS_CA_BUNDLE', 'CURL_CA_BUNDLE', 'SSL_CERT_FILE',
            ):
                os.environ.pop(key, None)
            net.configure_ssl_environment()
            self.assertEqual(os.environ['REQUESTS_CA_BUNDLE'], path)
            self.assertEqual(os.environ['CURL_CA_BUNDLE'], path)
            self.assertEqual(os.environ['SSL_CERT_FILE'], path)
            os.environ['REQUESTS_CA_BUNDLE'] = 'D:/keep/ca.pem'
            net.configure_ssl_environment()
            self.assertEqual(
                os.environ['REQUESTS_CA_BUNDLE'], 'D:/keep/ca.pem'
            )

    def _auth_with_config(self):
        class _Cfg:
            def get(self, key, default=None):
                if key == 'microsoft_account':
                    return {'access_token': 'token'}
                if key == 'verify_ssl':
                    return True
                return default

        auth = object.__new__(AuthManager)
        auth.config = _Cfg()
        return auth

    def test_minecraft_request_retries_transient_ssl_failure(self):
        import requests
        auth = self._auth_with_config()
        response = types.SimpleNamespace(status_code=200)
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append(kwargs.get('verify'))
            if len(calls) < 3:
                raise requests.exceptions.SSLError(
                    'certificate verify failed'
                )
            return response

        with patch('core.auth.requests.request', side_effect=fake_request),              patch('core.auth.ssl_verify_value', return_value='ca.pem'),              patch('core.auth.time.sleep') as sleep:
            result = auth._minecraft_authorized_request(
                'get', 'https://api.minecraftservices.com/minecraft/profile'
            )
        self.assertIs(result, response)
        self.assertEqual(calls, ['ca.pem', 'ca.pem', 'ca.pem'])
        self.assertEqual([c.args[0] for c in sleep.call_args_list], [0.35, 0.7])

    def test_minecraft_request_reports_error_after_three_failures(self):
        import requests
        from core.auth import AuthError
        auth = self._auth_with_config()
        calls = []

        def fake_request(method, url, **kwargs):
            calls.append(kwargs.get('verify'))
            raise requests.exceptions.SSLError(
                "certificate verify failed"
            )

        with patch('core.auth.requests.request', side_effect=fake_request),              patch('core.auth.ssl_verify_value', return_value='ca.pem'),              patch('core.auth.time.sleep'):
            with self.assertRaises(AuthError) as ctx:
                auth._minecraft_authorized_request(
                    'get',
                    'https://api.minecraftservices.com/minecraft/profile',
                )
        self.assertEqual(len(calls), 3)
        self.assertIn('连接 Minecraft 服务失败', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
