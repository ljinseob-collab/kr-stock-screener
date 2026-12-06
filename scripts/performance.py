"""성과 검증 — 일별 스냅샷 기록과 집계.

두 가지를 만든다.

1) `docs/data/history/{kr|us}/{YYYY-MM}/{YYYY-MM-DD}.json`  — 하루치 원본 기록(영구 보관)
   · 그날 화면에 있던 전 종목의 핵심 수치(종가·RSI·매물대 위치·평균단가·POC·배당률·
     시가총액·영업이익 배수·등락률)와 조건 통과 여부(신호별 종목 목록)를 남긴다.
   · 설명문·공시 전문·뉴스는 넣지 않아 하루 200KB 안팎으로 가볍다. 한 번 쓰고 고치지 않는다.
   · 나중에 매수 추천 점수·기준의 정확도를 되짚어 볼 때 쓰는 원장이다.

2) `docs/data/performance.json` — 브라우저가 읽는 요약·집계 파일
   · 최근 KEEP_DATES(20) 거래일의 종가 배열과 신호별 종목 목록만 담아
     날짜·조건별 스냅샷 조회(당시 가격 → 현재 가격)를 브라우저에서 바로 계산한다.
   · 신호별·날짜별 성과(승률·평균·중앙값·최고·최저, +1/3/7/14/30일)는 파이썬이 미리 계산한다.
   · 오래된 날짜는 잘라내므로 파일 크기가 계속 커지지 않는다(원본은 history/에 남는다).

신호 정의는 이 파일이 유일한 기준이다(프론트엔드는 계산하지 않고 결과만 표시).
"""

from __future__ import annotations

import json
import os
import re
import statistics
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

WINDOWS: Tuple[int, ...] = (1, 3, 7, 14, 30)   # 거래일(기록된 스냅샷 날짜 기준) 오프셋
KEEP_DATES = 20                                 # performance.json 에 남기는 최근 기록일 수
MAX_BYTES = 1_600_000                           # performance.json 상한(넘으면 오래된 날짜부터 자름)
DISC_DAYS = 5                                   # 공시 이벤트: 기준일 포함 최근 며칠
DISC_RE = re.compile(r"유상증자|무상증자|자사주|자기주식|소각|공급계약|단일판매|수주|"
                     r"잠정.{0,4}실적|영업실적|배당|전환사채|신주인수권")

# 상세 화면의 공시 키워드 배지(app.js DISC_TAGS)와 같은 기준 — 하루치 기록에 배지 이름을 남긴다
DISC_TAGS: List[Tuple[str, str, str]] = [
    (r"유상증자|제3자배정", "유증", "U"),
    (r"무상증자", "무증", "M"),
    (r"자사주|자기주식", "자사주", "J"),
    (r"소각", "소각", "S"),
    (r"공급계약|단일판매|수주", "수주", "O"),
    (r"잠정.{0,4}실적|실적.{0,4}공정공시|영업실적", "실적", "P"),
    (r"배당", "배당", "D"),
    (r"전환사채|신주인수권", "CB", "C"),
]
BADGE_DEFS = {code: label for _, label, code in DISC_TAGS}
FIN_CODE = {"green": "1", "blue": "2", "yellow": "3", "red": "4"}   # 실적 4색 코드

KR_SIGNALS: List[Tuple[str, str, str]] = [
    ("mine",   "내 기준 전체 통과",      "3년 흑자 · 영업익×10<시총 · 매물대 바닥권 · 평균단가 이하 · RSI≤35"),
    ("bottom", "매물대 하단 + 과매도",   "5년 누적 30% 이하 · RSI≤35"),
    ("vplow",  "매물대 바닥권",          "5년 누적 30% 이하"),
    ("rsi30",  "RSI 30 이하",            "과매도 단독 조건"),
    ("vwap",   "평균단가 이하",          "현재가 ≤ 5년 평균단가(VWAP)"),
    ("op3",    "실적 3년 흑자",          "영업이익 3개년 연속 흑자"),
    ("turn",   "실적 흑자전환",          "영업이익 흑자전환(최근 흑자)"),
    ("value",  "저평가 흑자주",          "3년 흑자 · 영업익×10<시총"),
    ("div3",   "고배당 3%↑",             "배당수익률 3% 이상"),
    ("divlow", "고배당 + 바닥권",        "배당 3%↑ · 매물대 누적 30% 이하"),
    ("disc",   "공시 이벤트",            "최근 5일 내 자사주·소각·수주·실적·계약·배당·유증 공시"),
    ("rsibounce", "과매도 반등(RSI↗)",   "RSI≤35 · 전일 대비 상승 전환(rsiDir=up)"),
    ("vol15",  "거래량 1.5배+",           "당일 거래량 ≥ 직전 20거래일 평균의 1.5배"),
]

