"""코스피 시가총액 상위 200 종목 스크리너.

조건: 52주 최고가 대비 10% 이내 · 20일 평균 위 · RS 80 이상
데이터:
  - 주가, 상장주식수: FinanceDataReader  -> data/ 에 저장, 다음 실행 때 파일 먼저 사용
  - RS 점수, RS 종가: 달리나음 RS 사이트 공개 페이지(최신 코스피 상대강도 글)

실행:  .venv/bin/python screener.py            (캐시 우선, 모자란 날짜만 받음)
       .venv/bin/python screener.py --offline  (네트워크 없이 저장된 파일만 사용)
결과:  index.html
"""
import html
import json
import os
import re
import sys
import urllib.request
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from html.parser import HTMLParser
from pathlib import Path

# python.org 의 macOS 파이썬은 기본 인증서가 없어서 certifi 번들을 쓴다.
try:
    import certifi
    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
except ImportError:
    pass

import pandas as pd
import FinanceDataReader as fdr

from data_store import load_history
from report_bt import render_backtest

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
RS_BASE = "https://dalinaum.github.io"
RS_HOME = RS_BASE + "/rs/"
FDR_URL = "https://github.com/FinanceData/FinanceDataReader"

TOP_N = 200
NEAR_HIGH_PCT = 10.0   # 52주 최고가 대비 하락폭 한도(%)
SMA_DAYS = 20
RS_MIN = 80
WEEKS52_DAYS = 252     # 52주 ≈ 252 거래일

OFFLINE = "--offline" in sys.argv
KST = ZoneInfo("Asia/Seoul")


def today_kst():
    return datetime.now(KST).date()


def log(*a):
    print(*a, file=sys.stderr)


def http_get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (personal screener)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8")


# ---------------------------------------------------------------- RS 점수
class _TableParser(HTMLParser):
    """페이지의 첫 번째 표(코스피 상대강도)만 행 단위로 읽는다."""

    def __init__(self):
        super().__init__()
        self.tables, self.depth, self.row, self.cell = [], 0, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.depth += 1
            self.tables.append([])
        elif tag == "tr" and self.depth:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = ""

    def handle_endtag(self, tag):
        if tag == "table":
            self.depth -= 1
        elif tag == "tr" and self.row is not None:
            if self.row:
                self.tables[-1].append(self.row)
            self.row = None
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(self.cell.strip())
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell += data


def _num(s):
    s = s.replace(",", "").strip()
    return float(s) if s else None


def latest_rs_url():
    home = http_get(RS_HOME)
    m = re.search(r'href="(/rs/rs/(\d{4})/(\d{2})/(\d{2})/kospi-rs\.html)"', home)
    if not m:
        raise RuntimeError("RS 사이트 첫 화면에서 코스피 상대강도 글을 찾지 못했습니다.")
    return RS_BASE + m.group(1), date(int(m.group(2)), int(m.group(3)), int(m.group(4)))


def load_rs():
    """가장 최근 코스피 RS 표. 이미 저장된 날짜면 파일을 쓴다."""
    DATA.mkdir(exist_ok=True)
    cached = sorted(DATA.glob("rs_kospi_*.csv"))
    if not OFFLINE:
        try:
            url, d = latest_rs_url()
            path = DATA / f"rs_kospi_{d.isoformat()}.csv"
            if not path.exists():
                log("RS 표 받는 중:", url)
                p = _TableParser()
                p.feed(http_get(url))
                rows = p.tables[0]
                assert rows[0][:6] == ["종목코드", "이름", "1년 전", "종가", "1년 수익률", "상대강도"], rows[0]
                recs = []
                for r in rows[1:]:
                    m = re.match(r"\s*(\d+)", r[5])
                    recs.append({"Code": r[0], "Name": r[1], "RSClose": _num(r[3]),
                                 "Ret1Y": r[4], "RS": int(m.group(1)) if m else None})
                df = pd.DataFrame(recs)
                df.attrs["url"] = url
                df.to_csv(path, index=False)
                (DATA / f"rs_kospi_{d.isoformat()}.url").write_text(url)
            cached = sorted(DATA.glob("rs_kospi_*.csv"))
        except Exception as e:  # 네트워크 문제면 저장된 파일로 진행
            log("RS 최신 확인 실패, 저장된 파일 사용:", e)
    if not cached:
        raise RuntimeError("RS 데이터가 없습니다. 네트워크 연결 후 다시 실행하세요.")
    path = cached[-1]
    d = date.fromisoformat(path.stem.replace("rs_kospi_", ""))
    url_file = path.with_suffix(".url")
    url = url_file.read_text().strip() if url_file.exists() else RS_HOME
    df = pd.read_csv(path, dtype={"Code": str})
    return df, d, url


