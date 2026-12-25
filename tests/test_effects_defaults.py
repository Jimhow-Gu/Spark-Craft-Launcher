"""Seasonal snow/fireworks defaults and period transitions."""

from __future__ import annotations

import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import ui.main_window as main_window
from ui.main_window import MainWindow


class _Overlay:
    def __init__(self):
        self.calls = []

    def set_active(self, value):
        self.calls.append(bool(value))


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


class EffectsDefaultTests(unittest.TestCase):
    def _fake(self, snow_available=False, fireworks_available=False):
        snow = _Overlay()
        fireworks = _Overlay()
        fake = SimpleNamespace(
            _snow_available=snow_available,
            _fireworks_available=fireworks_available,
            _snow_enabled=True,
            _fireworks_enabled=True,
            snow_overlay=snow,
            fireworks_overlay=fireworks,
            _update_snow_button=lambda: None,
            _update_fireworks_button=lambda: None,
            _position_media_buttons=lambda: None,
            _update_media_buttons=lambda: None,
        )
        return fake, snow, fireworks

    def test_new_season_resets_stale_off_to_on(self):
        config = _FakeConfig({
            'lidong_snow_enabled': False,
            'lidong_snow_season': 'christmas-2025',
        })
        with patch(
            'core.config.ConfigManager', return_value=config
        ), patch(
            'ui.main_window.snow_season_id', return_value='christmas-2026'
        ):
            enabled = main_window._seasonal_effect_default_enabled(
                'snow', True
            )
        self.assertTrue(enabled)
        self.assertTrue(config.data['lidong_snow_enabled'])
        self.assertEqual(
            config.data['lidong_snow_season'], 'christmas-2026'
        )
        self.assertGreaterEqual(config.saved, 1)

    def test_manual_off_in_same_season_is_kept(self):
        config = _FakeConfig({
            'newyear_fireworks_enabled': False,
            'newyear_fireworks_season': 'newyear-2027',
        })
        with patch(
            'core.config.ConfigManager', return_value=config
        ), patch(
            'ui.main_window.fireworks_season_id',
            return_value='newyear-2027',
        ):
            enabled = main_window._seasonal_effect_default_enabled(
                'fireworks', True
            )
        self.assertFalse(enabled)
        self.assertEqual(config.saved, 0)

    def test_refresh_enables_effects_only_in_season(self):
        fake, snow, fireworks = self._fake(False, False)
        with patch(
            'ui.main_window.is_snow_period', return_value=True
        ), patch(
            'ui.main_window.is_fireworks_period', return_value=True
        ), patch(
            'ui.main_window._seasonal_effect_default_enabled',
            return_value=True,
        ):
            MainWindow._refresh_snow_season(fake)
        self.assertTrue(fake._snow_available)
        self.assertTrue(fake._fireworks_available)
        self.assertEqual(snow.calls, [True])
        self.assertEqual(fireworks.calls, [True])

    def test_refresh_disables_effects_outside_season(self):
        fake, snow, fireworks = self._fake(True, True)
        with patch(
            'ui.main_window.is_snow_period', return_value=False
        ), patch(
            'ui.main_window.is_fireworks_period', return_value=False
        ):
            MainWindow._refresh_snow_season(fake)
        self.assertFalse(fake._snow_available)
        self.assertFalse(fake._fireworks_available)
        self.assertEqual(snow.calls, [False])
        self.assertEqual(fireworks.calls, [False])


if __name__ == '__main__':
    unittest.main()
