/* 국내·미국 주식 매물대 스크리너 — 정적 대시보드 (외부 라이브러리 없음) */
'use strict';

const PAGE = 60;
const WATCH_KEY = 'krscreener.watch.v1';   // ⭐ 관심종목 (이 브라우저에만 저장)
const TABS = {
  kr: {
    title: '국내주식 매물대 스크리너',
    tagline: '1~5년 매물대 · 평균단가 · RSI(14) · 배당 · 3년 실적 · 공시·뉴스',
    foot: 'KRX 정규장 종가 기준 · 매일 장 마감 후 자동 갱신 (평일 22:47 KST)',
    data: 'data/stocks.json',
    extras: 'data/extras'
  },
  us: {
    title: '미국주식 매물대 스크리너',
    tagline: 'S&P 500 · NASDAQ 100 · S&P 400 · 1~5년 매물대 · 주요 수익원 · 배당',
    foot: '매일 미국장 마감 후 자동 갱신 (평일 22:47 KST)',
    data: 'data/us_stocks.json',
    meta: 'data/us_meta.json',
    extras: 'data/us_extras'
  }
};

const state = {
  tab: 'kr',      // 현재 탭: 'kr' | 'us'
  all: [],        // 현재 탭 전체 종목
  rows: [],       // 필터·정렬 결과
  shown: 0,
  meta: null,
  cache: { kr: null, us: null },   // 탭별 로드 결과 {all, meta}
  loading: false,
  filters: {
    market: 'all', profit: 'all', value: false, cum: 'all',
    vwap: false, rsiMin: null, rsiMax: null, div: false, divMin: 0, q: '', sort: 'mc',
    bounce: false, vol: false, cameron: false, divmacd: false
  },
  preset: 'all',
  period: 5,      // 매물대 기준 기간(년): 1~5
  watch: new Set(),   // 관심종목 코드
  watchOnly: false,   // ⭐ 관심종목만 보기
  stockPages: { kr: new Set(), us: new Set() }   // 개별 페이지(/stock/{CODE}/)가 있는 종목 — data/stock_pages.json
};

const isUS = () => state.tab === 'us';

