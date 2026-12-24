#!/usr/bin/env python3
"""개별 종목 페이지(/stock/{CODE}/)와 docs/sitemap.xml 생성기.

검색엔진에서 "삼성전자 매물대", "NVDA RSI", "기아 3년 실적" 같은 롱테일로 들어오는
사람을 받기 위한 정적 페이지를 docs/data/stocks.json · us_stocks.json 스냅샷으로 만든다.
(2026-12-12 알파코인 스크리너의 /coin/{SYMBOL}/ 페이지와 같은 방식)

- 대상: 국내는 코스피200 ∪ 내 기준 전체 통과 ∪ 과매도 반등,
        미국은 나스닥100 ∪ 시총 상위 40 ∪ 내 기준 전체 통과 ∪ 과매도 반등 (핵심 약 250~350종목)
        전 종목(3,400+)을 다 만들면 용량이 커져 핵심 종목만 만든다.
- 제외 종목 유지: 한 번이라도 만든 /stock/{CODE}/ 페이지는 대상에서 빠져도 삭제하지 않는다.
        현재 데이터(stocks.json·us_stocks.json)에 남아 있으면 최신 수치로
        '현재 스크리너 조건 제외' 배지를 달아 다시 만들고, 데이터에서 사라졌으면
        마지막 HTML을 그대로 두고 상단에 '현재 데이터 없음' 배너만 끼워 넣는다.
        제외 종목 페이지는 HTTP 200으로 유지하되 sitemap.xml에는 넣지 않는다.
- 만드는 것: docs/stock/{CODE}/index.html, docs/stock/index.html(전체 색인),
              docs/stock/page.css, docs/data/stock_pages.json(화면이 '페이지 있음'을 아는 근거),
              docs/sitemap.xml(기존 항목 유지 + /stock/ URL 병합),
              docs/index.html 푸터의 '종목 전체 색인' 개수 갱신
- 숫자·기준 규칙은 화면(docs/app.js)의 것을 그대로 옮겨 쓴다(내 기준·과매도 반등·실적 4색).

사용:
  python scripts/build_stock_pages.py            # 현재 스냅샷으로 생성
  python scripts/build_stock_pages.py --check    # 파일을 쓰지 않고 결과만 확인
update_data.py · update_us_data.py 실행 끝에서 자동으로 호출되므로, 평일 22:47 갱신 때마다
최신 수치로 다시 만들어진다. 실패해도 스크리너 본체는 그대로 동작한다.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
KR_JSON = DOCS / "data" / "stocks.json"
US_JSON = DOCS / "data" / "us_stocks.json"
US_META = DOCS / "data" / "us_meta.json"
KR_EXTRA = DOCS / "data" / "extras"
US_EXTRA = DOCS / "data" / "us_extras"
OUT = DOCS / "stock"
SITEMAP = DOCS / "sitemap.xml"
INDEX = DOCS / "index.html"
PAGES_JSON = DOCS / "data" / "stock_pages.json"

SITE = "https://stock.mohading.com"
SITE_NAME = "모하딩 주식 스크리너"
GUIDE_URL = "https://mohading.com/stock-guide.html"
US_TOP = 40                 # 미국은 시총 상위 N개를 대표 종목으로 더한다
IDX_S = "<!-- stock-idx:start -->"
IDX_E = "<!-- stock-idx:end -->"
MKT_LBL = {"K": "코스피", "Q": "코스닥"}
FIN_TXT = {"green": "3년 흑자", "blue": "흑자전환", "yellow": "최근 적자", "red": "계속 적자"}
FIN_ICON = {"green": "🟢", "blue": "🔵", "yellow": "🟡", "red": "🔴"}
GA_ID = "G-15WVY98YQD"
CF_BEACON = '{"token": "f2671113645d4e9d9a8e1013d1f53f99"}'
EXCL_S = "<!-- excl-banner:start -->"
EXCL_E = "<!-- excl-banner:end -->"
KR_RULE_TXT = "코스피200 · 내 기준 전체 통과 · 과매도 반등"
US_RULE_TXT = "나스닥100 · 시총 상위 40 · 내 기준 전체 통과 · 과매도 반등"


# ---------------------------------------------------------------- 숫자 포맷 (docs/app.js 와 같게)
def num(v, default=0.0) -> float:
    try:
        if v is None or isinstance(v, bool):
            return default
        f = float(v)
        return f if f == f else default          # NaN 방지
    except (TypeError, ValueError):
        return default


def isna(v) -> bool:
    return v is None or (isinstance(v, float) and v != v)


def comma(v) -> str:
    """1,234 처럼 세 자리 콤마(파이썬 기본은 로케일과 무관하게 동작)"""
    return f"{int(round(v)):,}"


def won(v) -> str:
    if isna(v):
        return "–"
    return comma(num(v)) + "원"


def eok(v) -> str:
    """억원 단위 금액을 조·억으로 (삼성전자 1,028조 3,604억)"""
    if isna(v):
        return "–"
    v = num(v)
    a = abs(v)
    if a >= 10000:
        jo = v / 10000
        return (f"{jo:,.0f}조" if abs(jo) >= 100 else f"{jo:,.1f}조")
    return comma(v) + "억"


def usd_compact(v) -> str:
    if isna(v):
        return "–"
    v = num(v)
    a = abs(v)
    s = "-" if v < 0 else ""
    if a >= 1e12:
        return s + "$" + (f"{a/1e12:,.1f}T" if a >= 1e13 else f"{a/1e12:,.2f}T")
    if a >= 1e9:
        return s + "$" + (f"{a/1e9:,.0f}B" if a >= 1e11 else f"{a/1e9:,.1f}B")
    if a >= 1e6:
        return s + "$" + (f"{a/1e6:,.0f}M" if a >= 1e7 else f"{a/1e6:,.1f}M")
    return s + f"${a:,.0f}"


def usd(v, dec=2) -> str:
    if isna(v):
        return "–"
    return f"${num(v):,.{dec}f}"


def pct1(v) -> str:
    if isna(v):
        return "–"
    return f"{num(v):+.1f}%"


def chg2(v) -> str:
    if isna(v):
        return "–"
    return f"{num(v):+.2f}%"


def price_of(s, market) -> str:
    return usd(s.get("p")) if market == "us" else won(s.get("p"))


def cap_of(s, market) -> str:
    return usd_compact(s.get("mc")) if market == "us" else eok(s.get("mc"))


def money_of(v, market) -> str:
    return usd_compact(v) if market == "us" else eok(v)


def price_short(v, market) -> str:
    """차트 라벨처럼 짧게 (국내 12.3만 / 미국 $123)"""
    if isna(v):
        return "–"
    v = num(v)
    if market == "us":
        return f"${v:,.0f}" if v >= 100 else usd(v)
    if v >= 10000:
        return f"{v/10000:,.1f}만".replace(".0만", "만")
    return comma(v)


# ---------------------------------------------------------------- 기준 계산 (docs/app.js 와 같게)
def vp5(s) -> dict:
    """5년 매물대(기본 기간) — 페이지 수치는 5년 기준으로 고정한다."""
    vp = s.get("vp") or {}
    v = vp.get("5")
    if isinstance(v, dict):
        return v
    return {k: s.get(k) for k in ("poc", "vwap", "cum", "bl", "bh", "bins") if s.get(k) is not None}


def cum_of(s):
    v = vp5(s)
    c = v.get("cum")
    return None if isna(c) else num(c)


def fin_state(s, idx: int = 1):
    vals = [r[idx] for r in (s.get("fin") or []) if len(r) > idx and not isna(r[idx])]
    if not vals:
        return None
    last = vals[-1]
    if all(v > 0 for v in vals):
        key = "green"
    elif last > 0:
        key = "blue"
    elif any(v > 0 for v in vals):
        key = "yellow"
    else:
        key = "red"
    label = (f"{len(vals)}년 흑자" if key == "green" and len(vals) < 3
             else ("적자" if key == "red" and len(vals) < 3 else FIN_TXT[key]))
    return {"key": key, "label": label, "icon": FIN_ICON[key], "years": len(vals)}


def pos_tier(cum):
    if cum is None:
        return None
    if cum <= 30:
        return {"key": "low", "dot": "🟢", "label": "바닥권"}
    if cum <= 70:
        return {"key": "mid", "dot": "🟡", "label": "중간"}
    return {"key": "high", "dot": "🔴", "label": "상단"}


def is_mine(s) -> bool:
    v = vp5(s)
    op = fin_state(s, 1)
    cum = cum_of(s)
    return (bool(op) and op["key"] == "green" and s.get("pass") == 1
            and (100 if cum is None else cum) <= 30
            and bool(v.get("vwap")) and num(s.get("p")) <= num(v.get("vwap"))
            and 0 < num(s.get("rsi")) <= 35)


def is_bounce(s) -> bool:
    return 0 < num(s.get("rsi")) <= 35 and s.get("rsiDir") == "up"


def signals(s, market) -> list[str]:
    """지금 이 종목이 스크리너에서 걸리는 조건 — 페이지의 '지금 통과한 기준'."""
    out = []
    cum = cum_of(s)
    op, ni = fin_state(s, 1), fin_state(s, 2)
    if is_mine(s):
        out.append("내 기준 전체 통과")
    if is_bounce(s):
        out.append("과매도 반등(RSI≤35·↗)")
    if cum is not None and cum <= 30:
        out.append("매물대 하단(누적 30% 이하)")
    if 0 < num(s.get("rsi")) <= 30:
        out.append("RSI 30 이하")
    cam = s.get("cameron") or {}
    if cam.get("db") == "confirmed":
        out.append("🎯 RSI 쌍바닥 확정")
    elif cam.get("db") == "setup":
        out.append("👀 RSI 쌍바닥 예비")
    if cam.get("dt"):
        out.append("⚠️ RSI 쌍봉 과열")
    if cam.get("dm"):
        out.append("📈 다이버전스+MACD")
    v = vp5(s)
    if v.get("vwap") and num(s.get("p")) <= num(v["vwap"]):
        out.append("5년 평균단가 이하")
    if s.get("pass") == 1:
        out.append("영업이익×10 > 시가총액")
    if op and op["key"] in ("green", "blue"):
        out.append(f"실적 {op['icon']} {op['label']}")
    if num(s.get("volRatio20")) >= 1.5:
        out.append(f"거래량 {num(s['volRatio20']):.1f}배")
    if num(s.get("dy")) >= 3:
        out.append("배당수익률 3% 이상")
    if market == "kr" and s.get("k200") == 1:
        out.append("코스피200")
    if market == "us":
        if s.get("p500") == 1:
            out.append("S&P 500")
        if s.get("ndx") == 1:
            out.append("나스닥 100")
    return out


# ---------------------------------------------------------------- 대상 종목 고르기
def pick_stocks(kr_all: list[dict], us_all: list[dict]) -> tuple[list[dict], list[dict]]:
    kr = [s for s in kr_all if s.get("k200") == 1 or is_mine(s) or is_bounce(s)]
    us_top = sorted(us_all, key=lambda x: -num(x.get("mc")))[:US_TOP]
    top_codes = {s.get("c") for s in us_top}
    us = [s for s in us_all
          if s.get("ndx") == 1 or s.get("c") in top_codes or is_mine(s) or is_bounce(s)]
    kr.sort(key=lambda x: -num(x.get("mc")))
    us.sort(key=lambda x: -num(x.get("mc")))
    return kr, us


# ---------------------------------------------------------------- 상세(사업 구조) 붙이기
def load_extras(folder: Path) -> dict:
    out: dict = {}
    if not folder.exists():
        return out
    for p in sorted(folder.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:                                   # noqa: BLE001 - 보조 정보라 실패해도 계속
            continue
        if isinstance(d, dict):
            out.update(d)
    return out


# ---------------------------------------------------------------- 페이지 본문
def esc(s) -> str:
    return html.escape(str(s), quote=True)


def label_of(s, market) -> str:
    name = str(s.get("n") or "").strip()
    code = str(s.get("c") or "").strip()
    if market == "us" or not name:
        return f"{name} ({code})" if name and name.upper() != code.upper() else code
    return f"{name}({code})"


def meta_line(s, market, as_of) -> str:
    bits = []
    if market == "us":
        bits.append("미국 · " + str(s.get("x") or "US"))
        if s.get("p500") == 1:
            bits.append("S&P 500")
        if s.get("ndx") == 1:
            bits.append("나스닥 100")
    else:
        bits.append(MKT_LBL.get(s.get("m"), "국내"))
        if s.get("k200") == 1:
            bits.append("코스피200")
    bits.append(f"일봉 {int(num(s.get('nd'))):,}일")
    bits.append(f"기준일 {as_of}")
    return " · ".join(bits)


def stat_cells(s, market) -> list[tuple[str, str, str]]:
    v = vp5(s)
    cum = cum_of(s)
    tier = pos_tier(cum)
    pg = (num(s.get("p")) / num(v["poc"]) - 1) * 100 if v.get("poc") else None
    vg = (num(s.get("p")) / num(v["vwap"]) - 1) * 100 if v.get("vwap") else None
    rsi = num(s.get("rsi"))
    arrow = {"up": "↗", "down": "↘", "flat": "→"}.get(str(s.get("rsiDir") or ""), "")
    dy = s.get("dy")
    return [
        ("현재가", price_of(s, market), "기준일 종가"),
        ("전일 대비", chg2(s.get("chg")), "직전 거래일 종가 대비"),
        ("시가총액", cap_of(s, market), "시장 전체 시총"),
        ("매물대 위치", f"{tier['dot']} {tier['label']} {cum:.0f}%" if tier else "–",
         "현재가 이하 누적 거래량 비중(5년)"),
        ("최대 매물대 대비", pct1(pg), "POC 대비 현재가"),
        ("POC(최대 매물대)", price_of({"p": v.get("poc")}, market), "거래량이 가장 많았던 가격대"),
        ("5년 평균단가", price_of({"p": v.get("vwap")}, market), "거래량 가중평균(VWAP)"),
        ("평균단가 대비", pct1(vg), "현재가 ÷ 5년 평균단가"),
        ("RSI(14)", f"{rsi:.1f}{arrow}" if rsi else "–", "30 이하 과매도 · 70 이상 과매수"),
        ("거래량 배수", f"{num(s.get('volRatio20')):.2f}x" if not isna(s.get("volRatio20")) else "–",
         "직전 20거래일 평균 대비"),
        ("배당수익률", f"{num(dy):.2f}%" if not isna(dy) else "–",
         f"주당배당금 {price_of({'p': s.get('dps')}, market)}" if num(s.get("dps")) > 0 else "최근 배당 없음"),
        ("영업이익 배수", f"{num(s.get('mult')):.1f}배" if not isna(s.get("mult")) else "–",
         "시가총액 ÷ 최근 영업이익"),
    ]


def faq_items(s, market, as_of) -> list[tuple[str, str]]:
    name = str(s.get("n") or s.get("c"))
    code = str(s.get("c"))
    v = vp5(s)
    cum = cum_of(s)
    tier = pos_tier(cum)
    rsi = num(s.get("rsi"))
    arrow = {"up": "올라선(↗)", "down": "내려선(↘)", "flat": "보합(→)"}.get(str(s.get("rsiDir") or ""), "")
    pg = (num(s.get("p")) / num(v["poc"]) - 1) * 100 if v.get("poc") else None
    vg = (num(s.get("p")) / num(v["vwap"]) - 1) * 100 if v.get("vwap") else None

    a1 = f"{as_of} 확정 종가 기준 {name}의 현재가는 {price_of(s, market)}이고 전일 대비 {chg2(s.get('chg'))}입니다. "
    if tier:
        a1 += (f"5년 매물대 위치는 누적 {cum:.0f}%로 {tier['dot']} {tier['label']} 구간입니다"
               f"(현재가 이하 가격대에 5년 거래량의 {cum:.0f}%가 쌓여 있음). ")
        if v.get("poc"):
            a1 += f"거래량이 가장 많았던 POC는 {price_of({'p': v['poc']}, market)}이고, "
        if v.get("vwap"):
            a1 += f"5년 평균단가(VWAP)는 {price_of({'p': v['vwap']}, market)}입니다. 현재가는 "
            bits = []
            if v.get("poc"):
                bits.append(f"POC보다 {pct1(pg)} " + ("위" if num(pg) >= 0 else "아래"))
            if v.get("vwap"):
                bits.append(f"평균단가보다 {pct1(vg)} " + ("위" if num(vg) >= 0 else "아래"))
            a1 += ", ".join(bits) + "에 있습니다. "
        a1 += "매물대 위치가 낮다는 것은 위쪽에 물린 물량이 적다는 뜻이지 바닥을 보장하지는 않습니다. "
    else:
        a1 += "상장 기간이 짧아 5년 매물대를 계산할 자료가 부족합니다. "
    a1 += f"RSI(14)는 {rsi:.1f}로 " + ("과매도(30 이하) 구간입니다. " if rsi and rsi <= 30 else
                                        ("과매도에 가까운 35 이하 구간입니다. " if rsi and rsi <= 35 else
                                         ("과매수(70 이상) 구간입니다. " if rsi >= 70 else "중립 구간입니다. ")))
    a1 += "가격은 계속 바뀌므로 스크리너에서 최신 값으로 다시 확인하세요."

    op, ni = fin_state(s, 1), fin_state(s, 2)
    a2 = ""
    if op:
        a2 += f"{name}의 최근 {op['years']}개 사업연도 영업이익은 {op['icon']} {op['label']}입니다. "
    else:
        a2 += f"{name}의 연간 영업이익 자료가 없어 실적 판정을 하지 못했습니다. "
    if ni and ni["key"] != (op or {}).get("key"):
        a2 += f"당기순이익은 {ni['icon']} {ni['label']}입니다. "
    if s.get("pass") == 1 and not isna(s.get("mult")):
        a2 += (f"최근 영업이익의 10배가 시가총액보다 커서(영업이익 배수 {num(s['mult']):.1f}배) "
               "‘영업이익 × 10 > 시가총액’ 기준을 통과합니다. ")
    elif not isna(s.get("mult")):
        a2 += (f"영업이익 배수가 {num(s['mult']):.1f}배로 10배를 넘어 ‘영업이익 × 10 > 시가총액’ 기준에는 미달합니다. ")
    else:
        a2 += "영업이익이 적자이거나 자료가 없어 영업이익 배수를 계산하지 못했습니다. "
    a2 += ("세 기준(3년 연속 흑자 · 영업이익×10 > 시가총액 · 매물대 하단 · 평균단가 이하 · RSI 35 이하)을 모두 통과해 "
           "‘내 기준 전체 통과’에 들어 있습니다. " if is_mine(s) else
           "이 중 일부만 통과해 ‘내 기준 전체 통과’에는 들지 않았습니다. ")
    if is_bounce(s):
        a2 += f"RSI가 35 이하이면서 전일보다 {arrow} ‘과매도 반등’ 조건에도 해당합니다. "
    a2 += "이 기준은 투자 권유가 아닌 개인 선정 기준이며, 판단과 책임은 본인에게 있습니다."

    return [(f"{name} 주가와 5년 매물대 위치는?", a1),
            (f"{name} 내 기준(3년 흑자·영업익×10) 통과 여부는?", a2)]


def related_picks(s, pool: list[dict], extras: dict, n: int = 6) -> list[dict]:
    """같은 업종 → 시총이 비슷한 순으로 (내부 링크·크롤 경로)."""
    me = s.get("c")
    sector = (extras.get(me) or {}).get("s") or ""
    mc = num(s.get("mc"))
    others = [x for x in pool if x.get("c") != me]
    same = [x for x in others if sector and (extras.get(x.get("c")) or {}).get("s") == sector]
    same.sort(key=lambda x: abs(num(x.get("mc")) - mc) / max(mc, 1))
    picked = same[:4]
    rest = [x for x in others if x not in picked]
    rest.sort(key=lambda x: -num(x.get("mc")))
    for x in rest:
        if len(picked) >= n:
            break
        picked.append(x)
    return picked[:n]


def excl_banner_html(as_of: str, market: str = "kr", absent: bool = False) -> str:
    """스크리너 대상에서 빠진 종목 페이지 상단의 상태 배너(배지·기준일·스크리너 링크)."""
    if absent:
        title = "⚠️ 현재 데이터 없음 · 스크리너 조건 제외"
        when = f"<b>{esc(as_of)}</b> 기준 마지막으로 만든 스냅샷" if as_of else "마지막으로 만든 스냅샷"
        body = ("이 종목은 지금 스크리너 데이터에 없습니다(종목명·티커 변경, 상장폐지, 수집 대상 제외 등). "
                f"아래 내용은 {when}이라 현재 시세와 다릅니다.")
        cls = "card excl warn"
    else:
        rule = US_RULE_TXT if market == "us" else KR_RULE_TXT
        title = "ℹ️ 현재 스크리너 조건 제외"
        body = (f"이 종목은 <b>{esc(as_of)}</b> 종가 기준 스크리너 대상({esc(rule)})에서 빠졌습니다. "
                "과거 검색 유입 기록을 위해 페이지는 그대로 두었으며, 아래 수치는 "
                f"<b>{esc(as_of)}</b> 기준입니다. 조건에 다시 걸리면 자동으로 최신 수치로 바뀝니다.")
        cls = "card excl"
    return (f'{EXCL_S}\n  <section class="{cls}" role="note">\n'
            f'    <b>{title}</b>\n'
            f'    <p>{body}</p>\n'
            f'    <a class="btn primary" href="/">현재 스크리너 보기 →</a>\n'
            f'  </section>\n  {EXCL_E}')


def ensure_excl_banner(txt: str, absent: bool = True) -> str:
    """데이터에서 사라진 종목의 기존 HTML은 그대로 두고 상단 상태 배너만 끼워 넣거나 바꾼다."""
    m = re.search(r"기준일\s+(\d{4}-\d{2}-\d{2})", txt)
    banner = excl_banner_html(m.group(1) if m else "", market="us", absent=absent)
    if EXCL_S in txt and EXCL_E in txt:
        return re.sub(re.escape(EXCL_S) + r".*?" + re.escape(EXCL_E),
                      lambda _: banner, txt, count=1, flags=re.S)
    m2 = re.search(r'(<main>\s*<nav class="crumb">.*?</nav>)', txt, flags=re.S)
    if m2:
        return txt[:m2.end()] + "\n  " + banner + txt[m2.end():]
    if "<main>" in txt:
        return txt.replace("<main>", "<main>\n  " + banner, 1)
    return banner + "\n" + txt


def page_html(s, market, pool, extras, as_of, as_of_kst, excluded: bool = False) -> str:
    code = str(s.get("c"))
    name = str(s.get("n") or code)
    canonical = f"{SITE}/stock/{code}/"
    tier = pos_tier(cum_of(s))
    op, ni = fin_state(s, 1), fin_state(s, 2)
    rsi = num(s.get("rsi"))
    arrow = {"up": "↗", "down": "↘", "flat": "→"}.get(str(s.get("rsiDir") or ""), "")
    v = vp5(s)
    chg = num(s.get("chg"))
    updown = "up" if chg > 0 else ("down" if chg < 0 else "flat")
    x = extras.get(code) or {}
    rev_detail = x.get("revDetail") or ""
    site = x.get("w") or ""
    sector = x.get("s") or ""
    industry = x.get("i") or ""
    rev_chips = [t.strip() for t in str(s.get("revShort") or "").split("·") if t.strip()]

    sig = signals(s, market)
    sig_html = "".join(f'<span class="sig">{esc(t)}</span>' for t in sig) or "<span class=\"dim\">지금은 어떤 조건에도 걸리지 않았습니다.</span>"
    banner_html = ("\n  " + excl_banner_html(as_of, market=market, absent=False)) if excluded else ""
    excl_pill = ('\n      <span class="pill excl-pill">ℹ️ 현재 스크리너 조건 제외</span>'
                 if excluded else "")

    title = f"{name}({code}) 주가·매물대·RSI·3년 실적 | {SITE_NAME}"
    desc = (f"{name}({code}) {price_of(s, market)}, 전일 대비 {chg2(s.get('chg'))}. "
            + (f"5년 매물대 {tier['dot']} {tier['label']}(누적 {cum_of(s):.0f}%) · " if tier else "")
            + f"RSI(14) {rsi:.1f} · " + (f"영업이익 {op['icon']} {op['label']} · " if op else "")
            + "시가총액·배당·주요 수익원과 개인 기준 통과 여부를 정리했습니다. 투자 권유가 아닙니다.")
    desc = re.sub(r"\s+", " ", desc)[:200]

    cells = ""
    for key, val, sub in stat_cells(s, market):
        cls = updown if key == "전일 대비" else ""
        cells += (f'<div class="cell"><span class="k">{esc(key)}</span>'
                  f'<b class="v {cls}">{esc(val)}</b><span class="s">{esc(sub)}</span></div>')

    fin_rows = ""
    fin = s.get("fin") or []
    if fin:
        years = [str(r[0]) + (f".{int(num(s.get('fm'), 12)):02d}" if market == "us" and num(s.get("fm"), 12) != 12 else "") for r in fin]
        head = "".join(f"<th>{esc(y)}</th>" for y in years)
        ops = "".join(
            f'<td class="{"neg" if num(r[1]) < 0 else ""}">{esc(money_of(r[1], market))}</td>' for r in fin)
        nis = "".join(
            f'<td class="{"neg" if num(r[2]) < 0 else ""}">{esc(money_of(r[2], market))}</td>' for r in fin)
        unit = "USD" if market == "us" else "억원"
        fin_rows = (f'<div class="tw"><table class="fin"><thead><tr><th>구분 ({esc(unit)})</th>{head}</tr></thead>'
                    f"<tbody><tr><td>영업이익</td>{ops}</tr><tr><td>당기순이익</td>{nis}</tr></tbody></table></div>")
    else:
        fin_rows = '<p class="dim">연간 실적 자료가 없습니다(신규 상장·자료 미제공 등).</p>'

    last_op = num(fin[-1][1]) if fin else 0
    cmp_html = '<p class="dim">최근 사업연도 영업이익이 없어 비교할 수 없습니다.</p>'
    if last_op > 0:
        ten = last_op * 10
        mx = max(num(s.get("mc")), ten) or 1
        cmp_html = (
            '<div class="cmp">'
            f'<div class="cmp-row"><span>시가총액</span><div class="track"><i class="mc" style="width:{num(s.get("mc"))/mx*100:.1f}%"></i></div>'
            f'<b>{esc(cap_of(s, market))}</b></div>'
            f'<div class="cmp-row"><span>영업이익×10</span><div class="track"><i class="ten" style="width:{ten/mx*100:.1f}%"></i></div>'
            f'<b>{esc(money_of(ten, market))}</b></div>'
            f'<p class="dim">영업이익 배수 {num(s.get("mult")):.2f}배 · '
            + ("<b>기준 통과</b>(10배 미만)" if s.get("pass") == 1 else "<b>기준 미달</b>(10배 이상)")
            + "</p></div>"
        )

    faqs = faq_items(s, market, as_of)
    faq_html = "".join(f'<div class="faq"><h3>Q. {esc(q)}</h3><p>A. {esc(a)}</p></div>' for q, a in faqs)
    faq_ld = {"@context": "https://schema.org", "@type": "FAQPage",
              "mainEntity": [{"@type": "Question", "name": q,
                              "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs]}
    crumb_ld = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "주식 스크리너", "item": SITE + "/"},
        {"@type": "ListItem", "position": 2, "name": "종목 전체 색인", "item": SITE + "/stock/"},
        {"@type": "ListItem", "position": 3, "name": f"{name}({code})", "item": canonical},
    ]}

    rel = related_picks(s, pool, extras)
    rel_html = "".join(
        f'<li><a href="/stock/{esc(x2.get("c"))}/"><b>{esc(x2.get("n") or x2.get("c"))}</b> '
        f'<span class="dim">{esc(x2.get("c"))}</span> <span class="dim">{esc(price_short(x2.get("p"), market))}</span></a></li>'
        for x2 in rel
    )

    rev_block = ""
    if rev_chips or rev_detail:
        rev_block = '<section class="card"><h2>주요 수익원 · 사업 구조</h2>'
        if rev_chips:
            rev_block += '<div class="chips">' + "".join(f'<span class="chip">{esc(t)}</span>' for t in rev_chips) + "</div>"
        if rev_detail:
            rev_block += f'<p class="lead">{esc(rev_detail)}</p>'
        spec = []
        if sector:
            spec.append(f'<li><span class="k">업종</span><b>{esc(sector)}</b></li>')
        if industry:
            spec.append(f'<li><span class="k">세부 업종</span><b>{esc(industry)}</b></li>')
        if site:
            spec.append(f'<li><span class="k">공식 홈페이지</span><b><a href="{esc(site)}" target="_blank" rel="noopener nofollow">바로 가기 ↗</a></b></li>')
        if spec:
            rev_block += '<ul class="spec">' + "".join(spec) + "</ul>"
        rev_block += "</section>"

    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="robots" content="index,follow,max-image-preview:large">
<link rel="canonical" href="{esc(canonical)}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="{esc(SITE_NAME)}">
<meta property="og:title" content="{esc(name)}({esc(code)}) 주가·매물대·RSI·3년 실적">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:url" content="{esc(canonical)}">
<meta name="twitter:card" content="summary">
<meta name="theme-color" content="#2f45d0">
<link rel="stylesheet" href="../page.css">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%232f45d0'/%3E%3Cpath d='M7 21l5-7 4 4 4-6 5 5' stroke='%23fff' stroke-width='2.4' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{GA_ID}');
</script>
<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{CF_BEACON}'></script>
<script type="application/ld+json">{json.dumps(faq_ld, ensure_ascii=False)}</script>
<script type="application/ld+json">{json.dumps(crumb_ld, ensure_ascii=False)}</script>
</head>
<body>
<header class="topbar">
  <div class="inner">
    <a class="brand" href="/"><span class="logo">📈</span><span><b>{esc(SITE_NAME)}</b><i>1~5년 매물대 · 재무 · 배당 · RSI</i></span></a>
    <nav class="navs"><a class="nav-btn" href="/stock/">종목 전체 색인</a></nav>
  </div>
</header>
<main>
  <nav class="crumb"><a href="/">스크리너</a><span>›</span><a href="/stock/">종목 전체 색인</a><span>›</span><b>{esc(code)}</b></nav>{banner_html}

  <section class="card hero">
    <div class="hero-top">
      <div class="hero-txt">
        <h1>{esc(name)} <span class="code">{esc(code)}</span></h1>
        <p class="meta">{esc(meta_line(s, market, as_of))}</p>
      </div>
      <div class="price-box">
        <strong class="price">{esc(price_of(s, market))}</strong>
        <span class="chg {updown}">{esc(chg2(s.get("chg")))} <i>전일 대비</i></span>
      </div>
    </div>
    <div class="badges">{excl_pill}
      {f'<span class="pos {tier["key"]}">{tier["dot"]} 매물대 {tier["label"]} {cum_of(s):.0f}%</span>' if tier else ''}
      <span class="pill">RSI(14) <b>{rsi:.1f}</b>{arrow}</span>
      {f'<span class="fin {op["key"]}">{op["icon"]} {op["label"]}</span>' if op else ''}
      <span class="pill {'ok' if s.get("pass") == 1 else 'no'}">영업익×10 {('통과' if s.get("pass") == 1 else '미달')}</span>
      <span class="pill">배당 {f"{num(s.get('dy')):.2f}%" if num(s.get("dy")) > 0 else "–"}</span>
    </div>
    <div class="cta-row">
      <a class="btn primary" href="/?code={esc(code)}&amp;market={esc(market)}">스크리너에서 열기 →</a>
      <a class="btn ghost" href="{esc(GUIDE_URL)}">이용 가이드</a>
    </div>
    <p class="asof">{esc(as_of_kst)} 기준 스냅샷 · 점수·신호는 개인 기준 계산이며 투자 권유가 아닙니다.</p>
  </section>

  <section class="card">
    <h2>핵심 수치</h2>
    <div class="grid">{cells}</div>
    <p class="dim">시가총액·실적 단위: {'달러(USD)' if market == 'us' else '억원'} · 매물대는 5년 일별 종가·거래량을 20개 가격대로 나눈 분포입니다.</p>
  </section>

  <section class="card">
    <h2>{esc(name)} 5년 매물대와 평균단가</h2>
    <p class="lead">{esc(name)}의 5년 매물대 위치는 {'누적 ' + f'{cum_of(s):.0f}%로 ' + tier['dot'] + ' ' + tier['label'] + ' 구간입니다.' if tier else '계산할 자료가 부족합니다.'}
      현재가({esc(price_of(s, market))}) 이하 가격대에 5년 거래량의 {f'{cum_of(s):.0f}%' if tier else '–'}가 쌓여 있고,
      거래량이 가장 많았던 POC는 {esc(price_of({'p': v.get('poc')}, market))}, 5년 평균단가는 {esc(price_of({'p': v.get('vwap')}, market))}입니다.</p>
    <p class="dim">매물대 위치가 낮다는 것은 지금 가격 위에 물린 물량이 적다는 뜻이지 바닥이라는 뜻은 아닙니다. RSI·3년 실적·공시를 함께 보세요.</p>
  </section>

  <section class="card">
    <h2>3년 실적</h2>
    <div class="fin-line">
      <span>영업이익</span>{f'<span class="fin {op["key"]}">{op["icon"]} {op["label"]}</span>' if op else '<span class="fin na">–</span>'}
      <span>순이익</span>{f'<span class="fin {ni["key"]}">{ni["icon"]} {ni["label"]}</span>' if ni else '<span class="fin na">–</span>'}
    </div>
    {fin_rows}
    <h3 class="sub">시가총액 vs 영업이익×10</h3>
    {cmp_html}
  </section>

  {rev_block}

  <section class="card">
    <h2>{'지금 걸리는 신호 (참고)' if excluded else '지금 통과한 기준'}</h2>
    <div class="sigs">{sig_html}</div>
    <details class="rules">
      <summary>기준 자세히 보기</summary>
      <ul>
        <li><b>내 기준 전체 통과</b> — 3년 연속 흑자 + 영업이익×10 &gt; 시가총액 + 매물대 누적 30% 이하 + 현재가 ≤ 5년 평균단가 + RSI(14) 35 이하</li>
        <li><b>과매도 반등</b> — RSI(14) 35 이하이면서 전일 대비 RSI가 올라선 종목</li>
        <li><b>매물대 위치</b> — 현재가 이하 가격대에 쌓인 거래량 비율. 30% 이하 🟢 바닥권 · 70% 초과 🔴 상단</li>
        <li><b>영업이익×10 &gt; 시가총액</b> — 최근 사업연도 영업이익의 10배가 시총보다 크면 통과(배수 10배 미만)</li>
        <li><b>실적 4색</b> — 🟢 3년 흑자 · 🔵 흑자전환 · 🟡 최근 적자 · 🔴 계속 적자</li>
      </ul>
    </details>
  </section>

  <section class="card">
    <h2>자주 묻는 질문</h2>
    {faq_html}
  </section>

  <section class="card">
    <h2>함께 본 종목</h2>
    <ul class="rel">{rel_html or '<li class="dim">관련 종목이 없습니다.</li>'}</ul>
  </section>

  <footer class="foot">
    <p>{esc(name)}({esc(code)}) 페이지는 {esc(as_of_kst)} 스냅샷으로 만들었습니다. 가격은 계속 바뀌므로
      <a href="/?code={esc(code)}&amp;market={esc(market)}">스크리너에서 최신 값</a>을 확인하세요.
      이 화면은 공개 데이터를 정리한 참고 자료이고 <b>투자 판단과 책임은 본인에게 있습니다.</b></p>
    <nav class="foot-nav">
      <a href="/">주식 스크리너</a>
      <a href="/stock/">종목 전체 색인</a>
      <a href="{esc(GUIDE_URL)}">주식 가이드</a>
      <a href="https://alpha.mohading.com/">알파코인 스크리너</a>
      <a href="https://mohading.com/">모하딩 홈</a>
      <a href="https://mohading.com/disclaimer.html">투자 유의사항</a>
    </nav>
  </footer>
</main>
</body>
</html>
"""


