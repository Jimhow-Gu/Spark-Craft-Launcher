"""PCL homepage preset table contract tests."""

from __future__ import annotations

import unittest

from ui.pcl_home.presets import (
    PRESETS, by_key, by_key_or_pcl, by_pcl_index, visible_presets,
)


class PresetTableTests(unittest.TestCase):
    def test_all_25_indexes_and_21_visible(self):
        self.assertEqual(len(PRESETS), 25)
        self.assertEqual(
            {preset.pcl_index for preset in PRESETS},
            set(range(25)),
        )
        self.assertEqual(len(visible_presets()), 21)
        disabled = {
            preset.pcl_index for preset in PRESETS if not preset.enabled
        }
        self.assertEqual(disabled, {3, 7, 8, 10})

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
