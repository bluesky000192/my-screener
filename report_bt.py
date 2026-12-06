"""'내 전략 10년 성적표' 화면 조각. data/backtest/summary.json (backtest.py 결과)을 읽어 HTML 을 만든다."""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SUMMARY = ROOT / "data" / "backtest" / "summary.json"
LWC = "https://unpkg.com/lightweight-charts@5.3.0/dist/lightweight-charts.standalone.production.js"
BT_URL = "https://github.com/kernc/backtesting.py"
FDR_URL = "https://github.com/FinanceData/FinanceDataReader"


def pct(v, sign=True):
    return f"{v:+.1f}%" if sign else f"{v:.1f}%"


def render_backtest():
    if not SUMMARY.exists():
        return ""
    s = json.loads(SUMMARY.read_text())
    e = html.escape
    st, ko, tr = s["strategy"], s["kospi"], s["trades"]
    period = f'{s["start"]} ~ {s["end"]}'
    src = (f'<span class="src">{period} · <a href="{FDR_URL}">FinanceDataReader</a> 주가(수정주가)로 '
           f'<a href="{BT_URL}">Backtesting.py</a> 계산</span>')
    src_k = f'<span class="src">{period} · <a href="{FDR_URL}">FinanceDataReader</a> 코스피 지수(KS11) 종가</span>'

    def cls(v):
        return "up" if v > 0 else ("down" if v < 0 else "")

    years = sorted(set(st["yearly"]) | set(ko["yearly"]))
    yr_rows = "".join(
        f'<tr><td>{y}{"*" if y in (years[0], years[-1]) else ""}</td>'
        f'<td class="{cls(st["yearly"].get(y, 0))}">{pct(st["yearly"].get(y, 0))}</td>'
        f'<td class="{cls(ko["yearly"].get(y, 0))}">{pct(ko["yearly"].get(y, 0))}</td></tr>' for y in years)

    why = tr["why"]
    gross = ((1 + tr["avg_pct"] / 100) / (1 - 0.0025) ** 2 - 1) * 100
    per = s["per_stock"]
    n_pos = sum(1 for x in per if x["ret"] > 0)
    options = "".join(
        f'<option value="{e(x["code"])}">{x["rank"]}. {e(x["name"])} — 거래 {x["trades"]}번, {pct(x["ret"])}</option>'
        for x in per)
    first = max(per, key=lambda x: x["trades"])["code"]
    curve = json.dumps(s["curve"], separators=(",", ":"))
    rc = s["rs_check"]

    return f"""
<section id="bt">
<h2 class="sec">내 전략 10년 성적표 <small>{period}</small></h2>
<p class="interp"><b>해석</b>그날 종가로 세 조건(RS는 그날까지 종가로 달리나음 방식 직접 계산)이 맞으면 다음 날 시가에 사고, 산 값 +10%·−5%에 닿으면 그 값(갭이면 시가)에, 아니면 산 날부터 20거래일 뒤 시가에 팝니다. 같은 날 둘 다 닿으면 손절로 칩니다. 성적은 200종목에 돈을 똑같이 나눠 각자 굴린 합계입니다.</p>

<div class="kpis">
  <div class="kpi"><div class="k">총수익률</div>
    <div class="v"><span class="{cls(st['total_pct'])}">{pct(st['total_pct'])}</span><small>내 전략</small></div>
    <div class="v"><span class="{cls(ko['total_pct'])}">{pct(ko['total_pct'])}</span><small>코스피 보유</small></div></div>
  <div class="kpi"><div class="k">연평균</div>
    <div class="v"><span class="{cls(st['cagr_pct'])}">{pct(st['cagr_pct'])}</span><small>내 전략</small></div>
    <div class="v"><span class="{cls(ko['cagr_pct'])}">{pct(ko['cagr_pct'])}</span><small>코스피 보유</small></div></div>
  <div class="kpi"><div class="k">최대 낙폭</div>
    <div class="v"><span class="down">{pct(st['mdd_pct'])}</span><small>내 전략 ({st['mdd_date']})</small></div>
    <div class="v"><span class="down">{pct(ko['mdd_pct'])}</span><small>코스피 ({ko['mdd_date']})</small></div></div>
</div>
<p class="srcline">내 전략: {src} 코스피: {src_k}</p>

<div class="panel">
  <div class="legend"><span class="sw s1"></span>내 전략 <span class="sw s2"></span>코스피 그냥 보유 <span class="muted">(시작일 대비 %, 코스피는 비용 없음)</span></div>
  <div id="eqchart" class="chart"></div>
  {src}
</div>

<div class="two">
  <div class="panel">
    <h3>연도별 수익률</h3>
    <table class="yr"><thead><tr><th>연도</th><th>내 전략</th><th>코스피</th></tr></thead><tbody>{yr_rows}</tbody></table>
    <span class="src">* {years[0]}년은 {s['start']}부터, {years[-1]}년은 {s['end']}까지 · {period}</span>
  </div>
  <div class="panel">
    <h3>거래 내역 요약</h3>
    <ul class="stats">
      <li><span>거래 수</span><b>{tr['n']:,}번</b></li>
      <li><span>이긴 거래</span><b>{pct(tr['win_pct'], False)}</b></li>
      <li><span>거래당 평균 (비용 포함)</span><b class="{cls(tr['avg_pct'])}">{tr['avg_pct']:+.2f}%</b></li>
      <li><span>거래당 평균 (비용 0.25%×2 빼기 전)</span><b class="{cls(gross)}">{gross:+.2f}%</b></li>
      <li><span>이긴 거래 평균 / 진 거래 평균</span><b><span class="up">{tr['avg_win']:+.2f}%</span> / <span class="down">{tr['avg_loss']:+.2f}%</span></b></li>
      <li><span>판 이유: 익절 / 손절 / 20일</span><b>{why.get('익절', 0):,} / {why.get('손절', 0):,} / {why.get('20일', 0):,}</b></li>
      <li><span>평균 보유</span><b>{tr['avg_days']}거래일</b></li>
      <li><span>평균 투자 비중</span><b>{pct(s['avg_invested_pct'], False)}</b></li>
      <li><span>수익 난 종목</span><b>{n_pos} / {len(per)}</b></li>
    </ul>
    {src}
  </div>
</div>

<div class="panel why">
  <h3>코스피와 차이가 나는 이유 (확인한 것)</h3>
  <ul>
    <li><b>비용이 수익을 넘음</b> — 비용 전 거래당 {gross:+.2f}%인데 사고팔 때 0.25%씩, 한 번에 0.5%가 빠져 {tr['avg_pct']:+.2f}%가 됩니다. {tr['n']:,}번 거래하면 이 차이가 쌓입니다.</li>
    <li><b>−5% 손절이 너무 자주 걸림</b> — 거래의 {why.get('손절', 0) / tr['n'] * 100:.0f}%가 손절, 평균 {tr['avg_days']}거래일 만에 끝납니다. 52주 신고가 근처 종목은 하루 변동이 커서 잠깐 흔들려도 손절됩니다.</li>
    <li><b>돈의 대부분이 놀았음</b> — 각 종목 몫(1/200)은 조건이 맞을 때만 투자돼 평균 {pct(s['avg_invested_pct'], False)}만 주식에 있었습니다. 반면 코스피는 이 기간 내내 100% 투자 상태입니다.</li>
    <li><b>계산 실수가 아닌지 확인</b> — 직접 계산한 RS가 {s['rs_date']} 사이트 점수와 {rc['same']}/{rc['n']}종목 똑같았고, 무작위로 고른 거래의 신호일 조건·체결가(다음 날 시가)를 원자료로 다시 맞춰 봤습니다. 산 날 장중 손절이 빠지던 처음 버전의 오류(지정가 주문 때문)는 고쳤습니다.</li>
  </ul>
</div>

<p class="bias">⚠ 지금({s['rs_date']}) 시가총액 상위 200종목만으로 과거를 시험해서, 그사이 상장폐지되거나 순위 밖으로 밀려난 종목이 빠져 실제보다 결과가 좋게 나올 수 있습니다(RS 순위도 지금 상장된 {s['n_rs_universe']}종목끼리 매겼습니다).</p>

<div class="panel">
  <h3>종목별 사고판 자리</h3>
  <label class="pick">종목 <select id="pick">{options}</select></label>
  <div class="legend"><span class="mk buy">▲</span> 산 날(시가) <span class="mk sell">▼</span> 판 날 <span class="muted">(익절·손절은 그 값, 20일은 시가 · 처음엔 최근 1년, 끌거나 휠로 이전 기간 보기 · 이유와 수익률은 아래 표)</span></div>
  <div id="pxchart" class="chart tall"></div>
  <span class="src" id="pxsrc"></span>
  <div id="trades"></div>
</div>
</section>

<style>
#bt h3 {{ font-size:15px; margin:0 0 10px; }}
.kpis {{ display:grid; grid-template-columns:repeat(3,1fr); gap:12px; }}
.kpi {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px 16px; }}
.kpi .k {{ color:var(--mut); font-size:13px; margin-bottom:6px; }}
.kpi .v {{ display:flex; align-items:baseline; gap:8px; font-variant-numeric:tabular-nums; }}
.kpi .v span {{ font-size:22px; font-weight:700; }}
.kpi .v small {{ color:var(--mut); font-size:12px; }}
.up {{ color:#d63333; }} .down {{ color:#1c6fd6; }}
@media (prefers-color-scheme: dark) {{ .up {{ color:#ff6b6b; }} .down {{ color:#5ea8ff; }} }}
.srcline {{ margin:6px 0 14px; }} .srcline .src {{ display:inline; margin-right:10px; }}
.panel {{ background:var(--card); border:1px solid var(--line); border-radius:12px; padding:16px; margin:0 0 14px; }}
.chart {{ height:300px; margin:8px 0 6px; }} .chart.tall {{ height:420px; }}
.legend {{ font-size:13px; color:var(--fg); display:flex; align-items:center; gap:6px; flex-wrap:wrap; }}
.legend .muted, .muted {{ color:var(--mut); }}
.sw {{ display:inline-block; width:14px; height:3px; border-radius:2px; margin-left:6px; }}
.sw.s1 {{ background:#e8590c; }} .sw.s2 {{ background:#868e96; }}
.mk.buy {{ color:#d63333; }} .mk.sell {{ color:#1c6fd6; margin-left:8px; }}
.two {{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }}
.yr {{ width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums; font-size:14px; }}
.yr th, .yr td {{ text-align:right; padding:4px 6px; border-bottom:1px solid var(--line); }}
.yr th:first-child, .yr td:first-child {{ text-align:left; }}
.stats {{ list-style:none; padding:0; margin:0; font-size:14px; }}
.stats li {{ display:flex; justify-content:space-between; gap:10px; padding:5px 0; border-bottom:1px solid var(--line); }}
.stats b {{ font-variant-numeric:tabular-nums; }}
.why ul {{ margin:0; padding-left:18px; font-size:14px; }} .why li {{ margin:4px 0; }}
.bias {{ font-size:13.5px; color:var(--mut); margin:0 0 14px; }}
.pick select {{ font:inherit; padding:4px 6px; margin-left:6px; max-width:100%; }}
.pick {{ display:block; margin-bottom:8px; font-size:14px; }}
#trades table {{ width:100%; border-collapse:collapse; font-size:13px; font-variant-numeric:tabular-nums; margin-top:8px; }}
#trades th, #trades td {{ padding:4px 6px; border-bottom:1px solid var(--line); text-align:right; }}
#trades th:nth-child(-n+3), #trades td:nth-child(-n+3) {{ text-align:left; }}
#trades .wrap {{ max-height:260px; overflow:auto; }}
@media (max-width:720px) {{ .kpis, .two {{ grid-template-columns:1fr; }} }}
</style>
<script src="{LWC}"></script>
<script>
(function() {{
  const LW = window.LightweightCharts;
  if (!LW) {{ document.getElementById('eqchart').textContent = '차트 라이브러리를 불러오지 못했습니다 (인터넷 연결 확인).'; return; }}
  const css = getComputedStyle(document.documentElement);
  const fg = css.getPropertyValue('--mut').trim() || '#666', line = css.getPropertyValue('--line').trim() || '#ddd';
  const base = {{ layout: {{ background: {{ color: 'transparent' }}, textColor: fg, fontSize: 11 }},
    grid: {{ vertLines: {{ color: line }}, horzLines: {{ color: line }} }},
    rightPriceScale: {{ borderColor: line }}, timeScale: {{ borderColor: line, minBarSpacing: 0.05 }}, autoSize: true,
    localization: {{ locale: 'ko-KR' }} }};
  const pctFmt = {{ type: 'custom', formatter: v => (v > 0 ? '+' : '') + v.toFixed(1) + '%', minMove: 0.1 }};

  // 1) 누적 수익률
  const curve = {curve};
  const ec = LW.createChart(document.getElementById('eqchart'), base);
  const sKo = ec.addSeries(LW.LineSeries, {{ color: '#868e96', lineWidth: 2, priceFormat: pctFmt, title: '코스피' }});
  const sMe = ec.addSeries(LW.LineSeries, {{ color: '#e8590c', lineWidth: 2, priceFormat: pctFmt, title: '내 전략' }});
  sKo.setData(curve.map(r => ({{ time: r[0], value: r[2] }})));
  sMe.setData(curve.map(r => ({{ time: r[0], value: r[1] }})));
  ec.timeScale().fitContent();

  // 2) 종목 차트
  const pc = LW.createChart(document.getElementById('pxchart'), base);
  const candle = pc.addSeries(LW.CandlestickSeries, {{ upColor: '#d63333', borderUpColor: '#d63333', wickUpColor: '#d63333',
    downColor: '#1c6fd6', borderDownColor: '#1c6fd6', wickDownColor: '#1c6fd6',
    priceFormat: {{ type: 'price', precision: 0, minMove: 1 }} }});
  const markers = LW.createSeriesMarkers(candle, []);
  const sel = document.getElementById('pick');
  const esc = s => String(s).replace(/[&<>"]/g, c => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}})[c]);
  async function show(code) {{
    const r = await fetch('web/bt/' + code + '.json');
    if (!r.ok) {{ document.getElementById('pxsrc').textContent = '차트 데이터를 찾지 못했습니다: ' + code; return; }}
    const d = await r.json();
    candle.setData(d.ohlc.map(x => ({{ time: x[0], open: x[1], high: x[2], low: x[3], close: x[4] }})));
    const m = [];
    for (const t of d.trades) {{
      m.push({{ time: t.in, position: 'belowBar', color: '#d63333', shape: 'arrowUp', text: '▲' }});
      m.push({{ time: t.out, position: 'aboveBar', color: '#1c6fd6', shape: 'arrowDown', text: '▼' }});
    }}
    m.sort((a, b) => a.time < b.time ? -1 : a.time > b.time ? 1 : 0);
    markers.setMarkers(m);
    const n = d.ohlc.length;   // 처음엔 최근 1년만 크게 보여 준다 (왼쪽으로 끌면 이전 거래)
    if (n > 260) pc.timeScale().setVisibleLogicalRange({{ from: n - 250, to: n + 3 }}); else pc.timeScale().fitContent();
    const first = d.ohlc.length ? d.ohlc[0][0] : '';
    document.getElementById('pxsrc').innerHTML = first + ' ~ {s['end']} 일봉 · <a href="{FDR_URL}">FinanceDataReader</a> 수정주가 · 사고판 자리 <a href="{BT_URL}">Backtesting.py</a>';
    const rows = d.trades.slice().reverse().map(t =>
      `<tr><td>${{t.in}}</td><td>${{t.out}}</td><td>${{esc(t.why)}}</td><td>${{t.days ? t.days + '일' : '당일'}}</td><td class="${{t.ret > 0 ? 'up' : 'down'}}">${{t.ret > 0 ? '+' : ''}}${{t.ret.toFixed(2)}}%</td></tr>`).join('');
    document.getElementById('trades').innerHTML = d.trades.length
      ? `<div class="wrap"><table><thead><tr><th>산 날</th><th>판 날</th><th>이유</th><th>보유</th><th>수익률(비용 포함)</th></tr></thead><tbody>${{rows}}</tbody></table></div>`
      : '<p class="muted">이 기간에 조건이 맞은 날이 없어 거래가 없습니다.</p>';
  }}
  sel.addEventListener('change', () => show(sel.value));
  sel.value = '{first}';
  show(sel.value);
}})();
</script>"""
