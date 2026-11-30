"""PCL 主页下载事件的文件名/地址安全测试。"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from ui.pcl_home.downloads import (
    _safe_filename, _unique_destination, _valid_url,
    request_homepage_download,
)


class HomepageDownloadTests(unittest.TestCase):
    def test_url_validation(self):
        self.assertTrue(_valid_url('https://example.com/a.jpg'))
        self.assertTrue(_valid_url('http://example.com/a.jpg'))
        self.assertFalse(_valid_url('file:///C:/Windows/win.ini'))
        self.assertFalse(_valid_url('javascript:alert(1)'))
        self.assertFalse(_valid_url('https:///missing-host'))

    def test_filename_is_sanitized(self):
        self.assertEqual(
            _safe_filename('../../evil.jpg', 'https://example.com/a.jpg'),
            'evil.jpg',
        )
        self.assertEqual(
            _safe_filename('a:b?.png', 'https://example.com/a.jpg'),
            'a_b_.png',
        )
        self.assertEqual(
            _safe_filename('CON.txt', 'https://example.com/a.jpg'),
            '_CON.txt',
        )
        self.assertEqual(
            _safe_filename('', 'https://example.com/files/photo.jpg?x=1'),
            'photo.jpg',
        )
        self.assertEqual(
            _safe_filename('', 'https://example.com/'),
            '下载文件',
        )

    def test_unique_destination_adds_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / 'photo.jpg').write_bytes(b'x')
            with mock.patch(
                'ui.pcl_home.downloads._download_dir', return_value=folder
            ):
                dest = _unique_destination('photo.jpg')
            self.assertEqual(dest.name, 'photo (1).jpg')

    def test_invalid_payload_is_rejected_without_dialog(self):
        self.assertIsNone(request_homepage_download('not-a-url'))
        self.assertIsNone(request_homepage_download('file:///C:/x.txt'))


if __name__ == '__main__':
    unittest.main()
