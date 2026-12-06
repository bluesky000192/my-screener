"""주가 파일 캐시. data/prices/{code}.csv 를 먼저 쓰고 모자란 기간만 FinanceDataReader 에서 받는다."""
import json
import os
import sys
from datetime import date, timedelta
from pathlib import Path

try:
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:
    pass

import pandas as pd
import FinanceDataReader as fdr

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
PRICES = DATA / "prices"
COVER = PRICES / "_coverage.json"   # 종목별로 '여기부터 받아 봤다'는 시작일 (신규 상장 종목을 매번 다시 받지 않도록)
HIST_START = date(2015, 6, 1)        # 10년 시험 + 1년 준비 기간


def _cover():
    return json.loads(COVER.read_text()) if COVER.exists() else {}


def _save_cover(c):
    COVER.write_text(json.dumps(c, indent=0, sort_keys=True))


def _fetch(code, start, end):
    df = fdr.DataReader(code, start.isoformat(), end.isoformat())
    df.index.name = "Date"
    return df


def load_history(code, end, start=HIST_START, offline=False, cover=None):
    """start~end 주가. 파일에 없는 앞/뒤 기간만 받는다. cover 를 넘기면 호출자가 저장한다."""
    PRICES.mkdir(parents=True, exist_ok=True)
    f = PRICES / f"{code}.csv"
    own_cover = cover is None
    cover = _cover() if own_cover else cover
    df = pd.read_csv(f, parse_dates=["Date"], index_col="Date") if f.exists() else None
    if not offline:
        parts = [] if df is None else [df]
        asked = cover.get(code)
        if df is None or asked is None or date.fromisoformat(asked) > start:
            first = end + timedelta(days=1) if df is None else df.index[0].date()
            if first > start:
                parts.insert(0, _fetch(code, start, first - timedelta(days=1)))
            cover[code] = start.isoformat()
        if df is not None and df.index[-1].date() < end:
            parts.append(_fetch(code, df.index[-1].date() + timedelta(days=1), end))
        if parts:
            new = pd.concat([p for p in parts if len(p)]) if any(len(p) for p in parts) else parts[0]
            new = new[~new.index.duplicated(keep="last")].sort_index()
            if df is None or len(new) != len(df) or new.index[-1] != df.index[-1]:
                new.to_csv(f)
            df = new
        if own_cover:
            _save_cover(cover)
    if df is None:
        return None
    return df[(df.index.date >= start) & (df.index.date <= end)]


def load_many(codes, end, start=HIST_START, offline=False, workers=4):
    """여러 종목. {code: DataFrame}. 실패한 종목은 빠지고 stderr 에 남긴다."""
    from concurrent.futures import ThreadPoolExecutor
    cover = _cover()
    out = {}

    def one(c):
        try:
            return c, load_history(c, end, start, offline, cover)
        except Exception as e:
            print("주가 실패", c, e, file=sys.stderr)
            return c, None

    with ThreadPoolExecutor(workers) as ex:
        for i, (c, df) in enumerate(ex.map(one, codes), 1):
            if df is not None and len(df):
                out[c] = df
            if i % 100 == 0:
                print(f"  주가 {i}/{len(codes)}", file=sys.stderr)
    if not offline:
        _save_cover(cover)
    return out
