"""내 조건으로 10년 동안 샀다면? Backtesting.py 로 종목마다 시험하고 합친다.

사는 규칙: 그날 종가 기준 (52주 최고가 10% 이내) & (종가 > 20일 평균) & (그날 직접 계산한 RS >= 80)
          -> 다음 거래일 시가에 산다.
파는 규칙: 산 값 +10% 익절, -5% 손절, 둘 다 아니면 산 날부터 20거래일째 되는 날 시가에 판다.
비용:      사고팔 때마다 0.25% (Backtesting.py commission)
대상:      지금(RS 기준일) 시가총액 상위 200종목. RS 는 지금 코스피 상장 전 종목 안에서 순위를 매긴다.

실행:  .venv/bin/python backtest.py [--offline]
결과:  data/backtest/summary.json, web/bt/{code}.json  -> screener.py 가 화면에 붙인다.
"""
import json
import math
import sys
import warnings
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from backtesting import Backtest, Strategy

import screener as S
from data_store import load_many

warnings.filterwarnings("ignore", category=FutureWarning)
warnings.filterwarnings("ignore", message=".*bokeh.*")

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "backtest"
WEB = ROOT / "web" / "bt"

YEARS = 10
COST = 0.0025
TP, SL, HOLD = 0.10, 0.05, 20
QUARTER = 63          # 달리나음 RS 와 같은 분기 길이 (63거래일 x 4 = 252)


def log(*a):
    print(*a, file=sys.stderr)


# ---------------------------------------------------------------- RS (날마다, 그날까지의 종가만)
def rs_scores(closes: dict) -> pd.DataFrame:
    """달리나음 방식: 2*(오늘/1분기전) + (1분기전/2분기전) + (2분기전/3분기전) + (3분기전/4분기전).
    종목마다 '자기 거래일' 기준으로 63일씩 뒤로 간다. shift 는 과거만 보므로 미래 정보가 없다."""
    q = QUARTER
    cols = {}
    for code, c in closes.items():
        cols[code] = 2 * c / c.shift(q) + c.shift(q) / c.shift(2 * q) + c.shift(2 * q) / c.shift(3 * q) + c.shift(3 * q) / c.shift(4 * q)
    score = pd.DataFrame(cols).sort_index()
    rank = score.rank(axis=1)                    # 그날 점수가 있는 종목끼리만 순위
    n = score.notna().sum(axis=1)
    rs = np.floor(rank.mul(98).div(n, axis=0)) + 1
    return rs


# ---------------------------------------------------------------- 전략
class MyRule(Strategy):
    def init(self):
        pass

    def next(self):
        i = len(self.data) - 1
        for t in self.trades:
            if i - t.entry_bar >= HOLD - 1:      # 산 날 포함 20거래일을 채우면 다음 날(20거래일 뒤) 시가에 판다
                t.close()
        if self.position or self.orders:
            return
        if self.data.Signal[-1] > 0:
            o = self.data.NextOpen[-1]
            if not np.isfinite(o):
                return
            # 다음 날 시가에 시장가로 산다. 체결 즉시 체결가(=시가)의 -5% / +10% 에 손절·익절을 건다.
            # - 시장가여야 Backtesting.py 가 산 날 장중에도 손절·익절을 확인한다 (지정가면 다음 날로 미뤄짐).
            # - 체결가 기준 값은 buy() 의 가격 검사(오늘 종가 기준)를 통과 못 할 수 있어 주문 객체에 직접 넣는다.
            # - 같은 날 손절·익절이 둘 다 닿으면 라이브러리는 손절을 먼저 처리한다(보수적).
            # NextOpen 은 사는 결정에는 쓰지 않는다. 체결가를 아는 시점(시가)에 거는 주문 가격일 뿐이다.
            order = self.buy(size=0.99)
            order._replace(sl_price=o * (1 - SL), tp_price=o * (1 + TP))
            assert order.sl and order.tp


def clean(px):
    px = px[["Open", "High", "Low", "Close", "Volume"]].dropna(subset=["Close"])
    px = px[px["Close"] > 0].copy()
    for c in ("Open", "High", "Low"):
        bad = ~(px[c] > 0)
        px.loc[bad, c] = px.loc[bad, "Close"]   # 거래정지일 등 시가/고가/저가 0 -> 종가
    px["High"] = px[["Open", "High", "Low", "Close"]].max(axis=1)
    px["Low"] = px[["Open", "High", "Low", "Close"]].min(axis=1)
    return px