# ---------------------------------------------------------------- 상장 목록
def load_listing(asof):
    """StockListing('KOSPI'). RS 기준일 이후에 받은 파일이 있으면 그대로 쓴다."""
    files = sorted(DATA.glob("kospi_listing_*.csv"))
    fresh = [f for f in files if date.fromisoformat(f.stem.replace("kospi_listing_", "")) > asof]
    if fresh or (OFFLINE and files):
        f = (fresh or files)[-1]
    else:
        log("FDR 상장 목록 받는 중")
        df = fdr.StockListing("KOSPI")
        f = DATA / f"kospi_listing_{today_kst().isoformat()}.csv"
        df.to_csv(f, index=False)
    got = date.fromisoformat(f.stem.replace("kospi_listing_", ""))
    return pd.read_csv(f, dtype={"Code": str}), got


# ---------------------------------------------------------------- 주가
def load_prices(code, asof):
    """data/prices/{code}.csv 를 먼저 쓰고, 모자란 날짜만 FDR 에서 받는다 (data_store.py)."""
    return load_history(code, asof, offline=OFFLINE)


# ---------------------------------------------------------------- 계산
def evaluate(px):
    px = px.dropna(subset=["Close"])
    last = px.iloc[-1]
    win = px.tail(WEEKS52_DAYS)
    high52 = float(win["High"].max())
    high52_date = win["High"].idxmax().date()
    close = float(last["Close"])
    sma = float(px["Close"].tail(SMA_DAYS).mean())
    return {
        "close": close, "close_date": px.index[-1].date().isoformat(),
        "high52": high52, "high52_date": high52_date.isoformat(),
        "from_high_pct": (close / high52 - 1) * 100,
        "sma20": sma, "vs_sma_pct": (close / sma - 1) * 100,
        "days": len(px), "win_days": len(win),
    }


def main():
    rs, rs_date, rs_url = load_rs()
    log(f"RS 기준일 {rs_date}, {len(rs)}종목")
    listing, listing_got = load_listing(rs_date)

    m = listing[["Code", "Name", "Stocks"]].merge(rs[["Code", "RSClose", "RS"]], on="Code", how="left")
    no_rs = m[m["RSClose"].isna()]
    m = m.dropna(subset=["RSClose"]).copy()
    m["Marcap"] = m["Stocks"] * m["RSClose"]
    m = m.sort_values("Marcap", ascending=False).head(TOP_N).reset_index(drop=True)
    m["Rank"] = m.index + 1

    rows, failed = [], []
    for _, r in m.iterrows():
        try:
            px = load_prices(r.Code, rs_date)
            if px is None or px.empty:
                raise RuntimeError("주가 없음")
            ev = evaluate(px)
        except Exception as e:
            log("주가 실패", r.Code, r.Name, e)
            failed.append({"code": r.Code, "name": r.Name, "err": str(e)})
            continue
        ok_high = ev["from_high_pct"] >= -NEAR_HIGH_PCT
        ok_sma = ev["close"] > ev["sma20"]
        ok_rs = r.RS >= RS_MIN
        # 아깝게 빠진 정도: 조건마다 '기준값 대비 모자란 %' (맞으면 0)
        need_high = max(0.0, (0.9 * ev["high52"] - ev["close"]) / (0.9 * ev["high52"]) * 100)
        need_sma = 0.0 if ok_sma else (ev["sma20"] - ev["close"]) / ev["sma20"] * 100
        need_rs = max(0.0, (RS_MIN - r.RS) / RS_MIN * 100)
        rows.append({
            "rank": int(r.Rank), "code": r.Code, "name": r.Name,
            "stocks": int(r.Stocks), "rs_close": float(r.RSClose), "marcap": float(r.Marcap),
            "rs": int(r.RS), **ev,
            "ok": {"high": bool(ok_high), "sma": bool(ok_sma), "rs": bool(ok_rs)},
            "n_ok": int(ok_high) + int(ok_sma) + int(ok_rs),
            "shortfall": need_high + need_sma + need_rs,
            "close_mismatch": abs(ev["close"] - float(r.RSClose)) > 0.5,
        })

    stale = [x for x in rows if x["close_date"] != rs_date.isoformat()]
    hits = [x for x in rows if x["n_ok"] == 3]
    hits.sort(key=lambda x: x["rank"])
    near = sorted([x for x in rows if x["n_ok"] < 3], key=lambda x: (-x["n_ok"], x["shortfall"]))[:3]

    meta = {
        "rs_date": rs_date.isoformat(), "rs_url": rs_url,
        "listing_got": listing_got.isoformat(),
        "built": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "n_rs": len(rs), "n_listing": len(listing),
        "no_rs": no_rs[["Code", "Name"]].to_dict("records"),
        "failed": failed, "stale": [(x["code"], x["name"], x["close_date"]) for x in stale],
        "mismatch": [(x["code"], x["name"], x["close"], x["rs_close"]) for x in rows if x["close_mismatch"]],
        "evaluated": len(rows),
    }
    (DATA / "last_result.json").write_text(json.dumps({"meta": meta, "rows": rows}, ensure_ascii=False, indent=1))
    (ROOT / "index.html").write_text(render(meta, hits, near), encoding="utf-8")
    log(f"평가 {len(rows)}종목, 통과 {len(hits)}, 실패 {len(failed)}, 날짜 불일치 {len(stale)}, 종가 불일치 {len(meta['mismatch'])}")
    log("index.html 작성 완료")


