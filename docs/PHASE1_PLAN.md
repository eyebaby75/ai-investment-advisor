# AI 투자 자문회사 Phase 1 설계 계획

2026-12-12 · 성우

## 개요와 설계 원칙

이 시스템은 티커 1개와 계좌 정보를 받아 7개 에이전트가 분석·토론한 뒤 5개 항목의 실전 투자 판단표를 내는 Claude Code 프로젝트입니다. 핵심 원칙은 "숫자는 Python이 만들고, 에이전트는 숫자를 해석만 한다"입니다.

- **계산과 해석의 분리**: 모든 비율·추정치·적정가·비중은 `src/advisor/` 엔진이 JSON으로 산출합니다. 에이전트 정의에는 "엔진 출력에 없는 숫자를 직접 계산하지 말 것"을 명시합니다.
- **스냅샷 기반 재현성**: 외부 데이터(yfinance, SEC EDGAR)는 한 번 받아 `FinancialSnapshot` JSON으로 고정한 뒤, 이후 모든 계산과 토론은 같은 스냅샷을 씁니다. 같은 입력이면 같은 숫자가 나옵니다.
- **스키마가 곧 계약**: 에이전트 간 주고받는 모든 보고서는 Pydantic 모델로 검증되는 JSON입니다. 형식이 틀린 보고서는 다음 단계로 넘어가지 못합니다.
- **순수 함수와 불변 객체**: 계산 함수는 입력을 바꾸지 않고 새 `frozen` 모델을 반환하며, 함수당 50줄 미만을 유지합니다.
- **오케스트레이션은 슬래시 커맨드가 담당**: Claude Code 서브에이전트는 다른 서브에이전트를 호출할 수 없습니다. 그래서 `/analyze-stock` 커맨드(메인 세션)가 지휘를 맡고, `cio-orchestrator`는 모든 보고서를 받아 최종 판단을 내리는 역할로 정의합니다.

이 시스템의 출력은 개인 의사결정 보조 자료이며 투자 권유가 아닙니다. 판단표 하단에 이 문구를 고정으로 넣습니다.

## 디렉토리 구조

계산 엔진은 `src/advisor/` 한 패키지에 두고, 데이터 수집(io)·순수 계산(engine)·계약(schemas)·실행 진입점(cli)을 폴더로 분리합니다. 순수 계산 폴더는 네트워크와 파일 접근을 하지 않습니다.

