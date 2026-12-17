#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""네이버 증권 KRX 정규장 시세 직수집 단위 테스트.

당일 종가는 네이버 증권 실시간 시세(polling.finance.naver.com)의 **KRX 정규장** 칸만
쓴다. 같은 응답에 NXT 애프터마켓(overMarketPriceInfo)과 통합(integratedPriceInfo)
값이 함께 오므로, 정규장 칸(closePrice·openPrice·highPrice·lowPrice·
accumulatedTradingVolume)만 읽는지 고정한다.

- 2026-12-17 삼성전자: closePrice 180,800 (NXT overPrice 180,900 — 섞이면 안 된다)
- 2026-12-17 SK하이닉스: closePrice 1,245,000
- 거래정지 등으로 시가·고가·저가·거래량이 '-' 인 종목: 종가만 덮어쓴다
- 직전 거래일 종가는 (closePrice - compareToPreviousClosePrice)로 역산해 3% 넘게
  어긋날 때만 보정한다(2026-12-16 삼성전자: 일별 시세 174,800 / 역산 174,000 → 0.46% 차이로 유지)

실행: python scripts/test_krx_naver.py
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_data  # noqa: E402

# 2026-12-17 실제 응답(필요한 칸만 남김) — NXT·통합 값이 정규장 값과 다르다.
SAMSUNG_1217 = {
    "itemCode": "005930",
    "stockName": "삼성전자",
    "closePrice": "180,800",
    "compareToPreviousClosePrice": "6,800",
    "fluctuationsRatio": "3.91",
    "openPrice": "180,700",
    "highPrice": "181,000",
    "lowPrice": "176,200",
    "accumulatedTradingVolume": "17,538,816",
    "marketStatus": "CLOSE",
    "localTradedAt": "2026-12-17T20:00:00+09:00",
    "overMarketPriceInfo": {
        "tradingSessionType": "AFTER_MARKET",
        "overMarketStatus": "CLOSE",
        "overPrice": "180,900",
        "openPrice": "179,600",
        "highPrice": "181,600",
        "lowPrice": "176,300",
        "accumulatedTradingVolume": "10,082,884",
        "localTradedAt": "2026-12-17T20:00:00.000000+09:00",
    },
    "integratedPriceInfo": {
        "openPrice": "179,600",
        "highPrice": "181,600",
        "lowPrice": "176,200",
        "accumulatedTradingVolume": "27,621,700",
    },
}

HYNIX_1217 = {
    "itemCode": "000660",
    "closePrice": "1,245,000",
    "compareToPreviousClosePrice": "69,000",
    "openPrice": "1,240,000",
    "highPrice": "1,245,000",
    "lowPrice": "1,208,000",
    "accumulatedTradingVolume": "2,481,166",
    "marketStatus": "CLOSE",
    "localTradedAt": "2026-12-17T20:00:00+09:00",
    "overMarketPriceInfo": {"overPrice": "1,244,000"},
}

# 거래정지 등 — 종가는 있지만 시가·고가·저가·거래량이 '-'
HALTED = {
    "itemCode": "020560",
    "closePrice": "8,550",
    "compareToPreviousClosePrice": "0",
    "openPrice": "-",
    "highPrice": "-",
    "lowPrice": "-",
    "accumulatedTradingVolume": "-",
    "marketStatus": "CLOSE",
    "localTradedAt": "2026-12-17T20:00:00+09:00",
}


class NaverNumTest(unittest.TestCase):
    def test_commas(self):
        self.assertEqual(update_data._naver_num("1,245,000"), 1245000.0)
        self.assertEqual(update_data._naver_num("180800"), 180800.0)
        self.assertEqual(update_data._naver_num(8550), 8550.0)

    def test_missing_values(self):
        for v in (None, "", "-", "N/A", "nan"):
            with self.subTest(v=v):
                self.assertIsNone(update_data._naver_num(v))


