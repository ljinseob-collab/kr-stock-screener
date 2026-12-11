#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""장중 데이터 오염 방지 가드 (한국·미국 장 마감 시각 기준).

왜 필요한가
  GitHub Actions 의 `schedule` 은 정시(UTC 08:00 등)에 전 세계 크론이 몰려
  10시간 넘게 지연되거나 아예 누락되기도 한다. 그렇게 지연된 실행이 한국 장중
  (09:00~15:30 KST)에 떨어지면, 네이버 일별 시세 API 가 **당일 미완성 장중 봉**을
  돌려주고 스크립트가 그 값을 그날 종가인 것처럼 `as_of` 로 기록한다.
  그러면 화면·성과검증 이력(history/*.json, performance.json)이 장중 스냅숏으로
  오염된다(2026-12-11 09:55 KST 실행에서 실제 발생: 2,510종목 중 2,344종목의 값이
  마감 종가와 달랐다).

무엇을 하는가
  * `kr_last_settled()` / `us_last_settled()` : 지금 시각 기준 **마지막으로 장이
    끝나 확정 종가가 존재하는 거래일**을 구한다. (주말·장중·개장 전 보정)
  * 수집 구간의 끝(`end`)을 그 날짜로 잘라, API 가 당일 장중 봉을 돌려주지 않게 한다.
  * 방어적으로 받은 행도 한 번 더 잘라내고(`filter_rows`), `as_of` 도 같은 날짜로
    제한한다(`cap_as_of`).
  * 휴장일(설·추석·임시공휴일 등)은 달력으로 나열하지 않는다. 그 날짜에는 봉이
    없으므로 잘라도 무해하고, `as_of` 는 실제 마지막 거래일로 자연히 정해진다.

시각 고정(테스트·재현용)
  환경변수 `MARKET_GUARD_NOW` (ISO8601, 예: `2026-12-11T09:55:00+09:00`) 또는
  각 스크립트의 `--now` 인자로 현재 시각을 대신 넣을 수 있다.

강제 해제
  `--allow-intraday` 를 주면 가드를 끄고 예전처럼 오늘 날짜까지 수집한다
  (장중 스냅숏을 일부러 볼 때만 사용).
"""

from __future__ import annotations

import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Iterable, List, Optional

KST = timezone(timedelta(hours=9))

KR_OPEN = time(9, 0)
KR_CLOSE = time(15, 30)
# 마감 직후 몇 분은 데이터 반영이 늦을 수 있어 확정 종가로 인정하는 시각을 조금 늦춘다.
KR_SETTLE_DELAY = timedelta(minutes=5)

US_CLOSE = time(16, 0)          # 뉴욕시간 정규장 마감
US_SETTLE_DELAY = timedelta(minutes=5)

ENV_NOW = "MARKET_GUARD_NOW"


# ----------------------------------------------------------------------------
# 현재 시각
# ----------------------------------------------------------------------------

def now(override: Optional[str] = None) -> datetime:
    """현재 시각(한국시간, tz 포함). override > 환경변수 > 시스템 시계 순."""
    raw = override or os.environ.get(ENV_NOW) or ""
    if raw:
        dt = datetime.fromisoformat(str(raw).strip())
        if dt.tzinfo is None:                # 시간대를 안 적었으면 한국시간으로 본다
            dt = dt.replace(tzinfo=KST)
        return dt.astimezone(KST)
    return datetime.now(KST)


def _prev_weekday(d: date) -> date:
    while d.weekday() >= 5:                  # 토(5)·일(6)
        d -= timedelta(days=1)
    return d


# ----------------------------------------------------------------------------
# 한국장
# ----------------------------------------------------------------------------

def kr_phase(dt: Optional[datetime] = None) -> str:
    """한국장 상태: '주말' · '개장전' · '장중' · '마감후'."""
    dt = dt or now()
    if dt.weekday() >= 5:
        return "주말"
    t = dt.time()
    if t < KR_OPEN:
        return "개장전"
    if t < KR_CLOSE:
        return "장중"
    return "마감후"


def kr_is_intraday(dt: Optional[datetime] = None) -> bool:
    """지금 당일 봉이 아직 완성되지 않았을 수 있는가(주말 제외)."""
    dt = dt or now()
    if dt.weekday() >= 5:
        return False
    return dt.time() < KR_CLOSE


def kr_last_settled(dt: Optional[datetime] = None) -> date:
    """한국장 기준 마지막으로 확정 종가가 존재하는 날짜.

    평일 15:30 이전(장중·개장 전)이면 그 전 평일, 15:30 이후면 그날.
    주말이면 직전 금요일. (휴장일은 봉이 없으므로 그대로 두어도 무해)
    """
    dt = dt or now()
    d = dt.date()
    if d.weekday() >= 5:
        return _prev_weekday(d)
    if dt.time() < KR_CLOSE:
        return _prev_weekday(d - timedelta(days=1))
    return d


def kr_cutoff_ymd(dt: Optional[datetime] = None) -> str:
    return kr_last_settled(dt).strftime("%Y%m%d")


def kr_cutoff_iso(dt: Optional[datetime] = None) -> str:
    return kr_last_settled(dt).isoformat()


# ----------------------------------------------------------------------------
# 미국장
# ----------------------------------------------------------------------------

def _ny(dt: Optional[datetime] = None) -> datetime:
    from zoneinfo import ZoneInfo
    return (dt or now()).astimezone(ZoneInfo("America/New_York"))


def us_phase(dt: Optional[datetime] = None) -> str:
    et = _ny(dt)
    if et.weekday() >= 5:
        return "주말"
    t = et.time()
    return "장중" if time(9, 30) <= t < US_CLOSE else ("개장전" if t < time(9, 30) else "마감후")


def us_last_settled(dt: Optional[datetime] = None) -> date:
    """미국장 기준 마지막으로 확정 종가가 존재하는 날짜(뉴욕시간 16:00 마감)."""
    et = _ny(dt)
    d = et.date()
    if d.weekday() >= 5:
        return _prev_weekday(d)
    if et.time() < US_CLOSE:
        return _prev_weekday(d - timedelta(days=1))
    return d


def us_cutoff_ymd(dt: Optional[datetime] = None) -> str:
    return us_last_settled(dt).strftime("%Y%m%d")


def us_cutoff_iso(dt: Optional[datetime] = None) -> str:
    return us_last_settled(dt).isoformat()


# ----------------------------------------------------------------------------
# 공통 유틸
# ----------------------------------------------------------------------------

def clamp_end(end_ymd: str, cutoff_ymd: str) -> str:
    """수집 끝 날짜를 확정 거래일까지만 남긴다(YYYYMMDD 문자열 비교)."""
    if not end_ymd:
        return cutoff_ymd
    return min(str(end_ymd), str(cutoff_ymd))


def filter_rows(rows: Iterable[List[Any]], max_ymd: str) -> List[List[Any]]:
    """일별 봉 목록에서 max_ymd 이후(장중 봉)를 잘라낸다. rows[0] 은 'YYYYMMDD'."""
    if not max_ymd:
        return list(rows)
    return [r for r in rows if str(r[0])[:8] <= max_ymd]


def cap_as_of(as_of_ymd: str, cutoff_ymd: str) -> str:
    """계산된 기준일이 확정 거래일을 넘지 않게 한다."""
    if not as_of_ymd:
        return cutoff_ymd
    return min(str(as_of_ymd), str(cutoff_ymd))


def describe(dt: Optional[datetime] = None) -> str:
    """로그 한 줄용 요약."""
    dt = dt or now()
    return (f"한국시간 {dt:%Y-%m-%d %H:%M}({kr_phase(dt)}) · "
            f"한국장 확정 거래일 {kr_last_settled(dt):%Y-%m-%d} · "
            f"미국장 확정 거래일 {us_last_settled(dt):%Y-%m-%d}")


# ----------------------------------------------------------------------------
# 저장된 데이터 기준일 읽기
# ----------------------------------------------------------------------------

def read_as_of(path: str) -> Optional[str]:
    """stocks.json / us_stocks.json / us_meta.json 의 meta.as_of (없으면 None)."""
    import json
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:  # noqa: BLE001 - 파일 없음/깨짐은 '모름'으로
        return None
    meta = d.get("meta") if isinstance(d, dict) else None
    if not isinstance(meta, dict):
        meta = d if isinstance(d, dict) else {}
    as_of = meta.get("as_of")
    return str(as_of) if as_of else None