INDEX_HEAD = """<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{desc}">
<meta name="robots" content="index,follow">
<link rel="canonical" href="{site}/stock/">
<meta property="og:type" content="website">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{desc}">
<meta property="og:url" content="{site}/stock/">
<meta name="theme-color" content="#2f45d0">
<link rel="stylesheet" href="/stock/page.css">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%232f45d0'/%3E%3Cpath d='M7 21l5-7 4 4 4-6 5 5' stroke='%23fff' stroke-width='2.4' fill='none' stroke-linecap='round' stroke-linejoin='round'/%3E%3C/svg%3E">
<script async src="https://www.googletagmanager.com/gtag/js?id={ga}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{ga}');
</script>
<script defer src="https://static.cloudflareinsights.com/beacon.min.js" data-cf-beacon='{cf}'></script>
</head>
<body>
<header class="topbar">
  <div class="inner">
    <a class="brand" href="/"><span class="logo">📈</span><span><b>{site_name}</b><i>1~5년 매물대 · 재무 · 배당 · RSI</i></span></a>
    <nav class="navs"><a class="nav-btn" href="/">스크리너로</a></nav>
  </div>
</header>
<main>
  <nav class="crumb"><a href="/">스크리너</a><span>›</span><b>종목 전체 색인</b></nav>
  <section class="card">
    <h1>종목 전체 색인 <span class="code">{total}종목</span></h1>
    <p class="lead">종목을 누르면 그 종목의 현재가·5년 매물대·RSI·3년 실적·주요 수익원을 한 페이지로 볼 수 있습니다.
      국내는 코스피200과 내 기준 통과·과매도 반등 종목, 미국은 나스닥100과 시총 상위·내 기준 통과 종목을 담았습니다.</p>
    <p class="asof">{as_of} 스냅샷 기준 · 투자 권유가 아닌 개인 기준 기록입니다.</p>
    <div class="jump"><a href="#kr">🇰🇷 국내 {kr_n}</a><a href="#us">🇺🇸 미국 {us_n}</a></div>
  </section>
"""