class ParseItemTest(unittest.TestCase):
    def test_krx_regular_session_only(self):
        # NXT 애프터마켓(overPrice 180,900)·통합(거래량 27,621,700)은 쓰지 않는다.
        q = update_data.parse_naver_krx_item(SAMSUNG_1217)
        self.assertEqual(q["code"], "005930")
        self.assertEqual(q["ymd"], "20261217")
        self.assertEqual(q["status"], "CLOSE")
        self.assertEqual(q["close"], 180800)
        self.assertEqual(q["open"], 180700)
        self.assertEqual(q["high"], 181000)
        self.assertEqual(q["low"], 176200)
        self.assertEqual(q["vol"], 17538816)
        self.assertEqual(q["prev"], 174000)          # 180,800 - 6,800

    def test_hynix(self):
        q = update_data.parse_naver_krx_item(HYNIX_1217)
        self.assertEqual(q["close"], 1245000)
        self.assertEqual(q["prev"], 1176000)

    def test_halted_stock_keeps_close_only(self):
        q = update_data.parse_naver_krx_item(HALTED)
        self.assertEqual(q["close"], 8550)
        self.assertIsNone(q["open"])
        self.assertIsNone(q["high"])
        self.assertIsNone(q["low"])
        self.assertIsNone(q["vol"])
        self.assertIsNone(q["prev"])                 # 전일대비 0 → 역산값 없음

    def test_unusable_items(self):
        self.assertIsNone(update_data.parse_naver_krx_item({"itemCode": "005930",
                                                            "closePrice": "-",
                                                            "localTradedAt": "2026-12-17T20:00:00+09:00"}))
        self.assertIsNone(update_data.parse_naver_krx_item({"itemCode": "005930",
                                                            "closePrice": "180,800"}))
        self.assertIsNone(update_data.parse_naver_krx_item({"itemCode": "ABC",
                                                            "closePrice": "1",
                                                            "localTradedAt": "2026-12-17T20:00:00+09:00"}))

    def test_intraday_status_is_kept(self):
        item = dict(SAMSUNG_1217, marketStatus="OPEN")
        q = update_data.parse_naver_krx_item(item)
        self.assertEqual(q["status"], "OPEN")        # 덮어쓰기 판단은 build_krx_overrides 가 한다


class SessionTest(unittest.TestCase):
    def quotes(self):
        out = {}
        for item in (SAMSUNG_1217, HYNIX_1217, HALTED):
            q = update_data.parse_naver_krx_item(item)
            out[q["code"]] = q
        return out

    def test_session_date_and_closed(self):
        ymd, closed = update_data.krx_session_date(self.quotes())
        self.assertEqual(ymd, "20261217")
        self.assertTrue(closed)

    def test_empty(self):
        self.assertEqual(update_data.krx_session_date({}), (None, False))

    def test_majority_date_wins(self):
        qs = self.quotes()
        stale = dict(qs["000660"], ymd="20261216")
        qs["000660"] = stale
        ymd, _ = update_data.krx_session_date(qs)
        self.assertEqual(ymd, "20261217")

    def test_intraday_session_is_not_closed(self):
        qs = self.quotes()
        qs["005930"] = dict(qs["005930"], status="OPEN")
        qs["000660"] = dict(qs["000660"], status="OPEN")
        _, closed = update_data.krx_session_date(qs)
        self.assertFalse(closed)


class OverridesTest(unittest.TestCase):
    def setUp(self):
        self.quotes = {}
        for item in (SAMSUNG_1217, HYNIX_1217, HALTED):
            q = update_data.parse_naver_krx_item(item)
            self.quotes[q["code"]] = q

    def test_ok(self):
        m, status, n = update_data.build_krx_overrides(self.quotes, "20261217")
        self.assertEqual(status, "ok")
        self.assertEqual(n, 3)
        self.assertEqual(sorted(m), ["20261217"])
        self.assertEqual(m["20261217"]["005930"], (180800, 17538816, 180700, 181000, 176200))
        # 거래정지 종목도 종가는 들어간다(거래량·OHLC 는 None)
        self.assertEqual(m["20261217"]["020560"][0], 8550)
        self.assertIsNone(m["20261217"]["020560"][1])

    def test_not_ready_when_session_differs(self):
        m, status, n = update_data.build_krx_overrides(self.quotes, "20261218")
        self.assertEqual((m, status, n), ({}, "not_ready", 0))

    def test_intraday_items_are_skipped(self):
        qs = {k: dict(v, status="OPEN") for k, v in self.quotes.items()}
        self.assertEqual(update_data.build_krx_overrides(qs, "20261217")[1], "not_ready")

    def test_unreachable(self):
        self.assertEqual(update_data.build_krx_overrides({}, "20261217"), ({}, "unreachable", 0))


class PrevCandidateTest(unittest.TestCase):
    def test_prev_trading_ymd(self):
        self.assertEqual(update_data.prev_trading_ymd("20261217"), "20261216")   # 목 → 수
        self.assertEqual(update_data.prev_trading_ymd("20261221"), "20261218")   # 월 → 금
        self.assertEqual(update_data.prev_trading_ymd("20261214"), "20261211")   # 월 → 금

    def test_candidates(self):
        qs = {q["code"]: q for q in (update_data.parse_naver_krx_item(SAMSUNG_1217),
                                     update_data.parse_naver_krx_item(HYNIX_1217))}
        cand = update_data.build_krx_prev_candidates(qs, "20261217")
        self.assertEqual(cand, {"005930": 174000.0, "000660": 1176000.0})
        # 기준일이 다르면 역산값도 쓰지 않는다.
        self.assertEqual(update_data.build_krx_prev_candidates(qs, "20261218"), {})


