import hashlib
import json
import os
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from core.components import (
    ComponentError,
    ComponentManager,
    ComponentManifest,
    _replace_with_retry,
    _safe_extract_zip,
    runtime_component_target,
    verify_component,
)
from core.source_race import SourceRanker


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class _Handler(BaseHTTPRequestHandler):
    archive = b''

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = self.archive
        self.send_response(200)
        self.send_header('Content-Type', 'application/zip')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ComponentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def _make_component(self, root: Path, archive_path: Path) -> ComponentManifest:
        files = {
            'PySide6/avcodec-61.dll': b'A' * 1024,
            'PySide6/plugins/multimedia/ffmpegmediaplugin.dll': b'B' * 2048,
        }
        with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as zf:
            for name, body in files.items():
                zf.writestr(name, body)
        archive_bytes = archive_path.read_bytes()
        _Handler.archive = archive_bytes
        target = runtime_component_target()
        manifest = {
            'schema': 1,
            'id': 'media-ffmpeg',
            'version': '1.0.0',
            'app_build': target['app_build'],
            'qt_version': target['qt_version'],
            'arch': target['arch'],
            'total_size': sum(len(v) for v in files.values()),
            'files': [
                {'path': name, 'size': len(body), 'sha256': _sha(body)}
                for name, body in files.items()
            ],
            'archive': {
                'name': 'media-ffmpeg.zip',
                'size': len(archive_bytes),
                'sha256': _sha(archive_bytes),
                'urls': [f'{self.base}/media-ffmpeg.zip'],
            },
        }
        return ComponentManifest.from_dict(manifest)

    def test_missing_corrupt_extra_and_install(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive_path = base / 'media-ffmpeg.zip'
            manifest = self._make_component(base, archive_path)

            component_root = base / 'components' / manifest.id / manifest.version
            status = verify_component(component_root, manifest, full=True)
            self.assertFalse(status.complete)
            self.assertEqual(len(status.missing), 2)

            manager = ComponentManager(
                base / 'components',
                ranker=SourceRanker(cache=False),
            )
            installed = manager.install(manifest)
            self.assertTrue(installed.complete)
            self.assertTrue((component_root / 'PySide6/avcodec-61.dll').is_file())

            # 修改一个字节：大小不变，完整哈希必须发现。
            target = component_root / 'PySide6/avcodec-61.dll'
            target.write_bytes(b'C' * 1024)
            status = manager.check(manifest, full=True)
            self.assertFalse(status.complete)
            self.assertEqual(status.hash_mismatch, ['PySide6/avcodec-61.dll'])

            # 多余文件也要报告。
            (component_root / 'extra.dll').write_bytes(b'D')
            status = manager.check(manifest, full=True, strict_extra=True)
            self.assertIn('extra.dll', status.extra)

            # 强制重新下载可修复损坏/多余文件（“重新下载”按钮路径）。
            reinstalled = manager.install(manifest, force=True)
            self.assertTrue(reinstalled.complete)
            self.assertFalse((component_root / 'extra.dll').exists())

    def test_abi_mismatch_is_rejected_before_download(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            manifest = self._make_component(
                base, base / 'media-ffmpeg.zip'
            )
            manager = ComponentManager(base / 'components')
            with self.assertRaises(ComponentError):
                manager.install(manifest, expected_qt='0.0.0')

    def test_zip_slip_is_rejected(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            archive = base / 'evil.zip'
            with zipfile.ZipFile(archive, 'w') as zf:
                zf.writestr('../evil.txt', b'evil')
            manifest = ComponentManifest.from_dict({
                'schema': 1,
                'id': 'demo',
                'version': '1.0.0',
                'total_size': 1,
                'files': [{'path': 'ok.txt', 'size': 1, 'sha256': _sha(b'x')}],
                'archive': {
                    'name': 'evil.zip',
                    'size': archive.stat().st_size,
                    'sha256': _sha(archive.read_bytes()),
                    'urls': ['http://example.invalid/evil.zip'],
                },
            })
            with self.assertRaises(ComponentError):
                _safe_extract_zip(archive, base / 'extract', manifest)

    def test_replace_retries_after_permission_error(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / 'source'
            target = base / 'target'
            source.write_text('new', encoding='utf-8')
            target.write_text('old', encoding='utf-8')
            real_replace = os.replace
            calls = {'count': 0}

            def flaky_replace(src, dst):
                calls['count'] += 1
                if calls['count'] == 1:
                    raise PermissionError('locked by scanner')
                return real_replace(src, dst)

            with mock.patch(
                'core.components.os.replace', side_effect=flaky_replace
            ):
                _replace_with_retry(source, target, attempts=3)
            self.assertEqual(calls['count'], 2)
            self.assertEqual(target.read_text(encoding='utf-8'), 'new')

    def test_manifest_rejects_bad_hash(self):
        with self.assertRaises(ComponentError):
            ComponentManifest.from_dict({
                'schema': 1,
                'id': 'demo',
                'version': '1.0.0',
                'total_size': 1,
                'files': [{'path': 'a', 'size': 1, 'sha256': 'bad'}],
                'archive': {
                    'name': 'a.zip',
                    'size': 1,
                    'sha256': 'bad',
                    'urls': ['http://example.invalid/a.zip'],
                },
            })


if __name__ == '__main__':
    unittest.main()