def index_html(kr: list[dict], us: list[dict], extras: dict, as_of: str, as_of_kst: str) -> str:
    total = len(kr) + len(us)
    head = INDEX_HEAD.format(
        title=f"종목 전체 색인 {total}종목 — 주가·매물대·RSI·3년 실적 | {SITE_NAME}",
        desc=(f"국내 {len(kr)}종목·미국 {len(us)}종목의 주가, 5년 매물대 위치, RSI(14), 3년 영업이익·순이익, "
              f"주요 수익원을 종목별 페이지로 정리했습니다. {as_of} 스냅샷 기준."),
        site=SITE, ga=GA_ID, cf=CF_BEACON, site_name=SITE_NAME, total=comma(total),
        as_of=esc(as_of_kst), kr_n=comma(len(kr)), us_n=comma(len(us)),
    )

    def rows(items, market):
        out = []
        for s in items:
            code = str(s.get("c"))
            tier = pos_tier(cum_of(s))
            op = fin_state(s, 1)
            chg = num(s.get("chg"))
            cls = "up" if chg > 0 else ("down" if chg < 0 else "flat")
            sector = (extras.get(code) or {}).get("s") or ""
            sub = code if market == "us" else code + " · " + MKT_LBL.get(s.get("m"), "")
            if market == "us":
                sub = code + " · " + str(s.get("x") or "US")
            if sector:
                sub += " · " + sector
            pos_txt = f"{tier['dot']} {tier['label']} {cum_of(s):.0f}%" if tier else "–"
            fin_txt = f"{op['icon']} {op['label']}" if op else "–"
            out.append(
                f'<a class="crow" href="/stock/{esc(code)}/">'
                f'<span class="csym"><b>{esc(s.get("n") or code)}</b><i>{esc(sub)}</i></span>'
                f'<span class="cpx num">{esc(price_of(s, market))}</span>'
                f'<span class="cch num {cls}">{esc(chg2(s.get("chg")))}</span>'
                f'<span class="cpos">{esc(pos_txt)}</span>'
                f'<span class="cfin">{esc(fin_txt)}</span>'
                f'</a>'
            )
        return "".join(out)

    body = (
        '<section class="card" id="kr"><h2>🇰🇷 국내 <span class="code">'
        + comma(len(kr)) + "종목</span></h2>"
        + '<div class="clist-head"><span>종목</span><span class="num">현재가</span><span class="num">전일</span>'
          '<span>매물대(5년)</span><span>실적</span></div>'
        + '<div class="clist">' + rows(kr, "kr") + "</div></section>"
        + '<section class="card" id="us"><h2>🇺🇸 미국 <span class="code">'
        + comma(len(us)) + "종목</span></h2>"
        + '<div class="clist-head"><span>종목</span><span class="num">현재가</span><span class="num">전일</span>'
          '<span>매물대(5년)</span><span>실적</span></div>'
        + '<div class="clist">' + rows(us, "us") + "</div></section>"
        + f"""
  <footer class="foot">
    <p>{esc(as_of_kst)} 스냅샷 기준입니다. 가격은 계속 바뀌므로 <a href="/">스크리너</a>에서 최신 값을 확인하세요.
      점수·신호는 개인 기준 계산이며 투자 권유가 아닙니다. <b>투자 판단과 책임은 본인에게 있습니다.</b></p>
    <nav class="foot-nav">
      <a href="/">주식 스크리너</a>
      <a href="{esc(GUIDE_URL)}">주식 가이드</a>
      <a href="https://alpha.mohading.com/">알파코인 스크리너</a>
      <a href="https://mohading.com/">모하딩 홈</a>
      <a href="https://mohading.com/disclaimer.html">투자 유의사항</a>
    </nav>
  </footer>
</main>
</body>
</html>
"""
    )
    return head + body


