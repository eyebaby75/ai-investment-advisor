---
description: 티커 1개를 7개 에이전트 파이프라인으로 분석해 실전 투자 판단표를 만든다 (미국·한국 종목, 원화 계좌)
argument-hint: <TICKER> (예: AAPL, 005930.KS)
allowed-tools: Bash(python -m advisor:*), Bash(.venv/bin/python -m advisor:*), Bash(mkdir -p reports/:*), Read, Write, Agent, Task
---
분석 대상: `$ARGUMENTS`

당신은 이 파이프라인의 지휘자다. 숫자는 엔진만 만들고, 당신과 에이전트는 어떤 수치도 직접 계산하지 않는다(CLAUDE.md 절대 규칙).

## 0. 준비
0. `python`은 프로젝트 가상환경의 것이어야 한다. 첫 엔진 명령이 "No module named advisor"로 실패하면 모든 명령을 `.venv/bin/python -m advisor ...`로 바꿔 쓴다(에이전트에게도 그렇게 알린다).
1. `$ARGUMENTS`의 첫 단어를 TICKER로 쓴다. 비어 있으면 사용법을 알려주고 멈춘다.
2. 루트에 `account.json`이 있는지 확인한다. 없으면 `examples/account.example.json`을 복사해 채우라고 안내하고 멈춘다.
3. `RUN_DIR = reports/<TICKER>/<오늘 날짜 YYYY-MM-DD>`, `mkdir -p reports/<TICKER>/<날짜>/engine`

## 1. 데이터 수집 (엔진)
1. `python -m advisor fetch --ticker <TICKER>` → 출력의 `snapshot_id`를 SNAPSHOT_ID로 쓴다. 오류 JSON이면 code와 message를 그대로 보여주고 멈춘다.
   (`SEC_EDGAR_USER_AGENT` 또는 `DART_API_KEY`가 없다는 오류면 `.env.example`을 안내한다.)
2. `data_gaps`가 있으면 요약해 둔다(최종 보고에 포함).
3. `python -m advisor metrics --snapshot SNAPSHOT_ID --out RUN_DIR/metrics.json`
4. `metrics.json`의 `estimates.warnings`(엔진 EPS와 컨센서스의 큰 차이 등)가 있으면 data_gaps와 함께 요약해 둔다.

## 2. 애널리스트 5명 병렬 호출
서브에이전트 도구(Agent, 이전 이름 Task)로 아래 5개 에이전트를 **한 메시지에서 동시에** 호출한다. 각 프롬프트에 `TICKER`, `SNAPSHOT_ID`, `RUN_DIR`를 넘긴다.
- `fundamental-analyst` → `RUN_DIR/fundamental.json`
- `risk-forensic-analyst` → `RUN_DIR/risk.json`
- `valuation-strategist` → `RUN_DIR/valuation.json`
- `macro-portfolio-manager` (계좌 파일 `account.json`도 넘긴다) → `RUN_DIR/macro_portfolio.json`
- `technical-timing-trader` → `RUN_DIR/technical.json`

모두 끝나면 각 파일을 검증한다:
`python -m advisor validate-report --kind analyst --file RUN_DIR/<파일>.json --metrics RUN_DIR/metrics.json` (+ 해당 에이전트가 만든 `RUN_DIR/engine/*.json`)
실패한 보고서는 `missing_refs`와 오류를 담아 그 에이전트를 **1회만** 다시 호출한다. 두 번째도 실패하면 해당 기준을 "검증 실패"로 표시하고 진행한다.

## 3. 가이던스 보강 (선택)
risk-forensic-analyst가 overrides 제안(`guidance_vs_consensus_pct`, `margin_outlook`)을 남겼다면
`RUN_DIR/engine/overrides.json`에 쓰고 `python -m advisor fetch --ticker <TICKER> --overrides RUN_DIR/engine/overrides.json`으로
새 스냅샷을 만든 뒤 `metrics`를 다시 저장하고 risk-forensic-analyst만 다시 호출한다.

## 4. 투자위원회
`investment-committee`를 호출한다(TICKER, RUN_DIR). 결과 `RUN_DIR/committee.json`을
`python -m advisor validate-report --kind committee --file RUN_DIR/committee.json --metrics RUN_DIR/metrics.json --metrics RUN_DIR/engine/valuation.json --metrics RUN_DIR/engine/dcf.json --metrics RUN_DIR/engine/sensitivity.json --metrics RUN_DIR/engine/macro.json --metrics RUN_DIR/engine/position_size.json --metrics RUN_DIR/engine/technicals.json`으로 검증한다(없는 파일은 그 `--metrics` 한 쌍만 뺀다). 실패하면 `missing_refs`를 담아 위원회를 1회 다시 호출한다.

## 5. CIO 최종 판단
`cio-orchestrator`를 호출한다(TICKER, SNAPSHOT_ID, RUN_DIR). CIO는 `decide`로 엔진 판정을 받고
`RUN_DIR/final.json`, `RUN_DIR/final.md`를 만든다. 마지막으로 직접 한 번 더 검증한다. 이 명령은 `cio-orchestrator.md`의 검증 명령과 **같아야 한다**
(판단표는 valuation·position_size 등 여러 엔진 파일을 인용한다). `RUN_DIR/engine/`에 없는 파일은 그 `--metrics` 한 쌍만 뺀다:
`python -m advisor validate-report --kind final --file RUN_DIR/final.json --metrics RUN_DIR/metrics.json --metrics RUN_DIR/engine/valuation.json --metrics RUN_DIR/engine/dcf.json --metrics RUN_DIR/engine/sensitivity.json --metrics RUN_DIR/engine/macro.json --metrics RUN_DIR/engine/position_size.json --metrics RUN_DIR/engine/technicals.json --metrics RUN_DIR/engine/decision.json`
`valid`가 false이면 `missing_refs`와 `invalid_conditions`(판단을 바꿀 조건의 경로·값 오류)를 담아 CIO를 1회 다시 호출한다.

## 6. 보고
`RUN_DIR/final.md` 내용을 그대로 보여주고, 아래를 덧붙인다.
- 데이터 결측(`data_gaps`)과 "검증 실패"로 표시된 기준
- 생성된 파일 목록(`RUN_DIR`)
- 면책 문구: 이 판단표는 개인 의사결정 보조 자료이며 투자 권유가 아닙니다.
