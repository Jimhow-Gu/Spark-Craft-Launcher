"""节日日期：立冬、圣诞节、平安夜跨年与农历新年。

雪花：立冬当天、平安夜/圣诞节（12 月 24–25 日全天）、跨年时段
（12 月 31 日 18:00 至 1 月 1 日 06:00），以及春节假期（除夕至初五）全天。
烟花：跨年时段（12 月 31 日 18:00 至 1 月 1 日 06:00），以及春节的
除夕和正月初一全天。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

NEW_YEAR_EVE_START_HOUR = 18
NEW_YEAR_MORNING_END_HOUR = 6

# 2000-2100 年的立冬与农历正月初一日期（MMDD）。
_LIDONG_MMDD = (
    '1107', '1107', '1107', '1108', '1107', '1107', '1107', '1108', '1107', '1107',
    '1107', '1108', '1107', '1107', '1107', '1108', '1107', '1107', '1107', '1108',
    '1107', '1107', '1107', '1108', '1107', '1107', '1107', '1107', '1107', '1107',
    '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107',
    '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107',
    '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107', '1107',
    '1106', '1107', '1107', '1107', '1106', '1107', '1107', '1107', '1106', '1107',
    '1107', '1107', '1106', '1107', '1107', '1107', '1106', '1107', '1107', '1107',
    '1106', '1107', '1107', '1107', '1106', '1107', '1107', '1107', '1106', '1107',
    '1107', '1107', '1106', '1106', '1107', '1107', '1106', '1106', '1107', '1107',
    '1107',
)
_CNY_MMDD = (
    '0205', '0124', '0212', '0201', '0122', '0209', '0129', '0218', '0207', '0126',
    '0214', '0203', '0123', '0210', '0131', '0219', '0208', '0128', '0216', '0205',
    '0125', '0212', '0201', '0122', '0210', '0129', '0217', '0206', '0126', '0213',
    '0203', '0123', '0211', '0131', '0219', '0208', '0128', '0215', '0204', '0124',
    '0212', '0201', '0122', '0210', '0130', '0217', '0206', '0126', '0214', '0202',
    '0123', '0211', '0201', '0219', '0208', '0128', '0215', '0204', '0124', '0212',
    '0202', '0121', '0209', '0129', '0217', '0205', '0126', '0214', '0203', '0123',
    '0211', '0131', '0219', '0207', '0127', '0215', '0205', '0124', '0212', '0202',
    '0122', '0209', '0129', '0217', '0206', '0126', '0214', '0203', '0124', '0210',
    '0130', '0218', '0207', '0127', '0215', '0205', '0125', '0212', '0201', '0121',
    '0209',
)


def _date_from_mmdd(year: int, value: str) -> date:
    return date(int(year), int(value[:2]), int(value[2:]))


def _coerce_datetime(value: date | datetime | None = None) -> datetime:
    if value is None:
        return datetime.now()
    if isinstance(value, datetime):
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    raise TypeError(f'unsupported seasonal date: {value!r}')


def _coerce_date(value: date | datetime | None = None) -> date:
    if value is None:
        return date.today()
    if isinstance(value, datetime):
        return value.date()
    return value


def lidong_date(year: int | None = None) -> date:
    """返回指定年份的立冬日期。"""

    if year is None:
        year = date.today().year
    year = int(year)
    if 2000 <= year <= 2100:
        return _date_from_mmdd(year, _LIDONG_MMDD[year - 2000])
    return date(year, 11, 7)


def is_lidong(day: date | datetime | None = None) -> bool:
    day = _coerce_date(day)
    return day == lidong_date(day.year)


def is_christmas(day: date | datetime | None = None) -> bool:
    """圣诞雪花仅限平安夜和圣诞节两天（12 月 24–25 日）。"""

    day = _coerce_date(day)
    return day.month == 12 and day.day in (24, 25)


def is_new_year_eve_window(moment: date | datetime | None = None) -> bool:
    """跨年时段：12 月 31 日 18:00 至次日 1 月 1 日 06:00（本地时间）。"""

    dt = _coerce_datetime(moment)
    if dt.month == 12 and dt.day == 31:
        start = time(NEW_YEAR_EVE_START_HOUR, 0, 0, 0)
        return dt.time() >= start
    if dt.month == 1 and dt.day == 1:
        end = time(NEW_YEAR_MORNING_END_HOUR, 0, 0, 0)
        return dt.time() < end
    return False


def _new_year_celebration_year(moment: date | datetime | None = None) -> int | None:
    """处于跨年时段时返回对应的新年年份（12 月 31 日属于下一年）。"""

    dt = _coerce_datetime(moment)
    if not is_new_year_eve_window(dt):
        return None
    return dt.year + 1 if dt.month == 12 else dt.year


def lunar_new_year_date(year: int | None = None) -> date:
    """返回指定年份农历正月初一对应的公历日期。"""

    if year is None:
        year = date.today().year
    year = int(year)
    if 2000 <= year <= 2100:
        return _date_from_mmdd(year, _CNY_MMDD[year - 2000])
    return date(year, 2, 17)


def is_new_year_period(day: date | datetime | None = None) -> bool:
    """元旦假期日期（保留给旧调用；特效改用跨年时段）。"""

    day = _coerce_date(day)
    return day.month == 1 and day.day in (1, 2, 3)


def is_spring_festival_period(day: date | datetime | None = None) -> bool:
    """农历新年假期：除夕至正月初五。"""

    day = _coerce_date(day)
    new_year = lunar_new_year_date(day.year)
    return new_year - timedelta(days=1) <= day <= new_year + timedelta(days=5)


def is_spring_festival_fireworks_period(
    moment: date | datetime | None = None,
) -> bool:
    """春节烟花仅限除夕和正月初一全天（其余春节假期只下雪）。"""

    day = _coerce_date(moment)
    new_year = lunar_new_year_date(day.year)
    return day in (new_year - timedelta(days=1), new_year)


def is_snow_period(moment: date | datetime | None = None) -> bool:
    """雪花在立冬、平安夜/圣诞节、跨年时段以及春节假期启用。"""

    dt = _coerce_datetime(moment)
    day = dt.date()
    return (
        is_lidong(day)
        or is_christmas(day)
        or is_new_year_eve_window(dt)
        or is_spring_festival_period(day)
    )


def is_fireworks_period(moment: date | datetime | None = None) -> bool:
    """烟花在跨年时段以及春节的除夕、正月初一全天启用。"""

    dt = _coerce_datetime(moment)
    if is_new_year_eve_window(dt):
        return True
    return is_spring_festival_fireworks_period(dt.date())


def snow_season_id(moment: date | datetime | None = None) -> str:
    """当前雪花周期的稳定标识；新周期默认重新开启特效。"""

    dt = _coerce_datetime(moment)
    day = dt.date()
    if is_lidong(day):
        return f'lidong-{dt.year}'
    if is_christmas(day):
        return f'christmas-{dt.year}'
    celebration_year = _new_year_celebration_year(dt)
    if celebration_year is not None:
        return f'newyear-{celebration_year}'
    if is_spring_festival_period(day):
        return f'spring-{lunar_new_year_date(dt.year).year}'
    return ''


def fireworks_season_id(moment: date | datetime | None = None) -> str:
    """当前烟花周期的稳定标识；新周期默认重新开启特效。"""

    dt = _coerce_datetime(moment)
    celebration_year = _new_year_celebration_year(dt)
    if celebration_year is not None:
        return f'newyear-{celebration_year}'
    if is_spring_festival_fireworks_period(dt.date()):
        return f'spring-{lunar_new_year_date(dt.year).year}'
    return ''


def next_season_boundary(moment: date | datetime | None = None) -> datetime:
    """返回下一个特效应开始/结束的本地时间边界。"""

    dt = _coerce_datetime(moment)
    candidates = []
    for year in (dt.year, dt.year + 1):
        lidong = datetime.combine(lidong_date(year), time(0, 0, 0))
        candidates.extend((
            datetime(year, 1, 1, NEW_YEAR_MORNING_END_HOUR, 0, 0),
            lidong,
            lidong + timedelta(days=1),
            datetime(year, 12, 24, 0, 0, 0),
            datetime(year, 12, 26, 0, 0, 0),
            datetime(year, 12, 31, NEW_YEAR_EVE_START_HOUR, 0, 0),
        ))
        spring_start = datetime.combine(
            lunar_new_year_date(year) - timedelta(days=1), time(0, 0, 0)
        )
        spring_fireworks_end = datetime.combine(
            lunar_new_year_date(year) + timedelta(days=1), time(0, 0, 0)
        )
        spring_end = datetime.combine(
            lunar_new_year_date(year) + timedelta(days=6), time(0, 0, 0)
        )
        candidates.extend((spring_start, spring_fireworks_end, spring_end))
    future = [item for item in candidates if item > dt]
    if future:
        return min(future)
    return datetime(dt.year + 2, 1, 1, NEW_YEAR_MORNING_END_HOUR, 0, 0)


__all__ = [
    'NEW_YEAR_EVE_START_HOUR', 'NEW_YEAR_MORNING_END_HOUR',
    'lidong_date', 'is_lidong', 'is_christmas', 'lunar_new_year_date',
    'is_new_year_period', 'is_new_year_eve_window',
    'is_spring_festival_period', 'is_spring_festival_fireworks_period',
    'is_snow_period', 'is_fireworks_period',
    'snow_season_id', 'fireworks_season_id', 'next_season_boundary',
]
