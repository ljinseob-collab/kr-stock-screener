#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""로스 카메론(Ross Cameron) 스타일 RSI 쌍바닥·쌍봉·다이버전스 지표.

국내 스크리너(scripts/update_data.py)와 미국 스크리너(scripts/update_us_data.py)가
같은 규칙을 쓰도록 계산을 한 곳에 모았다. 네트워크·파일 접근 없는 순수 함수만 둔다.

봉(row) 형식
    [날짜(YYYYMMDD), 종가, 거래량, 시가, 고가, 저가]
    앞 세 칸만 있는 예전 형식도 받는다. 시가가 없으면 장악형(Engulfing) 판정을
    할 수 없으므로 쌍바닥·쌍봉·다이버전스 신호를 만들지 않는다.

종목별 출력(cameron 필드) — 신호가 있는 종목에만 넣는다
    {"db": "confirmed" | "setup",   # RSI 쌍바닥 확정 / 예비
     "dt": 1,                       # RSI 쌍봉(과열)
     "dm": 1,                       # 저점 다이버전스 + MACD 골든크로스
     "e": 진입가, "sl": 손절가, "t2": 목표가(손익비 1:2)}
    db·dm(매수 신호)이 있으면 e·sl·t2 를 함께 넣는다.

규칙
    볼린저 밴드 : 20일 단순이동평균 ± 2σ (모표준편차, 종가 기준)
    RSI         : 기존 스크리너와 같은 RSI(14) 와일더 시계열을 그대로 받는다
    쌍바닥 확정 : 최근 20거래일 안에서
                  ① RSI≤30 이면서 종가가 볼린저 하단 아래로 이탈한 첫 바닥
                  ② 그 뒤 8거래일 안에 상승 장악형 양봉(직전 음봉 몸통을 감싼다)
                  ③ ② 뒤에 볼린저 하단 안쪽(종가 ≥ 하단)에서 다시 눌린 두 번째 바닥
                     — 저점은 첫 바닥보다 2% 넘게 낮지 않을 것(이중 바닥)
                  ④ ③ 뒤 최근 3거래일 안에 양봉 마감
                     (단, 현재가가 ②의 장악형 양봉 저점 아래로 내려왔으면 패턴 무효로 보고 버린다)
    쌍바닥 예비 : ①·② 만 있고(①이 최근 10거래일 안) ③·④ 는 아직 — 마찬가지로 현재가가
                  장악형 양봉 저점 아래면 버린다
    쌍봉(과열)  : 최근 20거래일 안 ① RSI≥70 이면서 종가가 볼린저 상단 위로 돌파
                  → ② 하락 장악형 음봉 → ③ 볼린저 상단 안쪽에서 만든 두 번째 고점
                     (고점은 첫 고점보다 2% 넘게 높지 않을 것)
    다이버전스  : 최근 20거래일 안 두 저점에서 주가는 낮아지고 RSI 저점은 높아지며
                  + 최근 5거래일 안 MACD(12,26,9) 골든크로스 + 상승 장악형 양봉
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

BB_PERIOD = 20
BB_K = 2.0
RSI_OVERSOLD = 30.0
RSI_OVERBOUGHT = 70.0
MACD_FAST, MACD_SLOW, MACD_SIGNAL = 12, 26, 9
BOTTOM_WINDOW = 20      # 쌍바닥·쌍봉을 찾는 관찰 창(거래일)
SETUP_WINDOW = 10       # 예비 신호로 인정하는 첫 바닥 관찰 창(거래일)
ENGULF_MAX_GAP = 8      # 바닥 뒤 상승 장악형이 나와야 하는 최대 봉 수
RECENT_BULL = 3         # 확정: 최근 3거래일 안 양봉 마감
DIV_WINDOW = 20         # 다이버전스 저점 관찰 창
DIV_RECENT = 5          # MACD 골든크로스·장악형을 보는 최근 봉 수
DIV_MIN_GAP = 3         # 두 저점 사이 최소 봉 수
DIV_RSI_RISE = 1.0      # 두 번째 저점의 RSI 가 최소 이만큼 높아야 한다
SECOND_LOW_TOL = 0.02   # 두 번째 바닥·고점이 첫 번째보다 이 비율 넘게 벌어지면 무효


