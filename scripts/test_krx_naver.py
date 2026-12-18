#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""네이버 증권 KRX 정규장 일별 시세(price/list) 직수집 단위 테스트.

네이버 증권 모바일(m.stock.naver.com)이 종목 화면의 KRX/NXT 전환에서 KRX 를 골랐을 때
부르는 일별 시세 API(front-api/stock/domestic/price/list?exchangeType=KRX)를 쓴다.
응답 한 행에 두 종가가 함께 온다 —

  · regularMarketClosingPrice → KRX 정규장 종가  (이것만 쓴다)
  · closingPrice              → NXT 애프터마켓까지 반영된 통합 종가 (쓰지 않는다)
  · openingPrice·highPrice·lowPrice·tradingVolume → KRX 정규장 값

실측(2026-12-18 18:33 KST, NXT 애프터마켓 진행 중):
  · 삼성전자 005930 12-18: regularMarketClosingPrice 178,100 · closingPrice 178,600
  · 삼성전자 005930 12-17: regularMarketClosingPrice 179,000 · closingPrice 180,800
  · 삼성전자 005930 12-16: regularMarketClosingPrice 174,000 · closingPrice 174,800
  · SK하이닉스 000660 12-18: regularMarketClosingPrice 1,225,000 · closingPrice 1,230,000
  · SK하이닉스 000660 12-17: regularMarketClosingPrice 1,224,000 · closingPrice 1,245,000

지난 거래일 종가도 일별 시세(siseJson)에는 통합가가 섞여 있어, 응답에 함께 오는 최근
거래일(NAVER_KRX_PRICE_SIZE=10)을 모두 정규장 종가로 보정한다. 전일 종가를
(closePrice - compareToPreviousClosePrice) 로 역산하는 방법은 2026-12-17 실측에서
2,321종목 중 72종목이 3% 넘게 어긋나 쓰지 않는다.

