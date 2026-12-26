"""PCL homepage preset table contract tests."""

from __future__ import annotations

import unittest

from ui.pcl_home.presets import (
    PRESETS, by_key, by_key_or_pcl, by_pcl_index, visible_presets,
)


class PresetTableTests(unittest.TestCase):
    def test_remaining_24_indexes_and_18_visible(self):
        # 「你知道吗？」预设已删除，保留其余 PCL 编号。
        self.assertEqual(len(PRESETS), 24)
        self.assertEqual(
            {preset.pcl_index for preset in PRESETS},
            set(range(1, 25)),
        )
        self.assertEqual(len(visible_presets()), 18)
        disabled = {
            preset.pcl_index for preset in PRESETS if not preset.enabled
        }
        self.assertEqual(disabled, {3, 7, 8, 9, 10, 12})
        self.assertIsNone(by_key('hint'))
        self.assertIsNone(by_pcl_index(0))
        # 带明显 PCL 专属标题的预设不出现在设置列表中。
        self.assertNotIn(
            'pcl', ' '.join(p.title for p in visible_presets()).lower()
        )

    def test_keys_are_unique_and_stable(self):
        keys = [preset.key for preset in PRESETS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(by_key('mcnews').pcl_index, 2)
        self.assertEqual(by_key('weather').pcl_index, 23)
        self.assertEqual(by_pcl_index(2).key, 'mcnews')
        self.assertEqual(by_key_or_pcl('minecraft_news').key, 'mcnews')

    def test_sources_and_migrated_urls(self):
        for preset in PRESETS:
            if preset.is_builtin:
                continue
            self.assertTrue(preset.url.startswith(('http://', 'https://')))
            self.assertNotIn('/main/output/', preset.url)
        magazine = by_key('magazine')
        self.assertIn('/output/Custom.xaml', magazine.url)
        self.assertGreaterEqual(len(magazine.fallback_urls), 2)
        weather = by_key('weather')
        self.assertIn('{variable:PCLDailyWeatherPage:choose}', weather.url)

    def test_unknown_preset_falls_back_to_mcnews(self):
        self.assertEqual(by_key_or_pcl('not-exists').key, 'mcnews')
        self.assertEqual(by_key_or_pcl(999).key, 'mcnews')


if __name__ == '__main__':
    unittest.main()
