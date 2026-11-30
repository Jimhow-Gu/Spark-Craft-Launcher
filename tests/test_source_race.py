import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from core.source_race import SourceRanker


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/html':
            body = b'<!doctype html><html>not a file</html>'
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/404':
            self.send_response(404)
            self.end_headers()
            return
        size = 128 * 1024
        body = b'x' * size
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('Content-Length', str(size))
        self.end_headers()
        if path == '/slow':
            for start in range(0, size, 8192):
                try:
                    self.wfile.write(body[start:start + 8192])
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    return
                time.sleep(0.01)
        else:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass


class SourceRaceTests(unittest.TestCase):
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

    def test_fast_source_wins(self):
        ranker = SourceRanker(
            sample_bytes=64 * 1024,
            timeout=(1.0, 3.0),
            cache=False,
            max_workers=2,
        )
        urls = [f'{self.base}/slow', f'{self.base}/fast']
        with mock.patch('core.source_race.network_available', return_value=True):
            ranked = ranker.rank(urls)
        self.assertEqual(ranked[0], urls[1])

    def test_html_and_404_are_not_healthy(self):
        ranker = SourceRanker(
            sample_bytes=64 * 1024,
            timeout=(1.0, 3.0),
            cache=False,
        )
        urls = [f'{self.base}/fast', f'{self.base}/html', f'{self.base}/404']
        with mock.patch('core.source_race.network_available', return_value=True):
            ranked = ranker.rank(urls)
        self.assertEqual(ranked[0], urls[0])
        self.assertIn(urls[1], ranked[1:])
        self.assertIn(urls[2], ranked[1:])

    def test_failed_url_does_not_poison_host_cache(self):
        ranker = SourceRanker(cache=True)
        bad = ranker.probe(f'{self.base}/404')
        ranker._remember(bad)
        self.assertIsNone(ranker.cached(f'{self.base}/fast'))

        good = ranker.probe(f'{self.base}/fast')
        ranker._remember(good)
        self.assertIsNotNone(ranker.cached(f'{self.base}/fast'))

    def test_offline_keeps_caller_order(self):
        ranker = SourceRanker(cache=False)
        urls = [f'{self.base}/slow', f'{self.base}/fast']
        with mock.patch('core.source_race.network_available', return_value=False):
            ranked = ranker.rank(urls)
        self.assertEqual(ranked, urls)
        self.assertTrue(ranker.last_offline)


if __name__ == '__main__':
    unittest.main()