실행: python scripts/test_krx_naver.py
"""

from __future__ import annotations

import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import update_data  # noqa: E402

KST = timezone(timedelta(hours=9))

# 2026-12-18 실제 응답(필요한 칸만 남김) — closingPrice(통합)와 regularMarketClosingPrice(정규장)가 다르다.
SAMSUNG_1218_ITEMS = [
    {
        "tradingDateKst": "2026-12-18",
        "basePrice": "179000",
        "closingPrice": "178600",
        "regularMarketClosingPrice": "178100",
        "openingPrice": "179000",
        "highPrice": "180900",
        "lowPrice": "175900",
        "tradingVolume": "17336868",
        "tradingValue": "3089132000000.000",
        "regularMarketChangePrice": "-900",
        "regularMarketChangeRate": "-0.50",
        "changePrice": "-400",
        "changeRate": "-0.22",
    },
    {
        "tradingDateKst": "2026-12-17",
        "basePrice": "174000",
        "closingPrice": "180800",
        "regularMarketClosingPrice": "179000",
        "openingPrice": "180700",
        "highPrice": "181000",
        "lowPrice": "176200",
        "tradingVolume": "17556721",
        "regularMarketChangePrice": "5000",
        "regularMarketChangeRate": "2.87",
        "changePrice": "6800",
        "changeRate": "3.91",
    },
    {
        "tradingDateKst": "2026-12-16",
        "basePrice": "171700",
        "closingPrice": "174800",
        "regularMarketClosingPrice": "174000",
        "openingPrice": "167500",
        "highPrice": "175100",
        "lowPrice": "166700",
        "tradingVolume": "16392468",
        "regularMarketChangePrice": "2300",
        "regularMarketChangeRate": "1.34",
        "changePrice": "3100",
        "changeRate": "1.81",
    },
]

HYNIX_1218_ITEMS = [
    {
        "tradingDateKst": "2026-12-18",
        "basePrice": "1224000",
        "closingPrice": "1230000",
        "regularMarketClosingPrice": "1225000",
        "openingPrice": "1229000",
        "highPrice": "1267000",
        "lowPrice": "1194000",
        "tradingVolume": "3029101",
        "regularMarketChangePrice": "1000",
        "regularMarketChangeRate": "0.08",
        "changePrice": "6000",
        "changeRate": "0.49",
    },
    {
        "tradingDateKst": "2026-12-17",
        "basePrice": "1176000",
        "closingPrice": "1245000",
        "regularMarketClosingPrice": "1224000",
        "openingPrice": "1240000",
        "highPrice": "1245000",
        "lowPrice": "1208000",
        "tradingVolume": "2481166",
        "regularMarketChangePrice": "48000",
        "regularMarketChangeRate": "4.08",
        "changePrice": "69000",
        "changeRate": "5.60",
    },
    {
        "tradingDateKst": "2026-12-16",
        "basePrice": "1155000",
        "closingPrice": "1179000",
        "regularMarketClosingPrice": "1176000",
        "openingPrice": "1110000",
        "highPrice": "1199000",
        "lowPrice": "1101000",
        "tradingVolume": "3627056",
        "regularMarketChangePrice": "21000",
        "regularMarketChangeRate": "1.82",
        "changePrice": "24000",
        "changeRate": "2.08",
    },
]

# 거래정지 종목(020560) — 종가는 있지만 시가·고가·저가·거래량이 0 이다.
HALTED_ITEMS = [
    {
        "tradingDateKst": "2026-12-18",
        "basePrice": "8550",
        "closingPrice": "8550",
        "regularMarketClosingPrice": "8550",
        "openingPrice": "0",
        "highPrice": "0",
        "lowPrice": "0",
        "tradingVolume": "0",
    },
    {
        "tradingDateKst": "2026-12-17",
        "basePrice": "8550",
        "closingPrice": "8550",
        "regularMarketClosingPrice": "8550",
        "openingPrice": "0",
        "highPrice": "0",
        "lowPrice": "0",
        "tradingVolume": "0",
    },
    {
        "tradingDateKst": "2026-12-16",
        "basePrice": "8550",
        "closingPrice": "8550",
        "regularMarketClosingPrice": "8550",
        "openingPrice": "0",
        "highPrice": "0",
        "lowPrice": "0",
        "tradingVolume": "0",
    },
]


def _prices():
    """{code: {ymd: 시세}} — 위 실제 응답 3종목."""
    return {
        "005930": update_data.parse_krx_price_items(SAMSUNG_1218_ITEMS, "005930"),
        "000660": update_data.parse_krx_price_items(HYNIX_1218_ITEMS, "000660"),
        "020560": update_data.parse_krx_price_items(HALTED_ITEMS, "020560"),
    }


class NaverNumTest(unittest.TestCase):
    def test_commas(self):
        self.assertEqual(update_data._naver_num("1,245,000"), 1245000.0)
        self.assertEqual(update_data._naver_num("178100"), 178100.0)
        self.assertEqual(update_data._naver_num(8550), 8550.0)

    def test_missing_values(self):
        for v in (None, "", "-", "N/A", "nan"):
            with self.subTest(v=v):
                self.assertIsNone(update_data._naver_num(v))


class ParseKrxPriceItemsTest(unittest.TestCase):
    def test_samsung_uses_regular_close_not_integrated(self):
        # closingPrice 178,600(통합)이 아니라 regularMarketClosingPrice 178,100(정규장)을 쓴다.
        per = update_data.parse_krx_price_items(SAMSUNG_1218_ITEMS, "005930")
        q = per["20261218"]
        self.assertEqual(q["code"], "005930")
        self.assertEqual(q["ymd"], "20261218")
        self.assertEqual(q["close"], 178100)
        self.assertEqual(q["open"], 179000)
        self.assertEqual(q["high"], 180900)
        self.assertEqual(q["low"], 175900)
        self.assertEqual(q["vol"], 17336868)

    def test_recent_days_are_all_regular_close(self):
        per = update_data.parse_krx_price_items(SAMSUNG_1218_ITEMS, "005930")
        self.assertEqual(sorted(per), ["20261216", "20261217", "20261218"])
        self.assertEqual(per["20261217"]["close"], 179000)       # 통합 180,800 아님
        self.assertEqual(per["20261216"]["close"], 174000)       # 통합 174,800 아님
        self.assertEqual(per["20261217"]["vol"], 17556721)

    def test_hynix(self):
        per = update_data.parse_krx_price_items(HYNIX_1218_ITEMS, "000660")
        self.assertEqual(per["20261218"]["close"], 1225000)      # 통합 1,230,000 아님
        self.assertEqual(per["20261217"]["close"], 1224000)      # 통합 1,245,000 아님

    def test_halted_zero_ohlcv_to_none(self):
        per = update_data.parse_krx_price_items(HALTED_ITEMS, "020560")
        q = per["20261218"]
        self.assertEqual(q["close"], 8550)
        self.assertIsNone(q["open"])
        self.assertIsNone(q["high"])
        self.assertIsNone(q["low"])
        self.assertIsNone(q["vol"])

    def test_unusable_items_are_skipped(self):
        items = [
            {"tradingDateKst": "2026-12-18"},                                  # 종가 없음
            {"tradingDateKst": "2026-12-18", "regularMarketClosingPrice": "-"},  # 종가 '-'
            {"tradingDateKst": "", "regularMarketClosingPrice": "100"},
            "not-a-dict",
        ]
        self.assertEqual(update_data.parse_krx_price_items(items, "005930"), {})
        self.assertEqual(update_data.parse_krx_price_items(None, "005930"), {})


class SessionTest(unittest.TestCase):
    def test_latest_session_date(self):
        self.assertEqual(update_data.krx_session_date(_prices()), "20261218")

    def test_empty(self):
        self.assertIsNone(update_data.krx_session_date({}))
        self.assertIsNone(update_data.krx_session_date({"005930": {}}))

    def test_majority_date_wins(self):
        prices = _prices()
        prices["000660"] = {k: v for k, v in prices["000660"].items() if k < "20261218"}
        # 005930·020560 은 12-18, 000660 만 12-17 → 다수결로 12-18
        self.assertEqual(update_data.krx_session_date(prices), "20261218")

    def test_previous_session(self):
        self.assertEqual(update_data.krx_previous_session(_prices(), "20261218"), "20261217")
        self.assertIsNone(update_data.krx_previous_session({}, "20261218"))

    def test_closed_by_time(self):
        # 지난 날짜는 확정. 당일이면 15:35(KRX_REGULAR_SETTLE)부터 확정.
        self.assertTrue(update_data.krx_session_closed("20261217", datetime(2026, 12, 18, 9, 0, tzinfo=KST)))
        self.assertFalse(update_data.krx_session_closed("20261218", datetime(2026, 12, 18, 15, 34, tzinfo=KST)))
        self.assertTrue(update_data.krx_session_closed("20261218", datetime(2026, 12, 18, 15, 35, tzinfo=KST)))
        self.assertTrue(update_data.krx_session_closed("20261218", datetime(2026, 12, 18, 18, 33, tzinfo=KST)))
        self.assertFalse(update_data.krx_session_closed("20261218", datetime(2026, 12, 17, 18, 33, tzinfo=KST)))
        self.assertFalse(update_data.krx_session_closed("bad", datetime(2026, 12, 18, 18, 33, tzinfo=KST)))


class OverridesTest(unittest.TestCase):
    def test_ok_covers_recent_days(self):
        m, status, n = update_data.build_krx_overrides(_prices(), "20261218")
        self.assertEqual(status, "ok")
        self.assertEqual(n, 3)
        self.assertEqual(sorted(m), ["20261216", "20261217", "20261218"])
        self.assertEqual(m["20261218"]["005930"], (178100, 17336868, 179000, 180900, 175900))
        self.assertEqual(m["20261217"]["005930"][0], 179000)
        self.assertEqual(m["20261216"]["005930"][0], 174000)
        self.assertEqual(m["20261218"]["000660"][0], 1225000)
        # 거래정지 종목도 종가는 들어간다(거래량·OHLC 는 None)
        self.assertEqual(m["20261218"]["020560"][0], 8550)
        self.assertIsNone(m["20261218"]["020560"][1])

    def test_dates_after_end_are_excluded(self):
        m, status, n = update_data.build_krx_overrides(_prices(), "20261217")
        self.assertEqual(status, "ok")
        self.assertEqual(n, 3)
        self.assertEqual(sorted(m), ["20261216", "20261217"])

    def test_not_ready_when_end_missing(self):
        m, status, n = update_data.build_krx_overrides(_prices(), "20261221")
        self.assertEqual((m, status, n), ({}, "not_ready", 0))

    def test_unreachable(self):
        self.assertEqual(update_data.build_krx_overrides({}, "20261218"), ({}, "unreachable", 0))


class ApplyCloseTest(unittest.TestCase):
    """행 [날짜, 종가, 거래량, 시가, 고가, 저가] 덮어쓰기."""

    def setUp(self):
        self._save = dict(update_data.KRX_OVERRIDE)
        update_data.KRX_OVERRIDE.clear()

    def tearDown(self):
        update_data.KRX_OVERRIDE.clear()
        update_data.KRX_OVERRIDE.update(self._save)

    def test_exact_ohlc_overrides_nxt_row(self):
        # 통합가가 섞인 당일 행(종가 178,600)을 KRX 정규장 값(178,100)으로 바꾼다.
        rows = [["20261217", 174800.0, 16392468.0, 167500.0, 175100.0, 166700.0],
                ["20261218", 178600.0, 26687555.0, 181600.0, 182600.0, 175900.0]]
        update_data.KRX_OVERRIDE["20261218"] = {"005930": (178100, 17336868, 179000, 180900, 175900)}
        update_data.apply_krx_close("005930", rows)
        self.assertEqual(rows[1], ["20261218", 178100.0, 17336868.0, 179000.0, 180900.0, 175900.0])
        self.assertEqual(rows[0][1], 174800.0)       # 보정 대상이 아닌 행은 그대로

    def test_multiple_days_corrected(self):
        # 지난 거래일도 함께 정규장 종가로 덮어쓴다(2026-12-17 통합 180,800 → 정규장 179,000).
        rows = [["20261216", 174800.0, 16392468.0, 167500.0, 175100.0, 166700.0],
                ["20261217", 180800.0, 17556721.0, 180700.0, 181000.0, 176200.0],
                ["20261218", 178600.0, 26687555.0, 181600.0, 182600.0, 175900.0]]
        m, _, _ = update_data.build_krx_overrides(_prices(), "20261218")
        update_data.KRX_OVERRIDE.update(m)
        update_data.apply_krx_close("005930", rows)
        self.assertEqual([rows[0][1], rows[1][1], rows[2][1]], [174000.0, 179000.0, 178100.0])

    def test_ratio_when_ohlc_missing(self):
        rows = [["20261218", 1000.0, 100.0, 990.0, 1010.0, 980.0]]
        update_data.KRX_OVERRIDE["20261218"] = {"020560": (1100, None, None, None, None)}
        update_data.apply_krx_close("020560", rows)
        self.assertEqual(rows[0][1], 1100.0)
        self.assertEqual(rows[0][2], 100.0)          # 거래량은 그대로
        self.assertEqual(rows[0][3], 1089.0)         # 시가는 종가 비율(1.1배)로
        self.assertAlmostEqual(rows[0][4], 1111.0)

    def test_other_code_untouched(self):
        rows = [["20261218", 1000.0, 100.0, 990.0, 1010.0, 980.0]]
        update_data.KRX_OVERRIDE["20261218"] = {"005930": (178100, 1, 2, 3, 4)}
        update_data.apply_krx_close("020560", rows)
        self.assertEqual(rows[0][1], 1000.0)

    def test_nothing_to_do(self):
        rows = [["20261218", 1000.0, 100.0, 990.0, 1010.0, 980.0]]
        update_data.apply_krx_close("005930", rows)     # 예외 없이 그대로
        self.assertEqual(rows[0][1], 1000.0)


class LiveRegressionTest(unittest.TestCase):
    """2026-12-18 실측값(브리프 확인 항목)이 그대로 들어가는지."""

    def test_20261218_samsung_and_hynix(self):
        m, status, _ = update_data.build_krx_overrides(_prices(), "20261218")
        self.assertEqual(status, "ok")
        self.assertEqual(m["20261218"]["005930"][0], 178100)     # 삼성전자 정규장 종가
        self.assertEqual(m["20261218"]["000660"][0], 1225000)    # SK하이닉스 정규장 종가
        self.assertEqual(m["20261217"]["005930"][0], 179000)
        self.assertEqual(m["20261217"]["000660"][0], 1224000)


if __name__ == "__main__":
    unittest.main(verbosity=2)