```text
ai-investment-advisor/
├── CLAUDE.md                       # 프로젝트 헌법: 계산 금지 규칙, 파이프라인, 커밋 규칙
├── README.md
├── pyproject.toml                  # 의존성, pytest/coverage/ruff/mypy 설정
├── .env.example                    # SEC_EDGAR_USER_AGENT, DART_API_KEY 등 키 이름만 (값 없음)
├── .gitignore                      # .env, data/cache/, reports/ 제외
├── .claude/
│   ├── agents/
│   │   ├── cio-orchestrator.md
│   │   ├── fundamental-analyst.md
│   │   ├── risk-forensic-analyst.md
│   │   ├── valuation-strategist.md
│   │   ├── macro-portfolio-manager.md
│   │   ├── technical-timing-trader.md
│   │   └── investment-committee.md
│   ├── commands/
│   │   └── analyze-stock.md        # /analyze-stock <TICKER> 파이프라인 지휘
│   └── settings.json               # Bash 허용 범위를 python -m advisor.* 로 제한
├── src/advisor/
│   ├── __init__.py
│   ├── config.py                   # 환경변수 로딩·검증 (pydantic-settings)
│   ├── errors.py                   # 도메인 예외 + 사용자용 메시지 정제
│   ├── schemas/                    # Pydantic 계약 (모두 frozen)
│   │   ├── common.py               # Ticker, Money, Ratio, Period 등 기본 타입
│   │   ├── account.py              # AccountProfile, Holding
│   │   ├── financials.py           # FinancialSnapshot, 손익/재무상태/현금흐름 기간 데이터
│   │   ├── market.py               # PriceBar, PriceHistory, EstimateRevision
│   │   ├── filings.py              # FilingEvent, OfferingEvent
│   │   ├── metrics.py              # 엔진 출력 모델
│   │   └── reports.py              # 에이전트 보고서·위원회 투표·최종 판단표
│   ├── engine/                     # 순수 함수만 (I/O 없음)
│   │   ├── fundamentals.py         # 성장률, 마진, 유동비율, 재고, PP&E 효율, 순현금
│   │   ├── cashflow.py             # FCF, Burn Rate, Cash Runway
│   │   ├── estimates.py            # 예상 영업이익, Forward EPS
│   │   ├── dilution.py             # 희석률, 완전 희석 주식수, 자사주 실효성
│   │   ├── peakout.py              # 피크아웃 5단계, 턴어라운드 6단계
│   │   ├── valuation.py            # Forward PER/PSR, PBR, EV/EBITDA, PEG
│   │   ├── dcf.py                  # DCF와 안전마진
│   │   ├── sensitivity.py          # EPS × 적정 PER 시나리오 밴드
│   │   ├── position_sizing.py      # 투자 금액 상한, 비중 한도 검증
│   │   ├── technicals.py           # 이동평균, 피보나치, 스토캐스틱, 5일 돌파 규칙
│   │   └── decision_rules.py       # 4대 충돌 규칙, 80:20 가중 점수
│   ├── io/                         # 외부 경계 (네트워크·파일)
│   │   ├── yfinance_source.py      # 재무제표·가격·추정치 → 스키마 변환
│   │   ├── edgar_source.py         # SEC 공시 목록·XBRL companyfacts (미국)
│   │   ├── dart_source.py          # OpenDART 재무제표·증자·CB 공시 (한국)
│   │   ├── fx.py                   # USD→KRW 환율 (스냅샷 시점 고정)
│   │   ├── cache.py                # data/cache/ 스냅샷 저장·로드
│   │   └── report_store.py         # reports/<TICKER>/<날짜>/ 저장
│   └── cli/
│       └── main.py                 # python -m advisor <subcommand> → JSON stdout
├── tests/
│   ├── conftest.py                 # 공통 픽스처 (가상 기업 스냅샷)
│   ├── fixtures/                   # 고정 JSON (흑자 성장주, 적자 바이오, 은행, 산업재)
│   ├── unit/                       # engine/ 모듈별 1:1 테스트
│   ├── contract/                   # 스키마 검증·직렬화 왕복 테스트
│   └── integration/                # io 모킹 + CLI 종단 테스트
├── data/cache/                     # (gitignore) 스냅샷 캐시
└── reports/                        # (gitignore) 분석 결과물
```

## Pydantic 데이터 스키마

모든 모델은 `ConfigDict(frozen=True, extra="forbid")`로 선언해 변경 불가·알 수 없는 필드 거부를 보장합니다. 금액은 부동소수 오차를 피하려고 `Decimal`을 쓰고, 비율은 0.25 = 25% 형태의 `float`로 통일합니다. 모든 보고서에는 `schema_version`과 `snapshot_id`가 붙어 어떤 데이터로 만든 결론인지 추적됩니다.

### 입력 경계 (사용자·외부 데이터)

```python
Ticker = Annotated[str, StringConstraints(pattern=r"^(?:[A-Z][A-Z0-9.\-]{0,9}|\d{6}\.(?:KS|KQ))$", to_upper=True, strip_whitespace=True)]
Ratio = Annotated[float, Field(ge=-10, le=10)]          # 비율 (예: 0.25 = 25%)
PositiveMoney = Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2)]

class Holding(FrozenModel):
    ticker: Ticker
    market_value: PositiveMoney
    category: Literal["blue_chip", "index_etf", "growth_profitable", "growth_unprofitable", "high_volatility", "other"]

class AccountProfile(FrozenModel):
    total_assets: PositiveMoney
    cash: Annotated[Decimal, Field(ge=0)]
    holdings: tuple[Holding, ...] = ()
    max_tolerable_loss_pct: Annotated[float, Field(gt=0, le=0.5)]   # 감당 손실률
    # 검증기: cash + Σ holdings ≈ total_assets (허용 오차 1%), 종목 수 ≤ 20

class PeriodFinancials(FrozenModel):     # 연간 또는 분기 1개 기간
    period_end: date
    period_type: Literal["annual", "quarterly"]
    revenue: Decimal; gross_profit: Decimal; operating_income: Decimal
    sga: Decimal; rnd: Decimal; net_income: Decimal
    cash_and_equivalents: Decimal; current_assets: Decimal; current_liabilities: Decimal
    inventory: Decimal | None; ppe_net: Decimal | None
    long_term_debt: Decimal; total_debt: Decimal; retained_earnings: Decimal
    total_equity: Decimal; ebitda: Decimal | None
    cfo: Decimal; capex: Decimal              # capex는 양수로 정규화
    shares_basic: Decimal; shares_diluted: Decimal; sbc: Decimal | None

class FinancialSnapshot(FrozenModel):
    snapshot_id: str                          # sha256(티커+수집시각+원천)
    ticker: Ticker; fetched_at: datetime; source: tuple[str, ...]
    currency: str; sector: str | None; industry: str | None
    annual: tuple[PeriodFinancials, ...]      # 3~5년, 오래된 순
    quarterly: tuple[PeriodFinancials, ...]   # 최근 8~12분기
    price: PriceHistory; estimates: EstimateSet | None
    filings: tuple[FilingEvent, ...]
    data_gaps: tuple[str, ...] = ()           # 결측 필드 목록 (에이전트에게 그대로 노출)
```