US_SIGNALS: List[Tuple[str, str, str]] = [
    ("mine",   "내 기준 전체 통과",      "3년 흑자 · 영업익×10<시총 · 매물대 바닥권 · 평균단가 이하 · RSI≤35"),
    ("bottom", "매물대 하단 + 과매도",   "5년 누적 30% 이하 · RSI≤35"),
    ("vplow",  "매물대 바닥권",          "5년 누적 30% 이하"),
    ("rsi30",  "RSI 30 이하",            "과매도 단독 조건"),
    ("vwap",   "평균단가 이하",          "현재가 ≤ 5년 평균단가(VWAP)"),
    ("op3",    "실적 3년 흑자",          "영업이익 3개년 연속 흑자"),
    ("turn",   "실적 흑자전환",          "영업이익 흑자전환(최근 흑자)"),
    ("value",  "저평가 흑자주",          "3년 흑자 · 영업익×10<시총"),
    ("div3",   "고배당 3%↑",             "배당수익률 3% 이상"),
    ("divlow", "고배당 + 바닥권",        "배당 3%↑ · 매물대 누적 30% 이하"),
    ("rsibounce", "과매도 반등(RSI↗)",   "RSI≤35 · 전일 대비 상승 전환(rsiDir=up)"),
    ("vol15",  "거래량 1.5배+",           "당일 거래량 ≥ 직전 20거래일 평균의 1.5배"),
]

SIGNALS: Dict[str, List[Tuple[str, str, str]]] = {"kr": KR_SIGNALS, "us": US_SIGNALS}

PERF_NOTE = (
    "수익률은 기록된 스냅샷 종가 기준입니다. +N일은 N번째 다음 기록일(거래일) 종가와 비교한 값이고, "
    "현재 수익률은 가장 최근 기록일 종가 대비입니다. 승률은 수익률이 0%를 넘은 종목 비율입니다. "
    "조건은 5년 매물대 기준이며, 과거 데이터는 저장소 커밋 이력(2026-11-25~)에서 복원했습니다."
)


# ---------------------------------------------------------------------------
# 지표 해석 (app.js 의 cumOf / finState / isMine 과 같은 기준)
# ---------------------------------------------------------------------------

def vp5(s: Dict[str, Any]) -> Dict[str, Any]:
    """5년 매물대 값. 신형(vp 딕셔너리)과 11/25 이전 구형(최상위 필드) 모두 지원."""
    vp = s.get("vp")
    if isinstance(vp, dict) and vp:
        v = vp.get("5")
        if v is None:
            try:
                v = vp[str(max(int(k) for k in vp))]
            except (ValueError, TypeError):
                v = None
        if isinstance(v, dict):
            return v
    return {"poc": s.get("poc"), "vwap": s.get("vwap"), "cum": s.get("cum")}


def fin_state(s: Dict[str, Any], idx: int = 1) -> Optional[str]:
    """실적 4색: green 3년 흑자 · blue 흑자전환 · yellow 최근 적자 · red 계속 적자."""
    vals = [r[idx] for r in (s.get("fin") or []) if len(r) > idx and r[idx] is not None]
    if not vals:
        return None
    if all(v > 0 for v in vals):
        return "green"
    if vals[-1] > 0:
        return "blue"
    if any(v > 0 for v in vals):
        return "yellow"
    return "red"


def _num(v: Any, digits: Optional[int] = None) -> Optional[float]:
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f:  # NaN
        return None
    return round(f, digits) if digits is not None else f


