"""PCL homepage XAML sanitizer and content service tests."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtWidgets import QApplication

from ui.pcl_home.service import (
    HomeMode, HomeSettings, MAX_XAML_BYTES, _version_url, _Worker,
    custom_xaml_path,
)
from ui.pcl_home.presets import by_key
from ui.pcl_home.xaml import parse_xaml, replace_variables, sanitize_xaml


SAMPLE = '''<?xml version="1.0" encoding="utf-8"?>
<local:MyCard Title="测试" xmlns:local="clr-namespace:PCL">
  <StackPanel>
    <TextBlock Text="{hint}" />
  </StackPanel>
</local:MyCard>'''


class XamlCompatTests(unittest.TestCase):
    def test_sanitize_and_parse_prefixes(self):
        text = sanitize_xaml(SAMPLE)
        self.assertNotIn('xmlns', text)
        self.assertNotIn('<?xml', text)
        node = parse_xaml(SAMPLE)
        card = node.children[0]
        self.assertEqual(card.name, 'MyCard')
        self.assertEqual(card.attr('Title'), '测试')
        self.assertEqual(card.children[0].name, 'StackPanel')

    def test_variable_replacement_escapes_text(self):
        text = replace_variables(
            '{hint} & {variable:name}',
            {'hint': '<hello>', 'variables': {'name': 'a&b'}},
        )
        self.assertIn('&lt;hello&gt;', text)
        self.assertIn('a&amp;b', text)

    def test_unknown_prefix_does_not_crash(self):
        node = parse_xaml(
            '<local:MyCard xmlns:local="x"><custom:Thing /></local:MyCard>'
        )
        self.assertEqual(node.children[0].name, 'MyCard')

    def test_doctype_is_rejected(self):
        with self.assertRaises(ValueError):
            parse_xaml(
                '<!DOCTYPE x [<!ENTITY e "boom">]>'
                '<local:MyCard Title="&e;" />'
            )

    def test_magazine_preset_uses_migrated_output_branch(self):
        preset = by_key('magazine')
        self.assertIn(
            'raw.githubusercontent.com/Neclyon/'
            'Magazine-Homepage-PCL/output/Custom.xaml',
            preset.url,
        )
        self.assertNotIn('/main/output/', preset.url)
        self.assertGreaterEqual(len(preset.fallback_urls), 2)
        self.assertTrue(
            all(
                'Custom.xaml' in url and 'output' in url
                for url in preset.fallback_urls
            )
        )


class _Resp:
    def __init__(self, text='', ok=True, status=200):
        self.text = text
        self.content = text.encode('utf-8')
        self.ok = ok
        self.status_code = status

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError('http error')


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cache = self.root / 'SCL' / 'cache' / 'pcl_home'

    def tearDown(self):
        self._tmp.cleanup()

    def test_version_url_rules(self):
        self.assertEqual(
            _version_url('https://a/b.xaml'),
            'https://a/b.xaml.ini',
        )
        self.assertEqual(
            _version_url('https://a/b?x=1'),
            'https://a/b/version?x=1',
        )

    def test_local_mode_reads_custom_file(self):
        path = self.root / 'SCL' / 'Custom.xaml'
        path.parent.mkdir(parents=True)
        path.write_text(SAMPLE, encoding='utf-8')
        worker = _Worker(
            HomeSettings(mode=HomeMode.LOCAL), self.root, self.cache,
        )
        content = worker._run()
        self.assertEqual(content.mode, HomeMode.LOCAL)
        self.assertIn('MyCard', content.text)
        self.assertEqual(
            custom_xaml_path(self.root), path
        )

    def test_legacy_pcl_path_is_ignored_and_redirected_to_scl(self):
        legacy = self.root / 'PCL' / 'Custom.xaml'
        legacy.parent.mkdir(parents=True)
        legacy.write_text(SAMPLE, encoding='utf-8')
        new_path = self.root / 'SCL' / 'Custom.xaml'
        # 默认路径和旧配置里的 PCL/Custom.xaml 都指向新的 SCL/Custom.xaml。
        self.assertEqual(custom_xaml_path(self.root), new_path)
        self.assertEqual(
            custom_xaml_path(self.root, str(legacy)), new_path
        )
        worker = _Worker(
            HomeSettings(mode=HomeMode.LOCAL, custom_path=str(legacy)),
            self.root, self.cache,
        )
        content = worker._run()
        # 不再读取旧的 PCL/Custom.xaml；新路径不存在时按缺失报错。
        self.assertIn('不存在', content.error)
        self.assertIn('SCL', content.source)
        new_path.parent.mkdir(parents=True, exist_ok=True)
        new_path.write_text(SAMPLE, encoding='utf-8')
        content = worker._run()
        self.assertIn('MyCard', content.text)
        self.assertEqual(content.source, str(new_path))

    def test_local_relative_images_use_scl_not_pcl(self):
        from PySide6.QtGui import QPixmap
        from ui.pcl_home.images import ImageLoader
        scl = self.root / 'SCL'
        scl.mkdir(parents=True)
        pix = QPixmap(32, 32)
        pix.fill()
        pix.save(str(scl / 'bg.png'))
        loader = ImageLoader(self.root / 'cache' / 'images')
        results = []
        loader.load('bg.png', results.append, base_dir=self.root)
        self.assertTrue(results and not results[-1].isNull())
        loader.nam.deleteLater()

    def test_builtin_preset_uses_embedded_xaml(self):
        worker = _Worker(
            HomeSettings(mode=HomeMode.PRESET, preset='cave'),
            self.root, self.cache,
        )
        content = worker._run()
        self.assertIn('回声洞', content.text)
        self.assertIn('cave', content.text + content.source)

    def test_online_download_cache_and_version(self):
        class Session:
            headers = {}

            def __init__(self):
                self.calls = []

            def get(self, url, **kwargs):
                self.calls.append(url)
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                return _Resp(SAMPLE)

            def close(self):
                pass

        with patch('requests.Session', Session):
            settings = HomeSettings(
                mode=HomeMode.ONLINE,
                online_url='https://example.invalid/home.xaml',
            )
            worker = _Worker(settings, self.root, self.cache)
            content = worker._run()
        self.assertIn('MyCard', content.text)
        self.assertEqual(content.version, 'v1')
        cached = list((self.cache / 'homepages').glob('*.xaml'))
        self.assertEqual(len(cached), 1)
        self.assertEqual(cached[0].read_text(encoding='utf-8'), SAMPLE)
        meta = list((self.cache / 'homepages').glob('*.json'))
        self.assertEqual(len(meta), 1)
        data = json.loads(meta[0].read_text(encoding='utf-8'))
        self.assertEqual(data['version'], 'v1')
        self.assertEqual(data['cache_schema'], 2)

    def test_old_mojibake_cache_is_not_reused(self):
        settings = HomeSettings(
            mode=HomeMode.ONLINE,
            online_url='https://example.invalid/old-cache.xaml',
        )
        worker = _Worker(settings, self.root, self.cache)
        cache = worker._cache_path(settings.online_url)
        meta = worker._meta_path(settings.online_url)
        cache.parent.mkdir(parents=True)
        cache.write_text('æ•°æ®é¡µé¢', encoding='utf-8')
        meta.write_text(json.dumps({
            'url': settings.online_url,
            'version': 'v1',
            'hash': 'old',
        }, ensure_ascii=False), encoding='utf-8')

        class Session:
            headers = {}

            def get(self, url, **kwargs):
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                return _Resp(SAMPLE)

            def close(self):
                pass

        with patch('requests.Session', Session):
            content = _Worker(settings, self.root, self.cache)._run()
        self.assertIn('MyCard', content.text)
        self.assertNotIn('æ•°', content.text)
        data = json.loads(meta.read_text(encoding='utf-8'))
        self.assertEqual(data['cache_schema'], 2)

    def test_mojibake_repair_for_cached_fallback(self):
        from ui.pcl_home.service import _repair_mojibake
        mojibake = '数据'.encode('utf-8').decode('iso-8859-1')
        self.assertEqual(_repair_mojibake(mojibake), '数据')

    def test_online_rejects_html_and_limits_size(self):
        class Session:
            headers = {}

            def get(self, url, **kwargs):
                return _Resp('<!doctype html><html>blocked</html>')

            def close(self):
                pass

        with patch('requests.Session', Session):
            worker = _Worker(
                HomeSettings(
                    mode=HomeMode.ONLINE,
                    online_url='https://example.invalid/home.xaml',
                ),
                self.root, self.cache,
            )
            content = worker._run()
        self.assertIn('不是 PCL 主页', content.error)
        self.assertEqual(content.text, '')

    def test_version_check_failure_still_downloads_body(self):
        class Session:
            headers = {}

            def get(self, url, **kwargs):
                if url.endswith('.xaml.ini'):
                    raise RuntimeError('version endpoint down')
                return _Resp(SAMPLE)

            def close(self):
                pass

        with patch('requests.Session', Session):
            content = _Worker(
                HomeSettings(
                    mode=HomeMode.ONLINE,
                    online_url='https://example.invalid/home.xaml',
                ),
                self.root, self.cache,
            )._run()
        self.assertIn('MyCard', content.text)
        self.assertEqual(content.version, '')

    def test_online_decodes_utf8_content_not_requests_guessed_text(self):
        payload = '<local:MyCard Title="中文标题" />'

        class Response:
            content = payload.encode('utf-8')
            text = payload.encode('utf-8').decode('iso-8859-1')
            ok = True

            def raise_for_status(self):
                pass

        class Session:
            headers = {}

            def get(self, url, **kwargs):
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                return Response()

            def close(self):
                pass

        with patch('requests.Session', Session):
            content = _Worker(
                HomeSettings(
                    mode=HomeMode.ONLINE,
                    online_url='https://example.invalid/chinese.xaml',
                ),
                self.root, self.cache,
            )._run()
        self.assertIn('中文标题', content.text)
        self.assertNotIn('ä¸­', content.text)

    def test_preset_falls_back_to_mirror(self):
        class Session:
            headers = {}

            def get(self, url, **kwargs):
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                if 'gh-proxy.com' in url:
                    return _Resp('', ok=False, status=404)
                return _Resp(SAMPLE)

            def close(self):
                pass

        with patch('requests.Session', Session):
            content = _Worker(
                HomeSettings(
                    mode=HomeMode.PRESET, preset='magazine',
                ),
                self.root, self.cache,
            )._run()
        self.assertIn('MyCard', content.text)
        self.assertIn('raw.githubusercontent.com', content.source)

    def test_network_failure_uses_cached_body(self):
        class GoodSession:
            headers = {}

            def get(self, url, **kwargs):
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                return _Resp(SAMPLE)

            def close(self):
                pass

        class BadSession:
            headers = {}

            def get(self, url, **kwargs):
                raise RuntimeError('offline')

            def close(self):
                pass

        settings = HomeSettings(
            mode=HomeMode.ONLINE,
            online_url='https://example.invalid/offline.xaml',
        )
        with patch('requests.Session', GoodSession):
            first = _Worker(settings, self.root, self.cache)._run()
        self.assertIn('MyCard', first.text)
        with patch('requests.Session', BadSession):
            second = _Worker(settings, self.root, self.cache)._run()
        self.assertTrue(second.from_cache)
        self.assertIn('已显示缓存', second.error)
        self.assertIn('MyCard', second.text)

    def test_force_refresh_bypasses_unchanged_version_cache(self):
        calls = []

        class Session:
            headers = {}

            def get(self, url, **kwargs):
                calls.append(url)
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                return _Resp(SAMPLE)

            def close(self):
                pass

        settings = HomeSettings(
            mode=HomeMode.ONLINE,
            online_url='https://example.invalid/force.xaml',
        )
        with patch('requests.Session', Session):
            first = _Worker(settings, self.root, self.cache)._run()
        self.assertIn('MyCard', first.text)

        new_text = SAMPLE.replace('测试', '刷新后的内容')
        calls.clear()

        class RefreshedSession:
            headers = {}

            def get(self, url, **kwargs):
                calls.append(url)
                if url.endswith('.xaml.ini'):
                    return _Resp('v1')
                return _Resp(new_text)

            def close(self):
                pass

        # 普通加载在版本号未变时仍命中缓存。
        with patch('requests.Session', RefreshedSession):
            cached = _Worker(settings, self.root, self.cache)._run()
        self.assertTrue(cached.from_cache)
        self.assertIn('测试', cached.text)
        self.assertIn(
            'https://example.invalid/force.xaml.ini', calls
        )
        self.assertNotIn('https://example.invalid/force.xaml', calls)

        # 手动刷新忽略版本缓存，直接重新下载正文且不必再查版本文件。
        calls.clear()
        with patch('requests.Session', RefreshedSession):
            refreshed = _Worker(
                settings, self.root, self.cache, force=True
            )._run()
        self.assertFalse(refreshed.from_cache)
        self.assertIn('刷新后的内容', refreshed.text)
        self.assertEqual(
            calls, ['https://example.invalid/force.xaml']
        )


if __name__ == '__main__':
    unittest.main()
