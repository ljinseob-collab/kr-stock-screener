#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""KRX 확정치 판별(update_data.krx_commit_is_final) 단위 테스트.

FinanceData/fdr_krx_data_cache 의 하루치 CSV 는 장 마감 직후 **잠정치**로 먼저 커밋되고,
KRX 가 확정치를 공개하면 같은 파일이 다시 커밋된다(2026-12-11: 16:54 잠정 → 22:38 확정).
커밋 시각만으로 그 둘을 구분하는 규칙을 고정한다.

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
    def test_threshold_is_2200_kst(self):
        # 잠정치가 확정치로 새지 않도록 기준은 22:00 KST 여야 한다.
        self.assertEqual(update_data.KRX_FRESH_FROM, (22, 0))

    def test_provisional_commits_are_rejected(self):
        # 2026-12-11 실제 기록: 16:54 잠정치 → 이 값이 확정치로 통과해 종가가 틀렸다.
        for kst in ("2026-12-11 15:04", "2026-12-11 15:40", "2026-12-11 16:54",
                    "2026-12-11 19:42", "2026-12-11 21:56"):
            with self.subTest(kst=kst):
                self.assertIs(update_data.krx_commit_is_final("20261211", kst_to_utc(kst)), False)

    def test_final_commit_same_day_is_accepted(self):
        for kst in ("2026-12-11 22:00", "2026-12-11 22:38", "2026-12-11 23:59"):
            with self.subTest(kst=kst):
                self.assertIs(update_data.krx_commit_is_final("20261211", kst_to_utc(kst)), True)

    def test_later_day_commit_is_final(self):
        # 다음 날(또는 그 뒤) 커밋된 파일은 이미 확정치다.
        self.assertIs(update_data.krx_commit_is_final("20261210", kst_to_utc("2026-12-11 00:30")), True)
        self.assertIs(update_data.krx_commit_is_final("20261210", kst_to_utc("2026-12-15 09:00")), True)

    def test_utc_boundary_maps_to_kst(self):
        # 22:00 KST = 13:00 UTC. 그 직전(12:59 UTC)은 잠정치.
        self.assertIs(update_data.krx_commit_is_final("20261211", "2026-12-11T13:00:00Z"), True)
        self.assertIs(update_data.krx_commit_is_final("20261211", "2026-12-11T12:59:59Z"), False)

    def test_unreadable_values(self):
        self.assertIsNone(update_data.krx_commit_is_final("20261211", ""))
        self.assertIsNone(update_data.krx_commit_is_final("20261211", "not-a-date"))
        self.assertIsNone(update_data.krx_commit_is_final("2026-12-11", kst_to_utc("2026-12-11 22:38")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