def disc_badges(entry: Optional[Dict[str, Any]]) -> str:
    """상세 화면 공시 키워드 배지 코드(최근 공시 4건 기준). 예: 'JP' = 자사주/실적."""
    if not entry:
        return ""
    out: List[str] = []
    for item in (entry.get("d") or []):
        title = str(item[1]) if isinstance(item, (list, tuple)) and len(item) > 1 else ""
        for pat, _label, bcode in DISC_TAGS:
            if bcode not in out and re.search(pat, title):
                out.append(bcode)
    return "".join(out)


def _disc_hit(entry: Optional[Dict[str, Any]], as_of: str) -> bool:
    """기준일 포함 최근 DISC_DAYS 일 안에 키워드 공시가 있었는지."""
    if not entry:
        return False
    try:
        y, m, d = (int(x) for x in as_of.split("-"))
        base = y * 372 + m * 31 + d      # 날짜 문자열끼리 비교하기 위한 단순 순번
    except ValueError:
        return False
    for item in (entry.get("d") or [])[:6]:
        if not isinstance(item, (list, tuple)) or not item:
            continue
        ds = str(item[0])
        try:
            y2, m2, d2 = (int(x) for x in ds.split("-"))
        except ValueError:
            continue
        if not (0 <= base - (y2 * 372 + m2 * 31 + d2) <= DISC_DAYS):
            continue
        if DISC_RE.search(str(item[1]) if len(item) > 1 else ""):
            return True
    return False


# ---------------------------------------------------------------------------
# 1) 원본 기록(패널) 만들기
# ---------------------------------------------------------------------------

