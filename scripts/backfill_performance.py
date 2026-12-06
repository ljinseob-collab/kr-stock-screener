"""저장소 커밋 이력에서 매물대 스크리너 과거 스냅샷을 복원해 성과 기록을 만든다.

`scripts/update_data.py` / `update_us_data.py` 는 앞으로 매일 기록을 덧붙이지만,
사이트를 처음 만든 2026-11-25 이후의 이력은 이미 `docs/data/stocks.json` ·
`docs/data/us_stocks.json` 커밋으로 남아 있다. 이 스크립트는 full history 로 클론한
저장소에서 그 커밋들을 날짜별로 하나씩(그날의 마지막 커밋) 읽어

    docs/data/history/{kr|us}/{YYYY-MM}/{YYYY-MM-DD}.json   (원본 기록)
    docs/data/performance.json                              (요약·집계)

을 만든다. 한 번만 돌리면 되고, 여러 번 돌려도 같은 날짜 기록을 다시 쓸 뿐이다.

사용:
    python scripts/backfill_performance.py            # 전체 복원
    python scripts/backfill_performance.py --dry-run  # 어떤 날짜를 복원할지 미리 보기
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS_DIR = os.path.join(BASE_DIR, "docs", "data")

TARGETS = [("kr", "docs/data/stocks.json", "docs/data/extras", 16),
           ("us", "docs/data/us_stocks.json", "docs/data/us_extras", 16)]


def git(*args: str, binary: bool = False):
    r = subprocess.run(["git", "-C", BASE_DIR] + list(args), capture_output=True,
                       text=not binary)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 실패: {r.stderr if not binary else r.stderr.decode(errors='ignore')}")
    return r.stdout


def commits_for(path: str) -> List[str]:
    out = git("log", "--format=%H", "--", path).strip()
    return [x for x in out.splitlines() if x]


def snapshot_dates(path: str, log) -> List[Dict[str, Any]]:
    """as_of 날짜별로 그날의 마지막 커밋 하나씩. (최신 커밋이 그날의 확정 데이터)"""
    by_date: Dict[str, str] = {}
    for rev in commits_for(path):          # 최신 → 과거
        try:
            raw = git("show", f"{rev}:{path}", binary=True)
            meta = json.loads(raw).get("meta") or {}
        except Exception as exc:  # noqa: BLE001 - 커밋 하나가 깨져도 나머지는 진행
            log(f"  ! {rev[:8]} 읽기 실패: {exc}")
            continue
        as_of = meta.get("as_of")
        if not as_of:
            continue
        by_date.setdefault(as_of, rev)     # 최신 커밋만 남긴다
    return [{"as_of": d, "rev": rev} for d, rev in sorted(by_date.items())]


def load_extras(prefix: str, rev: str, shards: int) -> Dict[str, Dict[str, Any]]:
    out: Dict[str, Dict[str, Any]] = {}
    for i in range(shards):
        try:
            data = json.loads(git("show", f"{rev}:{prefix}/{i}.json", binary=True))
        except Exception:  # noqa: BLE001 - 그 시점에 없는 샤드는 건너뛴다
            continue
        if isinstance(data, dict):
            out.update(data)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="커밋 이력에서 성과 기록 복원")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    def log(msg: str) -> None:
        if not args.quiet:
            print(msg, flush=True)

    sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))
    import performance  # noqa: E402

    total = 0
    for market, path, extra_prefix, shards in TARGETS:
        dates = snapshot_dates(path, log)
        log(f"[{market}] 복원 대상 {len(dates)}일: " + ", ".join(d["as_of"] for d in dates))
        if args.dry_run:
            continue
        for item in dates:
            as_of, rev = item["as_of"], item["rev"]
            data = json.loads(git("show", f"{rev}:{path}", binary=True))
            stocks = data.get("stocks") or []
            meta = data.get("meta") or {}
            extras = load_extras(extra_prefix, rev, shards) if market == "kr" else None
            performance.record(market, stocks, as_of,
                               generated_at=str(meta.get("generated_at") or as_of + "T00:00:00"),
                               docs_dir=DOCS_DIR, extras=extras, log=log)
            total += 1
    if not args.dry_run:
        log(f"복원 완료: {total}일")
    return 0


if __name__ == "__main__":
    sys.exit(main())
