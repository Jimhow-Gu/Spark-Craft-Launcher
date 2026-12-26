"""Seasonal snow/fireworks schedule tests."""

from __future__ import annotations

import os
import unittest
from datetime import date, datetime

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from core.seasonal import (
    fireworks_season_id,
    is_christmas,
    is_fireworks_period,
    is_lidong,
    is_snow_period,
    is_spring_festival_fireworks_period,
    is_spring_festival_period,
    lidong_date,
    lunar_new_year_date,
    next_season_boundary,
    snow_season_id,
)


class SeasonalScheduleTests(unittest.TestCase):
    def test_snow_only_on_christmas_eve_and_christmas_day(self):
        self.assertTrue(is_christmas(date(2026, 12, 24)))
        self.assertTrue(is_christmas(date(2026, 12, 25)))
        self.assertFalse(is_christmas(date(2026, 12, 26)))
        self.assertFalse(is_christmas(date(2026, 12, 23)))
        for day in (date(2026, 12, 24), date(2026, 12, 25)):
            self.assertTrue(is_snow_period(day))
        # 圣诞前后其他日期不下雪，立冬单独恢复下雪。
        lidong = lidong_date(2026)
        self.assertTrue(is_lidong(lidong))
        self.assertTrue(is_snow_period(lidong))
        self.assertFalse(is_snow_period(lidong + __import__('datetime').timedelta(days=1)))
        self.assertFalse(is_snow_period(date(2026, 12, 26)))
        self.assertFalse(is_snow_period(date(2026, 12, 23)))

    def test_new_year_eve_window_fireworks_and_snow(self):
        before = datetime(2026, 12, 31, 17, 59, 59)
        start = datetime(2026, 12, 31, 18, 0, 0)
        late = datetime(2027, 1, 1, 5, 59, 59)
        end = datetime(2027, 1, 1, 6, 0, 0)
        for moment in (before, end, datetime(2027, 1, 2, 12, 0)):
            self.assertFalse(is_snow_period(moment))
            self.assertFalse(is_fireworks_period(moment))
        for moment in (start, late):
            self.assertTrue(is_snow_period(moment))
            self.assertTrue(is_fireworks_period(moment))
        # 12 月 31 日 18 点前不提前放，1 月 1 日 6 点后立刻结束。
        self.assertFalse(is_fireworks_period(datetime(2026, 12, 31, 17, 59, 0)))
        self.assertFalse(is_fireworks_period(datetime(2027, 1, 1, 6, 0, 1)))
        self.assertFalse(is_fireworks_period(date(2027, 1, 2)))

    def test_spring_festival_snow_full_holiday_fireworks_eve_and_day(self):
        from datetime import timedelta
        cny = lunar_new_year_date(2027)
        eve = cny - timedelta(days=1)
        self.assertTrue(is_spring_festival_period(cny))
        self.assertTrue(is_spring_festival_fireworks_period(eve))
        self.assertTrue(is_spring_festival_fireworks_period(cny))
        # 除夕与正月初一全天烟花 + 雪花。
        for day in (eve, cny):
            for hour in (0, 12, 23):
                moment = datetime(day.year, day.month, day.day, hour, 30)
                self.assertTrue(is_fireworks_period(moment))
                self.assertTrue(is_snow_period(moment))
        # 春节假期其余日期（初二至初五）只有雪花和春节彩蛋，没有烟花。
        for offset in (2, 3, 4, 5):
            day = cny + timedelta(days=offset)
            self.assertTrue(is_spring_festival_period(day))
            self.assertTrue(is_snow_period(day))
            self.assertFalse(is_fireworks_period(day))
        self.assertFalse(is_snow_period(cny + timedelta(days=6)))
        self.assertFalse(is_fireworks_period(cny + timedelta(days=6)))
        self.assertEqual(snow_season_id(cny), 'spring-2027')
        self.assertEqual(snow_season_id(cny + timedelta(days=3)), 'spring-2027')
        self.assertEqual(fireworks_season_id(cny), 'spring-2027')
        self.assertEqual(fireworks_season_id(eve), 'spring-2027')
        self.assertEqual(fireworks_season_id(cny + timedelta(days=2)), '')

    def test_season_ids_follow_new_schedule(self):
        self.assertEqual(
            snow_season_id(datetime(2026, 12, 24, 12, 0)),
            'christmas-2026',
        )
        self.assertEqual(
            snow_season_id(datetime(2026, 12, 25, 23, 59)),
            'christmas-2026',
        )
        self.assertEqual(
            snow_season_id(datetime(2026, 12, 31, 18, 0)),
            'newyear-2027',
        )
        self.assertEqual(
            snow_season_id(datetime(2027, 1, 1, 5, 0)),
            'newyear-2027',
        )
        self.assertEqual(
            fireworks_season_id(datetime(2026, 12, 31, 18, 0)),
            'newyear-2027',
        )
        self.assertEqual(
            fireworks_season_id(datetime(2027, 1, 1, 5, 0)),
            'newyear-2027',
        )
        self.assertEqual(snow_season_id(datetime(2026, 12, 26, 0, 0)), '')
        self.assertEqual(
            fireworks_season_id(datetime(2027, 2, 6, 12, 0)),
            'spring-2027',
        )

    def test_next_season_boundary_hits_evening_and_morning(self):
        self.assertEqual(
            next_season_boundary(datetime(2026, 12, 30, 12, 0)),
            datetime(2026, 12, 31, 18, 0),
        )
        self.assertEqual(
            next_season_boundary(datetime(2027, 1, 1, 5, 0)),
            datetime(2027, 1, 1, 6, 0),
        )
        self.assertEqual(
            next_season_boundary(datetime(2026, 12, 24, 12, 0)),
            datetime(2026, 12, 26, 0, 0),
        )
        self.assertEqual(
            next_season_boundary(datetime(2026, 12, 23, 12, 0)),
            datetime(2026, 12, 24, 0, 0),
        )
        lidong = lidong_date(2026)
        self.assertEqual(
            next_season_boundary(datetime(lidong.year, lidong.month, lidong.day, 12, 0)),
            datetime.combine(lidong + __import__('datetime').timedelta(days=1), datetime.min.time()),
        )
        cny = lunar_new_year_date(2027)
        from datetime import timedelta
        eve = cny - timedelta(days=1)
        self.assertEqual(
            next_season_boundary(datetime(2027, 2, 1, 12, 0)),
            datetime.combine(eve, datetime.min.time()),
        )
        # 除夕中午之后的下一个边界是初二 00:00（烟花结束，雪花继续）。
        self.assertEqual(
            next_season_boundary(datetime.combine(eve, datetime.min.time()) + timedelta(hours=12)),
            datetime.combine(cny + timedelta(days=1), datetime.min.time()),
        )
        # 初二之后下一个边界是初六 00:00（春节假期雪花/彩蛋结束）。
        self.assertEqual(
            next_season_boundary(datetime.combine(cny + timedelta(days=2), datetime.min.time()) + timedelta(hours=12)),
            datetime.combine(cny + timedelta(days=6), datetime.min.time()),
        )


if __name__ == '__main__':
    unittest.main()