PAGE_CSS = """/* 종목별 페이지(/stock/{CODE}/) — 스크리너와 같은 라이트·다크 테마 */
:root{
  color-scheme:light dark;
  --bg:#f3f5fa; --card:#fff; --chip:#f2f4f7; --line:#e4e8f0;
  --ink:#101828; --ink2:#344054; --muted:#667085;
  --accent:#2f45d0; --accent-soft:#eef1ff; --accent-line:#dfe4ff;
  --up:#d92b2b; --down:#2563eb; --ok:#077a5b; --ok-soft:#e6f7f0;
  --low:#067647; --low-soft:#e7f6ec; --mid:#a15c07; --mid-soft:#fff5e6; --high:#b42318; --high-soft:#fdeceb;
}
@media (prefers-color-scheme:dark){
  :root{ --bg:#0b1220; --card:#131d2e; --chip:#1b2739; --line:#25334a;
    --ink:#e6ecf7; --ink2:#c3cee0; --muted:#8ea0bb; --accent:#8298ff; --accent-soft:#1b2440; --accent-line:#2a3a66;
    --up:#ff6b6b; --down:#7aa2ff; --ok:#5ad1a5; --ok-soft:#12302a;
    --low-soft:#12302a; --mid-soft:#33280f; --high-soft:#3a1a1a; }
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font-family:-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif;line-height:1.55;font-size:15px}
a{color:var(--accent);text-decoration:none}
h1,h2,h3{margin:0;letter-spacing:-.02em}
.topbar{position:sticky;top:0;z-index:10;background:var(--card);border-bottom:1px solid var(--line)}
.topbar .inner{max-width:900px;margin:0 auto;padding:10px 16px;display:flex;align-items:center;gap:10px}
.brand{display:flex;align-items:center;gap:8px;color:var(--ink)}
.brand .logo{font-size:19px}
.brand span{display:flex;flex-direction:column;line-height:1.25}
.brand b{font-size:14.5px}
.brand i{font-style:normal;font-size:11px;color:var(--muted)}
.navs{margin-left:auto;display:flex;gap:8px}
.nav-btn{font-size:12.5px;font-weight:700;padding:7px 11px;border:1px solid var(--line);border-radius:9px;background:var(--card);color:var(--ink2)}
main{max-width:900px;margin:0 auto;padding:14px 16px 40px}
.crumb{font-size:12px;color:var(--muted);margin:4px 0 10px;display:flex;gap:6px;flex-wrap:wrap}
.crumb b{color:var(--ink2)}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:14px;box-shadow:0 1px 2px rgba(16,24,40,.04)}
.card h2{font-size:16.5px;margin-bottom:10px}
.card h2 .code,.hero h1 .code{font-size:12px;font-weight:600;color:var(--muted);vertical-align:middle}
.sub{font-size:13.5px;margin:16px 0 8px;color:var(--ink2)}
.hero-top{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:flex-end;justify-content:space-between}
.hero h1{font-size:22px}
.meta{font-size:12.5px;color:var(--muted);margin:4px 0 0}
.price-box{display:flex;flex-direction:column;align-items:flex-end;gap:2px}
.price{font-size:27px;font-weight:800;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.chg{font-size:13px;font-weight:750;font-variant-numeric:tabular-nums}
.chg i{font-style:normal;font-size:11px;color:var(--muted);font-weight:600}
.up{color:var(--up)} .down{color:var(--down)} .flat{color:var(--muted)}
.badges{display:flex;flex-wrap:wrap;gap:6px;margin-top:12px}
.pos,.pill,.fin,.sig{font-size:12px;font-weight:700;padding:3px 9px;border-radius:999px;border:1px solid var(--line);background:var(--chip);color:var(--ink2);white-space:nowrap}
.pos.low,.fin.green{color:var(--low);background:var(--low-soft);border-color:transparent}
.pos.mid,.fin.yellow{color:var(--mid);background:var(--mid-soft);border-color:transparent}
.pos.high,.fin.red{color:var(--high);background:var(--high-soft);border-color:transparent}
.fin.blue{color:var(--accent);background:var(--accent-soft);border-color:transparent}
.pill.ok{color:var(--ok);background:var(--ok-soft);border-color:transparent}
.pill b{font-variant-numeric:tabular-nums}
.pill.excl-pill{color:var(--accent);background:var(--accent-soft);border-color:var(--accent-line);white-space:normal}
.excl{border-color:var(--accent-line);background:var(--accent-soft)}
.excl.warn{border-color:transparent;background:var(--mid-soft)}
.excl>b{display:block;font-size:14.5px;color:var(--ink);margin-bottom:4px}
.excl p b{color:var(--ink);font-weight:750}
.excl p{font-size:12.5px;color:var(--ink2);margin:0 0 9px;line-height:1.55;word-break:keep-all}
.excl .btn{padding:7px 12px;font-size:12.5px}
.cta-row{display:flex;gap:8px;margin-top:14px;flex-wrap:wrap}
.btn{display:inline-block;padding:10px 16px;border-radius:10px;font-weight:750;font-size:14px;text-align:center}
.btn.primary{background:var(--accent);color:#fff}
.btn.ghost{border:1px solid var(--line);background:var(--card);color:var(--ink2)}
.asof{font-size:11.5px;color:var(--muted);margin:10px 0 0}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.cell{background:var(--chip);border-radius:10px;padding:9px 11px;display:flex;flex-direction:column;gap:1px}
.cell .k{font-size:11px;color:var(--muted)}
.cell .v{font-size:15px;font-weight:750;font-variant-numeric:tabular-nums}
.cell .s{font-size:10.5px;color:var(--muted);line-height:1.3}
.dim{font-size:12.5px;color:var(--muted);line-height:1.55}
.lead{font-size:14px;color:var(--ink2);margin:0 0 8px}
.fin-line{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px;font-size:12.5px;color:var(--muted)}
.tw{overflow-x:auto}
table.fin{width:100%;border-collapse:collapse;font-size:13px;min-width:320px}
table.fin th,table.fin td{padding:7px 6px;border-bottom:1px solid var(--line);text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
table.fin th:first-child,table.fin td:first-child{text-align:left;color:var(--muted);font-weight:600}
table.fin td.neg{color:var(--down)}
.cmp{display:flex;flex-direction:column;gap:7px;margin-top:4px}
.cmp-row{display:grid;grid-template-columns:96px 1fr auto;align-items:center;gap:8px;font-size:12.5px;color:var(--ink2)}
.cmp-row b{font-variant-numeric:tabular-nums}
.track{height:9px;background:var(--chip);border-radius:999px;overflow:hidden}
.track i{display:block;height:100%;border-radius:999px}
.track i.mc{background:var(--accent)}
.track i.ten{background:#f59e0b}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
.chip{font-size:12px;font-weight:700;padding:4px 10px;border-radius:999px;background:var(--accent-soft);border:1px solid var(--accent-line);color:var(--accent)}
.spec{list-style:none;padding:0;margin:0;display:grid;gap:4px;font-size:13px}
.spec li{display:flex;gap:8px;flex-wrap:wrap}
.spec .k{color:var(--muted);min-width:78px}
.sigs{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
.sig{color:var(--low);background:var(--low-soft);border-color:transparent}
.rules{font-size:13px;color:var(--ink2);margin-top:4px}
.rules summary{cursor:pointer;color:var(--accent);font-weight:700}
.rules ul{margin:8px 0 0;padding-left:18px;display:grid;gap:4px}
.faq{padding:11px 0;border-top:1px solid var(--line)}
.faq:first-of-type{border-top:0;padding-top:0}
.faq h3{font-size:14px;margin-bottom:4px}
.faq p{font-size:13.5px;color:var(--ink2);margin:0}
.rel{list-style:none;padding:0;margin:0;display:flex;flex-wrap:wrap;gap:8px}
.rel a{display:inline-flex;gap:6px;align-items:baseline;padding:6px 11px;border:1px solid var(--line);border-radius:999px;font-size:13px;background:var(--chip);color:var(--ink)}
.rel .dim{font-size:11px}
.foot{font-size:12px;color:var(--muted);padding:6px 4px 20px;line-height:1.6}
.foot p{margin:0 0 10px}
.foot-nav{display:flex;flex-wrap:wrap;gap:8px 14px}
.foot-nav a{color:var(--ink2);font-weight:600}
.jump{display:flex;gap:8px;margin-top:12px}
.jump a{font-size:12.5px;font-weight:700;padding:6px 11px;border:1px solid var(--line);border-radius:999px;background:var(--chip);color:var(--ink2)}
/* 색인 — PC 한 줄, 모바일 두 줄 */
.clist-head{display:none}
.clist{display:flex;flex-direction:column}
.crow{display:grid;grid-template-columns:1fr auto auto;align-items:center;gap:2px 10px;padding:9px 2px;border-bottom:1px solid var(--line);color:var(--ink)}
.crow:hover{background:var(--chip)}
.crow:last-child{border-bottom:0}
.csym{display:flex;flex-direction:column;min-width:0}
.csym b{font-size:13.5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.csym i{font-style:normal;font-size:11px;color:var(--muted)}
.cpx{font-size:13px;font-variant-numeric:tabular-nums;text-align:right}
.cch{font-size:12.5px;font-weight:700;font-variant-numeric:tabular-nums;text-align:right;min-width:60px}
.cpos{grid-column:1;grid-row:2;font-size:11px;color:var(--ink2);font-weight:600}
.cfin{grid-column:2/-1;grid-row:2;font-size:11px;color:var(--muted);text-align:right}
@media (min-width:721px){
  .clist-head{display:grid;grid-template-columns:1fr 92px 76px 132px 108px;gap:10px;padding:2px 2px 7px;border-bottom:1px solid var(--line);font-size:11px;color:var(--muted)}
  .clist-head .num{text-align:right}
  .crow{grid-template-columns:1fr 92px 76px 132px 108px;grid-template-rows:auto}
  .csym{flex-direction:row;align-items:baseline;gap:6px}
  .csym b{font-size:13px}
  .cpos{grid-column:4;grid-row:1;font-size:12px}
  .cfin{grid-column:5;grid-row:1;text-align:left;font-size:12px}
}
@media (max-width:720px){
  main{padding:10px 12px 32px}
  .card{padding:15px;border-radius:12px}
  .grid{grid-template-columns:repeat(2,minmax(0,1fr))}
  .hero h1{font-size:19px;line-height:1.35}
  .price{font-size:24px}
  .price-box{align-items:flex-start}
  .cell .v{font-size:14px}
  .brand i{display:none}
}
"""