# ---------------------------------------------------------------- 화면
def won(v):
    return f"{v:,.0f}원"


def jo(v):
    return f"{v / 1e12:,.1f}조원" if v >= 1e12 else f"{v / 1e8:,.0f}억원"


def render(meta, hits, near):
    e = html.escape
    d = meta["rs_date"]
    src_px = f'<a href="{FDR_URL}">FinanceDataReader</a>'
    src_rs = f'<a href="{e(meta["rs_url"])}">달리나음 RS</a>'
    src_ls = f'<a href="{FDR_URL}">FDR 상장목록</a>'

    def src(day, s):
        return f'<span class="src">{e(day)} · {s}</span>'

    def card(x):
        ok = x["ok"]

        def mark(b):
            return '<b class="ok">✓</b>' if b else '<b class="no">✗</b>'
        return f"""
<article class="card {'pass' if x['n_ok'] == 3 else ''}">
  <header>
    <div><h2>{e(x['name'])}</h2><span class="code">{e(x['code'])}</span></div>
    <div class="rank">시총 {x['rank']}위</div>
  </header>
  <div class="price">{won(x['close'])} {src(x['close_date'] + ' 종가', src_px)}</div>
  <div class="cap">시가총액 {jo(x['marcap'])}
    <span class="src">주식수 {x['stocks']:,}주 ({meta['listing_got']} 받음 · {src_ls}) × RS표 종가 {won(x['rs_close'])} ({d} · {src_rs})</span></div>
  <ul class="conds">
    <li>{mark(ok['high'])}<div><strong>52주 최고가 10% 이내</strong>
      <span class="val">최고가 {won(x['high52'])} ({e(x['high52_date'])}) 대비 {x['from_high_pct']:+.1f}%</span>
      {src(f"{x['close_date']} 기준 최근 {x['win_days']}거래일 고가", src_px)}</div></li>
    <li>{mark(ok['sma'])}<div><strong>20일 평균 위</strong>
      <span class="val">20일 평균 {won(x['sma20'])} 대비 {x['vs_sma_pct']:+.1f}%</span>
      {src(f"{x['close_date']} 기준 최근 20거래일 종가", src_px)}</div></li>
    <li>{mark(ok['rs'])}<div><strong>RS 80점 이상</strong>
      <span class="val">RS {x['rs']}점</span>
      {src(d, src_rs)}</div></li>
  </ul>
  {'' if x['n_ok'] == 3 else f'<p class="gap">조건 {x["n_ok"]}/3 충족 · 모자란 정도 합 {x["shortfall"]:.1f}%</p>'}
</article>"""

    if hits:
        body = f'<h2 class="sec">조건에 맞는 종목 {len(hits)}개 <small>(시총 순)</small></h2><div class="grid">' + "".join(card(x) for x in hits) + "</div>"
    else:
        body = ('<h2 class="sec">조건에 맞는 종목이 없습니다</h2>'
                '<h2 class="sec">아깝게 빠진 종목</h2>'
                '<p class="note">맞은 조건 수가 많은 순, 같으면 못 미친 조건마다 &lsquo;기준값 대비 모자란 %&rsquo;(RS는 80점 대비)를 더한 값이 작은 순.</p>'
                '<div class="grid">' + "".join(card(x) for x in near) + "</div>")

    notes = []
    if meta["no_rs"]:
        names = ", ".join(f"{e(r['Name'])}({e(r['Code'])})" for r in meta["no_rs"])
        notes.append(f"RS 표에 없는 {len(meta['no_rs'])}종목은 RS 종가가 없어 시총 순위에서 뺐습니다: {names}")
    if meta["failed"]:
        notes.append("주가를 못 받아 평가에서 빠진 종목: " + ", ".join(f"{e(r['name'])}({e(r['code'])})" for r in meta["failed"]))
    if meta["stale"]:
        notes.append("마지막 주가 날짜가 RS 기준일과 다른 종목: " + ", ".join(f"{e(n)}({e(dd)})" for c, n, dd in meta["stale"]))
    if meta["mismatch"]:
        notes.append(f"FDR 종가와 RS 표 종가가 다른 종목 {len(meta['mismatch'])}개: " + ", ".join(
            f"{e(n)}({c:,.0f}/{r:,.0f})" for _, n, c, r in meta["mismatch"][:10]) + (" 외" if len(meta["mismatch"]) > 10 else ""))
    notes_html = "".join(f"<li>{n}</li>" for n in notes)

    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>코스피 상위 200 스크리너 · {d}</title>