def signals(px, rs):
    high52 = px["High"].rolling(252, min_periods=252).max()
    sma = px["Close"].rolling(S.SMA_DAYS, min_periods=S.SMA_DAYS).mean()
    c1 = px["Close"] >= high52 * (1 - S.NEAR_HIGH_PCT / 100)
    c2 = px["Close"] > sma
    c3 = rs.reindex(px.index) >= S.RS_MIN
    return (c1 & c2 & c3).fillna(False)


def curve_stats(eq: pd.Series):
    eq = eq.dropna()
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    total = eq.iloc[-1] / eq.iloc[0] - 1
    dd = eq / eq.cummax() - 1
    yearly = eq.resample("YE").last()
    yearly = pd.concat([pd.Series([eq.iloc[0]], index=[eq.index[0]]), yearly])
    yr = (yearly.pct_change().dropna() * 100).round(1)
    return {
        "total_pct": round(total * 100, 1),
        "cagr_pct": round(((1 + total) ** (1 / years) - 1) * 100, 1),
        "mdd_pct": round(dd.min() * 100, 1),
        "mdd_date": dd.idxmin().date().isoformat(),
        "yearly": {str(k.year): v for k, v in yr.items()},
    }


def main():
    offline = "--offline" in sys.argv
    S.OFFLINE = offline
    rs_site, rs_date, rs_url = S.load_rs()
    listing, listing_got = S.load_listing(rs_date)
    end = rs_date
    start = date(end.year - YEARS, end.month, end.day)

    # 대상 200종목: 화면과 같은 방식 (주식수 x RS 표 종가)
    m = listing[["Code", "Name", "Stocks"]].merge(rs_site[["Code", "RSClose", "RS"]], on="Code")
    m["Marcap"] = m["Stocks"] * m["RSClose"]
    top = m.sort_values("Marcap", ascending=False).head(S.TOP_N).reset_index(drop=True)
    top["Rank"] = top.index + 1

    log("주가 불러오는 중 (코스피 전 종목 + 지수)")
    codes = listing["Code"].tolist()
    px_all = load_many(codes + ["KS11"], end, offline=offline)
    kospi = px_all.pop("KS11")["Close"]
    px_all = {c: clean(p) for c, p in px_all.items()}
    px_all = {c: p for c, p in px_all.items() if len(p)}

    log("RS 계산 중")
    rs = rs_scores({c: p["Close"] for c, p in px_all.items()})

    # 검증: 기준일에 직접 계산한 RS vs 사이트 RS
    mine = rs.loc[pd.Timestamp(end)].dropna().astype(int).rename("mine")
    cmp_ = rs_site.set_index("Code")["RS"].to_frame("site").join(mine, how="inner")
    rs_check = {
        "n": int(len(cmp_)),
        "same": int((cmp_.site == cmp_.mine).sum()),
        "within1": int(((cmp_.site - cmp_.mine).abs() <= 1).sum()),
        "max_diff": int((cmp_.site - cmp_.mine).abs().max()),
        "corr": round(float(cmp_.corr().iloc[0, 1]), 4),
    }
    log("RS 검증", rs_check)

    log("Backtesting.py 실행 중")
    WEB.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    per, curves, all_trades = [], {}, []
    for _, r in top.iterrows():
        px = px_all.get(r.Code)
        if px is None:
            log("주가 없음", r.Code, r.Name)
            continue
        sig = signals(px, rs[r.Code] if r.Code in rs else pd.Series(dtype=float))
        d = px.copy()
        d["Signal"] = sig.astype(float)
        d["NextOpen"] = d["Open"].shift(-1)
        d = d[(d.index.date >= start) & (d.index.date <= end)]
        if len(d) < 2:
            continue
        bt = Backtest(d, MyRule, cash=1e12, commission=COST, finalize_trades=True)
        st = bt.run()
        eq = st._equity_curve["Equity"]
        curves[r.Code] = eq / eq.iloc[0]
        tr = st._trades.copy()
        rows = []
        for _, t in tr.iterrows():
            ep, xp = float(t.EntryPrice), float(t.ExitPrice)
            if xp <= ep * (1 - SL) * (1 + 1e-9):
                why = "손절"
            elif xp >= ep * (1 + TP) * (1 - 1e-9):
                why = "익절"
            elif t.ExitTime == d.index[-1] and t.ExitBar - t.EntryBar < HOLD:
                why = "기간끝"
            else:
                why = "20일"
            ret = float(t.ReturnPct) * 100
            rows.append({"in": t.EntryTime.date().isoformat(), "out": t.ExitTime.date().isoformat(),
                         "in_px": ep, "out_px": xp, "ret": round(ret, 2), "why": why,
                         "days": int(t.ExitBar - t.EntryBar)})
            all_trades.append({"code": r.Code, "name": r.Name, **rows[-1]})
        n = len(rows)
        per.append({
            "rank": int(r.Rank), "code": r.Code, "name": r.Name,
            "first": d.index[0].date().isoformat(),
            "ret": round(float(st["Return [%]"]), 1), "trades": n,
            "win": round(sum(x["ret"] > 0 for x in rows) / n * 100, 1) if n else None,
            "exposure": round(float(st["Exposure Time [%]"]), 1),
        })
        ohlc = [[t.strftime("%Y-%m-%d"), *(round(float(v), 2) for v in row)]
                for t, row in zip(d.index, d[["Open", "High", "Low", "Close"]].values)]
        (WEB / f"{r.Code}.json").write_text(json.dumps({"code": r.Code, "name": r.Name, "ohlc": ohlc, "trades": rows},
                                                       ensure_ascii=False, separators=(",", ":")))

    # 합치기: 200종목에 돈을 똑같이 나눠 각자 굴린 합 (늦게 상장한 종목 몫은 상장 전까지 현금)
    k = kospi[(kospi.index.date >= start) & (kospi.index.date <= end)]
    idx = k.index
    eqs = pd.DataFrame({c: s.reindex(idx).ffill() for c, s in curves.items()}).fillna(1.0)
    port = eqs.mean(axis=1)
    invested = pd.DataFrame({c: (s.reindex(idx).ffill().diff().fillna(0) != 0) for c, s in curves.items()})

    tr = pd.DataFrame(all_trades)
    trade_stats = {
        "n": int(len(tr)),
        "win_pct": round(float((tr.ret > 0).mean() * 100), 1),
        "avg_pct": round(float(tr.ret.mean()), 2),
        "median_pct": round(float(tr.ret.median()), 2),
        "avg_win": round(float(tr[tr.ret > 0].ret.mean()), 2),
        "avg_loss": round(float(tr[tr.ret <= 0].ret.mean()), 2),
        "why": tr.why.value_counts().to_dict(),
        "avg_days": round(float(tr.days.mean()), 1),
        "best": tr.nlargest(3, "ret")[["name", "in", "ret"]].to_dict("records"),
        "worst": tr.nsmallest(3, "ret")[["name", "in", "ret"]].to_dict("records"),
        "per_year": tr.assign(y=tr["in"].str[:4]).groupby("y").ret.agg(["count", "mean"]).round(2).reset_index().to_dict("records"),
    }
    summary = {
        "start": idx[0].date().isoformat(), "end": idx[-1].date().isoformat(),
        "rs_date": rs_date.isoformat(), "listing_got": listing_got.isoformat(),
        "n_stocks": len(curves), "n_rs_universe": len(px_all),
        "rs_check": rs_check,
        "strategy": curve_stats(port), "kospi": curve_stats(k),
        "avg_invested_pct": round(float(invested.mean(axis=1).mean() * 100), 1),
        "trades": trade_stats,
        "per_stock": sorted(per, key=lambda x: x["rank"]),
        "curve": [[t.strftime("%Y-%m-%d"), round((p - 1) * 100, 2), round((kv / k.iloc[0] - 1) * 100, 2)]
                  for t, p, kv in zip(idx, port.values, k.values)],
    }
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    tr.to_csv(OUT / "trades.csv", index=False)
    log("전략", summary["strategy"], "\n코스피", summary["kospi"], "\n거래", {k2: v for k2, v in trade_stats.items() if k2 not in ("per_year",)},
        "\n평균 투자 비중", summary["avg_invested_pct"])
    S.main()   # 화면(index.html)에 성적표를 붙여 다시 만든다


if __name__ == "__main__":
    main()