### 엔진 출력 (metrics.py)

| 모델 | 주요 필드 | 생산 모듈 |
| --- | --- | --- |
| `FundamentalMetrics` | 매출 성장률 시계열, GP 마진 추세, 영업레버리지, 유동비율, 재고/매출 추세, 매출/PP&E, 순현금, 이익잉여금 증감 | fundamentals.py |
| `CashFlowMetrics` | FCF 시계열, CFO 흑자 전환 시점, 월별 Burn Rate, 캐시 런웨이(개월) | cashflow.py |
| `EarningsEstimate` | 시나리오별 예상 매출·GP 마진·영업이익·순이익·Forward EPS | estimates.py |
| `DilutionMetrics` | 오퍼링별 희석률, 완전 희석 주식수, 자사주 매입 대비 실제 주식수 변화 | dilution.py |
| `PeakOutCheck` | 5단계 각 항목 상태(`pass/warn/fail/unknown`)와 근거 수치 | peakout.py |
| `ValuationResult` | 기업 유형, 주 멀티플, 적정 주가 밴드(하/중/상), 피어·5년 평균 대비 위치, DCF 값, 안전마진 | valuation.py, dcf.py |
| `SensitivityGrid` | EPS 시나리오 × 적정 PER(금리 시나리오) 행렬의 적정 주가 | sensitivity.py |
| `PositionLimit` | 투자 금액 상한, 카테고리별 비중 한도, 현금 20% 준수 여부, 최종 허용 매수 금액 | position\_sizing.py |
| `TechnicalSignals` | 월·주·일봉 추세, 지지·저항 존, 피보나치 되돌림 위치, 이평 지지, 스토캐스틱, 다이버전스, 돌파 후 경과일 | technicals.py |
| `ConflictAssessment` | 적용된 4대 충돌 규칙, 80:20 가중 점수, 규칙이 제안하는 기본 결정 | decision\_rules.py |

### 에이전트 보고서 (reports.py)

```python
class Finding(FrozenModel):
    claim: str                     # 해석 문장
    evidence_refs: tuple[str, ...] # 근거 수치 경로, 예: "cashflow.runway_months"
    stance: Literal["positive", "neutral", "negative"]

class AnalystReport(FrozenModel):
    schema_version: Literal["1.0"]; snapshot_id: str
    agent: Literal["fundamental", "risk", "valuation", "macro_portfolio", "technical"]
    criterion: Literal["outlook", "price", "risk", "chart", "account"]   # 5대 분석 기준
    score: Annotated[int, Field(ge=-2, le=2)]                            # 매우 부정 ~ 매우 긍정
    findings: tuple[Finding, ...]; red_flags: tuple[str, ...]
    metrics: dict[str, Any]        # 해당 엔진 출력 원본 (복사본)

class CommitteeVote(FrozenModel):
    investor: Literal["buffett", "soros", "dalio", "wood", "ackman", "burry"]
    vote: Literal["buy", "hold", "avoid"]; rationale: str; key_condition: str

class CommitteeReport(FrozenModel):
    votes: tuple[CommitteeVote, ...]   # 정확히 6개, 투자자 중복 불가
    devils_advocate: tuple[str, ...]

class DecisionRow(FrozenModel):
    criterion: Literal["outlook", "price", "risk", "chart", "account"]
    summary: str; evidence_refs: tuple[str, ...]

class FinalDecision(FrozenModel):
    ticker: Ticker; snapshot_id: str
    rows: tuple[DecisionRow, ...]      # 정확히 5행
    decision: Literal["buy", "hold", "wait", "sell"]   # 매수/보유/보류/매도
    allowed_amount: Decimal            # PositionLimit 값 그대로 사용
    change_conditions: tuple[ChangeCondition, ...]  # 판단을 바꿀 객관적 조건 (지표·비교·임계값)
    applied_rules: tuple[str, ...]; disclaimer: str
```

