#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KRX 확정치 판별(update_data.krx_commit_is_final) 단위 테스트.

FinanceData/fdr_krx_data_cache 의 하루치 CSV 는 장 마감 직후 **잠정치**로 먼저 커밋되고,
KRX 가 확정치를 공개하면 같은 파일이 다시 커밋된다(2026-12-11: 16:54 잠정 → 22:38 확정,
2026-12-15: 21:26 확정). 커밋 시각만으로 그 둘을 구분하는 규칙을 고정한다.

- 기준일(오늘 쓸 종가): KRX_FRESH_FROM = 21:00 KST 이후 커밋만 확정치
- 지난 거래일 보정    : KRX_PAST_FROM  = 15:40 KST 이후 커밋(마감 후 값)이면 인정

실행: python scripts/test_krx_fresh.py
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_data  # noqa: E402


def kst_to_utc(s: str) -> str:
    """'YYYY-MM-DD HH:MM' (KST) → GitHub 커밋 시각 형식(UTC ISO8601)."""
    from datetime import datetime, timedelta, timezone
    dt = datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=timezone(timedelta(hours=9)))
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class KrxFreshFromTest(unittest.TestCase):
    def test_thresholds(self):
        # 잠정치가 당일 확정치로 새지 않도록 21:00, 지난 거래일 보정은 마감 후 15:40.
        self.assertEqual(update_data.KRX_FRESH_FROM, (21, 0))
        self.assertEqual(update_data.KRX_PAST_FROM, (15, 40))

    def test_provisional_commits_are_rejected_as_today(self):
        # 마감 직후 잠정 커밋은 13:47~18:46 에 올라온다(2026-12-11 16:54 잠정치가
        # 15:40 기준을 통과해 종가가 틀렸던 사례). 21:00 전이면 여전히 잠정치로 본다.
        for kst in ("2026-12-11 13:47", "2026-12-11 15:04", "2026-12-11 15:40",
                    "2026-12-11 16:54", "2026-12-11 18:46", "2026-12-11 20:59"):
            with self.subTest(kst=kst):
                self.assertIs(update_data.krx_commit_is_final("20261211", kst_to_utc(kst)), False)

    def test_final_commit_same_day_is_accepted_as_today(self):
        # 21:00 이후 커밋은 확정치로 인정한다(12-15 21:26 확정 커밋이 22:00 기준에서
        # 걸러져 그날 종가가 반영되지 않았던 문제를 막는다).
        for kst in ("2026-12-15 21:00", "2026-12-15 21:26", "2026-12-14 21:23",
                    "2026-12-10 21:56", "2026-12-11 22:38", "2026-12-11 23:59"):
            ymd = kst[:10].replace("-", "")
            with self.subTest(kst=kst):
                self.assertIs(update_data.krx_commit_is_final(ymd, kst_to_utc(kst)), True)

    def test_later_day_commit_is_final(self):
        # 다음 날(또는 그 뒤) 커밋된 파일은 이미 확정치다.
        self.assertIs(update_data.krx_commit_is_final("20261210", kst_to_utc("2026-12-11 00:30")), True)
        self.assertIs(update_data.krx_commit_is_final("20261210", kst_to_utc("2026-12-15 09:00")), True)

    def test_utc_boundary_maps_to_kst(self):
        # 21:00 KST = 12:00 UTC. 그 직전(11:59:59 UTC)은 잠정치.
        self.assertIs(update_data.krx_commit_is_final("20261215", "2026-12-15T12:00:00Z"), True)
        self.assertIs(update_data.krx_commit_is_final("20261215", "2026-12-15T11:59:59Z"), False)

    def test_past_day_healing_accepts_after_close(self):
        # 지난 거래일 보정은 마감 후 커밋이면 그날 마지막 값으로 인정한다
        # (12-08 18:46 · 12-09 18:35 · 12-10 21:56 처럼 확정 커밋이 늦게 오는 날).
        past = update_data.KRX_PAST_FROM
        for kst in ("2026-12-08 18:46", "2026-12-09 18:35", "2026-12-10 21:56"):
            ymd = kst[:10].replace("-", "")
            with self.subTest(kst=kst):
                self.assertIs(update_data.krx_commit_is_final(ymd, kst_to_utc(kst), past), True)
        # 마감 전(장중·이전 날 값) 커밋은 지난 거래일 보정에서도 잠정치로 본다.
        for kst in ("2026-12-08 13:47", "2026-12-08 04:06"):
            with self.subTest(kst=kst):
                self.assertIs(update_data.krx_commit_is_final("20261208", kst_to_utc(kst), past), False)

    def test_unreadable_values(self):
        self.assertIsNone(update_data.krx_commit_is_final("20261211", ""))
        self.assertIsNone(update_data.krx_commit_is_final("20261211", "not-a-date"))
        self.assertIsNone(update_data.krx_commit_is_final("2026-12-11", kst_to_utc("2026-12-11 22:38")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