# ---------------------------------------------------------------------------
# 이동평균 · 볼린저 밴드 · MACD
# ---------------------------------------------------------------------------

def sma_series(vals: Sequence[float], n: int) -> List[Optional[float]]:
    """단순이동평균 시계열. n개가 모이기 전은 None."""
    out: List[Optional[float]] = [None] * len(vals)
    s = 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= n:
            s -= vals[i - n]
        if i >= n - 1:
            out[i] = s / n
    return out


def stdev_series(vals: Sequence[float], n: int) -> List[Optional[float]]:
    """모표준편차 시계열(볼린저 밴드 표준 방식: n 으로 나눈다)."""
    out: List[Optional[float]] = [None] * len(vals)
    for i in range(n - 1, len(vals)):
        w = vals[i - n + 1:i + 1]
        m = sum(w) / n
        out[i] = math.sqrt(sum((x - m) ** 2 for x in w) / n)
    return out


def bollinger(closes: Sequence[float], period: int = BB_PERIOD,
              k: float = BB_K) -> List[Optional[Tuple[float, float, float]]]:
    """(중심선, 상단, 하단) 시계열. period 개가 모이기 전은 None."""
    mid = sma_series(closes, period)
    sd = stdev_series(closes, period)
    out: List[Optional[Tuple[float, float, float]]] = []
    for m, s in zip(mid, sd):
        if m is None or s is None:
            out.append(None)
        else:
            out.append((m, m + k * s, m - k * s))
    return out


def ema_series(vals: Sequence[float], n: int) -> List[Optional[float]]:
    """지수이동평균. 첫 값은 앞 n개의 단순평균으로 시작한다(표준 MACD 방식)."""
    out: List[Optional[float]] = [None] * len(vals)
    if len(vals) < n or n <= 0:
        return out
    k = 2.0 / (n + 1.0)
    e = sum(vals[:n]) / n
    out[n - 1] = e
    for i in range(n, len(vals)):
        e = vals[i] * k + e * (1.0 - k)
        out[i] = e
    return out


def macd_series(closes: Sequence[float], fast: int = MACD_FAST, slow: int = MACD_SLOW,
                signal: int = MACD_SIGNAL
                ) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    """(MACD 선, 신호선). 신호선은 MACD 선의 EMA(signal) 이다."""
    ef = ema_series(closes, fast)
    es = ema_series(closes, slow)
    macd: List[Optional[float]] = [
        None if (ef[i] is None or es[i] is None) else ef[i] - es[i] for i in range(len(closes))
    ]
    sig: List[Optional[float]] = [None] * len(closes)
    first = next((i for i, v in enumerate(macd) if v is not None), None)
    if first is None:
        return macd, sig
    vals = [v for v in macd[first:] if v is not None]
    if len(vals) < signal:
        return macd, sig
    k = 2.0 / (signal + 1.0)
    e = sum(vals[:signal]) / signal
    sig[first + signal - 1] = e
    for j in range(signal, len(vals)):
        e = vals[j] * k + e * (1.0 - k)
        sig[first + j] = e
    return macd, sig


# ---------------------------------------------------------------------------
# 캔들
# ---------------------------------------------------------------------------

def ohlc(row: Sequence[Any]) -> Optional[Tuple[float, float, float, float]]:
    """봉에서 (시가, 고가, 저가, 종가). 시가가 없으면 None(장악형 판정 불가)."""
    if len(row) < 4 or row[3] is None:
        return None
    c = float(row[1])
    o = float(row[3])
    h = float(row[4]) if len(row) > 4 and row[4] is not None else max(o, c)
    lo = float(row[5]) if len(row) > 5 and row[5] is not None else min(o, c)
    return o, h, lo, c


def is_bull(row: Sequence[Any]) -> bool:
    """양봉(종가 > 시가)."""
    b = ohlc(row)
    return bool(b) and b[3] > b[0]