# ---------------------------------------------------------------- 사이트맵 병합
LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")


def build_sitemap(stock_urls: list[tuple[str, str]], day: str) -> str:
    """기존 sitemap.xml 을 살리고(/stock/ 이외 항목은 그대로) 종목 URL 을 다시 채운다."""
    keep: list[str] = []
    seen: set[str] = set()
    if SITEMAP.exists():
        txt = SITEMAP.read_text(encoding="utf-8")
        for block in re.findall(r"<url>.*?</url>", txt, re.S):
            m = LOC_RE.search(block)
            if not m:
                continue
            loc = m.group(1)
            if "/stock/" in loc:
                continue                      # 종목 URL 은 이번 생성 결과로 새로 채운다
            if loc in seen:
                continue
            seen.add(loc)
            keep.append(block.strip())
    if SITE + "/" not in seen:
        keep.insert(0, f"<url><loc>{SITE}/</loc><lastmod>{day}</lastmod>"
                       "<changefreq>daily</changefreq><priority>1.0</priority></url>")
    blocks = keep + [
        f"<url><loc>{loc}</loc><lastmod>{lm}</lastmod><changefreq>daily</changefreq></url>"
        for loc, lm in stock_urls
    ]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n  '
            + "\n  ".join(blocks) + "\n</urlset>\n")