def build_panel(market: str, stocks: Sequence[Dict[str, Any]], as_of: str,
                extras: Optional[Dict[str, Dict[str, Any]]] = None) -> Dict[str, Any]:
    """한 기준일의 전 종목 핵심 수치 + 신호별 통과 종목."""
    if market not in SIGNALS:
        raise ValueError(f"unknown market: {market}")
    extras = extras or {}
    rows = [s for s in stocks if _num(s.get("p")) is not None]
    rows.sort(key=lambda s: str(s.get("c")))

    sig_ids = [sid for sid, _, _ in SIGNALS[market]]
    sets: Dict[str, List[int]] = {sid: [] for sid in sig_ids}
    code, name, p, rsi, cum, poc, vwap, dy, dps, mc, mult, chg = ([] for _ in range(12))
    rsi_delta: List[Optional[float]] = []
    rsi_dir: List[Optional[str]] = []
    volr: List[Optional[float]] = []
    fs: List[str] = []
    f_pass, f_ix, f_mkt = [], [], []
    badges: Dict[str, str] = {}

    for i, s in enumerate(rows):
        code.append(str(s.get("c")))
        name.append(str(s.get("n") or ""))
        v = vp5(s)
        price = _num(s.get("p"))
        c = _num(v.get("cum"))
        vw = _num(v.get("vwap"))
        r = _num(s.get("rsi"), 1)
        rd = _num(s.get("rsiDelta"), 1)
        rdir = s.get("rsiDir") if s.get("rsiDir") in ("up", "down", "flat") else None
        vr = _num(s.get("volRatio20"), 2)
        pocv = _num(v.get("poc"))
        p.append(round(price) if market == "kr" else round(price, 2))
        rsi.append(r)
        rsi_delta.append(rd)
        rsi_dir.append(rdir)
        volr.append(vr)
        cum.append(None if c is None else int(round(c)))
        poc.append(None if pocv is None else (round(pocv) if market == "kr" else round(pocv, 2)))
        vwap.append(None if vw is None else (round(vw) if market == "kr" else round(vw, 2)))
        dy.append(_num(s.get("dy"), 2))
        dps.append(_num(s.get("dps"), 2 if market == "us" else 0))
        mc.append(None if s.get("mc") is None else int(s["mc"]))
        mult.append(_num(s.get("mult"), 1))
        chg.append(_num(s.get("chg"), 2))

        passv = s.get("pass") == 1
        opx = fin_state(s, 1)
        nix = fin_state(s, 2)
        fs.append((FIN_CODE.get(opx) if opx else "0") + (FIN_CODE.get(nix) if nix else "0"))
        low = c is not None and c <= 30
        rsi35 = r is not None and 0 < r <= 35
        rsi30 = r is not None and 0 < r <= 30
        below_vwap = bool(vw) and price is not None and price <= vw
        dyv = _num(s.get("dy")) or 0.0

        f_pass.append("1" if passv else "0")
        if market == "kr":
            b = disc_badges(extras.get(code[-1]))
            if b:
                badges[code[-1]] = b
            ix = 1 if s.get("k200") == 1 else 0
            f_mkt.append("K" if s.get("m") == "K" else ("Q" if s.get("m") == "Q" else "?"))
        else:
            ix = (3 if (s.get("p500") == 1 and s.get("ndx") == 1)
                  else 2 if s.get("ndx") == 1
                  else 1 if s.get("p500") == 1 else 0)
            f_mkt.append("U")
        f_ix.append(str(ix))

        if opx == "green" and passv and low and below_vwap and rsi35:
            sets["mine"].append(i)
        if low and rsi35:
            sets["bottom"].append(i)
        if low:
            sets["vplow"].append(i)
        if rsi30:
            sets["rsi30"].append(i)
        if rsi35 and rdir == "up":
            sets["rsibounce"].append(i)
        if vr is not None and vr >= 1.5:
            sets["vol15"].append(i)
        if below_vwap:
            sets["vwap"].append(i)
        if opx == "green":
            sets["op3"].append(i)
        if opx == "blue":
            sets["turn"].append(i)
        if opx == "green" and passv:
            sets["value"].append(i)
        if dyv >= 3:
            sets["div3"].append(i)
        if dyv >= 3 and low:
            sets["divlow"].append(i)
        if market == "kr" and _disc_hit(extras.get(code[-1]), as_of):
            sets["disc"].append(i)

    return {
        "d": as_of,
        "m": market,
        "code": code,
        "name": name,
        "p": p,              # 종가
        "chg": chg,          # 전일 대비 등락률(%)
        "rsi": rsi,          # RSI(14)
        "rsiDelta": rsi_delta,   # 전일 대비 RSI 변화량
        "rsiDir": rsi_dir,       # RSI 방향 up/down/flat
        "volRatio20": volr,      # 20일 평균 대비 거래량 배수
        "cum": cum,          # 5년 매물대 누적 백분위(현재가 이하 거래량 비중, 낮을수록 바닥권)
        "poc": poc,          # 최대 매물대 가격 (POC 대비 % = p/poc-1)
        "vwap": vwap,        # 5년 평균단가
        "mc": mc,            # 시가총액(억원 / USD)
        "mult": mult,        # 시총÷영업이익 배수
        "dy": dy,            # 배당수익률(%)
        "dps": dps,          # 주당배당금
        "fs": fs,            # 실적 4색 [영업이익,당기순이익] 1=3년흑자 2=흑자전환 3=최근적자 4=계속적자 0=자료없음
        "flag": {"pass": "".join(f_pass),       # 영업익×10 > 시총
                 "ix": "".join(f_ix),           # 국내 1=코스피200 / 미국 1=S&P500 2=나스닥100 3=둘 다
                 "mkt": "".join(f_mkt)},        # 국내 K=코스피 Q=코스닥 / 미국 U
        "badge": badges,     # 공시 키워드 배지(종목코드 → 코드 문자열, 예 "005930":"JD")
        "badge_defs": BADGE_DEFS,
        "sig": sets,         # 신호별 통과 종목(배열 위치)
        "defs": [{"id": sid, "label": label, "hint": hint} for sid, label, hint in SIGNALS[market]],
        "note": PERF_NOTE,
    }


def history_path(docs_dir: str, market: str, as_of: str) -> str:
    return os.path.join(docs_dir, "history", market, as_of[:7], f"{as_of}.json")


