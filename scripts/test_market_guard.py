#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""market_guard 단위 테스트 (네트워크 불필요).

    python scripts/test_market_guard.py

실제로 오염이 났던 2026-12-11 09:55 KST 실행과, 그날 마감 후 실행, 주말·월요일
개장 전, 금요일 마감 경계를 고정 시각으로 검증한다.
"""

from __future__ import annotations

import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_guard as g  # noqa: E402

KST = timezone(timedelta(hours=9))


def kst(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=KST)


class KrGuard(unittest.TestCase):
    def test_intraday_run_excludes_today(self):
        # 실제 오염이 일어난 시점: 금요일 장중(09:55 KST)
        dt = kst("2026-12-11T09:55:00")
        self.assertEqual(g.kr_phase(dt), "장중")
        self.assertEqual(g.kr_last_settled(dt), date(2026, 12, 10))
        self.assertEqual(g.kr_cutoff_ymd(dt), "20261210")

    def test_after_close_run_uses_today(self):
        dt = kst("2026-12-11T17:26:00")
        self.assertEqual(g.kr_phase(dt), "마감후")
        self.assertEqual(g.kr_last_settled(dt), date(2026, 12, 11))

    def test_before_open_run_uses_previous_trading_day(self):
        dt = kst("2026-12-11T07:57:00")     # 12-10 마감 후 생성된 실행
        self.assertEqual(g.kr_phase(dt), "개장전")
        self.assertEqual(g.kr_last_settled(dt), date(2026, 12, 10))

    def test_monday_before_open_goes_to_friday(self):
        dt = kst("2026-12-14T08:00:00")
        self.assertEqual(g.kr_last_settled(dt), date(2026, 12, 11))

    def test_saturday_goes_to_friday(self):
        dt = kst("2026-12-12T07:50:00")
        self.assertEqual(g.kr_phase(dt), "주말")
        self.assertEqual(g.kr_last_settled(dt), date(2026, 12, 11))

    def test_close_boundary(self):
        self.assertEqual(g.kr_last_settled(kst("2026-12-11T15:29:00")), date(2026, 12, 10))
        self.assertEqual(g.kr_last_settled(kst("2026-12-11T15:30:00")), date(2026, 12, 11))

    def test_sunday_morning(self):
        self.assertEqual(g.kr_last_settled(kst("2026-12-13T05:00:00")), date(2026, 12, 11))


class UsGuard(unittest.TestCase):
    def test_korean_morning_is_after_us_close(self):
        # 2026-12-11 09:55 KST = 2026-12-10 19:55 ET → 12-10 종가는 확정
        self.assertEqual(g.us_last_settled(kst("2026-12-11T09:55:00")), date(2026, 12, 10))

    def test_korean_evening_is_before_us_close(self):
        # 2026-12-11 17:00 KST = 2026-12-11 03:00 ET → 12-11 장중, 확정은 12-10
        self.assertEqual(g.us_last_settled(kst("2026-12-11T17:00:00")), date(2026, 12, 10))

    def test_us_afternoon_market_hours(self):
        # 2026-12-12 05:00 KST = 2026-12-11 15:00 ET → 아직 장중, 확정은 12-10
        self.assertEqual(g.us_phase(kst("2026-12-12T05:00:00")), "장중")
        self.assertEqual(g.us_last_settled(kst("2026-12-12T05:00:00")), date(2026, 12, 10))

    def test_us_after_close(self):
        # 2026-12-11 17:00 ET = 2026-12-12 07:00 KST
        self.assertEqual(g.us_last_settled(kst("2026-12-12T07:00:00")), date(2026, 12, 11))

    def test_us_weekend(self):
        self.assertEqual(g.us_last_settled(kst("2026-12-13T12:00:00")), date(2026, 12, 11))


class Helpers(unittest.TestCase):
    def test_clamp_end(self):
        self.assertEqual(g.clamp_end("20261211", "20261210"), "20261210")
        self.assertEqual(g.clamp_end("20261209", "20261210"), "20261209")
        self.assertEqual(g.clamp_end("", "20261210"), "20261210")

    def test_filter_rows_drops_partial_bar(self):
        rows = [["20261209", 100.0, 10], ["20261210", 101.0, 11], ["20261211", 99.0, 5]]
        kept = g.filter_rows(rows, "20261210")
        self.assertEqual([r[0] for r in kept], ["20261209", "20261210"])

    def test_filter_rows_without_cutoff_keeps_all(self):
        rows = [["20261211", 99.0, 5]]
        self.assertEqual(g.filter_rows(rows, None), rows)

    def test_cap_as_of(self):
        self.assertEqual(g.cap_as_of("20261211", "20261210"), "20261210")
        self.assertEqual(g.cap_as_of("20261209", "20261210"), "20261209")

    def test_env_override(self):
        old = os.environ.get(g.ENV_NOW)
        os.environ[g.ENV_NOW] = "2026-12-11T09:55:00"
        try:
            self.assertEqual(g.kr_cutoff_ymd(), "20261210")   # 시간대 없으면 KST
        finally:
            if old is None:
                os.environ.pop(g.ENV_NOW, None)
            else:
                os.environ[g.ENV_NOW] = old


if __name__ == "__main__":
    unittest.main(verbosity=2)