`ChangeCondition`은 `metric`, `operator`(`>`, `<`, `crosses_above` 등), `threshold`, `then_decision`을 가진 구조화 조건입니다. "분위기가 좋아지면" 같은 서술형 조건은 스키마에서 통과할 수 없습니다.

## 계산 모듈 명세

11개 엔진 모듈은 모두 `(입력 모델) -> 새 출력 모델` 형태의 순수 함수이며, 분모가 0이거나 데이터가 없으면 예외 대신 `None`과 사유를 담은 `unknown` 상태를 돌려줍니다. 계산이 불가능한 것을 숫자로 꾸며내지 않기 위해서입니다.

| 모듈 | 주요 함수 | 공식 / 판정 규칙 | 경계 처리 |
| --- | --- | --- | --- |
| fundamentals | `growth_series`, `gross_margin_trend`, `operating_leverage`, `current_ratio`, `inventory_buildup`, `ppe_efficiency`, `net_cash`, `retained_earnings_trend` | GP 마진 = 매출총이익 ÷ 매출. 영업레버리지 = 영업이익 증가율 ÷ 매출 증가율. 유동비율 = 유동자산 ÷ 유동부채. 재고 누적 = 재고 증가율 > 매출 증가율이 2기 연속. PP&E 효율 = 매출 ÷ 순PP&E 추세. 순현금 = 현금성 자산 − 총부채 | 매출 0 또는 음수 기간은 비율 None. 3년 미만 데이터면 추세 unknown |
| cashflow | `free_cash_flow`, `cfo_turnaround`, `monthly_burn_rate`, `cash_runway_months` | FCF = CFO − CapEx. Burn Rate = 최근 4분기 FCF 합이 음수일 때 −합 ÷ 12. 런웨이 = 현금성 자산 ÷ 월 Burn Rate | FCF 흑자면 Burn Rate 0, 런웨이 "무한(None + 흑자 표시)" |
| estimates | `project_operating_income`, `forward_eps` | 예상 영업이익 = 예상 매출 × 예상 GP 마진 − 예상 판관비 및 R&D. Forward EPS = 예상 순이익 ÷ 완전 희석 예상 주식수 | 시나리오 3개(상향/유지/하향)를 한 번에 반환. 주식수 0 이하는 검증 오류 |
| dilution | `dilution_rate`, `fully_diluted_shares`, `buyback_effectiveness`, `classify_offering` | 희석률(%) = 신규 발행 주식수 ÷ 발행 후 총 주식수 × 100. 완전 희석 = 기본 주식수 + 옵션·RSU(SBC) + CB 전환 가능 주식. 자사주 실효성 = 매입 금액이 있는데 희석 주식수가 줄지 않으면 "SBC 상쇄용" | 오퍼링 분류: 12개월 내 S-3/424B5 2회 이상 + 런웨이 < 12개월이면 "생존형" |
| peakout | `peakout_checklist`, `turnaround_stage` | 5단계: 서프라이즈, 가이던스, YoY 2\~3분기 연속 둔화, 마진 전망, EPS 리비전 추세. 턴어라운드 6단계: 매출 회복 → GP 마진 개선 → 영업적자 축소 → CFO 개선 → FCF 개선 → 흑자 전환 중 도달 단계 반환 | 가이던스·리비전 데이터가 없으면 해당 항목만 unknown |
| valuation | `classify_company`, `forward_per_value`, `forward_psr_value`, `pbr_value`, `ev_ebitda_value`, `peg`, `select_conservative_multiple` | 적정가(PER) = 예상 EPS × 적정 PER. 적정가(PSR) = 예상 매출 × 적정 PSR ÷ 발행 주식수. 적정 멀티플 = min(피어 평균, 과거 5년 평균) | Trailing과 Forward를 섞으면 검증 오류. 피어는 같은 섹터만 허용 |
| dcf | `dcf_value`, `margin_of_safety` | FCF 5년 추정 + 영구성장 터미널 가치를 WACC로 할인. 안전마진 = (내재가치 − 현재가) ÷ 내재가치 | 영구성장률 ≥ WACC면 검증 오류. 적자 기업에는 적용 거부 |
| sensitivity | `valuation_band` | EPS 3시나리오 × 적정 PER 3시나리오(금리 ±100bp를 PER 조정 계수로 반영) = 9칸 행렬 | 조정 계수는 설정값으로 주입 (하드코딩 금지) |
| position\_sizing | `max_investment_amount`, `category_weight_cap`, `check_cash_floor`, `allowed_buy_amount` | 투자 금액 상한 = 감당 손실액 ÷ 가정 하락률. 비중 한도: 우량주·지수 ETF 20%(단일 종목 30% 미만), 적자·고변동성 기본 5%(최대 10% 미만), 현금 20% 이상. 허용 매수 금액 = 세 제약 중 최솟값 | 결과가 0 이하면 "매수 불가 + 사유" 반환 |
| technicals | `trend_by_timeframe`, `support_resistance_zones`, `fibonacci_retracement`, `moving_average_support`, `stochastic`, `divergence`, `breakout_hold_days` | 월봉→주봉→일봉 리샘플링 후 추세. 되돌림 30\~50%(최대 61.8%) 위치. 스토캐스틱 80/20. 돌파는 정규장 종가 + 거래량(20일 평균 대비 기준배수) 동반 후 5거래일 유지 | 가격 데이터 200일 미만이면 장기 추세 unknown |
| decision\_rules | `weighted_score`, `apply_conflict_rules` | 가중 점수 = 펀더멘탈 계열(전망·가격·위험) 80% + 차트 20%. 계좌 기준은 점수가 아닌 상한 제약으로만 작용. 4대 충돌 규칙을 순서대로 평가해 첫 번째로 해당하는 규칙의 기본 결정 반환 | 규칙 입력이 unknown이면 "보류" 쪽으로 보수적으로 결정 |

