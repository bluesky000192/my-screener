# 코스피 시가총액 상위 200 스크리너

조건: 52주 최고가 10% 이내 · 20일 평균 위 · RS 80점 이상 (RS: [달리나음 RS](https://dalinaum.github.io/rs/))
아래에 같은 조건의 10년 백테스트("내 전략 10년 성적표", [Backtesting.py](https://github.com/kernc/backtesting.py))가 붙어 있습니다.

## 화면 파일 (Vercel 이 그대로 보여 주는 정적 파일)
- `index.html` — 결과 화면
- `web/bt/{종목코드}.json` — 종목별 일봉과 사고판 자리 (차트가 불러옴)
- `data/last_result.json`, `data/backtest/summary.json`, `data/backtest/trades.csv` — 계산 결과

## 새 데이터로 다시 만들기 (내 컴퓨터)
```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python backtest.py      # 주가 받기(처음만 오래 걸림) → RS 계산 → 백테스트 → index.html 다시 만들기
git add -A && git commit -m "데이터 갱신" && git push   # Vercel 이 자동으로 다시 배포
```
주가 원자료(`data/prices/`)와 RS 표 사본은 저장소에 올리지 않습니다. 스크립트가 처음 실행할 때 내려받습니다.
