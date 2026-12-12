# Phase 2 검증 보고서: 결정론적 계산 엔진

2026-12-12 · 브랜치 `feat/phase2-engine`

## 결과

| 항목 | 결과 |
| --- | --- |
| 테스트 | 257개 통과, 0개 실패, live 2개는 기본 실행에서 제외 |
| 커버리지 (branch 포함) | 전체 94.8% (기준 80%), engine/ 모듈 96~100% |
| ruff (lint·format) | 통과 |
| mypy --strict | 통과 (34개 파일) |
| 함수 길이 | 모든 함수 50줄 미만 |

## 모듈과 공식

| 모듈 | 핵심 |
| --- | --- |
| `engine/fundamentals.py` | GP 마진 추세·가격 결정력, 영업레버리지, 유동비율, 재고 누적(2기 연속), 매출/PP&E, 순현금, 이익잉여금 |
| `engine/cashflow.py` | FCF = CFO − CapEx, CFO 선행 흑자 전환, 월 Burn Rate(최근 4분기), 캐시 런웨이 |
| `engine/estimates.py` | 예상 영업이익 = 매출 × GP 마진 − 판관비·R&D, Forward EPS = 순이익 ÷ 희석 주식수, 3시나리오 |
| `engine/dilution.py` | 희석률(%), 완전 희석 주식수, 자사주 실효성, 생존형 증자(12개월 2회 이상 + 런웨이 12개월 미만) |
| `engine/peakout.py` | 피크아웃 5단계, 턴어라운드 6단계 |
| `engine/valuation.py` | Forward PER / Forward PSR / PBR / EV/EBITDA, 보수적 멀티플(피어·5년 평균 중 낮은 값), Forward·Trailing 혼용 거부 |
| `engine/dcf.py` | 5년 FCF + 영구성장 터미널, 안전마진 20% 판정 |
| `engine/sensitivity.py` | EPS 3시나리오 × 금리 ±100bp = 9칸 적정가 |
| `engine/position_sizing.py` | 투자 상한 = 감당 손실액 ÷ 가정 하락률, 유형별 비중 한도, 현금 20% 하한 |
| `engine/technicals.py` | 월·주·일봉 추세, 지지·저항, 피보나치, 스토캐스틱 80/20, 다이버전스, 돌파 후 5일 유지 |
| `engine/decision_rules.py` | 펀더멘탈 80 : 차트 20, 4대 충돌 규칙 우선순위 |
| `io/` | yfinance, SEC EDGAR(미국), OpenDART(한국), 환율 환산, 캐시·보고서 저장 |
| `cli/main.py` | `python -m advisor <명령>` → JSON, `validate-report`로 근거 경로 검증 |

## 설계 문서와 달라진 점

- 재무제표 수치는 `Decimal`이 아니라 `float`로 다룹니다. 비율 계산이 대부분이고 원천 데이터가 이미 반올림된 값이기 때문입니다. 계좌 금액(원화)은 계획대로 `Decimal`입니다.
- 한국 종목 지원을 위해 `io/dart_source.py`, `io/fx.py`를 추가했습니다.
- 가이던스와 마진 전망은 yfinance가 주지 않으므로 `fetch --overrides <json>`으로 에이전트가 공시를 읽고 입력합니다. 입력하지 않으면 해당 피크아웃 항목은 `unknown`입니다.

## 확인하지 못한 것

- 이 개발 환경의 네트워크는 Yahoo Finance·SEC·DART 호스트를 허용하지 않아 실제 데이터 호출(`pytest -m live`)은 실행하지 못했습니다. 외부 호출은 모두 가짜 응답으로 검증했으며, 실제 호출 확인은 Phase 4에서 로컬 환경으로 진행합니다.

## 커버리지 상세 (100% 파일 제외)

```text
src/advisor/__main__.py                     2      2      0      0     0%   1-3
src/advisor/cli/main.py                   186     14     26      4    90%   57, 61, 77, 131, 180-182, 196-201, 210, 290-291
src/advisor/config.py                      31      2      4      2    89%   28, 33
src/advisor/engine/cashflow.py             48      1     12      1    97%   52
src/advisor/engine/dcf.py                  35      2      6      2    90%   27, 34
src/advisor/engine/fundamentals.py         71      1     22      1    98%   79
src/advisor/engine/peakout.py              75      1     24      1    98%   88
src/advisor/engine/position_sizing.py      43      1     12      1    96%   57
src/advisor/engine/technicals.py          143      3     50      3    97%   42, 100, 144
src/advisor/engine/valuation.py           104      2     34      3    96%   88->90, 127, 172
src/advisor/io/cache.py                    24      2      4      0    93%   35-36
src/advisor/io/dart_source.py              60      4     16      2    92%   40-41, 65, 89
src/advisor/io/edgar_source.py             37      0      4      1    98%   64->63
src/advisor/io/http.py                     41      7     10      1    80%   28->39, 31-35, 54-55
src/advisor/io/report_store.py             21      2      2      0    91%   23-24
src/advisor/io/yfinance_source.py         124     23     40      3    83%   87-88, 97, 188-189, 213, 216-219, 222, 225, 228, 231, 236-240, 244-247
src/advisor/schemas/account.py             37      1      6      1    95%   40
src/advisor/schemas/filings.py             22      1      2      1    92%   32
src/advisor/schemas/reports.py             67      1      4      0    99%   93
TOTAL                                    1671     70    338     27    95%
```