계좌 기준을 점수에 섞지 않고 상한 제약으로 둔 이유는, 좋은 종목이라도 계좌가 감당할 수 없는 금액은 사지 않는다는 규칙을 점수가 덮어쓰지 못하게 하기 위해서입니다. 돌파 거래량 기준배수, 금리 민감도 계수, 가정 하락률 기본값은 `config.py`의 설정값으로 두고 Phase 2 시작 전에 함께 정하겠습니다.

## 에이전트 구성과 입출력 계약

`/analyze-stock` 커맨드가 스냅샷을 한 번 만든 뒤 애널리스트 5명을 병렬로 돌리고, 위원회와 CIO가 순서대로 결론을 냅니다. 각 애널리스트는 같은 `snapshot_id`를 넘겨받아 자기 영역의 엔진 CLI만 호출하므로 서로를 기다리지 않습니다.

```mermaid
flowchart TD
  A["/analyze-stock TICKER<br/>티커 + 계좌 정보 입력"] --> B["Python 엔진: 수집·계산<br/>python -m advisor"]
  B --> C["FinancialSnapshot + Metrics JSON<br/>(snapshot_id)"]
  C --> F1["펀더멘탈 (기업 전망)"] & F2["리스크·공시 (위험)"] & F3["밸류에이션 (가격·적정가)"] & F4["거시·계좌 (계좌 상황)"] & F5["차트·타이밍 (차트)"]
  F1 & F2 & F3 & F4 & F5 --> IC["투자위원회 6인<br/>독립 투표 + 핵심 반론"]
  F1 & F2 & F3 & F4 & F5 --> CIO["CIO 최종 판단<br/>FinalDecision · 판단표 5행"]
  IC --> CIO
  CIO --> S["근거 검증 후 저장<br/>validate-report → reports/"]
```

위원회와 CIO는 계산 도구를 쓰지 않거나 판정 규칙 CLI만 쓰며, CIO가 만든 판단표는 저장 전에 모든 근거 경로가 실제 엔진 출력에 있는지 검증됩니다.

| 에이전트 | model | tools | 입력 | 호출하는 엔진 CLI | 출력 |
| --- | --- | --- | --- | --- | --- |
| fundamental-analyst | sonnet | Read, Bash | 스냅샷 | `fundamentals`, `cashflow`, `estimates` | AnalystReport (전망) |
| risk-forensic-analyst | sonnet | Read, Bash, WebFetch | 스냅샷 + 공시 목록 | `dilution`, `peakout`, `filings` | AnalystReport (위험) |
| valuation-strategist | sonnet | Read, Bash | 스냅샷 + 피어 티커 | `valuation`, `dcf`, `sensitivity` | AnalystReport (가격) |
| macro-portfolio-manager | sonnet | Read, Bash | 계좌 정보 + 금리·환율(^TNX, KRW=X) | `position-size` | AnalystReport (계좌) + PositionLimit |
| technical-timing-trader | sonnet | Read, Bash | 가격 이력 | `technicals` | AnalystReport (차트) |
| investment-committee | opus | Read | 보고서 5개 | 없음 (계산 금지) | CommitteeReport |
| cio-orchestrator | opus | Read, Bash | 보고서 5개 + 위원회 | `decide`, `validate-report` | FinalDecision |