def write_history(docs_dir: str, panel: Dict[str, Any], generated_at: str) -> str:
    path = history_path(docs_dir, panel["m"], panel["d"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {"generated_at": generated_at}
    payload.update({k: v for k, v in panel.items() if k != "name"})   # 이름은 names.json 에 한 번만
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return path


def names_path(docs_dir: str, market: str) -> str:
    return os.path.join(docs_dir, "history", market, "names.json")


def index_path(docs_dir: str, market: str) -> str:
    return os.path.join(docs_dir, "history", market, "index.json")


HISTORY_COLUMNS = ["p", "chg", "rsi", "rsiDelta", "rsiDir", "cum", "poc",
                   "vwap", "volRatio20", "flag", "sig"]


def history_dates(docs_dir: str, market: str) -> List[str]:
    """history/{market}/ 아래에 실제로 있는 날짜 파일 목록(오래된 순)."""
    base = os.path.join(docs_dir, "history", market)
    out: List[str] = []
    if not os.path.isdir(base):
        return out
    for month in sorted(os.listdir(base)):
        mdir = os.path.join(base, month)
        if not os.path.isdir(mdir):
            continue
        for fn in os.listdir(mdir):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", fn):
                out.append(fn[:-5])
    return sorted(set(out))


def write_index(docs_dir: str, market: str) -> str:
    """브라우저가 날짜 목록을 바로 알 수 있게 history/{market}/index.json 을 쓴다."""
    path = index_path(docs_dir, market)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {
        "format": 2,
        "market": market,
        "dates": history_dates(docs_dir, market),
        "columns": HISTORY_COLUMNS,
        "updated": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return path


def write_names(docs_dir: str, panel: Dict[str, Any]) -> str:
    """종목코드 → 이름 사전(하루치 파일에는 코드만 두고 이름은 여기 한 번만 쌓는다)."""
    path = names_path(docs_dir, panel["m"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    names: Dict[str, str] = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                names = {str(k): str(v) for k, v in data.items() if not str(k).startswith("_")}
        except (OSError, ValueError):
            names = {}
    changed = False
    for c, n in zip(panel["code"], panel["name"]):
        if n and names.get(c) != n:
            names[c] = n
            changed = True
    if changed or not os.path.exists(path):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(names.items())), f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    return path


# ---------------------------------------------------------------------------
# 2) 집계
# ---------------------------------------------------------------------------

def _stats(vals: List[float]) -> Optional[Dict[str, Any]]:
    if not vals:
        return None
    s = sorted(vals)
    n = len(s)
    return {
        "n": n,
        "avg": round(sum(s) / n, 2),
        "med": round(statistics.median(s), 2),
        "win": round(sum(1 for v in s if v > 0) / n * 100, 1),
        "best": round(s[-1], 2),
        "worst": round(s[0], 2),
    }


def _pct(a: Optional[float], b: Optional[float]) -> Optional[float]:
    if a is None or b is None or a <= 0:
        return None
    return (b / a - 1.0) * 100.0


def compute(m: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """performance.json 의 market 블록에서 날짜별 집계(daily)와 신호별 요약(summary)을 계산."""
    dates: List[str] = m["dates"]
    prices: Dict[str, List[Optional[float]]] = m["prices"]
    sets: Dict[str, Dict[str, List[int]]] = m["sets"]
    sig_ids = [d["id"] for d in m["signal_defs"]]

    daily: List[Dict[str, Any]] = []
    all_latest: Dict[str, List[float]] = {sid: [] for sid in sig_ids}
    all_win: Dict[str, Dict[int, List[float]]] = {sid: {w: [] for w in WINDOWS} for sid in sig_ids}

    for j, d in enumerate(dates):
        row: Dict[str, Any] = {"d": d, "s": {}}
        prow = prices.get(d) or []
        for sid in sig_ids:
            idxs = (sets.get(d) or {}).get(sid) or []
            latest: List[float] = []
            bests: List[float] = []
            worsts: List[float] = []
            wins: Dict[int, List[float]] = {w: [] for w in WINDOWS}
            for idx in idxs:
                e = prow[idx] if idx < len(prow) else None
                if not e:
                    continue
                for w in WINDOWS:
                    k = j + w
                    if k < len(dates):
                        r = _pct(e, (prices.get(dates[k]) or [None] * (idx + 1))[idx])
                        if r is not None:
                            wins[w].append(r)
                fut = []
                for k in range(j + 1, len(dates)):
                    pr = prices.get(dates[k]) or []
                    if idx < len(pr) and pr[idx]:
                        fut.append(pr[idx])
                if fut:
                    latest.append(_pct(e, fut[-1]))
                    bests.append(_pct(e, max(fut)))
                    worsts.append(_pct(e, min(fut)))
            if not latest:
                continue
            row["s"][sid] = {
                "n": len(latest),
                "avg": round(sum(latest) / len(latest), 2),
                "win": round(sum(1 for v in latest if v > 0) / len(latest) * 100, 1),
                "best": round(max(bests), 2),
                "worst": round(min(worsts), 2),
                "w": {str(w): _stats(vals) for w, vals in wins.items() if vals},
            }
            all_latest[sid].extend(v for v in latest if v is not None)
            for w in WINDOWS:
                all_win[sid][w].extend(v for v in wins[w] if v is not None)
        if row["s"]:
            daily.append(row)

    summary: Dict[str, Dict[str, Any]] = {}
    for sid in sig_ids:
        st = _stats(all_latest[sid])
        if not st:
            continue
        st["w"] = {str(w): _stats(all_win[sid][w]) for w in WINDOWS if all_win[sid][w]}
        st["dates"] = sum(1 for r in daily if sid in r["s"])
        st["per_date"] = [{"d": r["d"], "n": r["s"][sid]["n"], "avg": r["s"][sid]["avg"],
                           "win": r["s"][sid]["win"]} for r in daily if sid in r["s"]]
        summary[sid] = st
    return daily, summary


# ---------------------------------------------------------------------------
# 3) performance.json 갱신
# ---------------------------------------------------------------------------

def load_perf(path: str) -> Dict[str, Any]:
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    return {"meta": {"format": 1, "windows": list(WINDOWS), "keep_dates": KEEP_DATES,
                     "note": PERF_NOTE}}


def _market_block(perf: Dict[str, Any], market: str) -> Dict[str, Any]:
    blk = perf.get(market)
    if not isinstance(blk, dict):
        blk = {"as_of": None, "signal_defs": [], "codes": [], "names": [],
               "dates": [], "prices": {}, "sets": {}, "daily": [], "summary": {}}
        perf[market] = blk
    return blk


def update_perf(perf: Dict[str, Any], market: str, panel: Dict[str, Any]) -> Dict[str, Any]:
    """한 기준일 패널을 performance.json 블록에 넣고(같은 날짜는 교체) 집계를 다시 계산."""
    blk = _market_block(perf, market)
    as_of = panel["d"]
    blk["signal_defs"] = panel["defs"]

    codes: List[str] = blk["codes"]
    names: List[str] = blk["names"]
    pos = {c: i for i, c in enumerate(codes)}
    added = 0
    for i, c in enumerate(panel["code"]):
        if c not in pos:
            pos[c] = len(codes)
            codes.append(c)
            names.append(panel["name"][i])
            added += 1
        elif not names[pos[c]] and panel["name"][i]:
            names[pos[c]] = panel["name"][i]

    if added:
        for arr in blk["prices"].values():
            arr.extend([None] * added)

    parr: List[Optional[float]] = [None] * len(codes)
    for i, c in enumerate(panel["code"]):
        parr[pos[c]] = panel["p"][i]
    blk["prices"][as_of] = parr
    blk["sets"][as_of] = {sid: [pos[panel["code"][i]] for i in idxs]
                          for sid, idxs in panel["sig"].items()}
    blk["as_of"] = as_of

    dates = [d for d in blk["dates"] if d != as_of]
    dates.append(as_of)
    dates.sort()
    # 오래된 날짜부터 잘라 상한 유지
    while len(dates) > KEEP_DATES:
        old = dates.pop(0)
        blk["prices"].pop(old, None)
        blk["sets"].pop(old, None)
    blk["dates"] = dates
    blk["daily"], blk["summary"] = compute(blk)
    return blk


def save_perf(path: str, perf: Dict[str, Any], market: Optional[str] = None,
              generated_at: Optional[str] = None) -> int:
    meta = perf.setdefault("meta", {})
    meta["format"] = 1
    meta["windows"] = list(WINDOWS)
    meta["keep_dates"] = KEEP_DATES
    meta["note"] = PERF_NOTE
    if generated_at:
        meta["generated_at"] = generated_at
    if market:
        meta.setdefault("markets", {})[market] = {
            "as_of": perf[market]["as_of"],
            "dates": len(perf[market]["dates"]),
        }
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(perf, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)
    return os.path.getsize(path)


def record(market: str, stocks: Sequence[Dict[str, Any]], as_of: str, generated_at: str,
           docs_dir: str, extras: Optional[Dict[str, Dict[str, Any]]] = None,
           log=print) -> Dict[str, Any]:
    """한 기준일 기록(원본 + 집계). 같은 날짜로 다시 부르면 그날 기록을 새로 쓴다."""
    panel = build_panel(market, stocks, as_of, extras)
    hpath = write_history(docs_dir, panel, generated_at)
    write_names(docs_dir, panel)
    write_index(docs_dir, market)
    perf_path = os.path.join(docs_dir, "performance.json")
    perf = load_perf(perf_path)
    update_perf(perf, market, panel)
    # 파일이 커지면 오래된 날짜부터 자른다(원본은 history/ 에 그대로 남는다)
    trimmed = 0
    while True:
        size = save_perf(perf_path, perf, market=market, generated_at=generated_at)
        if size <= MAX_BYTES or len(perf[market]["dates"]) <= 1:
            break
        old = perf[market]["dates"].pop(0)
        perf[market]["prices"].pop(old, None)
        perf[market]["sets"].pop(old, None)
        perf[market]["daily"], perf[market]["summary"] = compute(perf[market])
        trimmed += 1
    counts = ", ".join(f"{sid} {len(v):,}" for sid, v in panel["sig"].items() if v)
    log(f"  성과 기록 {as_of} [{market}] {len(panel['code']):,}종목 · {counts}")
    log(f"  성과 파일 {os.path.relpath(hpath, os.path.dirname(docs_dir))} · "
        f"performance.json {size/1024:.0f}KB "
        f"({len(perf[market]['dates'])}일 보관" + (f", 오래된 {trimmed}일 정리" if trimmed else "") + ")")
    return panel


def stage_in_ci(paths: Iterable[str], base_dir: str, log=print) -> None:
    """GitHub Actions 에서만: 워크플로우의 '데이터 커밋' 단계가 인덱스를 커밋하므로 미리 스테이징."""
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    rel = []
    for p in paths:
        try:
            r = os.path.relpath(p, base_dir)
        except ValueError:
            continue
        if not r.startswith("..") and os.path.exists(p):
            rel.append(r)
    if not rel:
        return
    try:
        import subprocess
        subprocess.run(["git", "add", "--"] + rel, cwd=base_dir, check=False, timeout=300)
        log(f"  CI: 성과 기록 스테이징 ({len(rel)}개 파일)")
    except Exception as exc:  # noqa: BLE001 - 커밋 단계는 워크플로우가 처리
        log(f"  CI: 성과 기록 스테이징 생략 ({exc})")


# ---------------------------------------------------------------------------
# 4) 과거 이력 보충(백필) — 한 번 돌려 기존 history/*.json 에 전일 대비 RSI 값을 채운다
# ---------------------------------------------------------------------------

def _read_json(path: str) -> Optional[Dict[str, Any]]:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _write_json(path: str, data: Dict[str, Any]) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, path)


def backfill(docs_dir: str, markets: Sequence[str] = ("kr", "us"),
             perf_path: Optional[str] = None, log=print) -> None:
    """기존 하루치 기록에 전일 대비 RSI(rsiDelta·rsiDir)를 채우고,
    performance.json 의 과매도 반등·거래량 배수 조건 집계를 가능한 날짜만큼 다시 계산한다.

    · rsiDelta: 같은 종목코드의 직전 기록일 RSI 와 비교해 계산(원본 데이터 없이 가능)
    · volRatio20: 과거 파일에는 거래량 시계열이 없어 새로 채울 수 없다(새 기록부터 쌓임)
    """
    perf_path = perf_path or os.path.join(docs_dir, "performance.json")
    perf = _read_json(perf_path) if os.path.exists(perf_path) else None

    for market in markets:
        dates = history_dates(docs_dir, market)
        if not dates:
            log(f"  [{market}] 이력 파일이 없습니다")
            continue
        prev: Optional[Dict[str, Any]] = None
        for d in dates:
            path = history_path(docs_dir, market, d)
            panel = _read_json(path)
            if not panel:
                continue
            codes: List[str] = panel.get("code") or []
            rsi: List[Any] = panel.get("rsi") or []
            # 이미 수집 때 계산해 둔 값(최신 기록일)은 그대로 둔다 — 그날 실제 직전 거래일 RSI 로
            # 계산한 값이라, 기록일끼리 비교하는 백필 값보다 정확하다(수정주가 소급 반영 차이).
            have = any(v is not None for v in (panel.get("rsiDelta") or []))
            if prev is None:
                if "rsiDelta" not in panel:
                    panel["rsiDelta"] = [None] * len(codes)
                    panel["rsiDir"] = [None] * len(codes)
                    _write_json(path, panel)
            elif not have:
                pcode: List[str] = prev.get("code") or []
                prsi: List[Any] = prev.get("rsi") or []
                pmap = {c: i for i, c in enumerate(pcode)}
                delta: List[Optional[float]] = []
                dirs: List[Optional[str]] = []
                for i, c in enumerate(codes):
                    cur = rsi[i] if i < len(rsi) else None
                    j = pmap.get(c)
                    prv = prsi[j] if (j is not None and j < len(prsi)) else None
                    if cur is None or prv is None:
                        delta.append(None)
                        dirs.append(None)
                    else:
                        dv = round(float(cur) - float(prv), 1)
                        delta.append(dv)
                        dirs.append("up" if dv > 0 else ("down" if dv < 0 else "flat"))
                panel["rsiDelta"] = delta
                panel["rsiDir"] = dirs
                _write_json(path, panel)
            prev = panel
        write_index(docs_dir, market)
        log(f"  [{market}] 이력 {len(dates)}일 rsiDelta·rsiDir 보충 · index.json 갱신")

        if perf is None or not isinstance(perf.get(market), dict):
            continue
        blk = perf[market]
        pos = {c: i for i, c in enumerate(blk.get("codes") or [])}
        blk["signal_defs"] = [{"id": sid, "label": label, "hint": hint}
                              for sid, label, hint in SIGNALS[market]]
        for d in blk.get("dates") or []:
            panel = _read_json(history_path(docs_dir, market, d))
            if not panel:
                continue
            codes = panel.get("code") or []
            rsi = panel.get("rsi") or []
            dirs = panel.get("rsiDir") or []
            volr = panel.get("volRatio20") or []
            sets = blk["sets"].setdefault(d, {})
            if any(v is not None for v in dirs):
                sets["rsibounce"] = [pos[c] for i, c in enumerate(codes)
                                     if c in pos and i < len(rsi) and rsi[i] is not None
                                     and 0 < float(rsi[i]) <= 35 and dirs[i] == "up"]
            if any(v is not None for v in volr):
                sets["vol15"] = [pos[c] for i, c in enumerate(codes)
                                 if c in pos and i < len(volr) and volr[i] is not None
                                 and float(volr[i]) >= 1.5]
        blk["daily"], blk["summary"] = compute(blk)
        save_perf(perf_path, perf, market=market)
        last_dates = blk.get("dates") or []
        nb = len(blk["sets"].get(last_dates[-1], {}).get("rsibounce", [])) if last_dates else 0
        log(f"  [{market}] performance.json 조건 집계 갱신 (최신일 과매도 반등 {nb}종목)")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="성과 기록 보충 (history/*.json rsiDelta·rsiDir)")
    ap.add_argument("--docs", default="docs/data", help="docs/data 경로")
    ap.add_argument("--markets", default="kr,us")
    ap.add_argument("--perf", default="", help="performance.json 경로 (기본 docs/data/performance.json)")
    args = ap.parse_args()
    backfill(args.docs, [m.strip() for m in args.markets.split(",") if m.strip()],
             args.perf or None, log=print)
