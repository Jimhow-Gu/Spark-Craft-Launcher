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
        self.enabled_calls = []

    def set_active(self, value):
        self.calls.append(bool(value))

    def set_enabled(self, value):
        self.enabled_calls.append(bool(value))


class _Decor:
    def __init__(self):
        self.modes = []

    def set_mode(self, mode):
        self.modes.append(mode)

    def setGeometry(self, rect):
        pass

    def lower(self):
        pass


class _Central:
    def rect(self):
        return None


class _Button:
    def __init__(self):
        self.visible = []
        self.tooltips = []

    def setVisible(self, value):
        self.visible.append(bool(value))

    def setToolTip(self, value):
        self.tooltips.append(str(value))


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
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def _fake(self, snow_available=False, fireworks_available=False):
        snow = _Overlay()
        fireworks = _Overlay()
        decor = _Decor()
        fake = SimpleNamespace(
            _snow_available=snow_available,
            _fireworks_available=fireworks_available,
            _snow_enabled=True,
            _fireworks_enabled=True,
            _snow_manual=False,
            _fireworks_manual=False,
            snow_overlay=snow,
            fireworks_overlay=fireworks,
            festival_decor=decor,
            central=_Central(),
            _update_snow_button=lambda: None,
            _update_fireworks_button=lambda: None,
            _position_media_buttons=lambda: None,
            _update_media_buttons=lambda: None,
        )
        fake._refresh_festival_decor = (
            lambda: MainWindow._refresh_festival_decor(fake)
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

    def test_season_timer_targets_next_boundary_and_reschedules(self):
        from datetime import datetime
        # 12 月 26 日之后下一个特效边界是 12 月 31 日 18:00 跨年时段开始。
        self.assertEqual(
            main_window._ms_until_season_boundary(
                datetime(2026, 12, 26, 23, 59, 0)
            ),
            410_461_200,
        )
        # 跨年前一天 17:00 -> 18:00 开始（多 1.2 秒缓冲）。
        self.assertEqual(
            main_window._ms_until_season_boundary(
                datetime(2026, 12, 31, 17, 0, 0)
            ),
            3_601_200,
        )
        # 1 月 1 日 05:00 -> 06:00 跨年时段结束。
        self.assertEqual(
            main_window._ms_until_season_boundary(
                datetime(2027, 1, 1, 5, 0, 0)
            ),
            3_601_200,
        )
        # 平安夜前一天 23:59 -> 24 日 00:00 开始圣诞雪花。
        self.assertEqual(
            main_window._ms_until_season_boundary(
                datetime(2026, 12, 23, 23, 59, 0)
            ),
            61_200,
        )
        timer = SimpleNamespace(delays=[], start=lambda ms: timer.delays.append(ms))
        refreshed = []
        scheduled = []
        fake = SimpleNamespace(
            _snow_check_timer=timer,
            _refresh_snow_season=lambda: refreshed.append(True),
            _schedule_snow_check=lambda: scheduled.append(True),
        )
        MainWindow._on_snow_check_timer(fake)
        self.assertEqual(refreshed, [True])
        self.assertEqual(scheduled, [True])
        MainWindow._schedule_snow_check(fake)
        self.assertEqual(len(timer.delays), 1)
        self.assertGreaterEqual(timer.delays[0], 1000)
        self.assertLessEqual(timer.delays[0], 5 * 60 * 1000)

    def test_refresh_enables_effects_only_in_season(self):
        fake, snow, fireworks = self._fake(False, False)
        with patch(
            'ui.main_window.is_snow_period', return_value=True
        ), patch(
            'ui.main_window.is_fireworks_period', return_value=True
        ), patch(
            'ui.main_window.is_christmas', return_value=True
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=False
        ), patch(
            'ui.main_window._seasonal_effect_default_enabled',
            return_value=True,
        ):
            MainWindow._refresh_snow_season(fake)
        self.assertTrue(fake._snow_available)
        self.assertTrue(fake._fireworks_available)
        self.assertEqual(snow.calls, [True])
        self.assertEqual(fireworks.calls, [True])
        self.assertEqual(fake.festival_decor.modes[-1], 'christmas')

    def test_refresh_disables_effects_outside_season(self):
        fake, snow, fireworks = self._fake(True, True)
        with patch(
            'ui.main_window.is_snow_period', return_value=False
        ), patch(
            'ui.main_window.is_fireworks_period', return_value=False
        ), patch(
            'ui.main_window.is_christmas', return_value=False
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=False
        ):
            MainWindow._refresh_snow_season(fake)
        self.assertFalse(fake._snow_available)
        self.assertFalse(fake._fireworks_available)
        self.assertEqual(snow.calls, [False])
        self.assertEqual(fireworks.calls, [False])
        self.assertEqual(fake.festival_decor.modes[-1], '')

    def test_refresh_keeps_spring_decor_after_fireworks_end(self):
        fake, snow, fireworks = self._fake(True, True)
        with patch(
            'ui.main_window.is_snow_period', return_value=True
        ), patch(
            'ui.main_window.is_fireworks_period', return_value=False
        ), patch(
            'ui.main_window.is_christmas', return_value=False
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=True
        ):
            MainWindow._refresh_snow_season(fake)
        self.assertTrue(fake._snow_available)
        self.assertTrue(fake._snow_enabled)
        self.assertFalse(fake._fireworks_available)
        self.assertFalse(fake._fireworks_enabled)
        self.assertEqual(snow.calls, [])
        self.assertEqual(fireworks.calls, [False])
        self.assertEqual(fake.festival_decor.modes[-1], 'spring')

    def test_refresh_updates_decor_even_if_availability_unchanged(self):
        fake, snow, fireworks = self._fake(True, False)
        with patch(
            'ui.main_window.is_snow_period', return_value=True
        ), patch(
            'ui.main_window.is_fireworks_period', return_value=False
        ), patch(
            'ui.main_window.is_christmas', return_value=True
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=False
        ):
            MainWindow._refresh_snow_season(fake)
        self.assertEqual(fake.festival_decor.modes[-1], 'christmas')
        self.assertEqual(snow.calls, [])
        self.assertEqual(fireworks.calls, [])

    def test_spring_festival_decor_covers_full_holiday(self):
        fake, snow, fireworks = self._fake(True, True)
        with patch(
            'ui.main_window.is_christmas', return_value=False
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=True
        ):
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], 'spring')
            # 初二至初五没有烟花但仍有雪花，春节彩蛋保持显示。
            fake._fireworks_available = False
            fake._fireworks_enabled = False
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], 'spring')
            # 只开烟花、关掉雪花时（除夕/初一）仍显示春节彩蛋。
            fake._fireworks_available = True
            fake._snow_enabled = False
            fake._fireworks_enabled = True
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], 'spring')
            # 两个效果都关闭时隐藏。
            fake._fireworks_enabled = False
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], '')
            fake._snow_enabled = True
            fake._fireworks_enabled = False
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], 'spring')

    def test_christmas_decor_follows_snow_switch(self):
        fake, snow, fireworks = self._fake(True, True)
        with patch(
            'ui.main_window.is_christmas', return_value=True
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=False
        ):
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], 'christmas')
            fake._snow_enabled = False
            MainWindow._refresh_festival_decor(fake)
            self.assertEqual(fake.festival_decor.modes[-1], '')

    def test_festival_menu_actions_sync_with_switches(self):
        state = {'snow': False, 'fireworks': False}
        toggles = []

        def toggle_snow():
            state['snow'] = not state['snow']
            toggles.append(('snow', state['snow']))

        def toggle_fireworks():
            state['fireworks'] = not state['fireworks']
            toggles.append(('fireworks', state['fireworks']))

        fake = SimpleNamespace(
            _snow_available=True,
            _fireworks_available=True,
            _snow_enabled=False,
            _fireworks_enabled=False,
            _toggle_snow_effect=toggle_snow,
            _toggle_fireworks_effect=toggle_fireworks,
        )
        fake._set_snow_effect_enabled = (
            lambda value: MainWindow._set_snow_effect_enabled(fake, value)
        )
        fake._set_fireworks_effect_enabled = (
            lambda value: MainWindow._set_fireworks_effect_enabled(fake, value)
        )

        def rebuild():
            fake._snow_enabled = state['snow']
            fake._fireworks_enabled = state['fireworks']
            return MainWindow._build_festival_menu(fake)

        menu = rebuild()
        actions = {action.text(): action for action in menu.actions()}
        snow_action = actions['雪花（圣诞彩蛋）']
        fireworks_action = actions['烟花（春节彩蛋）']
        self.assertTrue(snow_action.isCheckable())
        self.assertTrue(fireworks_action.isCheckable())
        self.assertFalse(snow_action.isChecked())
        self.assertFalse(fireworks_action.isChecked())

        snow_action.trigger()
        self.assertEqual(toggles[-1], ('snow', True))
        menu2 = rebuild()
        actions2 = {action.text(): action for action in menu2.actions()}
        self.assertTrue(actions2['雪花（圣诞彩蛋）'].isChecked())
        self.assertFalse(actions2['烟花（春节彩蛋）'].isChecked())

        actions2['烟花（春节彩蛋）'].trigger()
        self.assertEqual(toggles[-1], ('fireworks', True))
        self.assertEqual(state, {'snow': True, 'fireworks': True})
        # 不在对应节日时间时菜单项隐藏/禁用，不能触发。
        fake._snow_available = False
        fake._fireworks_available = False
        menu3 = rebuild()
        actions3 = {action.text(): action for action in menu3.actions()}
        self.assertFalse(actions3['雪花（圣诞彩蛋）'].isVisible())
        self.assertFalse(actions3['雪花（圣诞彩蛋）'].isEnabled())
        self.assertFalse(actions3['烟花（春节彩蛋）'].isVisible())
        self.assertFalse(actions3['烟花（春节彩蛋）'].isEnabled())
        menu.deleteLater()
        menu2.deleteLater()
        menu3.deleteLater()

    def test_media_buttons_at_most_four_and_wrap_in_collapsed_sidebar(self):
        class _MediaButton:
            def __init__(self, visible=True):
                self._visible = visible
                self.pos = (0, 0)

            def width(self):
                return 28

            def height(self):
                return 28

            def isVisible(self):
                return self._visible

            def move(self, x, y):
                self.pos = (x, y)

        class _Row:
            def __init__(self):
                self.height = 28
                self.updated = 0

            def setFixedHeight(self, value):
                self.height = value

            def update(self):
                self.updated += 1

        class _Panel:
            def __init__(self):
                self.updated = 0

            def width(self):
                return 90

            def update(self):
                self.updated += 1

        buttons = [_MediaButton() for _ in range(5)]
        fake = SimpleNamespace(
            video_toggle_btn=buttons[0],
            music_toggle_btn=buttons[1],
            snow_toggle_btn=buttons[2],
            fireworks_toggle_btn=buttons[3],
            media_row=_Row(),
            left_panel=_Panel(),
        )
        fake._media_button_targets = (
            lambda width: MainWindow._media_button_targets(fake, width)
        )
        fake._media_targets_height = (
            lambda targets: MainWindow._media_targets_height(targets)
        )
        targets = MainWindow._media_button_targets(fake, 90)
        self.assertLessEqual(len(targets), 4)
        self.assertEqual(len(targets), 4)
        by_button = {id(button): (x, y) for button, x, y in targets}
        # 上排雪花/烟花，下排视频/音乐，两列对齐成田字。
        self.assertEqual(by_button[id(buttons[2])][1], 0)
        self.assertEqual(by_button[id(buttons[3])][1], 0)
        self.assertEqual(by_button[id(buttons[0])][1], 30)
        self.assertEqual(by_button[id(buttons[1])][1], 30)
        self.assertEqual(by_button[id(buttons[2])][0], by_button[id(buttons[0])][0])
        self.assertEqual(by_button[id(buttons[3])][0], by_button[id(buttons[1])][0])
        self.assertLess(by_button[id(buttons[2])][0], by_button[id(buttons[3])][0])
        for button, x, y in targets:
            self.assertGreaterEqual(x, 0)
            self.assertLessEqual(x + button.width(), 90)
        MainWindow._position_media_buttons(fake, 90)
        self.assertEqual(fake.media_row.height, 58)
        # 展开侧栏也不横排，仍然是同样的 2×2 田字对齐。
        expanded = MainWindow._media_button_targets(fake, 180)
        expanded_map = {id(button): (x, y) for button, x, y in expanded}
        self.assertEqual(len(expanded), 4)
        self.assertEqual(expanded_map[id(buttons[2])][1], 0)
        self.assertEqual(expanded_map[id(buttons[3])][1], 0)
        self.assertEqual(expanded_map[id(buttons[0])][1], 30)
        self.assertEqual(expanded_map[id(buttons[1])][1], 30)
        self.assertEqual(expanded_map[id(buttons[2])][0], expanded_map[id(buttons[0])][0])
        self.assertEqual(expanded_map[id(buttons[3])][0], expanded_map[id(buttons[1])][0])
        # 居中：两列整体在侧栏宽度内左右对称。
        left = expanded_map[id(buttons[2])][0]
        right = 180 - (expanded_map[id(buttons[3])][0] + buttons[3].width())
        self.assertEqual(left, right)
        # 第 5 个按钮不会出现在这里（至多 4 个）。
        self.assertTrue(all(button in buttons[:4] for button, _x, _y in expanded))

    def test_effect_buttons_open_only_in_corresponding_season(self):
        snow = _Overlay()
        fireworks = _Overlay()
        decor = _Decor()
        snow_btn = _Button()
        fireworks_btn = _Button()
        fake = SimpleNamespace(
            _snow_available=False,
            _fireworks_available=False,
            _snow_enabled=False,
            _fireworks_enabled=False,
            snow_overlay=snow,
            fireworks_overlay=fireworks,
            festival_decor=decor,
            central=_Central(),
            snow_toggle_btn=snow_btn,
            fireworks_toggle_btn=fireworks_btn,
        )
        fake._update_snow_button = lambda: MainWindow._update_snow_button(fake)
        fake._update_fireworks_button = (
            lambda: MainWindow._update_fireworks_button(fake)
        )
        fake._refresh_festival_decor = (
            lambda: MainWindow._refresh_festival_decor(fake)
        )
        config = _FakeConfig()
        with patch(
            'core.config.ConfigManager', return_value=config
        ), patch(
            'ui.main_window.set_button_icon'
        ), patch(
            'ui.main_window.is_christmas', return_value=False
        ), patch(
            'ui.main_window.is_spring_festival_period', return_value=False
        ):
            MainWindow._update_snow_button(fake)
            MainWindow._update_fireworks_button(fake)
            # 非节日时间两个按钮都隐藏，点击也不会预览特效。
            self.assertEqual(snow_btn.visible[-1], False)
            self.assertEqual(fireworks_btn.visible[-1], False)
            MainWindow._toggle_snow_effect(fake)
            MainWindow._toggle_fireworks_effect(fake)
            self.assertFalse(fake._snow_enabled)
            self.assertFalse(fake._fireworks_enabled)
            self.assertEqual(snow.enabled_calls, [])
            self.assertEqual(fireworks.enabled_calls, [])

            # 圣诞/雪花时段只开放雪花按钮。
            fake._snow_available = True
            MainWindow._update_snow_button(fake)
            MainWindow._update_fireworks_button(fake)
            self.assertEqual(snow_btn.visible[-1], True)
            self.assertEqual(fireworks_btn.visible[-1], False)
            MainWindow._toggle_snow_effect(fake)
            self.assertTrue(fake._snow_enabled)
            self.assertEqual(snow.enabled_calls[-1], True)

            # 烟花时段开放烟花按钮。
            fake._fireworks_available = True
            MainWindow._update_fireworks_button(fake)
            self.assertEqual(fireworks_btn.visible[-1], True)
            MainWindow._toggle_fireworks_effect(fake)
            self.assertTrue(fake._fireworks_enabled)
            self.assertEqual(fireworks.enabled_calls[-1], True)

            MainWindow._toggle_snow_effect(fake)
            self.assertFalse(fake._snow_enabled)
            self.assertEqual(snow.enabled_calls[-1], False)


if __name__ == '__main__':
    unittest.main()