def is_bull_engulf(prev: Sequence[Any], cur: Sequence[Any]) -> bool:
    """상승 장악형 양봉 — 직전 음봉 몸통을 현재 양봉 몸통이 감싼다."""
    a, b = ohlc(prev), ohlc(cur)
    if not a or not b:
        return False
    po, _, _, pc = a
    co, _, _, cc = b
    if not (pc < po):          # 직전 봉이 음봉이어야 한다
        return False
    if not (cc > co):          # 현재 봉이 양봉이어야 한다
        return False
    return co <= pc and cc >= po


def is_bear_engulf(prev: Sequence[Any], cur: Sequence[Any]) -> bool:
    """하락 장악형 음봉 — 직전 양봉 몸통을 현재 음봉 몸통이 감싼다."""
    a, b = ohlc(prev), ohlc(cur)
    if not a or not b:
        return False
    po, _, _, pc = a
    co, _, _, cc = b
    if not (pc > po):
        return False
    if not (cc < co):
        return False
    return co >= pc and cc <= po


# ---------------------------------------------------------------------------
# 패턴 판정
# ---------------------------------------------------------------------------

def _is_oversold_break(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]],
                       bb: Sequence[Optional[Tuple[float, float, float]]], i: int) -> bool:
    """RSI≤30 이면서 종가가 볼린저 하단 아래로 이탈한 봉."""
    if i < 0 or i >= len(rows):
        return False
    if rsi[i] is None or bb[i] is None:
        return False
    return rsi[i] <= RSI_OVERSOLD and float(rows[i][1]) < bb[i][2]


def _is_overbought_break(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]],
                         bb: Sequence[Optional[Tuple[float, float, float]]], i: int) -> bool:
    """RSI≥70 이면서 종가가 볼린저 상단 위로 돌파한 봉."""
    if i < 0 or i >= len(rows):
        return False
    if rsi[i] is None or bb[i] is None:
        return False
    return rsi[i] >= RSI_OVERBOUGHT and float(rows[i][1]) > bb[i][1]


def _low_of(row: Sequence[Any]) -> float:
    b = ohlc(row)
    return b[2] if b else float(row[1])


def _high_of(row: Sequence[Any]) -> float:
    b = ohlc(row)
    return b[1] if b else float(row[1])


def detect_double_bottom(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]],
                         bb: Sequence[Optional[Tuple[float, float, float]]]
                         ) -> Optional[Dict[str, Any]]:
    """RSI 쌍바닥. {'state': 'confirmed'|'setup', 'b1', 'engulf', 'b2'?} 또는 None."""
    n = len(rows)
    if n < BB_PERIOD + 2 or len(rsi) != n or len(bb) != n:
        return None
    start = max(0, n - BOTTOM_WINDOW)
    bottoms = [i for i in range(start, n) if _is_oversold_break(rows, rsi, bb, i)]
    if not bottoms:
        return None

    for b1 in reversed(bottoms):                     # 가장 최근 바닥부터 본다
        if b1 < 1:
            continue
        e = None
        for j in range(b1 + 1, min(b1 + 1 + ENGULF_MAX_GAP, n)):
            if is_bull_engulf(rows[j - 1], rows[j]):
                e = j
                break
        if e is None:
            continue

        # 두 번째 바닥: 장악형 양봉 뒤, 볼린저 하단 안쪽에서 다시 눌린 봉
        b2 = None
        low1 = _low_of(rows[b1])
        for k in range(e + 1, n - 1):                # 마지막 봉 뒤에는 신호 확인용 봉이 필요
            if bb[k] is None:
                continue
            close_k = float(rows[k][1])
            if close_k < bb[k][2]:                   # 하단을 다시 이탈 → 새 바닥, 계속 찾는다
                continue
            if _low_of(rows[k]) >= low1 * (1.0 - SECOND_LOW_TOL) and close_k <= float(rows[e][1]):
                b2 = k
                break

        if b2 is not None:
            recent_bull = any(is_bull(rows[k]) for k in range(max(b2 + 1, n - RECENT_BULL), n))
            # 현재가가 장악형 양봉 저점 아래면 패턴 무효(반등 실패) — 신호로 쓰지 않는다.
            if recent_bull and float(rows[-1][1]) > _low_of(rows[e]):
                return {"state": "confirmed", "b1": b1, "engulf": e, "b2": b2}
            continue

        if b1 >= n - SETUP_WINDOW and float(rows[-1][1]) > _low_of(rows[e]):
            return {"state": "setup", "b1": b1, "engulf": e}
    return None