class ApplyCloseTest(unittest.TestCase):
    """행 [날짜, 종가, 거래량, 시가, 고가, 저가] 덮어쓰기."""

    def setUp(self):
        self._save = (dict(update_data.KRX_OVERRIDE), update_data.KRX_PREV_YMD,
                      dict(update_data.KRX_PREV_CANDIDATE), list(update_data.KRX_PREV_HEALED))
        update_data.KRX_OVERRIDE.clear()
        update_data.KRX_PREV_YMD = ""
        update_data.KRX_PREV_CANDIDATE.clear()
        update_data.KRX_PREV_HEALED.clear()

    def tearDown(self):
        ov, ymd, cand, healed = self._save
        update_data.KRX_OVERRIDE.clear()
        update_data.KRX_OVERRIDE.update(ov)
        update_data.KRX_PREV_YMD = ymd
        update_data.KRX_PREV_CANDIDATE.clear()
        update_data.KRX_PREV_CANDIDATE.update(cand)
        update_data.KRX_PREV_HEALED.clear()
        update_data.KRX_PREV_HEALED.extend(healed)

    def test_exact_ohlc_overrides_nxt_row(self):
        # NXT 가 섞인 당일 행(종가 180,900)을 KRX 정규장 값으로 바꾼다.
        rows = [["20261216", 174800.0, 16392468.0, 167500.0, 175100.0, 166700.0],
                ["20261217", 180900.0, 27621700.0, 179600.0, 181600.0, 176300.0]]
        update_data.KRX_OVERRIDE["20261217"] = {"005930": (180800, 17538816, 180700, 181000, 176200)}
        update_data.apply_krx_close("005930", rows)
        self.assertEqual(rows[1], ["20261217", 180800.0, 17538816.0, 180700.0, 181000.0, 176200.0])
        self.assertEqual(rows[0][1], 174800.0)       # 기준일이 아닌 행은 그대로

    def test_ratio_when_ohlc_missing(self):
        rows = [["20261217", 1000.0, 100.0, 990.0, 1010.0, 980.0]]
        update_data.KRX_OVERRIDE["20261217"] = {"020560": (1100, None, None, None, None)}
        update_data.apply_krx_close("020560", rows)
        self.assertEqual(rows[0][1], 1100.0)
        self.assertEqual(rows[0][2], 100.0)          # 거래량은 그대로
        self.assertEqual(rows[0][3], 1089.0)         # 시가는 종가 비율(1.1배)로
        self.assertAlmostEqual(rows[0][4], 1111.0)

    def test_other_code_untouched(self):
        rows = [["20261217", 1000.0, 100.0, 990.0, 1010.0, 980.0]]
        update_data.KRX_OVERRIDE["20261217"] = {"005930": (180800, 1, 2, 3, 4)}
        update_data.apply_krx_close("020560", rows)
        self.assertEqual(rows[0][1], 1000.0)

    def test_prev_heal_only_above_tolerance(self):
        # 2026-12-16 삼성전자: 일별 시세 174,800 vs 역산 174,000 = 0.46% → 유지
        update_data.KRX_PREV_YMD = "20261216"
        update_data.KRX_PREV_CANDIDATE["005930"] = 174000.0
        rows = [["20261216", 174800.0, 16392468.0, 167500.0, 175100.0, 166700.0]]
        update_data.apply_krx_close("005930", rows)
        self.assertEqual(rows[0][1], 174800.0)
        self.assertEqual(update_data.KRX_PREV_HEALED, [])

    def test_prev_heal_when_grossly_wrong(self):
        # 하루치가 통째로 어긋난 경우(예: 잠정 스냅샷)만 역산값으로 보정한다.
        update_data.KRX_PREV_YMD = "20261216"
        update_data.KRX_PREV_CANDIDATE["005930"] = 174000.0
        rows = [["20261216", 190000.0, 1.0, 190000.0, 190000.0, 190000.0]]
        update_data.apply_krx_close("005930", rows)
        self.assertEqual(rows[0][1], 174000.0)
        self.assertAlmostEqual(rows[0][3], 190000.0 * 174000.0 / 190000.0)
        self.assertEqual(update_data.KRX_PREV_HEALED, ["005930"])

    def test_nothing_to_do(self):
        rows = [["20261217", 1000.0, 100.0, 990.0, 1010.0, 980.0]]
        update_data.apply_krx_close("005930", rows)     # 예외 없이 그대로
        self.assertEqual(rows[0][1], 1000.0)


class LiveRegressionTest(unittest.TestCase):
    """2026-12-17 실제 값이 그대로 들어가는지(브리프 확인 항목)."""

    def test_20261217_samsung_and_hynix(self):
        qs = {}
        for item in (SAMSUNG_1217, HYNIX_1217):
            q = update_data.parse_naver_krx_item(item)
            qs[q["code"]] = q
        m, status, _ = update_data.build_krx_overrides(qs, "20261217")
        self.assertEqual(status, "ok")
        self.assertEqual(m["20261217"]["005930"][0], 180800)     # 삼성전자
        self.assertEqual(m["20261217"]["000660"][0], 1245000)    # SK하이닉스


if __name__ == "__main__":
    unittest.main(verbosity=2)