<style>
:root {{ --bg:#f6f7f9; --fg:#1b1f24; --mut:#6a737d; --card:#fff; --line:#e3e6ea; --ok:#1a7f37; --no:#c62828; --acc:#0b57d0; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111418; --fg:#e8eaed; --mut:#9aa0a6; --card:#1b1f24; --line:#2d333b; --ok:#3fb950; --no:#f47067; --acc:#8ab4f8; }} }}
* {{ box-sizing:border-box; }}
body {{ margin:0; font:15px/1.5 -apple-system, "Apple SD Gothic Neo", "Noto Sans KR", sans-serif; background:var(--bg); color:var(--fg); }}
main {{ max-width:1100px; margin:0 auto; padding:28px 20px 60px; }}
h1 {{ font-size:24px; margin:0 0 4px; }}
a {{ color:var(--acc); }}
.sub {{ color:var(--mut); margin:0 0 16px; }}
.interp {{ background:var(--card); border:1px solid var(--line); border-radius:10px; padding:10px 14px; margin:0 0 8px; font-size:14px; }}
.interp b {{ color:var(--mut); font-weight:600; margin-right:6px; }}
.sec {{ font-size:18px; margin:28px 0 10px; }}
.sec small {{ color:var(--mut); font-weight:400; font-size:14px; }}
.note {{ color:var(--mut); font-size:13px; margin:-4px 0 12px; }}
.grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(320px, 1fr)); gap:14px; }}
.card {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px; }}
.card.pass {{ border-left:4px solid var(--ok); }}
.card header {{ display:flex; justify-content:space-between; align-items:flex-start; gap:8px; }}
.card h2 {{ font-size:18px; margin:0; display:inline; }}
.code {{ color:var(--mut); margin-left:6px; font-size:13px; }}
.rank {{ font-size:12px; color:var(--mut); border:1px solid var(--line); border-radius:999px; padding:2px 8px; white-space:nowrap; }}
.price {{ font-size:22px; font-weight:700; margin:8px 0 2px; font-variant-numeric:tabular-nums; }}
.cap {{ font-size:14px; }}
.src {{ display:block; font-size:11.5px; font-weight:400; color:var(--mut); }}
.conds {{ list-style:none; padding:0; margin:12px 0 0; border-top:1px solid var(--line); }}
.conds li {{ display:flex; gap:10px; padding:8px 0; border-bottom:1px solid var(--line); }}
.conds li > b {{ font-size:18px; width:20px; text-align:center; }}
.ok {{ color:var(--ok); }} .no {{ color:var(--no); }}
.conds strong {{ display:block; font-size:14px; }}
.val {{ display:block; font-variant-numeric:tabular-nums; }}
.gap {{ margin:10px 0 0; font-size:13px; color:var(--mut); }}
footer {{ margin-top:32px; font-size:12.5px; color:var(--mut); }}
footer ul {{ padding-left:18px; }}
</style></head>
<body><main>
<h1>코스피 시가총액 상위 {TOP_N} 스크리너</h1>
<p class="sub">기준일 {d}({"월화수목금토일"[date.fromisoformat(d).weekday()]}) 종가 · 조건: 52주 최고가 10% 이내 · 20일 평균 위 · RS 80점 이상</p>
<p class="interp"><b>해석</b>52주 최고가는 최근 252거래일 장중 고가 최고치, 20일 평균은 종가 단순평균(기준일 포함)이고 &lsquo;위&rsquo;는 종가 &gt; 평균, 시총 순위는 우선주를 별도 종목으로 셉니다.</p>
{body}
{render_backtest()}
<footer>
<p>평가 {meta['evaluated']}종목 · RS 표 {meta['n_rs']}종목({d}, {src_rs}) · FDR 상장목록 {meta['n_listing']}종목({meta['listing_got']} 받음, 상장목록의 종가·시가총액 칸은 쓰지 않음) · 화면 생성 {meta['built']}</p>
<ul>{notes_html}</ul>
</footer>
</main></body></html>"""


if __name__ == "__main__":
    main()