### 에이전트 정의 형식

```markdown
---
name: fundamental-analyst
description: 3~5년 재무 추세, 재무상태표 5대 체크, FCF·런웨이, Forward EPS를 엔진 수치로 해석한다. /analyze-stock 파이프라인에서 호출.
tools: Read, Bash
model: sonnet
---
규칙: 숫자는 `python -m advisor ... --snapshot <id>` 출력만 인용한다. 직접 계산하지 않는다.
출력: AnalystReport JSON (schemas/reports.py), 모든 finding에 evidence_refs 필수.
```

### /analyze-stock 실행 순서

1. 인자 검증 후 `python -m advisor fetch --ticker <T>`로 스냅샷을 만들고 `snapshot_id`를 받습니다. 계좌 정보는 `account.json`(gitignore)에서 읽습니다.
2. 애널리스트 5명을 병렬로 호출하고, 각 보고서를 `python -m advisor validate-report`로 스키마 검증합니다. 실패한 보고서는 사유와 함께 1회 재요청합니다.
3. investment-committee가 5개 보고서를 읽고 6인 투표와 반론을 냅니다.
4. cio-orchestrator가 `decide`로 80:20 가중 점수와 4대 충돌 규칙 결과를 받아 최종 결정과 판단 변경 조건을 씁니다. 매수 금액은 PositionLimit 값을 그대로 씁니다.
5. 판단표를 JSON과 Markdown으로 `reports/<TICKER>/<날짜>/`에 저장하고 요약을 출력합니다.

## 테스트 전략

목표는 `src/advisor/` 전체 라인 커버리지 80% 이상, `engine/`은 95% 이상이며, `pytest --cov=advisor --cov-fail-under=80`이 실패하면 Phase가 끝나지 않은 것으로 봅니다. 모든 엔진 함수는 RED → GREEN → IMPROVE 순서로 만들고, 커밋도 `test:` 다음 `feat:`, 필요하면 `refactor:` 순으로 남겨 순서를 기록으로 확인할 수 있게 합니다.

| 계층 | 대상 | 방법 | 예시 |
| --- | --- | --- | --- |
| 단위 | engine/ 11개 모듈 | AAA 패턴, 손으로 계산한 기대값, `pytest.approx`로 허용오차 명시 | FCF = 120 − 45 = 75, 런웨이 = 600 ÷ 25 = 24개월 |
| 경계값 | 0·음수·결측·극단값 | `pytest.mark.parametrize` | 유동부채 0, 매출 감소기의 영업레버리지, 영구성장률 = WACC |
| 성질 기반 | 불변성·단조성 | `hypothesis` | 계산 전후 입력 객체 동일, EPS가 오르면 적정가도 오름, 하락률이 커지면 투자 상한은 줄어듦 |
| 계약 | schemas/ | 유효/무효 JSON 픽스처, 직렬화 왕복 | 위원회 투표 5개 또는 중복 투자자는 거부, 판단표 5행 미만 거부 |
| 통합 | io/ + cli | `데이터 소스를 인터페이스로 두고 가짜 구현 주입, EDGAR는 httpx.MockTransport, 녹화된 응답 픽스처` | yfinance 결측 필드 → `data_gaps`에 기록, EDGAR 403 → 정제된 오류 메시지 |
| 보안 | 오류·로그 | 출력 문자열 검사 | 오류 메시지에 User-Agent 이메일, 파일 경로, 트레이스백이 없음 |

- **픽스처 기업 4종**: 흑자 성장주, 적자 바이오(런웨이 9개월, 반복 ATM), 은행(PBR·ROE), 산업재(EV/EBITDA)를 가상 수치로 만들어 유형별 분기를 모두 탑니다. 실제 기업 데이터는 단위 테스트에 쓰지 않습니다.
- **네트워크 없는 테스트**: 단위·계약 테스트는 네트워크를 차단(`pytest-socket` 대신 conftest에서 소켓 차단 픽스처)해 실행합니다. 실제 API를 부르는 테스트는 `@pytest.mark.live`로 분리하고 기본 실행에서 제외합니다.
- **금지 사항**: 실패 테스트의 `skip`/`xfail` 처리, 허용오차를 넓혀 통과시키기, assertion 삭제는 하지 않습니다. 기대값이 틀렸다면 근거를 적고 수정합니다.
- **정적 검사**: `ruff`(린트·포맷)와 `mypy --strict`(engine/, schemas/)를 Phase 2부터 함께 돌립니다.