def update_footer_link(total: int) -> bool:
    """docs/index.html 푸터의 '종목 전체 색인' 링크 개수를 맞춘다(링크 1개 유지)."""
    if not INDEX.exists():
        return False
    txt = INDEX.read_text(encoding="utf-8")
    if IDX_S not in txt or IDX_E not in txt:
        return False
    new = re.sub(IDX_S + r".*?" + IDX_E, IDX_S + f" <b>{comma(total)}</b>종목" + IDX_E, txt, flags=re.S)
    if new != txt:
        INDEX.write_text(new, encoding="utf-8")
        return True
    return False


# ---------------------------------------------------------------- 실행
def build(kr_json: Path = KR_JSON, us_json: Path = US_JSON, docs: Path = DOCS,
          check: bool = False) -> dict:
    t0 = time.time()
    out_dir = Path(docs) / "stock"
    kr_data = json.loads(Path(kr_json).read_text(encoding="utf-8"))
    kr_all = kr_data.get("stocks") or []
    kr_meta = kr_data.get("meta") or {}
    us_all: list[dict] = []
    us_meta: dict = {}
    if Path(us_json).exists():
        us_data = json.loads(Path(us_json).read_text(encoding="utf-8"))
        us_all = us_data.get("stocks") or []
        us_meta = us_data.get("meta") or {}
    if US_META.exists():
        try:
            us_meta = json.loads(US_META.read_text(encoding="utf-8")) or us_meta
        except Exception:                                     # noqa: BLE001
            pass

    as_of = str(kr_meta.get("as_of") or "")
    gen = str(kr_meta.get("generated_at") or "")
    as_of_kst = (gen[:16].replace("T", " ") + " KST") if gen else as_of
    day = as_of[:10] or time.strftime("%Y-%m-%d")

    kr, us = pick_stocks(kr_all, us_all)
    kr_extras = load_extras(KR_EXTRA)
    us_extras = load_extras(US_EXTRA)

    if not check:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "page.css").write_text(PAGE_CSS, encoding="utf-8")

    keep: set[str] = set()
    wrote = 0
    excl_data = 0
    excl_kept = 0
    for market, items, extras in (("kr", kr, kr_extras), ("us", us, us_extras)):
        for s in items:
            code = str(s.get("c") or "").strip()
            if not code or "/" in code:
                continue
            keep.add(code)
            wrote += 1
            if check:
                continue
            target = out_dir / code
            target.mkdir(parents=True, exist_ok=True)
            (target / "index.html").write_text(
                page_html(s, market, items, extras, as_of, as_of_kst), encoding="utf-8")

    total = len([1 for s in kr if str(s.get("c") or "").strip()]) + \
        len([1 for s in us if str(s.get("c") or "").strip()])

    if not check:
        (out_dir / "index.html").write_text(
            index_html(kr, us, kr_extras, as_of, as_of_kst), encoding="utf-8")

        # 화면(app.js)이 '이 종목은 개별 페이지가 있다'를 아는 유일한 근거
        PAGES_JSON.write_text(json.dumps({
            "as_of": as_of,
            "generated_at": gen,
            "kr": [str(s.get("c")) for s in kr],
            "us": [str(s.get("c")) for s in us],
        }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

        update_footer_link(total)

        # 대상에서 빠진 종목 페이지는 삭제하지 않고 상태 배너를 달아 유지한다.
        #  - 데이터에 남아 있으면 최신 수치 + '현재 스크리너 조건 제외' 배지로 다시 만든다.
        #  - 데이터에서 사라졌으면 기존 HTML을 그대로 두고 '현재 데이터 없음' 배너만 넣는다.
        data_by_code: dict[str, tuple[str, dict]] = {}
        for s in kr_all:
            c = str(s.get("c") or "").strip()
            if c:
                data_by_code.setdefault(c, ("kr", s))
        for s in us_all:
            c = str(s.get("c") or "").strip()
            if c:
                data_by_code.setdefault(c, ("us", s))
        for d in sorted(out_dir.iterdir(), key=lambda p: p.name):
            if not d.is_dir() or d.name in keep:
                continue
            code = d.name
            target = d / "index.html"
            hit = data_by_code.get(code)
            if hit:
                market, s = hit
                pool = kr if market == "kr" else us
                extras = kr_extras if market == "kr" else us_extras
                target.write_text(
                    page_html(s, market, pool, extras, as_of, as_of_kst, excluded=True), encoding="utf-8")
                excl_data += 1
            elif target.exists():
                txt = target.read_text(encoding="utf-8")
                new = ensure_excl_banner(txt, absent=True)
                if new != txt:
                    target.write_text(new, encoding="utf-8")
                excl_kept += 1

        urls = [(f"{SITE}/stock/", day)] + [
            (f"{SITE}/stock/{s.get('c')}/", day) for s in (kr + us) if str(s.get("c") or "").strip()
        ]
        SITEMAP.write_text(build_sitemap(urls, day), encoding="utf-8")

    return {"pages": total, "kr": len(kr), "us": len(us), "urls": total + 2,
            "sec": time.time() - t0, "as_of": as_of_kst, "wrote": wrote,
            "excl": excl_data, "excl_kept": excl_kept}


def stage_in_ci(log=print) -> None:
    """GitHub Actions 는 '데이터 커밋' 단계에서 인덱스에 있는 것을 그대로 커밋하므로 미리 스테이징한다.

    워크플로 파일은 건드리지 않고 docs/stock · docs/sitemap.xml 만 인덱스에 올린다
    (docs/data/stock_pages.json 은 워크플로의 `git add docs/data` 가 함께 담는다).
    """
    import os
    import subprocess
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return
    rel = ["docs/stock", "docs/sitemap.xml"]
    try:
        subprocess.run(["git", "add", "--"] + rel, cwd=ROOT, check=False, timeout=180)
        log(f"  CI: {', '.join(rel)} 스테이징")
    except Exception as exc:                                   # noqa: BLE001
        log(f"  CI: 종목 페이지 스테이징 생략 ({exc})")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="파일을 쓰지 않고 결과만 확인")
    args = ap.parse_args()
    st = build(check=args.check)
    print(f"종목 페이지 {st['pages']}장(국내 {st['kr']} · 미국 {st['us']}) · "
          f"제외 유지 {st.get('excl', 0) + st.get('excl_kept', 0)}장(데이터 있음 {st.get('excl', 0)} · 데이터 없음 {st.get('excl_kept', 0)}) · "
          f"사이트맵 {st['urls']}개 URL · {st['sec']:.2f}초 ({st['as_of']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