def detect_double_top(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]],
                      bb: Sequence[Optional[Tuple[float, float, float]]]
                      ) -> Optional[Dict[str, Any]]:
    """RSI 쌍봉(과열). {'t1', 'engulf', 't2'} 또는 None."""
    n = len(rows)
    if n < BB_PERIOD + 2 or len(rsi) != n or len(bb) != n:
        return None
    start = max(0, n - BOTTOM_WINDOW)
    tops = [i for i in range(start, n) if _is_overbought_break(rows, rsi, bb, i)]
    if not tops:
        return None

    for t1 in reversed(tops):
        if t1 < 1:
            continue
        e = None
        for j in range(t1 + 1, min(t1 + 1 + ENGULF_MAX_GAP, n)):
            if is_bear_engulf(rows[j - 1], rows[j]):
                e = j
                break
        if e is None:
            continue

        high1 = _high_of(rows[t1])
        for k in range(e + 1, n):
            if bb[k] is None:
                continue
            close_k = float(rows[k][1])
            if close_k > bb[k][1]:                   # 상단을 다시 돌파 → 새 고점
                continue
            if _high_of(rows[k]) <= high1 * (1.0 + SECOND_LOW_TOL) and close_k >= float(rows[e][1]):
                return {"t1": t1, "engulf": e, "t2": k}
    return None


def find_low_divergence(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]]
                        ) -> Optional[Tuple[int, int]]:
    """최근 20거래일 두 저점에서 '주가 저점은 하락 + RSI 저점은 상승'. (p1, p2) 또는 None."""
    n = len(rows)
    if n < 5 or len(rsi) != n:
        return None
    start = max(1, n - DIV_WINDOW)
    pivots = [
        i for i in range(start, n - 1)
        if rsi[i] is not None
        and float(rows[i][1]) <= float(rows[i - 1][1])
        and float(rows[i][1]) <= float(rows[i + 1][1])
    ]
    for a in range(len(pivots) - 1):
        i1 = pivots[a]
        for i2 in pivots[a + 1:]:
            if i2 - i1 < DIV_MIN_GAP:
                continue
            if (float(rows[i2][1]) < float(rows[i1][1]) * 0.995
                    and rsi[i2] is not None and rsi[i1] is not None
                    and rsi[i2] > rsi[i1] + DIV_RSI_RISE):
                return i1, i2
    return None


def detect_divergence(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]]
                      ) -> Optional[Dict[str, Any]]:
    """저점 다이버전스 + MACD 골든크로스 + 상승 장악형. {'engulf': i} 또는 None."""
    n = len(rows)
    if n < BB_PERIOD + 2 or len(rsi) != n:
        return None
    closes = [float(r[1]) for r in rows]
    macd, sig = macd_series(closes)

    # ① 최근 5거래일 안 MACD 골든크로스
    golden = False
    for i in range(max(1, n - DIV_RECENT), n):
        if macd[i] is None or sig[i] is None or macd[i - 1] is None or sig[i - 1] is None:
            continue
        if macd[i] > sig[i] and macd[i - 1] <= sig[i - 1]:
            golden = True
            break
    if not golden:
        return None

    # ② 최근 5거래일 안 상승 장악형 양봉 (가장 최근 것)
    engulf = None
    for j in range(n - 1, max(0, n - DIV_RECENT) - 1, -1):
        if is_bull_engulf(rows[j - 1], rows[j]):
            engulf = j
            break
    if engulf is None:
        return None
    if float(rows[-1][1]) <= _low_of(rows[engulf]):      # 반등 실패(무효화)는 버린다
        return None

    # ③ 두 저점: 주가 저점은 낮아지고 RSI 저점은 높아진다
    pair = find_low_divergence(rows, rsi)
    if not pair:
        return None
    return {"engulf": engulf, "p1": pair[0], "p2": pair[1]}


