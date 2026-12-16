#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""로스 카메론 RSI 쌍바닥·쌍봉·다이버전스 지표(scripts/cameron.py) 단위 테스트.

실행: python scripts/test_cameron.py
"""

from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cameron as C  # noqa: E402


def bar(close: float, open_: float = None, high: float = None, low: float = None,
        date: str = "20260101") -> list:
    """봉 한 개. 시가를 주지 않으면 종가와 같게(몸통 없음) 만든다."""
    o = close if open_ is None else open_
    h = max(o, close) + 0.3 if high is None else high
    lo = min(o, close) - 0.3 if low is None else low
    return [date, float(close), 1000.0, float(o), float(h), float(lo)]


def rows_from(closes, opens=None) -> list:
    return [bar(c, None if not opens else opens[i]) for i, c in enumerate(closes)]


def rsi_wilder(closes, period=14):
    """검증용 독립 구현(와일더 RSI). update_data.rsi_series 와 같은 값이 나와야 한다."""
    out = [None] * len(closes)
    if len(closes) < period + 1:
        return out
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, len(closes))]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, len(closes))]
    ag, al = sum(gains[:period]) / period, sum(losses[:period]) / period

    def val():
        if al == 0:
            return 100.0
        return 100.0 - 100.0 / (1.0 + ag / al)

    out[period] = val()
    for i in range(period, len(gains)):
        ag = (ag * (period - 1) + gains[i]) / period
        al = (al * (period - 1) + losses[i]) / period
        out[i + 1] = val()
    return out


def double_bottom_series(n_extra: int = 0):
    """쌍바닥 확정 시나리오: 완만한 하락 → 급락(RSI≤30·밴드 이탈) → 상승 장악형
    → 밴드 안쪽 두 번째 바닥 → 마지막 봉 양봉."""
    closes, p = [], 100.0
    for _ in range(30):
        p *= 0.995
        closes.append(p)
    closes.append(closes[-1] * 0.94)     # 급락 = 첫 바닥
    closes.append(closes[-1] * 1.06)     # 상승 장악형 양봉
    closes.append(closes[-1] * 1.00)
    closes.append(closes[-1] * 0.985)    # 두 번째 바닥
    closes.append(closes[-1] * 1.005)
    closes.append(closes[-1] * 1.03)     # 양봉 마감
    closes += [closes[-1] * 1.001] * n_extra
    rows = rows_from(closes)
    n = len(rows)
    rows[n - 6][3] = closes[n - 6] * 1.03     # 급락 봉은 음봉(시가 > 종가)
    rows[n - 5][3] = closes[n - 6] * 0.99     # 장악형 양봉(직전 음봉 몸통을 감쌈)
    for i in range(n - 4, n):
        rows[i][3] = closes[i] * 0.995        # 이후 봉은 모두 양봉
    return rows, closes


class BollingerTest(unittest.TestCase):
    def test_sma_and_stdev(self):
        vals = [1.0, 2.0, 3.0, 4.0, 5.0]
        self.assertEqual(C.sma_series(vals, 3), [None, None, 2.0, 3.0, 4.0])
        sd = C.stdev_series(vals, 5)[-1]
        self.assertAlmostEqual(sd, math.sqrt(2.0), places=9)   # 모표준편차(÷n)

    def test_bollinger_band(self):
        closes = [10, 11, 12, 13, 14, 15, 16, 17, 18, 19,
                  20, 21, 22, 23, 24, 25, 26, 27, 28, 29]
        bb = C.bollinger(closes)
        self.assertTrue(all(b is None for b in bb[:19]))
        mid, up, lo = bb[-1]
        self.assertAlmostEqual(mid, 19.5)
        sd = C.stdev_series(closes, 20)[-1]
        self.assertAlmostEqual(up, 19.5 + 2 * sd)
        self.assertAlmostEqual(lo, 19.5 - 2 * sd)
        self.assertTrue(up > mid > lo)

    def test_short_series_is_none(self):
        self.assertTrue(all(b is None for b in C.bollinger([1.0, 2.0, 3.0])))


class MacdTest(unittest.TestCase):
    def test_constant_series_is_zero(self):
        macd, sig = C.macd_series([50.0] * 60)
        self.assertAlmostEqual(macd[-1], 0.0, places=9)
        self.assertAlmostEqual(sig[-1], 0.0, places=9)

    def test_rising_series_is_positive(self):
        macd, sig = C.macd_series([100 + i for i in range(80)])
        self.assertGreater(macd[-1], 0)
        self.assertGreater(sig[-1], 0)

    def test_warmup_is_none(self):
        macd, sig = C.macd_series([100.0 + i for i in range(20)])
        self.assertTrue(all(v is None for v in macd))
        self.assertTrue(all(v is None for v in sig))


class CandleTest(unittest.TestCase):
    def test_bull_engulf(self):
        prev = bar(close=9.5, open_=10.5)     # 음봉
        cur = bar(close=11.0, open_=9.4)      # 양봉이 직전 몸통을 감쌈
        self.assertTrue(C.is_bull_engulf(prev, cur))
        self.assertFalse(C.is_bull_engulf(cur, prev))

    def test_bull_engulf_needs_full_body(self):
        prev = bar(close=9.5, open_=10.5)
        cur = bar(close=10.0, open_=9.4)      # 고가가 직전 시가에 못 미침
        self.assertFalse(C.is_bull_engulf(prev, cur))

    def test_bear_engulf(self):
        prev = bar(close=11.0, open_=10.0)    # 양봉
        cur = bar(close=9.6, open_=11.2)      # 음봉이 직전 몸통을 감쌈
        self.assertTrue(C.is_bear_engulf(prev, cur))
        self.assertFalse(C.is_bear_engulf(cur, prev))

    def test_without_open_no_engulf(self):
        prev = ["20260101", 9.5, 1000.0]      # 시가 없는 예전 형식
        cur = ["20260102", 11.0, 1000.0]
        self.assertFalse(C.is_bull_engulf(prev, cur))
        self.assertFalse(C.is_bear_engulf(prev, cur))

    def test_is_bull(self):
        self.assertTrue(C.is_bull(bar(close=11.0, open_=10.0)))
        self.assertFalse(C.is_bull(bar(close=10.0, open_=10.0)))


class DoubleBottomTest(unittest.TestCase):
    def test_confirmed(self):
        rows, closes = double_bottom_series()
        rsi = rsi_wilder(closes)
        bb = C.bollinger(closes)
        res = C.detect_double_bottom(rows, rsi, bb)
        self.assertIsNotNone(res)
        self.assertEqual(res["state"], "confirmed")
        self.assertLess(res["b1"], res["engulf"])
        self.assertLess(res["engulf"], res["b2"])

    def test_setup_when_no_second_bottom_yet(self):
        # 두 번째 바닥 뒤에 볼 봉이 없도록 마지막 봉을 장악형 직후로 자른다.
        rows, closes = double_bottom_series()
        rows2, closes2 = rows[:32], closes[:32]
        rows2 = [list(r) for r in rows2]
        rsi = rsi_wilder(closes2)
        bb = C.bollinger(closes2)
        res = C.detect_double_bottom(rows2, rsi, bb)
        self.assertIsNotNone(res)
        self.assertEqual(res["state"], "setup")

    def test_no_signal_on_flat_market(self):
        closes = [100.0 + (i % 3) * 0.1 for i in range(60)]
        rows = rows_from(closes)
        rsi = rsi_wilder(closes)
        bb = C.bollinger(closes)
        self.assertIsNone(C.detect_double_bottom(rows, rsi, bb))

    def test_invalidated_when_price_falls_below_engulf_low(self):
        # 확정 신호 뒤 가격이 장악형 양봉 저점 아래로 넘어지면(반등 실패) 신호를 버린다.
        rows, closes = double_bottom_series()
        res = C.detect_double_bottom(rows, rsi_wilder(closes), C.bollinger(closes))
        self.assertIsNotNone(res)
        low_e = C._low_of(rows[res["engulf"]])
        for k in range(2):                       # 무효화 봉 두 개 추가(마지막은 양봉)
            rows = rows + [bar(low_e * 0.97, open_=low_e * 0.95)]
        closes = [r[1] for r in rows]
        self.assertLess(closes[-1], low_e)
        self.assertIsNone(C.detect_double_bottom(rows, rsi_wilder(closes), C.bollinger(closes)))

    def test_short_series_is_none(self):
        rows = rows_from([100.0] * 10)
        self.assertIsNone(C.detect_double_bottom(rows, [50.0] * 10, [None] * 10))


class DoubleTopTest(unittest.TestCase):
    def test_confirmed(self):
        # 상승 → 과열(RSI≥70·상단 돌파) → 하락 장악형 음봉 → 밴드 안쪽 두 번째 고점
        closes, p = [], 60.0
        for _ in range(30):
            p *= 1.008
            closes.append(p)
        closes.append(closes[-1] * 1.07)     # 과열 돌파 = 첫 고점
        closes.append(closes[-1] * 0.94)     # 하락 장악형
        closes.append(closes[-1] * 1.00)
        closes.append(closes[-1] * 1.02)     # 두 번째 고점(첫 고점보다 낮음)
        closes.append(closes[-1] * 0.995)
        rows = rows_from(closes)
        n = len(rows)
        rows[n - 5][3] = closes[n - 5] * 0.97    # 첫 고점 봉은 양봉
        rows[n - 4][3] = closes[n - 5] * 1.01    # 장악형 음봉(시가 > 직전 종가, 종가 ≤ 직전 시가)
        rows[n - 3][3] = closes[n - 3] * 1.004
        rows[n - 2][3] = closes[n - 2] * 1.004
        rsi = rsi_wilder(closes)
        bb = C.bollinger(closes)
        res = C.detect_double_top(rows, rsi, bb)
        self.assertIsNotNone(res)
        self.assertLess(res["t1"], res["engulf"])
        self.assertLess(res["engulf"], res["t2"])

    def test_no_signal_on_flat_market(self):
        closes = [100.0 + (i % 3) * 0.1 for i in range(60)]
        rows = rows_from(closes)
        rsi = rsi_wilder(closes)
        self.assertIsNone(C.detect_double_top(rows, rsi, C.bollinger(closes)))


class DivergenceTest(unittest.TestCase):
    @staticmethod
    def build(bounce=1.012, dip=0.96, dipn=4, reb=1.02, rebn=4):
        closes, p = [], 100.0
        for _ in range(30):
            p *= 0.99
            closes.append(p)
        for _ in range(10):
            closes.append(closes[-1] * bounce)
        for _ in range(dipn):
            closes.append(closes[-1] * dip)
        for _ in range(rebn):
            closes.append(closes[-1] * reb)
        rows = rows_from(closes)
        n = len(rows)
        rows[n - 3][3] = closes[n - 3] * 1.02    # 음봉
        rows[n - 2][3] = closes[n - 2] * 0.96    # 상승 장악형 양봉
        return rows, closes

    def test_lower_low_with_higher_rsi(self):
        rows, closes = self.build()
        rsi = rsi_wilder(closes)
        pair = C.find_low_divergence(rows, rsi)
        self.assertIsNotNone(pair)
        i1, i2 = pair
        self.assertLess(closes[i2], closes[i1])
        self.assertGreater(rsi[i2], rsi[i1])

    def test_detect_divergence_with_macd_cross(self):
        rows, closes = self.build()
        rsi = rsi_wilder(closes)
        res = C.detect_divergence(rows, rsi)
        self.assertIsNotNone(res)
        self.assertGreaterEqual(res["engulf"], len(rows) - C.DIV_RECENT)

    def test_no_divergence_without_recent_cross(self):
        # 계속 오르는 장에서는 골든크로스가 최근 5봉에 없다.
        closes = [100.0 * (1.004 ** i) for i in range(80)]
        rows = rows_from(closes)
        rsi = rsi_wilder(closes)
        self.assertIsNone(C.detect_divergence(rows, rsi))


class TradePlanTest(unittest.TestCase):
    def test_risk_reward_is_1_to_2(self):
        rows = rows_from([100.0] * 25)
        bb = C.bollinger([100.0] * 25)
        e, sl, t2 = C.trade_plan(rows, bb, 20, decimals=0)
        self.assertEqual(e, 100)
        self.assertLess(sl, e)
        self.assertAlmostEqual(t2 - e, 2 * (e - sl), delta=1)

    def test_stop_below_entry_even_without_band(self):
        rows = [bar(50.0), bar(50.0, open_=52.0)]
        e, sl, t2 = C.trade_plan(rows, [None, None], 1, decimals=2)
        self.assertLess(sl, e)
        self.assertAlmostEqual(t2 - e, 2 * (e - sl), delta=0.02)


class AnalyseTest(unittest.TestCase):
    def test_double_bottom_compact_field(self):
        rows, closes = double_bottom_series()
        rsi = rsi_wilder(closes)
        cam = C.analyse(rows, rsi, decimals=0)
        self.assertIsNotNone(cam)
        self.assertEqual(cam["db"], "confirmed")
        for k in ("e", "sl", "t2"):
            self.assertIn(k, cam)
            self.assertIsInstance(cam[k], int)     # 국내는 원 단위 정수
        self.assertLess(cam["sl"], cam["e"])
        self.assertGreater(cam["t2"], cam["e"])

    def test_us_decimals(self):
        rows, closes = double_bottom_series()
        rsi = rsi_wilder(closes)
        cam = C.analyse(rows, rsi, decimals=2)
        self.assertIsNotNone(cam)
        self.assertEqual(round(cam["e"], 2), cam["e"])

    def test_flat_market_has_no_field(self):
        closes = [100.0 + (i % 3) * 0.1 for i in range(120)]
        rows = rows_from(closes)
        self.assertIsNone(C.analyse(rows, rsi_wilder(closes)))

    def test_length_mismatch_is_none(self):
        rows, closes = double_bottom_series()
        self.assertIsNone(C.analyse(rows, rsi_wilder(closes)[:-2]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