## 의존성과 보안 설계

런타임 패키지는 4개, 개발 패키지는 5개로 제한합니다. pandas·numpy는 yfinance가 이미 끌어오므로 따로 추가하지 않고, 기술적 지표는 TA-Lib 같은 별도 라이브러리 대신 직접 구현합니다(이동평균·스토캐스틱·피보나치는 각각 20줄 안팎이고 테스트로 검증 가능합니다). 버전은 Phase 2 착수 시 PyPI 최신 안정 버전을 확인해 고정합니다.

| 패키지 | 구분 | 용도 |
| --- | --- | --- |
| Python 3.12+ | 런타임 | 기본 언어 |
| pydantic v2 | 런타임 | 스키마·경계 검증 |
| pydantic-settings | 런타임 | `.env`·환경변수 로딩 |
| yfinance | 런타임 | 재무제표, 가격, 애널리스트 추정치·리비전 |
| httpx | 런타임 | SEC EDGAR API (제출 목록, XBRL companyfacts) |
| pytest, pytest-cov | 개발 | 테스트·커버리지 |
| hypothesis | 개발 | 성질 기반 테스트 (불변성·단조성) |
| ruff, mypy | 개발 | 린트·포맷·타입 검사 |

### 보안 원칙

- **비밀값**: `SEC_EDGAR_USER_AGENT`(이름 + 연락처, SEC 요구사항)와 향후 추가할 API 키는 `.env`에만 두고, 저장소에는 값이 없는 `.env.example`만 올립니다. `config.py`는 `SecretStr`로 받아 repr·로그에 노출되지 않게 합니다.
- **입력 검증**: 티커는 정규식 화이트리스트, 금액은 양수·자릿수 제한, 감당 손실률은 0\~50%로 경계에서 거릅니다. 외부 응답도 스키마를 통과해야 엔진에 들어갑니다.
- **명령 주입 방지**: 에이전트는 `python -m advisor <subcommand> --ticker X` 형태로만 엔진을 부르고, `.claude/settings.json`의 Bash 허용 목록을 이 명령으로 좁힙니다. CLI는 인자를 다시 검증하고 셸을 거치지 않습니다.
- **오류 정제**: CLI 최상단에서 모든 예외를 잡아 `{"error": {"code": "DATA_UNAVAILABLE", "message": "..."}}`처럼 코드와 안전한 메시지만 내보냅니다. 상세 트레이스는 `ADVISOR_DEBUG=1`일 때 로컬 로그 파일에만 남깁니다.
- **외부 호출 예절**: EDGAR는 초당 10회 이하로 제한하고 타임아웃·재시도(지수 백오프)를 둡니다.
- **개인 정보**: 계좌 정보와 분석 결과(`reports/`)는 gitignore 대상이며 외부 API로 전송하지 않습니다.

## 리스크와 완화책

가장 큰 리스크는 데이터 품질입니다. 계산이 정확해도 입력이 비어 있거나 틀리면 결론이 틀리므로, 결측을 숨기지 않고 드러내는 것을 기본 전략으로 합니다.

| 리스크 | 영향 | 완화책 |
| --- | --- | --- |
| yfinance는 비공식 라이브러리라 필드명 변경·차단·결측이 잦음 | 재무 데이터 누락, 파이프라인 중단 | 어댑터 계층에서 필드 매핑을 한곳에 모음, EDGAR XBRL로 교차 확인, 결측은 `data_gaps`로 명시, 스냅샷 캐시 |
| yfinance 무료 재무제표는 보통 연간 4년·분기 5개 내외 | 5년 추세·과거 5년 평균 멀티플 부족 | EDGAR companyfacts에서 장기 시계열 보강. 부족하면 가용 기간만 쓰고 보고서에 명시 |
| 애널리스트 가이던스·피어 그룹 데이터가 제한적 | 피크아웃·멀티플 비교 정확도 하락 | 피어 티커는 사용자 입력 또는 에이전트 제안 후 사용자 확인, 가이던스는 8-K 본문을 에이전트가 읽어 숫자만 구조화 입력 |
| 에이전트가 엔진 밖의 숫자를 만들어냄 (환각·암산) | 잘못된 판단 | 모든 주장에 `evidence_refs` 필수, 판단표 생성 시 참조 경로가 실제 엔진 출력에 있는지 검증하는 `validate-report` CLI |
| 서브에이전트는 다른 서브에이전트를 호출 불가 | CIO가 직접 지휘하는 구조 불가 | `/analyze-stock` 커맨드가 지휘, CIO는 최종 종합 담당 (개요 참고) |
| 기업 유형 자동 분류 오류 (예: 흑자 전환 직전 성장주) | 잘못된 멀티플 적용 | 분류 근거를 출력하고 valuation-strategist가 이의를 제기하면 다른 유형으로 재계산 (`--force-type` 인자) |
| 에이전트 7개 순차 실행 시 토큰·시간 비용 | 1회 분석에 수 분 소요 | 4개 애널리스트 병렬 실행, 애널리스트는 `sonnet`, CIO·위원회는 `opus`로 모델 분리 |
| 투자 자문으로 오해될 수 있는 출력 | 법적·재무적 오해 | 개인용 도구로 한정, 판단표에 면책 문구 고정, 매매 실행 기능은 만들지 않음 |