# ---------------------------------------------------------------------------
# 타점(진입·손절·목표 1:2)
# ---------------------------------------------------------------------------

def trade_plan(rows: Sequence[Sequence[Any]],
               bb: Sequence[Optional[Tuple[float, float, float]]],
               engulf_idx: int, decimals: int = 0) -> Tuple[float, float, float]:
    """진입가(현재 종가)·손절가·목표가(손익비 1:2).

    손절가는 상승 장악형 양봉의 저점(신호 무효화 가격)이다. 그 봉의 저점을 읽을 수
    없을 때만 그날 볼린저 하단을 쓴다. 두 값을 깊은 쪽으로 묶으면 손절폭이 수십 %까지
    벌어져 목표가가 쓸모없어지므로, 실제 이탈 기준인 캔들 저점을 쓴다.
    """
    entry = float(rows[-1][1])
    stop: Optional[float] = None
    if 0 <= engulf_idx < len(rows):
        b = ohlc(rows[engulf_idx])
        if b:
            stop = b[2]
        if stop is None and bb[engulf_idx] is not None:
            stop = float(bb[engulf_idx][2])
    if stop is None:
        stop = entry * 0.97
    if stop <= 0 or stop >= entry:              # 방어: 손절가가 진입가 위/같으면 3% 아래
        stop = entry * 0.97

    if decimals <= 0:                           # 국내: 원 단위. 손절가는 아래로 내림
        e = int(round(entry))
        sl = int(math.floor(stop))
        if sl >= e:
            sl = int(math.floor(e * 0.97))
        t2 = int(round(e + 2.0 * (e - sl)))
        return e, sl, t2
    e2 = round(entry, decimals)
    sl2 = round(stop, decimals)
    if sl2 >= e2:
        sl2 = round(e2 * 0.97, decimals)
    t2f = round(e2 + 2.0 * (e2 - sl2), decimals)
    return e2, sl2, t2f


# ---------------------------------------------------------------------------
# 종목 1개 분석
# ---------------------------------------------------------------------------

def analyse(rows: Sequence[Sequence[Any]], rsi: Sequence[Optional[float]],
            decimals: int = 0) -> Optional[Dict[str, Any]]:
    """종목 1개의 cameron 필드. 신호가 없으면 None.

    decimals: 가격 반올림 자리수(국내 0, 미국 2).
    """
    n = len(rows)
    if n < BB_PERIOD + 2 or len(rsi) != n:
        return None
    closes = [float(r[1]) for r in rows]
    bb = bollinger(closes)

    cam: Dict[str, Any] = {}
    db = detect_double_bottom(rows, rsi, bb)
    if db:
        cam["db"] = db["state"]
    if detect_double_top(rows, rsi, bb):
        cam["dt"] = 1
    dm = detect_divergence(rows, rsi)
    if dm:
        cam["dm"] = 1

    if not cam:
        return None

    idx = None
    if db:
        idx = db["engulf"]
    elif dm:
        idx = dm["engulf"]
    if idx is not None:
        e, sl, t2 = trade_plan(rows, bb, idx, decimals)
        cam["e"], cam["sl"], cam["t2"] = e, sl, t2
    return cam


def summary(cam: Optional[Dict[str, Any]]) -> str:
    """로그·검증용 한 줄 요약."""
    if not cam:
        return "-"
    tags = []
    if cam.get("db") == "confirmed":
        tags.append("쌍바닥확정")
    elif cam.get("db") == "setup":
        tags.append("쌍바닥예비")
    if cam.get("dt"):
        tags.append("쌍봉")
    if cam.get("dm"):
        tags.append("다이버전스")
    if "e" in cam:
        tags.append(f"진입 {cam['e']} / 손절 {cam['sl']} / 목표 {cam['t2']}")
    return " · ".join(tags)
