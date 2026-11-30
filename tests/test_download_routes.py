import unittest

from core.download_routes import asset_candidates


class DownloadRouteTests(unittest.TestCase):
    def test_update_style_route_order(self):
        browser = 'https://github.com/o/r/releases/download/v1/a.zip'
        api = 'https://api.github.com/repos/o/r/releases/assets/123'
        extra = 'https://mirror.example/a.zip'
        candidates = asset_candidates(browser, api, [extra])
        urls = [url for url, _ in candidates]
        headers = dict(candidates)

        self.assertEqual(urls[0], 'https://gh-proxy.com/' + browser)
        self.assertIn('https://ghfast.top/' + browser, urls)
        self.assertIn('https://ghproxy.cc/' + browser, urls)
        self.assertIn('https://ghproxy.net/' + browser, urls)
        self.assertEqual(urls[-1], extra)
        self.assertIn('https://gh-proxy.com/' + api, urls)
        self.assertIn(
            'https://api.kkgithub.com/repos/o/r/releases/assets/123', urls
        )
        self.assertIn(api, urls)
        self.assertEqual(headers[api].get('Accept'), 'application/octet-stream')
        self.assertTrue(headers[extra] == {})

    def test_explicit_urls_only(self):
        candidates = asset_candidates('', '', ['https://a.example/x.zip', 'https://a.example/x.zip'])
        self.assertEqual(candidates, [('https://a.example/x.zip', {})])


if __name__ == '__main__':
    unittest.main()