분석 대상은 미국과 한국 상장 종목이고, 계좌 금액은 원화로 받습니다. 한국 종목은 SEC 대신 금융감독원 OpenDART(정기보고서, 유상증자·CB 발행 공시)를 쓰며, 미국 종목의 달러 금액은 yfinance의 KRW=X 환율로 원화 환산해 비중을 계산합니다. 환율은 스냅샷 시점 값으로 고정해 재현성을 유지합니다.

## Phase별 실행 계획과 승인 요청

승인이 나면 Phase 2부터 아래 순서로 진행하고, 각 Phase 끝에 테스트·커버리지 결과를 보고한 뒤 다음 Phase로 넘어갑니다.

| Phase | 산출물 | 완료 기준 | 커밋 단위 (예시) |
| --- | --- | --- | --- |
| 2-1 기반 | pyproject, config, errors, schemas | 스키마 계약 테스트 통과, mypy 통과 | `chore: 프로젝트 골격`, `test: 스키마 계약`, `feat: Pydantic 스키마` |
| 2-2 재무·현금흐름 | fundamentals, cashflow, estimates | 모듈별 커버리지 95%+ | 모듈마다 `test:` → `feat:` → `refactor:` |
| 2-3 리스크 | dilution, peakout | 생존형 증자·턴어라운드 픽스처 통과 | 위와 동일 |
| 2-4 밸류에이션 | valuation, dcf, sensitivity | 기업 유형 4종 모두 밴드 산출 | 위와 동일 |
| 2-5 계좌·차트·규칙 | position\_sizing, technicals, decision\_rules | 4대 충돌 규칙 각각 테스트 | 위와 동일 |
| 2-6 데이터·CLI | io/, cli | `pytest --cov` 전체 80%+ | `feat: yfinance/EDGAR 어댑터`, `feat: CLI` |
| 3 에이전트 | `.claude/agents/` 7개, `CLAUDE.md`, `/analyze-stock` | frontmatter 형식 검증, 에이전트별 CLI 호출 경로 확인 | `docs: CLAUDE.md`, `feat: 에이전트 정의`, `feat: analyze-stock 커맨드` |
| 4 통합·보안 | 샘플 티커 1개 종단 실행, 보안 체크리스트, 코드 리뷰 | 판단표 JSON·Markdown 생성, `validate-report` 통과, 비밀값 스캔 0건 | `test: 통합 테스트`, `docs: 검증 보고서` |

### 승인받고 싶은 결정

1. 팀구조: `/analyze-stock` 커맨드가 지휘하고 `cio-orchestrator`는 최종 종합만 맡는 구조
2. 에이전트 보고서를 Pydantic JSON으로 강제하고, 사람이 읽는 Markdown은 최종 판단표에서만 생성
3. 80:20 가중은 전망·가격·위험(80%)과 차트(20%)에만 적용하고, 계좌 기준은 상한 제약으로 처리
4. 런타임 의존성 4개(pydantic, pydantic-settings, yfinance, httpx)로 시작
5. 분석 대상은 미국·한국 상장 종목, 계좌 금액은 원화(KRW) 입력 (확정)

이 프로젝트에는 아직 저장소가 없으므로, Phase 2 코드 작업과 커밋을 시작하려면 GitHub 저장소를 추가하거나 로컬 폴더(데스크톱 "투자 자문")에서 작업할지 정해야 합니다.