/* ---------------- 포맷 ---------------- */
const nf = new Intl.NumberFormat('ko-KR');
const nfUSD = new Intl.NumberFormat('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmtInt = v => (v === null || v === undefined || Number.isNaN(v)) ? '–' : nf.format(Math.round(v));

function fmtEok(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return '–';
  const a = Math.abs(v);
  if (a >= 10000) {
    const jo = v / 10000;
    return (Math.abs(jo) >= 100 ? jo.toFixed(0) : jo.toFixed(1)) + '조';
  }
  return nf.format(Math.round(v)) + '억';
}

/* 달러 금액을 $5.17T · $158.1B · $850M 처럼 줄여 쓴다 */
function usdCompact(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return '–';
  const a = Math.abs(v), sign = v < 0 ? '-' : '';
  if (a >= 1e12) return sign + '$' + (a / 1e12).toFixed(a >= 1e13 ? 1 : 2) + 'T';
  if (a >= 1e9) return sign + '$' + (a / 1e9).toFixed(a >= 1e11 ? 0 : 1) + 'B';
  if (a >= 1e6) return sign + '$' + (a / 1e6).toFixed(a >= 1e7 ? 0 : 1) + 'M';
  if (a >= 1e3) return sign + '$' + (a / 1e3).toFixed(1) + 'K';
  return sign + '$' + a.toFixed(0);
}

/* 조·억 달러 (상세 화면 보조 표기) */
function usdKorean(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return '';
  const a = Math.abs(v);
  if (a >= 1e12) {
    const jo = Math.floor(a / 1e12);
    const eok = Math.round((a % 1e12) / 1e8);
    return `약 ${nf.format(jo)}조 ${eok ? nf.format(eok) + '억' : ''} 달러`;
  }
  if (a >= 1e8) return `약 ${nf.format(Math.round(a / 1e8))}억 달러`;
  return `$${nf.format(Math.round(a))}`;
}

const fmtPrice = v => (v === null || v === undefined || Number.isNaN(v)) ? '–'
  : (isUS() ? '$' + nfUSD.format(v) : nf.format(Math.round(v)));
const fmtCap = v => isUS() ? usdCompact(v) : fmtEok(v);
const fmtMoney = v => isUS() ? usdCompact(v) : fmtEok(v);
const fmtDps = v => (v === null || v === undefined || Number.isNaN(v)) ? '–'
  : (isUS() ? '$' + (v < 10 ? v.toFixed(2) : nfUSD.format(v)) : fmtInt(v) + '원');
const unitTxt = () => isUS() ? 'USD' : '원';
const fmtPct = v => (v === null || v === undefined || Number.isNaN(v)) ? '–'
  : (v > 0 ? '+' : '') + v.toFixed(1) + '%';
const fmtDy = v => (v === null || v === undefined || Number.isNaN(v)) ? '–' : v.toFixed(2) + '%';
const fmtChg = v => (v === null || v === undefined || Number.isNaN(v)) ? '–'
  : (v > 0 ? '+' : '') + v.toFixed(2) + '%';
const signCls = v => (v === null || v === undefined) ? '' : (v > 0 ? 'pos' : (v < 0 ? 'neg' : ''));
const mktName = m => (m === 'K' ? '코스피' : '코스닥');
const idxBadges = s => {
  if (!isUS()) return s.k200 === 1 ? '<span class="mkt k200">K200</span>' : '';
  return (s.p500 === 1 ? '<span class="mkt k200">S&amp;P500</span>' : '') +
    (s.ndx === 1 ? '<span class="mkt ndx">NDX</span>' : '');
};

/* 생성 시각을 한국 시간으로 (CI 러너는 UTC로 기록하므로 브라우저에서 KST로 변환) */
function kstStamp(iso) {
  const t = Date.parse(iso);
  if (Number.isNaN(t)) return String(iso || '').replace('T', ' ').slice(0, 16);
  const d = new Date(t + 9 * 3600 * 1000);
  const p = n => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ` +
    `${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
}

const pocGap = s => { const v = vpOf(s); return (v && v.poc) ? (s.p / v.poc - 1) * 100 : null; };
const vwapGap = s => { const v = vpOf(s); return (v && v.vwap) ? (s.p / v.vwap - 1) * 100 : null; };

/* 선택 기간(1~5년)의 매물대 값. 해당 기간 거래가 없으면 null */
function vpOf(s) {
  if (s.vp) return s.vp[String(state.period)] || null;
  return (s.poc === undefined && s.cum === undefined) ? null
    : { poc: s.poc, vwap: s.vwap, bl: s.bl, bh: s.bh, bins: s.bins, cum: s.cum };
}
const cumOf = s => { const v = vpOf(s); return (v && v.cum !== undefined && v.cum !== null) ? v.cum : null; };

/* 매물대 위치 3단계: 누적 30% 이하 바닥권 / 70% 초과 상단 / 그 사이 중간 */
const posTier = cum => (cum === null || cum === undefined) ? null
  : (cum <= 30 ? { key: 'low', dot: '🟢', label: '바닥권' }
  : (cum <= 70 ? { key: 'mid', dot: '🟡', label: '중간' }
  : { key: 'high', dot: '🔴', label: '상단' }));
const posBadge = cum => {
  const t = posTier(cum);
  if (!t) return '<span class="pos-badge na">– 자료 없음</span>';
  return `<span class="pos-badge ${t.key}">${t.dot} ${t.label}</span>`;
};
const gapCls = v => (v === null || v === undefined) ? '' : (v <= 0 ? 'good' : 'high');

/* ---------------- 새 지표: RSI 방향(↗↘) · 20일 평균 대비 거래량 ---------------- */
const rsiDirOf = s => (s && (s.rsiDir === 'up' || s.rsiDir === 'down' || s.rsiDir === 'flat')) ? s.rsiDir : null;
const isBounce = s => !!s && typeof s.rsi === 'number' && s.rsi > 0 && s.rsi <= 35 && rsiDirOf(s) === 'up';
const hasVolSurge = s => !!s && typeof s.volRatio20 === 'number' && s.volRatio20 >= 1.5;

/* ---------------- 로스 카메론 지표 (cameron 필드) ----------------
   서버가 신호가 있는 종목에만 넣는다: db(쌍바닥 confirmed/setup) · dt(쌍봉)
   · dm(다이버전스+MACD) · e/sl/t2(진입·손절·목표가, 손익비 1:2) */
const camOf = s => (s && s.cameron) || null;
const isDoubleBottom = s => { const c = camOf(s); return !!c && (c.db === 'confirmed' || c.db === 'setup'); };
const isDivMacd = s => { const c = camOf(s); return !!c && !!c.dm; };

function camBadges(s, lg) {
  const c = camOf(s);
  if (!c) return '';
  const out = [];
  if (c.db === 'confirmed') out.push(['🎯 쌍바닥 확정', 'db-c', 'RSI 과매도 이탈 → 상승 장악형 → 볼린저 내부 두 번째 바닥 → 양봉 마감']);
  else if (c.db === 'setup') out.push(['👀 쌍바닥 예비', 'db-s', 'RSI 과매도 이탈 뒤 상승 장악형 양봉만 나온 상태(두 번째 바닥 대기)']);
  if (c.dt) out.push(['⚠️ 쌍봉 과열', 'dt', 'RSI 과열 돌파 → 하락 장악형 음봉 → 볼린저 내부 두 번째 고점']);
  if (c.dm) out.push(['📈 다이버전스', 'dm', '주가 저점은 내려가고 RSI 저점은 올라가는 다이버전스 + MACD 골든크로스 + 상승 장악형']);
  return out.map(([txt, k, tip]) =>
    `<span class="pat-badge ${k}${lg ? ' lg' : ''}" title="${tip}">${txt}</span>`).join('');
}

function rsiArrow(s, big) {
  const d = rsiDirOf(s);
  if (!d) return '';
  const arrow = d === 'up' ? '↗' : (d === 'down' ? '↘' : '→');
  const dv = (typeof s.rsiDelta === 'number') ? (s.rsiDelta > 0 ? '+' : '') + s.rsiDelta.toFixed(1) : '';
  const bounce = isBounce(s);
  const title = `전일 대비 RSI ${dv || '변화 없음'}${bounce ? ' · 과매도 반등' : ''}`;
  return `<span class="rsi-dir ${d}${bounce ? ' bounce' : ''}${big ? ' lg' : ''}" title="${title}" aria-label="${title}">${arrow}</span>`;
}

function volBadge(s, big) {
  const v = s && s.volRatio20;
  if (typeof v !== 'number' || Number.isNaN(v)) return '';
  const hot = v >= 1.5;
  return `<span class="vol-badge${hot ? ' hot' : ''}${big ? ' lg' : ''}"` +
    ` title="당일 거래량 ÷ 직전 20거래일 평균 = ${v.toFixed(2)}배${hot ? ' (평균의 1.5배 이상)' : ''}">거래량 ${v.toFixed(1)}x</span>`;
}

/* 실적 4색: 🟢 3년 흑자 · 🔵 흑자전환 · 🟡 최근 적자 · 🔴 계속 적자 */
const FIN_TXT = { green: '3년 흑자', blue: '흑자전환', yellow: '최근 적자', red: '계속 적자' };
const FIN_ICON = { green: '🟢', blue: '🔵', yellow: '🟡', red: '🔴' };
const finState = (s, idx) => {          // idx: 1=영업이익, 2=당기순이익
  const vals = (s.fin || []).map(r => r[idx]).filter(v => v !== null && v !== undefined);
  if (!vals.length) return null;
  const last = vals[vals.length - 1];
  let key;
  if (vals.every(v => v > 0)) key = 'green';
  else if (last > 0) key = 'blue';                 // 이전 해에 적자가 있었는데 최근 흑자
  else if (vals.some(v => v > 0)) key = 'yellow';  // 흑자였던 해가 있는데 최근 적자
  else key = 'red';
  const label = key === 'green' && vals.length < 3 ? `${vals.length}년 흑자`
    : (key === 'red' && vals.length < 3 ? '적자' : FIN_TXT[key]);
  return { key, label, icon: FIN_ICON[key], years: vals.length };
};
const finBadge = (st, who, full, extraCls = '') => {
  const tag = who ? `<b>${who}</b>` : '';
  if (!st) return `<span class="fin-badge na ${extraCls}" title="${full} 3개년 확정 실적이 없습니다">${tag}–</span>`;
  return `<span class="fin-badge ${st.key} ${extraCls}" title="${full}: ${st.label} (최근 ${st.years}개 사업연도 확정 실적)">` +
    `${tag}${st.icon} ${st.label}</span>`;
};

/* ---------------- 데이터 로드 (국내·미국 탭) ---------------- */
function setStatus(text, warn) {
  const st = document.getElementById('status');
  if (!st) return;
  st.textContent = text;
  st.classList.toggle('warn', !!warn);
}

async function loadTab(tab) {
  if (!TABS[tab]) return;
  if (state.cache[tab]) { activateTab(tab); return; }
  if (state.loading) return;
  state.loading = true;
  setStatus(tab === 'us' ? '미국 종목 데이터 불러오는 중…' : '데이터 불러오는 중…');
  document.querySelector('.tab[data-tab="' + tab + '"]')?.classList.add('loading');
  try {
    if (tab === 'us') {
      const [sres, mres] = await Promise.all([
        fetch(TABS.us.data, { cache: 'no-cache' }),
        fetch(TABS.us.meta, { cache: 'no-cache' })
      ]);
      if (!sres.ok) throw new Error('HTTP ' + sres.status);
      if (!mres.ok) throw new Error('HTTP ' + mres.status);
      const [sdata, meta] = await Promise.all([sres.json(), mres.json()]);
      state.cache.us = { all: sdata.stocks || [], meta };
    } else {
      const res = await fetch(TABS.kr.data, { cache: 'no-cache' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      state.cache.kr = { all: data.stocks || [], meta: data.meta };
    }
    activateTab(tab);
  } catch (err) {
    setStatus((tab === 'us' ? '미국' : '국내') + ' 데이터를 불러오지 못했습니다: ' + err.message, true);
    console.error(err);
  } finally {
    state.loading = false;
    document.querySelector('.tab[data-tab="' + tab + '"]')?.classList.remove('loading');
  }
}

async function switchTab(tab) {
  if (tab === state.tab && state.cache[tab]) return;
  await loadTab(tab);
}

/* 종목별 페이지 목록(data/stock_pages.json) — 상세 창의 '📄 상세 페이지' 버튼을 이 목록으로만 보인다 */
async function loadStockPages() {
  try {
    const res = await fetch('data/stock_pages.json', { cache: 'no-cache' });
    if (!res.ok) return;
    const d = await res.json();
    state.stockPages.kr = new Set((d.kr || []).map(String));
    state.stockPages.us = new Set((d.us || []).map(String));
    const panel = document.getElementById('detail');
    if (panel && !panel.hidden && panel.dataset.code) openDetail(panel.dataset.code, true);
  } catch (e) { /* 목록이 없으면 버튼만 안 보인다 */ }
}

/* /?code=005930&market=kr|us — 종목 페이지의 '스크리너에서 열기' 로 들어오면 그 종목 상세 창을 바로 연다 */
function findStock(code) {
  const up = String(code).toUpperCase();
  return state.all.find(s => String(s.c).toUpperCase() === up) || null;
}

async function openFromQuery() {
  if (!DEEP_CODE) return;
  let hit = findStock(DEEP_CODE);
  if (!hit && DEEP_MARKET !== 'kr' && !state.cache.us) {
    await loadTab('us');
    hit = findStock(DEEP_CODE);
  }
  if (hit) openDetail(hit.c);
}

function activateTab(tab) {
  state.tab = tab;
  document.body.dataset.tab = tab;
  const t = TABS[tab];
  document.getElementById('app-title').textContent = t.title;
  document.getElementById('app-tagline').textContent = t.tagline;
  document.getElementById('foot-note').textContent = t.foot;
  document.title = t.title + ' · 1~5년 매물대·재무·배당·RSI';
  document.querySelectorAll('.tab').forEach(b => {
    const on = b.dataset.tab === tab;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('[data-guide]').forEach(g => { g.hidden = g.dataset.guide !== tab; });
  const c = state.cache[tab];
  if (c) { state.all = c.all; state.meta = c.meta; }
  setIndexOptions();
  initMeta();
  applyPreset('all', false);
  syncPeriodBtns();
  updatePeriodLabels();
  filterRows();
  updateWatchCount();
  updateThLabels();
  /* 성과 검증 화면을 열어 둔 채 데이터가 도착하면 화면 표시를 되돌린다 */
  if (document.body.dataset.view === 'perf') openPerf();
}

function setIndexOptions() {
  const sel = document.getElementById('f-market');
  if (!sel) return;
  const cur = sel.value;
  sel.innerHTML = isUS()
    ? '<option value="all">전체</option><option value="SP500">S&amp;P 500</option><option value="NDX">나스닥 100</option>'
    : '<option value="all">전체</option><option value="K">코스피</option><option value="Q">코스닥</option><option value="K200">코스피200</option>';
  sel.value = [...sel.options].some(o => o.value === cur) ? cur : 'all';
  const lbl = document.getElementById('lbl-market');
  if (lbl) lbl.textContent = isUS() ? '지수' : '시장';
}

function updateThLabels() {
  const cap = document.getElementById('lbl-th-cap');
  if (cap) cap.textContent = isUS() ? '시가총액 (USD)' : '시가총액';
}

function initMeta() {
  const m = state.meta;
  if (!m) return;
  const idx = isUS()
    ? (m.sp500_count ? ` · S&P500 ${nf.format(m.sp500_count)}` : '')
    : (m.k200_count ? ` · 코스피200 ${nf.format(m.k200_count)}` : '');
  setStatus(`기준일 ${m.as_of} · ${nf.format(m.count)}종목 · ${m.years}년 일봉 · 매물대 ${state.period}년` + idx);
  const total = document.getElementById('total');
  if (total) total.textContent = nf.format(m.count);
  const gen = document.getElementById('generated');
  if (gen) gen.textContent = `데이터 생성 ${kstStamp(m.generated_at)}` +
    (m.failed ? ` · 데이터가 부족해 제외한 ${m.failed}종목` : '');

  const cnt = {
    all: state.all.length,
    bottom: state.all.filter(s => (cumOf(s) ?? 100) <= 30 && s.rsi > 0 && s.rsi <= 35).length,
    mine: state.all.filter(isMine).length,
    bounce: state.all.filter(isBounce).length,
    cameron: state.all.filter(isDoubleBottom).length,
    divmacd: state.all.filter(isDivMacd).length,
    value: state.all.filter(s => { const op = finState(s, 1); return op && op.key === 'green' && s.pass === 1; }).length
  };
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = nf.format(v); };
  set('cnt-all', cnt.all);
  set('cnt-bottom', cnt.bottom);
  set('cnt-mine', cnt.mine);
  set('cnt-bounce', cnt.bounce);
  set('cnt-cameron', cnt.cameron);
  set('cnt-divmacd', cnt.divmacd);
  set('cnt-value', cnt.value);
  updateWatchCount();
}

/* ---------------- ⭐ 관심종목 ---------------- */
function loadWatch() {
  try {
    const a = JSON.parse(localStorage.getItem(WATCH_KEY) || '[]');
    state.watch = new Set(Array.isArray(a) ? a.filter(c => typeof c === 'string') : []);
  } catch (e) {
    state.watch = new Set();
  }
}

function saveWatch() {
  try { localStorage.setItem(WATCH_KEY, JSON.stringify([...state.watch])); } catch (e) { /* 저장 불가(사생활 모드 등) */ }
}

function updateWatchCount() {
  const el = document.getElementById('cnt-watch');
  if (!el) return;
  const n = state.all.filter(s => state.watch.has(s.c)).length;
  el.textContent = nf.format(n);
}

function starBtn(code, extra) {
  const on = state.watch.has(code);
  const label = on ? '관심종목에서 빼기' : '관심종목에 추가';
  return `<button type="button" class="star-btn${extra ? ' ' + extra : ''}${on ? ' on' : ''}"` +
    ` data-star="${code}" aria-pressed="${on}" title="${label}" aria-label="${label}">` +
    `<span class="star-ico" aria-hidden="true">${on ? '★' : '☆'}</span></button>`;
}

/* 같은 종목의 별 버튼(목록·상세)을 모두 같은 상태로 맞춘다 */
function refreshStars(code) {
  const on = state.watch.has(code);
  const label = on ? '관심종목에서 빼기' : '관심종목에 추가';
  document.querySelectorAll(`[data-star="${code}"]`).forEach(b => {
    b.classList.toggle('on', on);
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    b.title = label;
    b.setAttribute('aria-label', label);
    const ic = b.querySelector('.star-ico');
    if (ic) ic.textContent = on ? '★' : '☆';
  });
}

function toggleWatch(code) {
  if (!code) return;
  if (state.watch.has(code)) state.watch.delete(code); else state.watch.add(code);
  saveWatch();
  refreshStars(code);
  updateWatchCount();
  if (state.watchOnly) filterRows();
}

function setWatchOnly(on) {
  state.watchOnly = !!on;
  const b = document.getElementById('f-watch');
  if (!b) return;
  b.classList.toggle('on', state.watchOnly);
  b.setAttribute('aria-pressed', state.watchOnly ? 'true' : 'false');
}

function isMine(s) {
  const v = vpOf(s);
  const op = finState(s, 1);
  return !!op && op.key === 'green' && s.pass === 1 && (cumOf(s) ?? 100) <= 30
    && v && v.vwap && s.p <= v.vwap && s.rsi > 0 && s.rsi <= 35;
}

/* ---------------- 필터 ---------------- */
function filterRows() {
  const f = state.filters;
  const q = f.q.trim().toLowerCase();
  let out = state.all.filter(s => {
    if (isUS()) {
      if (f.market === 'SP500' && s.p500 !== 1) return false;
      if (f.market === 'NDX' && s.ndx !== 1) return false;
    } else if (f.market === 'K200') { if (s.k200 !== 1) return false; }
    else if (f.market !== 'all' && s.m !== f.market) return false;
    if (f.profit !== 'all') {
      const op = finState(s, 1);
      const k = op ? op.key : null;
      if (f.profit === 'op3' && k !== 'green') return false;
      if (f.profit === 'turn' && k !== 'blue') return false;
      if (f.profit === 'pos' && !(k === 'green' || k === 'blue')) return false;
    }
    if (f.value && s.pass !== 1) return false;
    if (f.cum !== 'all') {
      const c = cumOf(s);
      if (c === null) return false;
      if (f.cum === 'low' && c > 30) return false;
      if (f.cum === 'mid' && (c <= 30 || c >= 70)) return false;
      if (f.cum === 'high' && c < 70) return false;
    }
    if (f.vwap) {
      const v = vpOf(s);
      if (!(v && v.vwap && s.p <= v.vwap)) return false;
    }
    if (f.rsiMin !== null || f.rsiMax !== null) {
      if (!(s.rsi > 0)) return false;
      if (f.rsiMin !== null && s.rsi < f.rsiMin) return false;
      if (f.rsiMax !== null && s.rsi > f.rsiMax) return false;
    }
    if (q && !(s.n.toLowerCase().includes(q) || s.c.toLowerCase().includes(q)
      || (s.revShort || '').toLowerCase().includes(q))) return false;
    if (f.bounce && !isBounce(s)) return false;
    if (f.vol && !hasVolSurge(s)) return false;
    if (f.cameron && !isDoubleBottom(s)) return false;
    if (f.divmacd && !isDivMacd(s)) return false;
    if (f.div && !(s.dps > 0)) return false;
    if (f.divMin > 0 && !((s.dy ?? 0) >= f.divMin)) return false;
    if (state.watchOnly && !state.watch.has(s.c)) return false;
    return true;
  });

  const sorters = {
    mc: (a, b) => (b.mc || 0) - (a.mc || 0),
    div: (a, b) => ((b.dy ?? -1) - (a.dy ?? -1)) || ((b.mc || 0) - (a.mc || 0)),
    cum: (a, b) => ((cumOf(a) ?? 101) - (cumOf(b) ?? 101)) || ((a.rsi ?? 101) - (b.rsi ?? 101)),
    rsi: (a, b) => ((a.rsi ?? 101) - (b.rsi ?? 101)) || ((cumOf(a) ?? 101) - (cumOf(b) ?? 101)),
    mult: (a, b) => ((a.mult ?? 1e9) - (b.mult ?? 1e9)) || ((b.mc || 0) - (a.mc || 0)),
    poc: (a, b) => ((pocGap(a) ?? 1e9) - (pocGap(b) ?? 1e9)),
    vwap: (a, b) => ((vwapGap(a) ?? 1e9) - (vwapGap(b) ?? 1e9)),
    vol: (a, b) => ((b.volRatio20 ?? -1) - (a.volRatio20 ?? -1)) || ((b.mc || 0) - (a.mc || 0)),
    rsiup: (a, b) => ((b.rsiDelta ?? -999) - (a.rsiDelta ?? -999)) || ((a.rsi ?? 101) - (b.rsi ?? 101)),
    name: (a, b) => a.n.localeCompare(b.n, 'ko')
  };
  out.sort(sorters[f.sort] || sorters.mc);
  state.rows = out;
  state.shown = 0;
  renderHook();
  renderRows();
  updateFilterCount();
}

/* ---------------- 🔥 오늘의 매수검토 TOP 3 (상단 하이라이트) ----------------
   현재 탭 전체 종목에서 '내 기준 전체 통과' → (없으면) '과매도 반등' → (없으면) '매물대 하단+과매도'
   순으로 후보를 잡고, 내 기준 매력도가 높은 3개를 골라 보여 준다. 누르면 그 종목 상세 창.
   화면의 필터(프리셋·검색)와 상관없이 탭 전체 기준이라, 탭을 바꾸거나 기간을 바꾸면 함께 갱신된다. */
function hookScore(s) {
  const clamp = x => Math.max(0, Math.min(1, x));
  const cum = cumOf(s);
  const rsi = s.rsi || 0;
  const v = vpOf(s);
  const vg = (v && v.vwap) ? (s.p / v.vwap - 1) * 100 : null;      // 음수면 평균단가 아래
  let sc = 0;
  if (cum !== null) sc += clamp((45 - cum) / 45) * 35;               // 매물대 여유 35
  if (rsi > 0) sc += clamp((45 - rsi) / 20) * 25;                    // RSI 여유 25
  if (vg !== null) sc += clamp(-vg / 15) * 15;                       // 5년 평균단가 아래 15
  if (s.pass === 1) sc += 15;                                        // 영업익×10 통과 15
  else if (s.mult > 0) sc += clamp((10 - s.mult) / 10) * 15;         // 미달이면 10배에 가까울수록 일부
  const op = finState(s, 1);
  if (op) sc += op.key === 'green' ? 6 : (op.key === 'blue' ? 3 : 0); // 3년 흑자 6
  if (s.dy > 0) sc += clamp(s.dy / 3) * 4;                            // 배당 4
  return Math.round(sc);
}

function hookPicks() {
  const pools = [
    { key: 'mine', label: '내 기준 전체 통과', fn: isMine },
    { key: 'bounce', label: '과매도 반등', fn: isBounce },
    { key: 'bottom', label: '매물대 하단 + 과매도', fn: s => (cumOf(s) ?? 100) <= 30 && s.rsi > 0 && s.rsi <= 35 }
  ];
  for (const p of pools) {
    const list = state.all.filter(p.fn).map(s => ({ s, score: hookScore(s) }));
    if (list.length) {
      list.sort((a, b) => b.score - a.score
        || ((cumOf(a.s) ?? 101) - (cumOf(b.s) ?? 101))
        || ((a.s.rsi ?? 101) - (b.s.rsi ?? 101))
        || ((b.s.mc || 0) - (a.s.mc || 0)));
      return { pool: p, count: list.length, top: list.slice(0, 3) };
    }
  }
  return { pool: null, count: 0, top: [] };
}

/* 핵심 한 줄 — 현재가 · 매물대 위치 · RSI · 실적 (값이 없는 항목은 빼고 적는다) */
function hookWhy(s) {
  const bits = [fmtPrice(s.p) + (isUS() ? '' : '원')];
  const cum = cumOf(s);
  const t = posTier(cum);
  if (t) bits.push(`${t.dot} ${t.label} ${cum}%`);
  if (s.rsi > 0) {
    const d = rsiDirOf(s);
    bits.push('RSI ' + s.rsi.toFixed(1) + (d === 'up' ? ' ↗' : (d === 'down' ? ' ↘' : '')));
  }
  const op = finState(s, 1);
  if (op) bits.push(`${op.icon} ${op.label}`);
  return bits.join(' · ');
}

function renderHook() {
  const sec = document.getElementById('hook');
  const box = document.getElementById('hook-list');
  if (!sec || !box) return;
  if (!state.all.length) return;          // 데이터가 오기 전에는 빈 카드를 보여 주지 않는다
  const { pool, count, top } = hookPicks();
  sec.hidden = false;
  const sub = document.getElementById('hook-sub');
  if (sub) sub.textContent = pool
    ? `${pool.label} ${nf.format(count)}종목 · 내 기준 매력도 상위`
    : '지금은 뚜렷한 신호 종목이 없습니다';
  if (!pool) {
    box.innerHTML = '<p class="hook-empty">지금은 내 기준·과매도 반등에 걸린 종목이 없습니다. 필터를 바꾸거나 장 마감 뒤 갱신된 데이터로 다시 보세요.</p>';
    return;
  }
  box.innerHTML = top.map(({ s, score }, i) => {
    const chg = (typeof s.chg === 'number') ? s.chg : null;
    const cls = chg === null ? 'flat' : (chg > 0 ? 'up' : (chg < 0 ? 'down' : 'flat'));
    const chgTxt = chg === null ? '–' : (chg > 0 ? '▲' : (chg < 0 ? '▼' : '')) + Math.abs(chg).toFixed(2) + '%';
    return `<button type="button" class="hook-item" data-code="${esc(s.c)}" title="${esc(s.n + ' · 눌러서 상세 보기')}">
      <span class="hook-rk">${i + 1}</span>
      <span class="hook-body">
        <span class="hook-l1">
          <b class="hook-name">${esc(s.n)}</b>
          <span class="hook-code">${esc(s.c)}</span>
          <span class="hook-sc" title="내 기준 매력도(0~100) — 매물대 위치 35 · RSI 25 · 5년 평균단가 이하 15 · 영업익×10 통과 15 · 3년 흑자 6 · 배당 4">매력도 ${score}</span>
          <span class="hook-chg ${cls}" title="전일 종가 대비">${chgTxt}</span>
        </span>
        <span class="hook-why">${esc(hookWhy(s))}</span>
      </span>
      <span class="hook-go" aria-hidden="true">›</span>
    </button>`;
  }).join('');
}

/* ---------------- 렌더 ---------------- */
function rowHtml(s) {
  const vp = vpOf(s) || {};
  const pg = pocGap(s), vg = vwapGap(s);
  const cum = cumOf(s);
  const cumTxt = cum === null || cum === undefined ? '–' : cum;
  const rsi = s.rsi;
  const rsiCls = rsi >= 70 ? 'hot' : (rsi <= 35 ? 'cold' : '');
  const rsiWidth = Math.max(2, Math.min(100, rsi || 0));

  let value;
  if (s.mult) {
    value = `<span class="badge ${s.pass === 1 ? 'ok' : 'no'}">${s.mult.toFixed(1)}배 ${s.pass === 1 ? '통과' : ''}` +
      `<span class="badge-bar"><i style="width:${Math.min(100, s.mult * 10)}%"></i></span></span>`;
  } else {
    value = `<span class="badge na">–</span>`;
  }

  const opSt = finState(s, 1), niSt = finState(s, 2);
  const prof = `<div class="fin">${finBadge(opSt, '영익', '영업이익')}${finBadge(niSt, '순익', '당기순이익')}</div>`;

  const short = s.nd && s.nd < 250 ? `<span class="mini" title="상장 1년 미만: 매물대에 반영된 거래일이 ${s.nd}일뿐입니다">1년 미만</span>` : '';
  const stale = s.ld ? `<span class="mini" title="최근 거래일 ${s.ld}">거래정지?</span>` : '';

  const chg = (typeof s.chg === 'number') ? s.chg : null;
  const chgHtml = chg === null ? ''
    : `<span class="chg ${signCls(chg)}" title="전일 종가 대비 등락률">${fmtChg(chg)}</span>`;

  /* 주요 수익원 — 종목명·코드 줄 아래에 한 줄 전체 폭으로 */
  const rev = s.revShort
    ? `<span class="rev-line" title="주요 수익원: ${esc(s.revShort)}">${esc(s.revShort)}</span>`
    : '';
  const codeLine = isUS()
    ? `<span class="code-line"><span class="scode">${s.c}</span><span class="mkt ${s.x === 'NYSE' ? 'NY' : 'US'}">${esc(s.x || 'US')}</span>${idxBadges(s)}${short}${stale}</span>`
    : `<span class="code-line"><span class="scode">${s.c}</span><span class="mkt ${s.m}">${mktName(s.m)}</span>${idxBadges(s)}${short}${stale}</span>`;
  const pat = camBadges(s);
  const patLine = pat ? `<span class="pat-line">${pat}</span>` : '';

  return `<div class="row" data-code="${s.c}" role="row" tabindex="0">
    <div class="cell star">${starBtn(s.c)}</div>
    <div class="cell name">
      <div class="name-line"><span class="stock-name" title="${esc(s.n)}">${esc(s.n)}</span>${codeLine}</div>
      ${patLine}
      ${rev}
    </div>
    <div class="cell num price-cell" data-label="현재가"><span class="price">${fmtPrice(s.p)}</span>${chgHtml}</div>
    <div class="cell num" data-label="시가총액">${fmtCap(s.mc)}</div>
    <div class="cell num div-cell" data-label="배당" title="${s.dps > 0 ? `주당배당금 ${fmtDps(s.dps)} ÷ 현재가` : '최근 1년 배당 없음'}">
      <span class="div-y ${s.dy >= 3 ? 'hi' : ''}">${fmtDy(s.dy)}</span>
      ${s.dps > 0 ? `<span class="sub">${fmtDps(s.dps)}</span>` : ''}
    </div>
    <div class="cell num" data-label="RSI(14)·거래량">
      <div class="rsi">
        <div class="rsi-line"><span class="rsi-val ${rsiCls}">${rsi ? rsi.toFixed(1) : '–'}</span>${rsiArrow(s)}</div>
        <div class="rsi-track"><div class="rsi-fill" style="width:${rsiWidth}%"></div></div>
        ${volBadge(s)}
      </div>
    </div>
    <div class="cell num pos" data-label="매물대 위치" title="${state.period}년 거래량 누적 ${cumTxt}% · POC ${fmtPrice(vp.poc)}">
      <div class="vp-pos">${posBadge(cum)}
      <span class="pos-gap ${gapCls(pg)}">최대 매물대 ${fmtPct(pg)}</span></div>
    </div>
    <div class="cell num" data-label="${state.period}년 평균 대비"><span class="${signCls(vg)}">${fmtPct(vg)}</span></div>
    <div class="cell num" data-label="영업익×10 vs 시총">${value}</div>
    <div class="cell num" data-label="실적 추이">${prof}</div>
  </div>`;
}

function esc(s) {
  return String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function renderRows(append) {
  const box = document.getElementById('rows');
  const next = state.rows.slice(state.shown, state.shown + PAGE);
  const html = next.map(rowHtml).join('');
  if (append) box.insertAdjacentHTML('beforeend', html);
  else box.innerHTML = html;
  state.shown += next.length;

  document.getElementById('shown').textContent = nf.format(state.rows.length);
  document.getElementById('empty').hidden = state.rows.length !== 0;
  const more = document.getElementById('more');
  more.hidden = state.shown >= state.rows.length;
  more.textContent = `더 보기 (${nf.format(Math.min(PAGE, state.rows.length - state.shown))}개) · 남은 ${nf.format(state.rows.length - state.shown)}개`;
}

/* ---------------- 상세: 최근 공시·뉴스 (지연 로드) ----------------
   네이버 API 는 CORS 를 열어주지 않아 브라우저에서 직접 못 부른다.
   update_data.py 가 종목별 공시·뉴스를 16개 파일(data/extras/{n}.json)로 나눠
   두었고, 상세 화면을 열 때 그 종목이 든 파일 하나만 받아 캐시한다. */
const EXT_CACHE = {};

/* 국내: 종목코드 숫자 합 % 16 (서버와 같은 방식) · 미국: 티커 문자코드 합 % 16 */
function shardOf(code) {
  const n = state.meta && state.meta.extra ? state.meta.extra.shards : 16;
  if (isUS()) {
    let s = 0;
    for (const ch of String(code)) s += ch.charCodeAt(0);
    return s % n;
  }
  let s = 0;
  for (const ch of String(code)) if (ch >= '0' && ch <= '9') s += Number(ch);
  return s % n;
}

function extVersion() {
  const g = (state.meta && state.meta.generated_at) || '';
  return g.replace(/\D/g, '').slice(0, 12) || '0';
}

async function loadExtras(s) {
  const tab = state.tab;
  const base = TABS[tab].extras;
  const shard = shardOf(s.c);
  const key = tab + ':' + shard;
  try {
    if (!EXT_CACHE[key]) {
      const res = await fetch(`${base}/${shard}.json?v=${extVersion()}`, { cache: 'no-cache' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      EXT_CACHE[key] = await res.json();
    }
    renderExtras(s.c, EXT_CACHE[key][s.c] || null);
  } catch (err) {
    renderExtras(s.c, null, true);
  }
}

/* 공시 제목 키워드 → 배지 (굵직한 이벤트만) */
const DISC_TAGS = [
  [/유상증자|제3자배정/, '유증', 'red'],
  [/무상증자/, '무증', 'blue'],
  [/자사주|자기주식/, '자사주', 'violet'],
  [/소각/, '소각', 'orange'],
  [/공급계약|단일판매|수주/, '수주', 'green'],
  [/잠정.*실적|실적.*공정공시|영업실적/, '실적', 'teal'],
  [/배당/, '배당', 'amber'],
  [/전환사채|신주인수권/, 'CB', 'slate']
];

function discTags(title) {
  const out = [];
  for (const [re, label, cls] of DISC_TAGS) {
    if (re.test(title) && !out.some(t => t[0] === label)) out.push([label, cls]);
    if (out.length >= 2) break;
  }
  return out.map(([label, cls]) => `<span class="d-tag ${cls}">${label}</span>`).join('');
}

const mmdd = d => (d || '').slice(5).replace('-', '.');

function renderExtras(code, x, failed) {
  const dBox = document.getElementById('d-disc');
  const nBox = document.getElementById('d-news');
  const panel = document.getElementById('detail');
  if (!nBox || !panel || panel.hidden || panel.dataset.code !== code) return;
  renderRev(x, failed);

  if (failed) {
    const msg = '<p class="muted rload">정보를 불러오지 못했습니다.</p>';
    if (dBox) dBox.innerHTML = msg;
    nBox.innerHTML = msg;
    return;
  }

  if (dBox) {
    const discs = (x && x.d) || [];
    dBox.innerHTML = discs.length
      ? discs.map(r => `<div class="ri"><span class="ri-d">${mmdd(r[0])}</span>` +
          `<span class="ri-t">${discTags(r[1])}${esc(r[1])}</span></div>`).join('')
      : '<p class="muted rload">최근 공시가 없습니다.</p>';
  }

  const news = (x && x.n) || [];
  nBox.innerHTML = news.length
    ? news.map(r => {
        const link = newsHref(r[3]);
        const inner = `<span class="ri-d">${mmdd(r[0])}</span>` +
          `<span class="ri-t">${esc(r[1])}<span class="ri-m">${esc(r[2] || '')}</span></span>`;
        return link ? `<a class="ri" href="${esc(link)}" target="_blank" rel="noopener">${inner}</a>`
          : `<div class="ri">${inner}</div>`;
      }).join('')
    : '<p class="muted rload">최근 뉴스가 없습니다.</p>';
}

function isSafeLink(u) {
  return /^https?:\/\/[^\s"'<>]+$/.test(String(u || ''));
}

/* 국내 뉴스는 'officeId/articleId', 미국 뉴스는 완전한 URL 로 저장된다 */
function newsHref(v) {
  const s = String(v || '');
  if (isSafeLink(s)) return s;
  if (!isUS() && /^\d{3}\/\d+$/.test(s)) return `https://n.news.naver.com/mnews/article/${s}`;
  return '';
}

/* 상세 화면 「주요 수익원 · 사업 구조」 */
function renderRev(x, failed) {
  const box = document.getElementById('d-rev');
  if (!box) return;
  const existing = box.querySelector('.rev-chips');
  if (failed) {
    if (!existing) box.innerHTML = '<p class="muted rload">사업 구조를 불러오지 못했습니다.</p>';
    return;
  }
  const detail = (x && x.revDetail) || '';
  const meta = [x && x.s, x && x.i].filter(Boolean).join(' · ');
  const site = (x && x.w && isSafeLink(x.w))
    ? `<a class="rev-site" href="${esc(x.w)}" target="_blank" rel="noopener">${esc(siteHost(x.w))} ↗</a>` : '';
  const chips = existing ? existing.outerHTML : '';
  box.innerHTML = chips +
    (detail ? `<p class="rev-detail">${esc(detail)}</p>` : '') +
    `<div class="rev-foot">${meta ? `<span class="rev-meta">${esc(meta)}</span>` : ''}${site}</div>`;
}

function siteHost(u) {
  try { return new URL(u).hostname.replace(/^www\./, ''); } catch (e) { return '기업 홈페이지'; }
}

/* ---------------- 📊 최근 이력 (history/{kr|us}/...) ----------------
   하루치 기록은 컬럼 배열(code·p·chg·rsi·rsiDelta·rsiDir·volRatio20·cum·sig …)로 저장돼 있다.
   index.json 으로 날짜 목록을 받고, 최근 HIST_MAX 일치 파일만 받아 캐시한다.
   상세 모달의 '📊 최근 이력'과 성과 검증 탭의 '종목별 이력 검색'이 같은 캐시를 쓴다. */
const HIST_MAX = 8;
const HIST = { kr: null, us: null };
const HIST_SIG_ORDER = ['rsibounce', 'vol15', 'mine', 'bottom', 'rsi30', 'vplow', 'value', 'vwap', 'op3', 'turn', 'div3', 'divlow', 'disc'];
const HIST_SIG_LABEL = {
  mine: '내 기준', bottom: '바닥+과매도', vplow: '바닥권', rsi30: 'RSI≤30',
  rsibounce: '과매도 반등', vol15: '거래량 1.5x', vwap: '평균 이하', op3: '3년 흑자',
  turn: '흑자전환', value: '저평가', div3: '배당 3%', divlow: '배당+바닥', disc: '공시'
};

function histCache(market) {
  if (!HIST[market]) HIST[market] = { index: null, files: {}, names: null };
  return HIST[market];
}

async function loadHistIndex(market) {
  const h = histCache(market);
  if (h.index) return h.index;
  const res = await fetch(`data/history/${market}/index.json?v=${PERF_V}`, { cache: 'no-cache' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  h.index = await res.json();
  return h.index;
}

async function loadHistNames(market) {
  const h = histCache(market);
  if (h.names) return h.names;
  const res = await fetch(`data/history/${market}/names.json?v=${PERF_V}`, { cache: 'no-cache' });
  if (!res.ok) throw new Error('HTTP ' + res.status);
  h.names = await res.json();
  return h.names;
}

async function loadHistFiles(market, limit = HIST_MAX) {
  const idx = await loadHistIndex(market);
  const dates = (idx.dates || []).slice(-limit);
  const h = histCache(market);
  const missing = dates.filter(d => !h.files[d]);
  await Promise.all(missing.map(async d => {
    const res = await fetch(`data/history/${market}/${d.slice(0, 7)}/${d}.json?v=${PERF_V}`, { cache: 'no-cache' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    h.files[d] = await res.json();
  }));
  return dates;
}

/* 한 종목의 날짜별 기록(최근 일자순) */
function histSeries(market, code, dates) {
  const h = histCache(market);
  const out = [];
  for (const d of [...dates].reverse()) {
    const f = h.files[d];
    if (!f || !f.code) continue;
    const i = f.code.indexOf(code);
    if (i < 0) continue;
    const sigs = [];
    for (const def of (f.defs || [])) {
      const set = (f.sig || {})[def.id];
      if (set && set.includes(i)) sigs.push(def.id);
    }
    out.push({
      d,
      p: f.p ? f.p[i] : null,
      chg: f.chg ? f.chg[i] : null,
      rsi: f.rsi ? f.rsi[i] : null,
      delta: f.rsiDelta ? f.rsiDelta[i] : null,
      dir: f.rsiDir ? f.rsiDir[i] : null,
      cum: f.cum ? f.cum[i] : null,
      vr: f.volRatio20 ? f.volRatio20[i] : null,
      sigs
    });
  }
  return out;
}

function histPrice(v, market) {
  if (v === null || v === undefined) return '–';
  return market === 'us' ? '$' + nfUSD.format(v) : nf.format(Math.round(v));
}

function histChips(sigs) {
  if (!sigs.length) return '<span class="hist-none">–</span>';
  const order = [...sigs].sort((a, b) => {
    const ia = HIST_SIG_ORDER.indexOf(a), ib = HIST_SIG_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib);
  });
  return order.map(id => `<span class="hist-tag ${id}">${esc(HIST_SIG_LABEL[id] || id)}</span>`).join('');
}

function histTable(rows, market) {
  if (!rows.length) {
    return '<p class="muted" style="font-size:13px">이 기간에 이 종목의 기록이 없습니다(신규 상장 등).</p>';
  }
  const hasVr = rows.some(r => typeof r.vr === 'number');
  const body = rows.map(r => {
    const t = posTier(r.cum);
    const pos = t ? `<span class="hist-pos ${t.key}">${t.dot} ${r.cum}%</span>` : '<span class="hist-none">–</span>';
    const dir = r.dir === 'up' ? '<i class="hd up">↗</i>' : (r.dir === 'down' ? '<i class="hd down">↘</i>' : '');
    const dlt = (typeof r.delta === 'number') ? `<span class="hist-d">${r.delta > 0 ? '+' : ''}${r.delta.toFixed(1)}</span>` : '';
    const vr = typeof r.vr === 'number'
      ? `<span class="vol-badge${r.vr >= 1.5 ? ' hot' : ''}">${r.vr.toFixed(1)}x</span>`
      : '<span class="hist-none">–</span>';
    return `<tr>
      <td class="hd-date">${r.d.slice(5)}</td>
      <td>${histPrice(r.p, market)}</td>
      <td class="${r.chg > 0 ? 'perf-pos' : (r.chg < 0 ? 'perf-neg' : '')}">${r.chg === null || r.chg === undefined ? '–' : (r.chg > 0 ? '+' : '') + r.chg.toFixed(2) + '%'}</td>
      <td>${r.rsi === null || r.rsi === undefined ? '–' : r.rsi.toFixed(1)}${dir}${dlt}</td>
      <td class="hist-opt">${pos}</td>
      <td>${vr}</td>
      <td class="hist-opt hist-sigs">${histChips(r.sigs)}</td>
    </tr>`;
  }).join('');
  return `<div class="perf-table-wrap hist-wrap"><table class="perf-table hist-table">
    <thead><tr><th>날짜</th><th>종가</th><th>등락률</th><th>RSI</th><th class="hist-opt">매물대(5년)</th><th>거래량</th><th class="hist-opt">통과 조건</th></tr></thead>
    <tbody>${body}</tbody>
  </table></div>` +
    (hasVr ? '' : '<p class="hist-note">거래량 배수는 이 기록부터 쌓입니다(과거 파일에는 거래량 시계열이 없음).</p>');
}

async function loadDetailHistory(s) {
  const panel = document.getElementById('detail');
  const box = document.getElementById('d-hist');
  if (!box) return;
  try {
    const dates = await loadHistFiles(state.tab);
    if (!panel || panel.hidden || panel.dataset.code !== s.c) return;
    box.innerHTML = histTable(histSeries(state.tab, s.c, dates), state.tab);
  } catch (err) {
    box.innerHTML = '<p class="muted rload">이력을 불러오지 못했습니다.</p>';
  }
}

/* ---------------- 상세 패널 ---------------- */
/* keepPos: 기간만 바꿀 때처럼 상세를 다시 그릴 때 스크롤·포커스를 건드리지 않는다 */
function openDetail(code, keepPos) {
  const s = state.all.find(x => x.c === code);
  if (!s) return;
  const d = document.getElementById('detail');
  const wasOpen = !d.hidden && d.dataset.code === code;
  d.dataset.code = code;
  document.getElementById('d-name').textContent = s.n;
  document.getElementById('d-sub').textContent = isUS()
    ? `${s.c} · ${s.x || 'US'}${s.p500 === 1 ? ' · S&P 500' : ''}${s.ndx === 1 ? ' · 나스닥 100' : ''} · 일봉 ${nf.format(s.nd || 0)}일 · 매물대 ${state.period}년` +
      (s.ld ? ` · 최근 거래 ${s.ld}` : '')
    : `${s.c} · ${mktName(s.m)}${s.k200 === 1 ? ' · 코스피200' : ''} · 일봉 ${nf.format(s.nd || 0)}일 · 매물대 ${state.period}년` +
      (s.ld ? ` · 최근 거래 ${s.ld}` : '');
  const star = document.getElementById('d-star');
  if (star) star.dataset.star = code;
  refreshStars(code);
  syncPeriodBtns();
  document.getElementById('d-body').innerHTML = detailHtml(s);
  d.hidden = false;
  document.body.style.overflow = 'hidden';
  if (!keepPos && !wasOpen) {
    const body = document.getElementById('d-body');
    if (body) body.scrollTop = 0;          // 스크롤은 #d-body 에서만 — 닫기 X 는 위에 고정
    d.querySelector('.close').focus({ preventScroll: true });
  }
  loadExtras(s);
  loadDetailHistory(s);
}

function closeDetail() {
  document.getElementById('detail').hidden = true;
  document.body.style.overflow = '';
}

/* 로스 카메론 타점 박스 — 매수 신호면 진입가 / 손절가 / 목표가(1:2)를 한 줄로 */
function camBoxHtml(s) {
  const c = camOf(s);
  if (!c) return '';
  const hasPlan = (typeof c.e === 'number' && typeof c.sl === 'number' && typeof c.t2 === 'number');
  const fmtP = v => (isUS() ? '$' + nfUSD.format(v) : nf.format(Math.round(v)) + '원');
  const rel = v => (typeof v === 'number' && c.e) ? (v / c.e - 1) * 100 : null;
  const why = c.db === 'confirmed' ? 'RSI 쌍바닥 확정'
    : (c.db === 'setup' ? 'RSI 쌍바닥 예비' : (c.dm ? '저점 다이버전스 + MACD' : 'RSI 쌍봉 과열'));
  const risk = hasPlan && c.e ? (c.e - c.sl) / c.e * 100 : 0;
  const stale = risk > 12;
  const grid = hasPlan ? `
    <div class="cam-grid">
      <div class="cam-cell"><span class="k">진입가</span><b>${fmtP(c.e)}</b><span class="sub">현재 종가</span></div>
      <div class="cam-cell sl"><span class="k">손절가</span><b>${fmtP(c.sl)}</b><span class="sub">${fmtPct(rel(c.sl))}</span></div>
      <div class="cam-cell tp"><span class="k">목표가 1:2</span><b>${fmtP(c.t2)}</b><span class="sub">${fmtPct(rel(c.t2))}</span></div>
    </div>
    <p class="cam-note">손절가는 상승 장악형 양봉의 저점(신호 무효화 가격), 목표가는 손익비 1:2입니다.` +
    (stale ? ` <b>이미 반등이 진행돼 손절폭이 ${risk.toFixed(0)}%로 벌어졌습니다 — 신호가 늦은 편입니다.</b>` : '') +
    `</p>`
    : `<p class="cam-note">지금은 매수 타점이 아니라 <b>과열 경고</b>입니다 — 분할 매도 구간으로 봅니다.</p>`;
  return `<div class="section-title">🎯 로스 카메론 타점 <span class="hint">${why}</span></div>
    <div class="cam-box ${hasPlan ? 'buy' : 'warn'}">
      <div class="cam-head">${camBadges(s, true)}</div>
      ${grid}
    </div>`;
}

function detailHtml(s) {
  const vp = vpOf(s) || {};
  const pg = pocGap(s), vg = vwapGap(s);
  const cum = cumOf(s);
  const cumTxt = cum === null ? '–' : cum;
  const P = state.period;

  /* --- 통계 카드 --- */
  const chg = (typeof s.chg === 'number') ? s.chg : null;
  const chgTag = chg === null ? ''
    : `<span class="dchg ${signCls(chg)}">${fmtChg(chg)}</span><span class="dchg-lbl">전일 대비</span>`;

  const stats = `
  <div class="price-row"><span class="big">${fmtPrice(s.p)}</span><span class="unit">${isUS() ? 'USD · 현재가' : '원 · 현재가'}</span>${chgTag}</div>
  <div class="dstats">
    <div class="dstat span2">
      <div class="k">매물대 위치 <span class="muted">· ${P}년</span></div>
      <div class="v">${posBadge(cum)}</div>
      <div class="dsub ${gapCls(pg)}">최대 매물대 대비 ${fmtPct(pg)} <span class="muted">(누적 ${cumTxt}%)</span></div>
    </div>
    <div class="dstat"><div class="k">POC (최대 매물대)</div><div class="v">${fmtPrice(vp.poc)}</div></div>
    <div class="dstat"><div class="k">시가총액</div><div class="v">${fmtCap(s.mc)}</div>
      ${isUS() ? `<div class="dsub">${usdKorean(s.mc)}</div>` : ''}</div>
    <div class="dstat"><div class="k">RSI(14) <span class="muted">· 전일 대비</span></div>
      <div class="v ${s.rsi >= 70 ? 'pos' : ''}">${s.rsi ? s.rsi.toFixed(1) : '–'}${rsiArrow(s, true)}</div>
      <div class="dsub">${typeof s.rsiDelta === 'number' ? (s.rsiDelta > 0 ? '+' : '') + s.rsiDelta.toFixed(1) : '–'}${isBounce(s) ? ' · 과매도 반등' : ''}${typeof s.volRatio20 === 'number' ? ' · ' + volBadge(s, true) : ''}</div>
    </div>
    <div class="dstat"><div class="k">${P}년 평균단가</div><div class="v">${fmtPrice(vp.vwap)}<small>${fmtPct(vg)}</small></div></div>
    <div class="dstat span2">
      <div class="k">배당수익률 <span class="muted">· ${s.dps > 0 ? (isUS() ? '최근 1년 배당' : `${s.dvy}년 배당`) : '최근 사업연도'}</span></div>
      <div class="v ${s.dy >= 3 ? 'pos' : ''}">${s.dps > 0 ? s.dy.toFixed(2) : '–'}<small>${s.dps > 0 ? '%' : ''}</small></div>
      <div class="dsub">${s.dps > 0 ? `현재가 기준${s.dy >= 3 ? ' · 고배당(3%↑)' : ''}` : '무배당'}</div>
    </div>
    <div class="dstat"><div class="k">주당배당금</div><div class="v">${s.dps > 0 ? fmtDps(s.dps) : '–'}</div>
      <div class="dsub">${s.dps > 0 ? (isUS() ? '최근 1년 합계' : `${s.dvy}년`) : '무배당'}</div></div>
  </div>`;

  /* --- 매물대 차트 --- */
  const chart = vp.bins && vp.bins.length
    ? `<div class="section-title">${P}년 매물대 <span class="hint">가로 막대 = 거래량 비중 · ${vp.bins.length}구간</span></div>
       <div class="vp">${vpSvg(s)}
         <div class="vp-legend">
           <span><i style="background:var(--cur)"></i>현재가</span>
           <span><i style="background:var(--poc)"></i>POC</span>
           <span><i style="background:var(--vwap)"></i>${P}년 평균</span>
         </div>
       </div>`
    : '';

  /* --- 재무 --- */
  const fin = s.fin && s.fin.length ? s.fin : [];
  const opSt = finState(s, 1), niSt = finState(s, 2);
  const years = fin.map(r => (s.fm && s.fm !== 12 ? `${r[0]}.${String(s.fm).padStart(2, '0')}` : `${r[0]}`));
  const finTable = fin.length ? `
    <table class="fin">
      <thead><tr><th>구분 (${isUS() ? 'USD' : '억원'})</th>${years.map(y => `<th>${y}</th>`).join('')}</tr></thead>
      <tbody>
        <tr><td>영업이익</td>${fin.map(r => `<td class="${r[1] < 0 ? 'neg' : (r[1] === null ? '' : 'pos')}">${fmtMoney(r[1])}</td>`).join('')}</tr>
        <tr><td>당기순이익</td>${fin.map(r => `<td class="${r[2] < 0 ? 'neg' : (r[2] === null ? '' : 'pos')}">${fmtMoney(r[2])}</td>`).join('')}</tr>
      </tbody>
    </table>`
    : `<p class="muted" style="font-size:13px">연간 실적 데이터가 없습니다(신규 상장·자료 미제공 등).</p>`;

  /* --- 시총 vs 영업이익×10 --- */
  const lastOp = fin.length ? fin[fin.length - 1][1] : null;
  let cmp = `<p class="muted" style="font-size:13px">최근 사업연도 영업이익이 없어 비교할 수 없습니다.</p>`;
  if (lastOp && lastOp > 0) {
    const ten = lastOp * 10;
    const max = Math.max(s.mc, ten) || 1;
    cmp = `<div class="cmp">
      <div class="cmp-row"><span class="lbl">시가총액</span>
        <div class="cmp-track"><div class="cmp-bar mc" style="width:${(s.mc / max * 100).toFixed(1)}%"></div></div>
        <span class="val">${fmtCap(s.mc)}</span></div>
      <div class="cmp-row"><span class="lbl">영업이익×10</span>
        <div class="cmp-track"><div class="cmp-bar ten" style="width:${(ten / max * 100).toFixed(1)}%"></div></div>
        <span class="val">${fmtCap(ten)}</span></div>
      <div class="cmp-note">영업이익 배수(시총÷영업이익) <b>${s.mult ? s.mult.toFixed(2) + '배' : '–'}</b> ·
        ${s.pass === 1 ? '<b>기준 통과</b> (10배 미만)' : '<b>기준 미달</b> (10배 이상)'}</div>
    </div>`;
  }

  const note = [];
  if (s.nd && s.nd < 250) note.push(`상장 1년 미만이라 매물대가 ${s.nd}거래일치만 반영됩니다.`);
  if (s.ld) note.push(`최근 거래일이 ${s.ld}로 기준일과 다릅니다(거래정지·관리종목 등).`);

  const revChips = (s.revShort || '').split('·').map(t => `<span class="rev-chip">${esc(t.trim())}</span>`).join('');
  const revBlock = (isUS() || s.revShort)
    ? `<div class="section-title">주요 수익원 · 사업 구조 <span class="hint">무엇으로 돈을 버는 회사인지</span></div>
       <div class="revbox" id="d-rev"><div class="rev-chips">${revChips}</div><p class="muted rload">사업 구조 불러오는 중…</p></div>`
    : '';

  const finHint = isUS() ? 'Yahoo Finance 연간 확정 실적(USD)' : '네이버 금융 연간 확정 실적';
  const discBlock = isUS() ? ''
    : `<div class="section-title">최근 공시 <span class="hint">네이버 금융${state.meta && state.meta.extra ? ` · 최근 ${state.meta.extra.disc}건` : ''}</span></div>
       <div class="rlist" id="d-disc"><p class="muted rload">불러오는 중…</p></div>`;
  const newsBlock = `<div class="section-title">최근 뉴스 <span class="hint">${isUS() ? 'Yahoo Finance' : '네이버 금융'}${state.meta && state.meta.extra ? ` · 최근 ${state.meta.extra.news}건` : ''}</span></div>
    <div class="rlist" id="d-news"><p class="muted rload">불러오는 중…</p></div>`;
  const links = isUS() ? usLinks(s) : krLinks(s);

  return `${stats}${camBoxHtml(s)}${revBlock}${chart}
    <div class="section-title">3년 실적 <span class="hint">${finHint}</span></div>
    <div class="fin-detail"><span class="fin-k">영업이익</span>${finBadge(opSt, '', '영업이익', 'lg')}<span class="fin-k">순이익</span>${finBadge(niSt, '', '당기순이익', 'lg')}</div>
    ${finTable}
    <div class="section-title">시가총액 vs 영업이익×10</div>
    ${cmp}
    <div class="section-title"><span class="st-title">📊 최근 이력</span> <span class="hint">성과 기록 · 날짜별 종가·RSI·매물대·거래량·통과 조건</span></div>
    <div class="hist" id="d-hist"><p class="muted rload">이력 불러오는 중…</p></div>
    ${discBlock}
    ${newsBlock}
    ${links}
    ${note.length ? `<p class="dnote">⚠ ${note.join(' ')}</p>` : ''}
    <p class="dnote">매물대는 최근 ${P}년 일별 ${isUS() ? '수정' : ''}종가·거래량을 20개 가격대로 나눈 분포입니다. 현재가 이하 누적 비중이 낮을수록 위쪽 매물이 적은 하단 구간입니다. 투자 판단 전 ${isUS() ? 'SEC 공시' : '공시'}로 다시 확인하세요.</p>`;
}

/* 개별 페이지(/stock/{CODE}/)가 있는 종목만 '📄 상세 페이지' 버튼 — data/stock_pages.json 기준 */
function pageLink(s) {
  const set = state.stockPages[state.tab];
  if (!set || !set.has(String(s.c))) return '';
  return `<a class="page" href="/stock/${encodeURIComponent(s.c)}/" target="_blank" rel="noopener"` +
    ` title="이 종목의 매물대·RSI·3년 실적·주요 수익원을 한 페이지로">📄 상세 페이지 ↗</a>`;
}

function krLinks(s) {
  return `<div class="links">
      ${pageLink(s)}
      <a class="primary" href="https://stock.naver.com/domestic/stock/${s.c}/price" target="_blank" rel="noopener">네이버 금융</a>
      <a href="https://stock.naver.com/domestic/stock/${s.c}/notice" target="_blank" rel="noopener">네이버 공시</a>
      <a href="https://dart.fss.or.kr/dsab007/main.do?option=corp&amp;textCrpNm=${encodeURIComponent(s.n)}" target="_blank" rel="noopener">DART 공시</a>
      <a href="https://stock.naver.com/domestic/stock/${s.c}/info/financial" target="_blank" rel="noopener">기업 실적 분석</a>
    </div>`;
}

/* 미국: 네이버 해외증권(확인된 종목 페이지) · Yahoo Finance · SEC EDGAR */
function naverWorldUrl(s) {
  return (s.nv && isSafeLink(s.nv)) ? s.nv : '';
}

function usLinks(s) {
  const cik = s.cik ? String(s.cik).padStart(10, '0') : '';
  const sec = cik
    ? `https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${cik}&type=&dateb=&owner=include&count=40`
    : `https://www.sec.gov/edgar/search/#/q=${encodeURIComponent(s.c)}`;
  const nvLink = s.nv
    ? `<a class="primary" href="${naverWorldUrl(s)}" target="_blank" rel="noopener">네이버 해외증권</a>` : '';
  const yahoo = `<a class="${s.nv ? '' : 'primary'}" href="https://finance.yahoo.com/quote/${encodeURIComponent(s.c)}/" target="_blank" rel="noopener">Yahoo Finance</a>`;
  return `<div class="links">
      ${pageLink(s)}
      ${nvLink}
      ${yahoo}
      <a href="${sec}" target="_blank" rel="noopener">SEC 공시</a>
      <a href="https://stockanalysis.com/stocks/${encodeURIComponent(s.c.toLowerCase())}/financials/" target="_blank" rel="noopener">재무제표</a>
    </div>`;
}

/* 매물대 SVG: 가격은 세로축, 거래량 비중은 가로 막대 */
function vpSvg(s) {
  const W = 470, H = 400;
  const L = 54, R = 74, T = 14, B = 16;
  const vp = vpOf(s) || {};
  const bins = vp.bins || [];
  const n = bins.length;
  const lo = vp.bl, hi = vp.bh;
  const P = state.period;
  const span = hi - lo || 1;
  const innerH = H - T - B;
  const innerW = W - L - R;
  const rowH = innerH / n;
  const maxShare = Math.max(...bins, 1);
  const yOf = price => T + (1 - (price - lo) / span) * innerH;
  const yBin = i => T + (n - 1 - i) * rowH;

  let g = '';
  // 가로 눈금 (5구간 가격 라벨)
  for (let i = 0; i <= n; i += 5) {
    const price = lo + span * i / n;
    const y = yOf(price);
    g += `<line x1="${L}" x2="${W - R}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" stroke="var(--chart-grid)" stroke-width="1"/>`;
    g += `<text x="${L - 6}" y="${(y + 3.5).toFixed(1)}" text-anchor="end" font-size="10" fill="var(--chart-label)">${priceLabel(price)}</text>`;
  }
  // 막대
  const pocIdx = bins.indexOf(Math.max(...bins));
  bins.forEach((share, i) => {
    const w = Math.max(1.5, share / maxShare * innerW);
    const y = yBin(i) + rowH * 0.16;
    const h = rowH * 0.68;
    const isPoc = i === pocIdx;
    g += `<rect x="${L}" y="${y.toFixed(1)}" width="${w.toFixed(1)}" height="${h.toFixed(1)}" rx="2" fill="${isPoc ? 'var(--chart-poc)' : 'var(--chart-bar)'}" opacity="${isPoc ? 0.9 : 0.5}"/>`;
    if (w > 40) {
      g += `<text x="${(L + w - 5).toFixed(1)}" y="${(y + h * 0.75).toFixed(1)}" text-anchor="end" font-size="9.5" fill="${isPoc ? 'var(--chart-poc-text)' : 'var(--chart-bar-text)'}">${share.toFixed(0)}%</text>`;
    }
  });

  // 기준선 + 오른쪽 가격 라벨
  const marks = [];
  marks.push({ price: s.p, color: 'var(--cur)', label: priceLabel(s.p) });
  if (vp.poc) marks.push({ price: vp.poc, color: 'var(--poc-mark)', label: priceLabel(vp.poc) });
  if (vp.vwap) marks.push({ price: vp.vwap, color: 'var(--vwap-mark)', label: priceLabel(vp.vwap) });

  marks.forEach(m => {
    const y = yOf(m.price);
    g += `<line x1="${L}" x2="${W - R}" y1="${y.toFixed(1)}" y2="${y.toFixed(1)}" stroke="${m.color}" stroke-width="1.5" stroke-dasharray="5 3"/>`;
  });

  // 라벨 겹침 회피: 위에서부터 12px 간격 확보
  marks.sort((a, b) => yOf(a.price) - yOf(b.price));
  let prevY = -99;
  marks.forEach(m => {
    let y = yOf(m.price);
    if (y - prevY < 12) y = prevY + 12;
    prevY = y;
    g += `<rect x="${W - R + 2}" y="${(y - 6).toFixed(1)}" width="${R - 8}" height="12" rx="2" fill="${m.color}"/>` +
      `<text x="${(W - R + 2 + (R - 8) / 2).toFixed(1)}" y="${(y + 3.6).toFixed(1)}" text-anchor="middle" font-size="9.5" fill="#fff" font-weight="700">${m.label}</text>`;
  });

  // 축
  g += `<line x1="${L}" x2="${L}" y1="${T}" y2="${H - B}" stroke="var(--line)" stroke-width="1"/>`;
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(s.n)} ${P}년 매물대 차트. 현재가 ${isUS() ? '$' + s.p : s.p + '원'}, POC ${fmtPrice(vp.poc)}, ${P}년 평균단가 ${fmtPrice(vp.vwap)}">${g}</svg>`;
}

function priceLabel(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return '–';
  if (isUS()) return v >= 1000 ? '$' + nf.format(Math.round(v)) : '$' + v.toFixed(v < 10 ? 2 : 0);
  if (v >= 10000) return Math.round(v / 10000) + '만';
  return nf.format(Math.round(v));
}

/* ---------------- 기간 전환 (1~5년) ---------------- */
function syncPeriodBtns() {
  document.querySelectorAll('.seg-btn[data-period], .seg-btn[data-dperiod]').forEach(b => {
    const p = Number(b.dataset.period || b.dataset.dperiod);
    b.classList.toggle('active', p === state.period);
  });
}

/* 목록·상세 화면의 기간 버튼을 함께 바꾸고 현재 화면을 다시 그린다 */
function setPeriod(p) {
  if (!(p >= 1 && p <= 5) || state.period === p) return;
  state.period = p;
  syncPeriodBtns();
  updatePeriodLabels();
  if (state.meta) initMeta();
  filterRows();
  const d = document.getElementById('detail');
  if (!d.hidden && d.dataset.code) openDetail(d.dataset.code, true);
}

function updatePeriodLabels() {
  const P = state.period;
  const set = (id, text) => { const el = document.getElementById(id); if (el) el.textContent = text; };
  set('lbl-cum', `${P}년 매물대 위치`);
  set('lbl-vwap', `현재가 ≤ ${P}년 평균단가`);
  set('lbl-sort-vwap', `${P}년 평균 대비 낮은 순`);
  set('lbl-th-vwap', `${P}년 평균 대비`);
  set('lbl-legend-vwap', `${P}년 평균`);
}

/* ---------------- 이벤트 ---------------- */
function isChecked(id) {
  const el = document.getElementById(id);
  return !!(el && el.checked);
}

function readFilters() {
  const f = state.filters;
  f.market = document.getElementById('f-market').value;
  f.profit = document.getElementById('f-profit').value;
  f.value = document.getElementById('f-value').checked;
  f.cum = document.getElementById('f-cum').value;
  f.vwap = document.getElementById('f-vwap').checked;
  f.div = document.getElementById('f-div').checked;
  f.bounce = document.getElementById('f-bounce').checked;
  f.vol = document.getElementById('f-vol').checked;
  f.cameron = isChecked('f-cameron');
  f.divmacd = isChecked('f-divmacd');
  f.q = document.getElementById('f-q').value;
  f.sort = document.getElementById('f-sort').value;
  f.divMin = Number(document.getElementById('f-divmin').value) || 0;
  const mn = document.getElementById('f-rsi-min').value;
  const mx = document.getElementById('f-rsi-max').value;
  f.rsiMin = mn === '' ? null : Number(mn);
  f.rsiMax = mx === '' ? null : Number(mx);
  syncChips();
}

function syncChips() {
  const f = state.filters;
  document.querySelectorAll('.chip[data-rsi]').forEach(ch => {
    const [a, b] = ch.dataset.rsi.split(',').map(Number);
    ch.classList.toggle('on', f.rsiMin === a && f.rsiMax === b);
  });
}

function activeFilterCount() {
  const f = state.filters;
  let n = 0;
  if (f.market !== 'all') n++;
  if (f.profit !== 'all') n++;
  if (f.value) n++;
  if (f.cum !== 'all') n++;
  if (f.vwap) n++;
  if (f.div) n++;
  if (f.divMin > 0) n++;
  if (f.rsiMin !== null || f.rsiMax !== null) n++;   // 배당률 조건은 '상세 조건' 안에 있다
  if (f.bounce) n++;
  if (f.vol) n++;
  if (f.cameron) n++;
  if (f.divmacd) n++;
  if (f.q.trim()) n++;
  return n;
}

function updateFilterCount() {
  const n = activeFilterCount();
  const el = document.getElementById('filter-count');
  if (el) el.textContent = n ? `${n}개 조건` : '조건 없음';
}

function setPreset(p) {
  state.preset = p;
  document.querySelectorAll('.preset').forEach(b => b.classList.toggle('active', b.dataset.preset === p));
}

function applyPreset(p, doRender = true) {
  const set = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
  const check = (id, v) => { const el = document.getElementById(id); if (el) el.checked = v; };
  if (p === 'all') {
    set('f-market', 'all'); set('f-profit', 'all'); check('f-value', false);
    set('f-cum', 'all'); check('f-vwap', false); check('f-div', false); set('f-divmin', '0');
    set('f-q', '');
    set('f-rsi-min', ''); set('f-rsi-max', '');
    check('f-bounce', false); check('f-vol', false);
    check('f-cameron', false); check('f-divmacd', false);
  } else if (p === 'cameron') {
    /* 🎯 RSI 쌍바닥 — 확정 + 예비 */
    set('f-market', 'all'); set('f-profit', 'all'); check('f-value', false);
    set('f-cum', 'all'); check('f-vwap', false); check('f-div', false); set('f-divmin', '0');
    set('f-q', ''); set('f-rsi-min', ''); set('f-rsi-max', '');
    check('f-bounce', false); check('f-vol', false);
    check('f-cameron', true); check('f-divmacd', false);
  } else if (p === 'divmacd') {
    /* 📈 다이버전스 + MACD 골든크로스 */
    set('f-market', 'all'); set('f-profit', 'all'); check('f-value', false);
    set('f-cum', 'all'); check('f-vwap', false); check('f-div', false); set('f-divmin', '0');
    set('f-q', ''); set('f-rsi-min', ''); set('f-rsi-max', '');
    check('f-bounce', false); check('f-vol', false);
    check('f-cameron', false); check('f-divmacd', true);
  } else if (p === 'bounce') {
    /* 과매도 반등: RSI≤35 이면서 전일 대비 상승 전환 */
    set('f-market', 'all'); set('f-profit', 'all'); check('f-value', false);
    set('f-cum', 'all'); check('f-vwap', false); check('f-div', false); set('f-divmin', '0');
    set('f-q', ''); set('f-rsi-min', ''); set('f-rsi-max', '');
    check('f-bounce', true); check('f-vol', false);
    check('f-cameron', false); check('f-divmacd', false);
  } else if (p === 'bottom') {
    set('f-market', 'all'); set('f-profit', 'all'); check('f-value', false);
    set('f-cum', 'low'); check('f-vwap', false); check('f-div', false); set('f-divmin', '0');
    set('f-q', '');
    set('f-rsi-min', ''); set('f-rsi-max', '35');
    check('f-bounce', false); check('f-vol', false);
    check('f-cameron', false); check('f-divmacd', false);
  } else if (p === 'mine') {
    set('f-market', 'all'); set('f-profit', 'op3'); check('f-value', true);
    set('f-cum', 'low'); check('f-vwap', true); check('f-div', false); set('f-divmin', '0');
    set('f-q', '');
    set('f-rsi-min', ''); set('f-rsi-max', '35');
    check('f-bounce', false); check('f-vol', false);
    check('f-cameron', false); check('f-divmacd', false);
  } else if (p === 'value') {
    /* 저평가 흑자주: 3년 연속 흑자 + 영업이익×10 > 시가총액 */
    set('f-market', 'all'); set('f-profit', 'op3'); check('f-value', true);
    set('f-cum', 'all'); check('f-vwap', false); check('f-div', false); set('f-divmin', '0');
    set('f-q', '');
    set('f-rsi-min', ''); set('f-rsi-max', '');
    check('f-bounce', false); check('f-vol', false);
    check('f-cameron', false); check('f-divmacd', false);
  }
  setWatchOnly(false);
  setPreset(p);
  readFilters();
  if (doRender) filterRows();
  if (window.innerWidth < 900) document.getElementById('filters').classList.add('collapsed');
  refreshFiltersToggle();
}

function initFilterToggle() {
  const box = document.getElementById('filters');
  const btn = document.getElementById('toggle-filters');
  if (!box || !btn) return;
  box.classList.add('collapsed');     // 처음에는 항상 접힌 상태 (표가 바로 보이게)
  btn.addEventListener('click', () => {
    box.classList.toggle('collapsed');
    refreshFiltersToggle();
  });
  refreshFiltersToggle();
}

function refreshFiltersToggle() {
  const box = document.getElementById('filters');
  const btn = document.getElementById('toggle-filters');
  if (!box || !btn) return;
  const open = !box.classList.contains('collapsed');
  btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  const chev = btn.querySelector('.chev');
  if (chev) chev.textContent = open ? '▲' : '▼';
  const lbl = btn.querySelector('.qb-more-lbl');
  if (lbl) lbl.textContent = open ? '상세 조건 접기' : '상세 조건';
}

function bindEvents() {
  document.querySelectorAll('.tab').forEach(btn =>
    btn.addEventListener('click', () => {
      if (btn.dataset.perf) { openPerf(); return; }
      if (document.body.dataset.view === 'perf') closePerf();
      switchTab(btn.dataset.tab);
    }));

  document.querySelectorAll('.seg-btn[data-period]').forEach(btn =>
    btn.addEventListener('click', () => setPeriod(Number(btn.dataset.period))));

  document.querySelectorAll('.preset').forEach(btn =>
    btn.addEventListener('click', () => applyPreset(btn.dataset.preset)));

  ['f-bounce', 'f-vol', 'f-cameron', 'f-divmacd'].forEach(id =>
    document.getElementById(id).addEventListener('change', () => { setPreset(''); readFilters(); filterRows(); }));

  ['f-market', 'f-profit', 'f-cum', 'f-sort', 'f-divmin'].forEach(id =>
    document.getElementById(id).addEventListener('change', () => { setPreset(''); readFilters(); filterRows(); }));
  ['f-value', 'f-vwap', 'f-div'].forEach(id =>
    document.getElementById(id).addEventListener('change', () => { setPreset(''); readFilters(); filterRows(); }));

  /* ⭐ 관심종목만 보기 */
  document.getElementById('f-watch').addEventListener('click', () => {
    setWatchOnly(!state.watchOnly);
    filterRows();
  });

  /* 별 버튼(목록·상세 공통) — 행 클릭으로 상세가 열리지 않게 먼저 처리한다 */
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-star]');
    if (!b) return;
    e.preventDefault();
    e.stopPropagation();
    toggleWatch(b.dataset.star);
  }, true);

  /* 상세 화면 안의 기간 버튼 (1~5년) */
  document.getElementById('d-period').addEventListener('click', e => {
    const b = e.target.closest('[data-dperiod]');
    if (b) setPeriod(Number(b.dataset.dperiod));
  });

  let t = null;
  document.getElementById('f-q').addEventListener('input', () => {
    clearTimeout(t); t = setTimeout(() => { setPreset(''); readFilters(); filterRows(); }, 180);
  });
  ['f-rsi-min', 'f-rsi-max'].forEach(id =>
    document.getElementById(id).addEventListener('input', () => {
      clearTimeout(t); t = setTimeout(() => { setPreset(''); readFilters(); filterRows(); }, 250);
    }));

  document.querySelectorAll('.chip[data-rsi]').forEach(ch => ch.addEventListener('click', () => {
    const [a, b] = ch.dataset.rsi.split(',');
    const mn = document.getElementById('f-rsi-min'), mx = document.getElementById('f-rsi-max');
    const on = mn.value === a && mx.value === b;
    mn.value = on ? '' : a;
    mx.value = on ? '' : b;
    setPreset(''); readFilters(); filterRows();
  }));

  document.getElementById('reset').addEventListener('click', () => applyPreset('all'));

  document.getElementById('rows').addEventListener('click', e => {
    if (e.target.closest('[data-star]')) return;
    const row = e.target.closest('.row');
    if (row) openDetail(row.dataset.code);
  });
  document.getElementById('rows').addEventListener('keydown', e => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const row = e.target.closest('.row');
    if (row) { e.preventDefault(); openDetail(row.dataset.code); }
  });

  document.getElementById('more').addEventListener('click', () => renderRows(true));

  /* 🔥 상단 매수검토 TOP 3 — 누른 종목의 상세 창을 바로 연다(클릭 기록은 GA4 이벤트로 남긴다) */
  const hookSec = document.getElementById('hook');
  if (hookSec) hookSec.addEventListener('click', e => {
    const el = e.target.closest('.hook-item[data-code]');
    if (!el) return;
    if (typeof window.gtag === 'function') {
      const rk = el.querySelector('.hook-rk');
      window.gtag('event', 'hook_click', { code: el.dataset.code, market: state.tab, rank: rk ? rk.textContent : '' });
    }
    openDetail(el.dataset.code);
  });

  document.getElementById('detail').addEventListener('click', e => {
    if (e.target.closest('[data-close]')) closeDetail();
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !document.getElementById('detail').hidden) closeDetail();
  });

  ['f-rsi-min', 'f-rsi-max'].forEach(id => {
    const el = document.getElementById(id);
    el.addEventListener('blur', () => {
      if (el.value === '') return;
      let v = Number(el.value);
      if (!Number.isFinite(v)) v = '';
      else v = Math.max(0, Math.min(100, v));
      el.value = v;
    });
  });
}

/* 시작: 국내 탭 로드 → 이벤트 연결 */
bindEvents();
/* ?view=perf · #perf 바로가기: 종목 데이터(2.5MB)를 기다리지 않고 성과 검증부터 연다 */
const PERF_DEEP = new URLSearchParams(location.search).get('view') === 'perf' || location.hash === '#perf';
/* /?code=005930&market=kr|us — 종목 페이지(/stock/...)의 '스크리너에서 열기' 링크로 들어오면 그 종목 상세 창을 바로 연다 */
const DEEP_CODE = (new URLSearchParams(location.search).get('code') || '').trim();
const DEEP_MARKET = (new URLSearchParams(location.search).get('market') || '').trim().toLowerCase();
if (PERF_DEEP) openPerf();
loadStockPages();
loadTab(DEEP_MARKET === 'us' ? 'us' : 'kr').then(() => {
  loadWatch();
  initFilterToggle();
  if (state.meta) filterRows();   // 저장된 관심종목 별 표시 반영
  updateWatchCount();
  openFromQuery();
  if (PERF_DEEP) openPerf();
}).catch(err => {
  setStatus('데이터를 불러오지 못했습니다: ' + err.message, true);
  console.error(err);
});

/* =====================================================================
   📊 성과 검증 — 매일 기록한 스냅샷으로 조건·시점별 승률과 수익률 비교
   · 데이터: data/performance.json (파이썬이 매일 갱신, 최근 20거래일)
   · 조건 계산은 서버(scripts/performance.py)가 하고 이 화면은 표시만 한다
   · 📸 지금 시점 기록: 보고 있는 목록·가격을 이 브라우저(localStorage)에 저장
   ===================================================================== */
const PERF_V = '20261207c';
const PERF_SNAP_KEY = 'krscreener.perf.snaps.v1';
const PERF_WINDOWS = [1, 3, 7, 14, 30];
const PERF_COLORS = ['#2f45d0', '#e11d48', '#0ea5e9', '#16a34a', '#f59e0b',
  '#7c3aed', '#0891b2', '#db2777', '#65a30d', '#475569', '#b45309'];
const PERF = {
  data: null,
  market: 'kr',
  sort: { key: 'avg', dir: -1 },
  date: null,
  signal: 'mine',
  trendOn: new Set(),
  loading: false
};

const perfM = () => (PERF.data ? PERF.data[PERF.market] : null);
const perfDefs = () => (perfM() && perfM().signal_defs) || [];
const perfDef = id => perfDefs().find(d => d.id === id) || { id, label: id, hint: '' };
const pctTxt = v => (v === null || v === undefined || Number.isNaN(v)) ? '–'
  : (v > 0 ? '+' : '') + v.toFixed(2) + '%';
const pctCls = v => (v === null || v === undefined) ? 'perf-dim' : (v > 0 ? 'perf-pos' : (v < 0 ? 'perf-neg' : 'perf-dim'));
const winCls = v => (v === null || v === undefined) ? 'perf-dim' : (v >= 60 ? 'perf-pos' : (v < 50 ? 'perf-neg' : ''));
const perfPrice = (v, market) => (v === null || v === undefined) ? '–'
  : (market === 'us' ? '$' + nfUSD.format(v) : nf.format(Math.round(v)));

function perfStat(vals) {
  const v = vals.filter(x => x !== null && x !== undefined && !Number.isNaN(x));
  if (!v.length) return null;
  const s = [...v].sort((a, b) => a - b);
  const n = s.length;
  const mid = n % 2 ? s[(n - 1) / 2] : (s[n / 2 - 1] + s[n / 2]) / 2;
  return {
    n,
    avg: v.reduce((a, b) => a + b, 0) / n,
    med: mid,
    win: v.filter(x => x > 0).length / n * 100,
    best: s[n - 1],
    worst: s[0]
  };
}

async function ensurePerf() {
  if (PERF.data || PERF.loading) return;
  PERF.loading = true;
  try {
    const res = await fetch(`data/performance.json?v=${PERF_V}`, { cache: 'no-cache' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    PERF.data = await res.json();
  } finally {
    PERF.loading = false;
  }
}

function openPerf() {
  document.body.dataset.view = 'perf';
  document.getElementById('perf-view').hidden = false;
  document.querySelectorAll('.tab').forEach(b => {
    const on = !!b.dataset.perf;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('[data-guide]').forEach(g => { g.hidden = true; });
  document.getElementById('app-title').textContent = '📊 성과 검증';
  document.getElementById('app-tagline').textContent = '조건·시점별 수익률과 승률 — 매일 기록한 종가 기준';
  document.getElementById('foot-note').textContent = '기록은 매일 데이터 갱신 때 자동으로 쌓입니다';
  document.title = '📊 성과 검증 · 조건·시점별 수익률과 승률';
  setStatus('성과 기록 불러오는 중…');
  ensurePerf().then(renderPerf).catch(err => {
    setStatus('성과 기록을 불러오지 못했습니다: ' + err.message, true);
    document.getElementById('perf-kpis').innerHTML =
      '<div class="perf-empty">성과 기록(performance.json)을 불러오지 못했습니다. 잠시 뒤 다시 열어 주세요.</div>';
  });
}

function closePerf() {
  delete document.body.dataset.view;
  const tab = state.tab;
  const t = TABS[tab] || TABS.kr;
  document.querySelectorAll('.tab').forEach(b => {
    const on = b.dataset.tab === tab;
    b.classList.toggle('active', on);
    b.setAttribute('aria-selected', on ? 'true' : 'false');
  });
  document.querySelectorAll('[data-guide]').forEach(g => { g.hidden = g.dataset.guide !== tab; });
  document.getElementById('app-title').textContent = t.title;
  document.getElementById('app-tagline').textContent = t.tagline;
  document.getElementById('foot-note').textContent = t.foot;
  document.title = t.title + ' · 1~5년 매물대·재무·배당·RSI';
  initMeta();
}

function renderPerf() {
  const m = perfM();
  if (!m || !m.dates || !m.dates.length) {
    setStatus('아직 성과 기록이 없습니다', true);
    document.getElementById('perf-kpis').innerHTML =
      '<div class="perf-empty">아직 기록이 없습니다. 다음 데이터 갱신 때부터 쌓입니다.</div>';
    document.getElementById('perf-summary-body').innerHTML = '';
    document.getElementById('perf-bars').innerHTML = '';
    document.getElementById('perf-trend').innerHTML = '';
    document.getElementById('perf-legend').innerHTML = '';
    document.getElementById('perf-snap-body').innerHTML = '';
    return;
  }
  const d0 = m.dates[0], dN = m.dates[m.dates.length - 1];
  setStatus(`성과 기록 ${m.as_of} · ${m.dates.length}회 (${d0}~${dN}) · 5년 매물대 기준`);
  document.getElementById('perf-sub').textContent =
    `${PERF.market === 'us' ? '미국' : '국내'} ${nf.format(m.codes.length)}종목 · 기준일 ${m.as_of} · ` +
    `최근 ${m.dates.length}회 기록(${d0}~${dN})의 종가로 계산했습니다.`;
  document.querySelectorAll('[data-perf-market]').forEach(b =>
    b.classList.toggle('active', b.dataset.perfMarket === PERF.market));
  if (PERF_HIST.market !== PERF.market) perfHistReset(PERF.market);

  if (!m.dates.includes(PERF.date)) PERF.date = dN;
  if (!perfDefs().some(d => d.id === PERF.signal)) PERF.signal = perfDefs()[0] ? perfDefs()[0].id : 'mine';

  renderPerfKpis();
  renderPerfBars();
  renderPerfSummary();
  renderPerfTrend();
  renderPerfSnapshot();
  renderPerfManual();
}

function renderPerfKpis() {
  const m = perfM();
  const rows = perfDefs().map(d => ({ def: d, s: m.summary[d.id] })).filter(r => r.s && r.s.n >= 3);
  const box = document.getElementById('perf-kpis');
  if (!rows.length) {
    box.innerHTML = '<div class="perf-empty">아직 계산할 기록이 모자랍니다(기준일이 2일 이상 필요).</div>';
    return;
  }
  // 표본이 너무 작은 조건이 1위로 올라오지 않게 20건 이상을 우선 본다
  const solid = rows.filter(r => r.s.n >= 20);
  const pool = solid.length ? solid : rows;
  const byWin = [...pool].sort((a, b) => b.s.win - a.s.win || b.s.avg - a.s.avg)[0];
  const byAvg = [...pool].sort((a, b) => b.s.avg - a.s.avg)[0];
  const byWorst = [...pool].sort((a, b) => b.s.worst - a.s.worst)[0];
  const nAll = rows.reduce((a, r) => a + r.s.n, 0);
  const kpi = (k, v, s, cls) => `<div class="perf-kpi"><div class="k">${k}</div>` +
    `<div class="v ${cls || ''}">${v}</div><div class="s">${s}</div></div>`;
  box.innerHTML =
    kpi('승률 1위 조건', esc(byWin.def.label), `승률 ${byWin.s.win.toFixed(1)}% · ${nf.format(byWin.s.n)}건`, 'perf-pos') +
    kpi('평균 수익률 1위', esc(byAvg.def.label), `평균 ${pctTxt(byAvg.s.avg)} · ${nf.format(byAvg.s.n)}건`, pctCls(byAvg.s.avg)) +
    kpi('손실이 가장 작은 조건', esc(byWorst.def.label), `최악 ${pctTxt(byWorst.s.worst)}`) +
    kpi('기록 규모', nf.format(nAll) + '건', `${m.dates.length}회 기록 · ${nf.format(m.codes.length)}종목`);
}

function renderPerfBars() {
  const m = perfM();
  const box = document.getElementById('perf-bars');
  const rows = perfDefs().map(d => ({ def: d, s: m.summary[d.id] })).filter(r => r.s && r.s.n);
  if (!rows.length) { box.innerHTML = ''; return; }
  const maxAbs = Math.max(1, ...rows.map(r => Math.abs(r.s.avg)));
  rows.sort((a, b) => b.s.avg - a.s.avg);
  const vals = rows.map(r => r.s.avg);
  const lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  const span = (hi - lo) || 1;                       // 0% 위치를 기준선으로 두고 좌우로 뻗는다
  const pos = v => (v - lo) / span * 100;
  box.innerHTML = rows.map(r => {
    const a = pos(Math.min(r.s.avg, 0));
    const b = pos(Math.max(r.s.avg, 0));
    return `<div class="perf-bar" title="${esc(r.def.hint || '')}">
      <span class="nm">${esc(r.def.label)}</span>
      <span class="track"><i class="fill ${r.s.avg >= 0 ? 'pos' : 'neg'}" style="left:${a.toFixed(2)}%;width:${Math.max(0.8, b - a).toFixed(2)}%"></i></span>
      <span class="vv ${pctCls(r.s.avg)}">${pctTxt(r.s.avg)}</span>
      <span class="ww">승률 <b>${r.s.win.toFixed(1)}%</b></span>
    </div>`;
  }).join('');
}

function renderPerfSummary() {
  const m = perfM();
  const head = document.getElementById('perf-summary-head');
  const body = document.getElementById('perf-summary-body');
  const rows = perfDefs().map(d => ({ def: d, s: m.summary[d.id] })).filter(r => r.s && r.s.n);
  if (!rows.length) {
    head.innerHTML = '';
    body.innerHTML = '<tr><td class="perf-empty">기준일이 2일 이상 쌓이면 조건별 성과가 계산됩니다.</td></tr>';
    return;
  }
  const wins = PERF_WINDOWS.filter(w => rows.some(r => r.s.w && r.s.w[String(w)]));
  const cols = [
    { key: 'n', label: '기록' },
    { key: 'win', label: '승률' },
    { key: 'avg', label: '평균' },
    { key: 'med', label: '중앙값' },
    { key: 'best', label: '최고' },
    { key: 'worst', label: '최저' },
    ...wins.map(w => ({ key: 'w' + w, label: '+' + w + '일', win: 'w' + w }))
  ];
  const sort = PERF.sort;
  head.innerHTML = '<th class="' + (sort.key === 'name' ? 'sorted' : '') + '" data-sort="name">조건</th>' +
    cols.map(c => `<th class="${sort.key === c.key ? 'sorted' : ''}" data-sort="${c.key}">${c.label}${sort.key === c.key ? (sort.dir < 0 ? ' ▼' : ' ▲') : ''}</th>`).join('');

  const val = (r, key) => {
    if (key === 'n') return r.s.n;
    if (key.startsWith('w')) { const w = r.s.w && r.s.w[key.slice(1)]; return w ? w.avg : null; }
    return r.s[key];
  };
  const sorted = [...rows].sort((a, b) => {
    if (sort.key === 'name') return a.def.label.localeCompare(b.def.label, 'ko') * sort.dir;
    const va = val(a, sort.key), vb = val(b, sort.key);
    if (va === null || va === undefined) return 1;
    if (vb === null || vb === undefined) return -1;
    return (va - vb) * sort.dir;
  });

  body.innerHTML = sorted.map(r => {
    const cells = cols.map(c => {
      if (c.key === 'n') return `<td>${nf.format(r.s.n)}</td>`;
      if (c.win) {
        const w = r.s.w && r.s.w[c.win.slice(1)];
        if (!w) return '<td class="perf-dim">–</td>';
        return `<td class="${pctCls(w.avg)}">${pctTxt(w.avg)}<div class="perf-dim" style="font-size:10.5px">${w.win.toFixed(0)}%</div></td>`;
      }
      const v = r.s[c.key];
      if (c.key === 'win') return `<td class="${winCls(v)}">${v === undefined ? '–' : v.toFixed(1) + '%'}</td>`;
      return `<td class="${c.key === 'best' ? 'perf-pos' : (c.key === 'worst' ? 'perf-neg' : pctCls(v))}">${pctTxt(v)}</td>`;
    }).join('');
    return `<tr><td class="sig"><b>${esc(r.def.label)}</b><span>${esc(r.def.hint || '')}</span></td>${cells}</tr>`;
  }).join('');

  head.querySelectorAll('th[data-sort]').forEach(th => {
    th.addEventListener('click', () => {
      const k = th.dataset.sort;
      if (PERF.sort.key === k) PERF.sort.dir *= -1;
      else PERF.sort = { key: k, dir: (k === 'name' || k === 'n') ? 1 : -1 };
      renderPerfSummary();
    });
  });
}

function renderPerfTrend() {
  const m = perfM();
  const box = document.getElementById('perf-trend');
  const legend = document.getElementById('perf-legend');
  const ids = perfDefs().map(d => d.id).filter(id => {
    const s = m.summary[id];
    return s && s.per_date && s.per_date.length > 1;
  });
  if (!ids.length) {
    box.innerHTML = '<p class="perf-empty">기준일이 3일 이상 쌓이면 시기별 비교 그래프가 그려집니다.</p>';
    legend.innerHTML = '';
    return;
  }
  const on = PERF.trendOn.size ? ids.filter(id => PERF.trendOn.has(id)) : ids.slice(0, 4);
  const dates = m.dates;
  const W = 760, H = 250, padL = 48, padR = 14, padT = 14, padB = 28;
  const series = on.map(id => ({ id, pts: m.summary[id].per_date }));
  const vals = series.flatMap(s => s.pts.map(p => p.avg));
  let lo = Math.min(0, ...vals), hi = Math.max(0, ...vals);
  if (hi - lo < 1) { hi += 1; lo -= 1; }
  const pad = (hi - lo) * 0.12;
  lo -= pad; hi += pad;
  const x = i => padL + (W - padL - padR) * (dates.length > 1 ? i / (dates.length - 1) : 0.5);
  const y = v => padT + (H - padT - padB) * (1 - (v - lo) / (hi - lo));

  let svg = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="시기별 평균 수익률">`;
  for (const v of [lo, (lo + hi) / 2, hi]) {
    svg += `<line x1="${padL}" y1="${y(v).toFixed(1)}" x2="${W - padR}" y2="${y(v).toFixed(1)}" stroke="var(--chart-grid)" stroke-width="1"/>` +
      `<text x="${padL - 6}" y="${(y(v) + 3.5).toFixed(1)}" fill="var(--chart-label)" font-size="10" text-anchor="end">${pctTxt(v)}</text>`;
  }
  svg += `<line x1="${padL}" y1="${y(0).toFixed(1)}" x2="${W - padR}" y2="${y(0).toFixed(1)}" stroke="var(--line-strong)" stroke-width="1.2"/>`;
  const step = Math.max(1, Math.ceil(dates.length / 6));
  dates.forEach((d, i) => {
    if (i % step && i !== dates.length - 1) return;
    svg += `<text x="${x(i).toFixed(1)}" y="${H - 9}" fill="var(--chart-label)" font-size="10" text-anchor="middle">${d.slice(5)}</text>`;
  });
  series.forEach(s => {
    const color = PERF_COLORS[ids.indexOf(s.id) % PERF_COLORS.length];
    const pts = s.pts.filter(p => dates.includes(p.d));
    const dstr = pts.map(p => `${x(dates.indexOf(p.d)).toFixed(1)},${y(p.avg).toFixed(1)}`).join(' ');
    svg += `<polyline fill="none" stroke="${color}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" points="${dstr}"/>`;
    pts.forEach(p => {
      svg += `<circle cx="${x(dates.indexOf(p.d)).toFixed(1)}" cy="${y(p.avg).toFixed(1)}" r="3" fill="${color}"><title>${esc(p.d)} · ${esc(perfDef(s.id).label)} · 평균 ${pctTxt(p.avg)} (${p.n}종목)</title></circle>`;
    });
  });
  svg += '</svg>';
  box.innerHTML = svg;

  legend.innerHTML = ids.map(id => {
    const color = PERF_COLORS[ids.indexOf(id) % PERF_COLORS.length];
    const on2 = on.includes(id);
    return `<button type="button" class="perf-chip ${on2 ? 'on' : ''}" data-trend="${id}" style="${on2 ? `color:${color}` : ''}">` +
      `<i class="sw"></i>${esc(perfDef(id).label)}</button>`;
  }).join('') + (PERF.trendOn.size ? '<button type="button" class="perf-chip" data-trend="__reset">전체 보기</button>' : '');
  legend.querySelectorAll('[data-trend]').forEach(b => b.addEventListener('click', () => {
    const id = b.dataset.trend;
    if (id === '__reset') { PERF.trendOn = new Set(); }
    else if (PERF.trendOn.has(id)) PERF.trendOn.delete(id);
    else PERF.trendOn.add(id);
    renderPerfTrend();
  }));
}

function perfSnapRows(m, date, sig) {
  const di = m.dates.indexOf(date);
  if (di < 0) return [];
  const idxs = (m.sets[date] || {})[sig] || [];
  const px = m.dates.map(d => m.prices[d] || []);
  const last = m.dates.length - 1;
  const out = [];
  for (const i of idxs) {
    const e = px[di][i];
    if (!e) continue;
    const r = {};
    for (const w of PERF_WINDOWS) {
      const k = di + w;
      if (k <= last && px[k][i]) r[w] = (px[k][i] / e - 1) * 100;
    }
    let cur = null, best = null, worst = null;
    for (let k = di + 1; k <= last; k++) {
      const p2 = px[k][i];
      if (!p2) continue;
      cur = (p2 / e - 1) * 100;
      if (best === null || cur > best) best = cur;
      if (worst === null || cur < worst) worst = cur;
    }
    out.push({ i, c: m.codes[i], n: m.names[i] || m.codes[i], e, cur, best, worst, r });
  }
  return out;
}

function renderPerfSnapshot() {
  const m = perfM();
  const dateSel = document.getElementById('perf-date');
  const sigSel = document.getElementById('perf-signal');
  const dates = [...m.dates].reverse();
  dateSel.innerHTML = dates.map(d =>
    `<option value="${d}">${d}${d === m.dates[m.dates.length - 1] ? ' (최신)' : ''}</option>`).join('');
  dateSel.value = PERF.date;
  sigSel.innerHTML = perfDefs().map(d => `<option value="${d.id}">${esc(d.label)}</option>`).join('');
  sigSel.value = PERF.signal;

  const rows = perfSnapRows(m, PERF.date, PERF.signal);
  const def = perfDef(PERF.signal);
  const head = document.getElementById('perf-snap-head');
  const body = document.getElementById('perf-snap-body');
  const sum = document.getElementById('perf-snap-sum');
  const wins = PERF_WINDOWS.filter(w => rows.some(r => r.r[w] !== undefined));
  head.innerHTML = '<th>종목</th><th>그날 종가</th><th>현재가</th><th>수익률</th>' +
    '<th class="opt">최고</th><th class="opt">최저</th>' + wins.map(w => `<th>+${w}일</th>`).join('');
  if (!rows.length) {
    sum.innerHTML = `<span class="perf-dim">${PERF.date} · ${esc(def.label)} — 그날 이 조건에 걸린 종목이 없습니다.</span>`;
    body.innerHTML = '<tr><td colspan="' + (6 + wins.length) + '" class="perf-empty">조건을 바꾸거나 다른 날짜를 골라 보세요.</td></tr>';
    return;
  }
  const st = perfStat(rows.map(r => r.cur));
  sum.innerHTML =
    `<span><b>${nf.format(rows.length)}</b>종목</span>` +
    (st ? `<span>평균 <b class="${pctCls(st.avg)}">${pctTxt(st.avg)}</b></span>` +
      `<span>중앙값 <b class="${pctCls(st.med)}">${pctTxt(st.med)}</b></span>` +
      `<span>승률 <b class="${winCls(st.win)}">${st.win.toFixed(1)}%</b></span>` +
      `<span>최고 <b class="perf-pos">${pctTxt(st.best)}</b></span>` +
      `<span>최저 <b class="perf-neg">${pctTxt(st.worst)}</b></span>` : '') +
    (st ? '' : '<span class="perf-dim">최신 기록일이라 아직 수익률을 잴 수 없습니다.</span>');

  const sort = document.getElementById('perf-sort').value;
  const list = [...rows].sort((a, b) => {
    if (sort === 'name') return a.n.localeCompare(b.n, 'ko');
    if (sort === 'loss') return (a.cur === null ? 1e9 : a.cur) - (b.cur === null ? 1e9 : b.cur);
    if (sort === 'price') return (b.e || 0) - (a.e || 0);
    return (b.cur === null ? -1e9 : b.cur) - (a.cur === null ? -1e9 : a.cur);
  });
  const LIMIT = 120;
  body.innerHTML = list.slice(0, LIMIT).map(r => `<tr>
    <td class="name">${esc(r.n)}<span class="code">${esc(r.c)}</span></td>
    <td>${perfPrice(r.e, m.m || PERF.market)}</td>
    <td>${perfPrice(r.cur === null ? r.e : r.e * (1 + r.cur / 100), PERF.market)}</td>
    <td class="${pctCls(r.cur)}">${pctTxt(r.cur)}</td>
    <td class="opt ${pctCls(r.best)}">${pctTxt(r.best)}</td>
    <td class="opt ${pctCls(r.worst)}">${pctTxt(r.worst)}</td>
    ${wins.map(w => `<td class="${pctCls(r.r[w])}">${pctTxt(r.r[w])}</td>`).join('')}
  </tr>`).join('') +
    (list.length > LIMIT ? `<tr><td colspan="${6 + wins.length}" class="perf-dim">${nf.format(list.length - LIMIT)}종목 더 있습니다 — 정렬을 바꿔 보세요.</td></tr>` : '');
}

/* ---------- 📸 지금 시점 기록 (localStorage) ---------- */
function loadPerfSnaps() {
  try {
    const a = JSON.parse(localStorage.getItem(PERF_SNAP_KEY) || '[]');
    return Array.isArray(a) ? a.filter(x => x && Array.isArray(x.items)) : [];
  } catch (e) { return []; }
}

function savePerfSnaps(a) {
  try { localStorage.setItem(PERF_SNAP_KEY, JSON.stringify(a.slice(0, 40))); } catch (e) { /* 저장 불가 */ }
}

function perfScreenLabel() {
  const base = { all: '전체 종목', bottom: '매물대 하단 + 과매도', mine: '내 기준 전체 통과', value: '저평가 흑자주' }[state.preset];
  const n = activeFilterCount();
  if (base) return base;
  return n ? `직접 고른 조건 ${n}개` : '화면 목록';
}

function perfSnapNow() {
  const m = perfM();
  const hint = document.getElementById('perf-snap-hint');
  if (!m) return;
  const lastDate = m.dates[m.dates.length - 1];
  let label, items, asOf, note;
  if (state.tab === PERF.market && state.rows && state.rows.length && state.cache[PERF.market]) {
    const MAXITEMS = 500;
    label = perfScreenLabel();
    asOf = (state.meta && state.meta.as_of) || lastDate;
    items = state.rows.slice(0, MAXITEMS).map(s => [s.c, s.n, s.p]).filter(x => x[2]);
    note = `${PERF.market === 'us' ? '미국' : '국내'} 탭 화면에 보이던 ${nf.format(items.length)}종목을 기록했습니다` +
      (state.rows.length > MAXITEMS ? ` (화면 목록 ${nf.format(state.rows.length)}개 중 앞에서 ${MAXITEMS}개)` : '');
  } else {
    const def = perfDef(PERF.signal);
    const idxs = (m.sets[lastDate] || {})[PERF.signal] || [];
    const px = m.prices[lastDate] || [];
    label = `성과 검증 · ${def.label}`;
    asOf = lastDate;
    items = idxs.map(i => [m.codes[i], m.names[i] || m.codes[i], px[i]]).filter(x => x[2]);
    note = `‘${def.label}’ ${nf.format(items.length)}종목을 ${lastDate} 종가로 기록했습니다`;
  }
  if (!items.length) {
    hint.textContent = '기록할 종목이 없습니다. 먼저 화면에서 조건을 골라 목록을 띄워 주세요.';
    return;
  }
  const snaps = loadPerfSnaps();
  snaps.unshift({
    id: 'snap-' + Date.now(),
    at: new Date().toISOString(),
    market: PERF.market,
    label,
    as_of: asOf,
    items
  });
  savePerfSnaps(snaps);
  hint.textContent = note + ' — 이 브라우저에만 저장됩니다.';
  renderPerfManual();
}

function renderPerfManual() {
  const m = perfM();
  const box = document.getElementById('perf-manual-list');
  const hint = document.getElementById('perf-snap-hint');
  const snaps = loadPerfSnaps();
  if (!snaps.length) {
    box.innerHTML = '<p class="perf-empty">저장한 기록이 없습니다. 사이트를 보다가 기억해 두고 싶은 목록이 있으면 <b>📸 지금 시점 기록</b>을 눌러 주세요.</p>';
    if (hint && !hint.textContent) hint.textContent = '';
    return;
  }
  const krName = { kr: '국내', us: '미국' };
  const posCache = {};
  const posOf = mk => {
    if (!posCache[mk]) {
      const d = PERF.data && PERF.data[mk];
      const map = {};
      if (d) d.codes.forEach((c, i) => { map[c] = i; });
      posCache[mk] = { map, last: d && d.dates.length ? d.dates[d.dates.length - 1] : null,
                       px: d && d.dates.length ? (d.prices[d.dates[d.dates.length - 1]] || []) : [] };
    }
    return posCache[mk];
  };
  box.innerHTML = snaps.map((s, idx) => {
    const { map: pos, last: lastDate, px } = posOf(s.market);
    const rows = s.items.map(it => {
      const i = pos[it[0]];
      const cur = (i !== undefined && px[i]) ? px[i] : null;
      return { c: it[0], n: it[1], p: it[2], cur, ret: (cur && it[2]) ? (cur / it[2] - 1) * 100 : null };
    });
    const st = perfStat(rows.map(r => r.ret));
    const sameDay = lastDate && s.as_of === lastDate;
    return `<div class="perf-snap-item">
      <div class="top">
        <div>
          <div class="lbl">${esc(s.label)}</div>
          <div class="meta">${krName[s.market] || s.market} · ${s.items.length}종목 · 기록 기준일 ${esc(s.as_of)} · 저장 ${kstStamp(s.at)}</div>
        </div>
        <div class="nums">
          ${st ? `평균 <b class="${pctCls(st.avg)}">${pctTxt(st.avg)}</b> · 승률 <b class="${winCls(st.win)}">${st.win.toFixed(0)}%</b> · 최고 <b class="perf-pos">${pctTxt(st.best)}</b>` : '<span class="perf-dim">비교할 뒤 기록이 아직 없습니다</span>'}
        </div>
        <button type="button" class="perf-btn sm" data-del="${esc(s.id)}">삭제</button>
      </div>
      ${st ? `<div class="meta" style="margin-top:3px">${lastDate} 종가 대비${sameDay ? ' (기록한 날과 같은 날이라 아직 0%)' : ''}</div>` : ''}
      <details style="margin-top:6px"><summary class="perf-dim" style="font-size:12px;cursor:pointer">${s.items.length}종목 보기</summary>
        <div class="perf-table-wrap"><table class="perf-table perf-snap" style="min-width:420px">
          <thead><tr><th>종목</th><th>기록가</th><th>지금</th><th>수익률</th></tr></thead>
          <tbody>${[...rows].sort((a, b) => (b.ret === null ? -1e9 : b.ret) - (a.ret === null ? -1e9 : a.ret)).slice(0, 60).map(r =>
            `<tr><td class="name">${esc(r.n)}<span class="code">${esc(r.c)}</span></td>` +
            `<td>${perfPrice(r.p, s.market)}</td><td>${perfPrice(r.cur, s.market)}</td>` +
            `<td class="${pctCls(r.ret)}">${pctTxt(r.ret)}</td></tr>`).join('')}</tbody>
        </table></div>
      </details>
    </div>`;
  }).join('') + (snaps.length > 1 ? '<div style="margin-top:4px"><button type="button" class="perf-btn sm" id="perf-snap-clear">저장한 기록 모두 지우기</button></div>' : '');

  box.querySelectorAll('[data-del]').forEach(b => b.addEventListener('click', () => {
    const id = b.dataset.del;
    savePerfSnaps(loadPerfSnaps().filter(x => x.id !== id));
    renderPerfManual();
  }));
  const clear = document.getElementById('perf-snap-clear');
  if (clear) clear.addEventListener('click', () => {
    if (!confirm('저장한 시점 기록을 모두 지울까요? 되돌릴 수 없습니다.')) return;
    savePerfSnaps([]);
    renderPerfManual();
  });
}

/* ---------- 🔎 종목별 이력 검색 (history/ 기반) ---------- */
const PERF_HIST = { q: '', code: null, market: null, timer: null };

async function perfHistSearch() {
  const hits = document.getElementById('perf-hist-hits');
  if (!hits) return;
  const q = PERF_HIST.q.trim().toLowerCase();
  if (!q) {
    hits.innerHTML = '';
    return;
  }
  let names;
  try {
    names = await loadHistNames(PERF.market);
  } catch (err) {
    hits.innerHTML = '<p class="perf-empty">종목 목록을 불러오지 못했습니다.</p>';
    return;
  }
  const found = Object.entries(names)
    .filter(([c, n]) => String(n).toLowerCase().includes(q) || c.toLowerCase().startsWith(q))
    .slice(0, 12);
  if (!found.length) {
    hits.innerHTML = `<p class="perf-empty">'${esc(PERF_HIST.q)}'에 맞는 ${PERF.market === 'us' ? '미국' : '국내'} 종목이 없습니다.</p>`;
    return;
  }
  hits.innerHTML = found.map(([c, n]) =>
    `<button type="button" class="ph-hit${PERF_HIST.code === c ? ' on' : ''}" data-hist-code="${esc(c)}">` +
    `<b>${esc(n)}</b><span>${esc(c)}</span></button>`).join('');
  hits.querySelectorAll('[data-hist-code]').forEach(b =>
    b.addEventListener('click', () => perfHistShow(b.dataset.histCode)));
}

async function perfHistShow(code) {
  PERF_HIST.code = code;
  document.querySelectorAll('[data-hist-code]').forEach(b =>
    b.classList.toggle('on', b.dataset.histCode === code));
  const out = document.getElementById('perf-hist-out');
  if (!out) return;
  out.innerHTML = '<p class="perf-empty">이력 불러오는 중…</p>';
  try {
    const [names, dates] = await Promise.all([loadHistNames(PERF.market), loadHistFiles(PERF.market)]);
    const rows = histSeries(PERF.market, code, dates);
    out.innerHTML = `<div class="perf-hist-head"><b>${esc(names[code] || code)}</b>` +
      `<span class="perf-dim">${esc(code)} · 최근 ${rows.length}회 기록</span></div>` +
      histTable(rows, PERF.market);
  } catch (err) {
    out.innerHTML = '<p class="perf-empty">이력을 불러오지 못했습니다.</p>';
  }
}

function perfHistReset(market) {
  PERF_HIST.market = market;
  PERF_HIST.code = null;
  PERF_HIST.q = '';
  const q = document.getElementById('perf-hist-q');
  if (q) q.value = '';
  const hits = document.getElementById('perf-hist-hits');
  if (hits) hits.innerHTML = '';
  const out = document.getElementById('perf-hist-out');
  if (out) out.innerHTML = '<p class="perf-empty">위에서 종목을 검색해 고르면 날짜별 이력이 나옵니다.</p>';
}

function bindPerfEvents() {
  document.querySelectorAll('[data-perf-market]').forEach(b => b.addEventListener('click', () => {
    if (PERF.market === b.dataset.perfMarket) return;
    PERF.market = b.dataset.perfMarket;
    PERF.trendOn = new Set();
    PERF.date = null;
    perfHistReset(PERF.market);
    if (PERF.data) renderPerf();
  }));
  document.getElementById('perf-date').addEventListener('change', e => {
    PERF.date = e.target.value;
    renderPerfSnapshot();
  });
  document.getElementById('perf-signal').addEventListener('change', e => {
    PERF.signal = e.target.value;
    renderPerfSnapshot();
  });
  document.getElementById('perf-sort').addEventListener('change', renderPerfSnapshot);
  document.getElementById('perf-snap-now').addEventListener('click', perfSnapNow);
  const hq = document.getElementById('perf-hist-q');
  if (hq) hq.addEventListener('input', () => {
    PERF_HIST.q = hq.value;
    clearTimeout(PERF_HIST.timer);
    PERF_HIST.timer = setTimeout(perfHistSearch, 200);
  });
}

bindPerfEvents();
