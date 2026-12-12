# Phase 3 검증 보고서: 에이전트와 슬래시 커맨드

2026-12-12 · 브랜치 `feat/phase3-agents` (Phase 2 브랜치 위에 쌓음)

## 결과

| 항목 | 결과 |
| --- | --- |
| 테스트 | 304개 통과 (Phase 2 대비 +47), live 2개 제외 |
| 커버리지 | 94.8% |
| ruff, mypy --strict | 통과 |

## 추가된 파일

| 파일 | 내용 |
| --- | --- |
| `CLAUDE.md` | 절대 규칙(숫자는 엔진만, 근거 경로 필수, 80:20, 충돌 규칙, 보안), 파이프라인, 명령 요약 |
| `.claude/agents/*.md` (7개) | 역할, 계산 금지, 호출할 엔진 명령, 해석 기준, 점수 기준, 출력 스키마와 검증 명령 |
| `.claude/commands/analyze-stock.md` | 수집 → 애널리스트 5명 병렬 → 위원회 → CIO, 보고서마다 `validate-report`, 실패 시 1회 재요청 |
| `.claude/settings.json` | Bash를 `python -m advisor`로 제한, `.env` 읽기·`env`·`printenv`·`curl` 차단 |
| `examples/` | 계좌(원화), 가이던스 overrides, DCF 가정 예시 |

## 에이전트 모델 배치

| 에이전트 | model | tools |
| --- | --- | --- |
| fundamental-analyst | sonnet | Read, Write, Bash |
| risk-forensic-analyst | sonnet | Read, Write, Bash, WebFetch |
| valuation-strategist | sonnet | Read, Write, Bash, WebFetch |
| macro-portfolio-manager | sonnet | Read, Write, Bash |
| technical-timing-trader | sonnet | Read, Write, Bash |
| investment-committee | opus | Read, Write (계산 도구 없음) |
| cio-orchestrator | opus | Read, Write, Bash |

## 에이전트를 위해 엔진에 추가한 명령

- `benchmark`: 피어 멀티플 평균을 엔진이 계산해 MultipleBenchmark 파일 생성. Forward PSR은 yfinance가 주지 않아 출처 값을 `--values`로 받는다.
- `macro`: 미국 10년물 금리, USD/KRW, S&P 500, KOSPI 3개월·1년 변화율.
- `--out`: 주요 명령 결과를 `RUN_DIR/engine/<이름>.json`으로 저장. `validate-report --metrics`를 여러 번 지정해 이 파일들을 근거로 쓴다.

## 자동 검증되는 계약

- 에이전트가 정확히 7개이고 frontmatter(name = 파일명, description, tools, model)가 올바른지
- 문서에 적힌 `python -m advisor <명령>`이 실제 CLI에 존재하는지
- 문서가 안내하는 근거 경로(예: `cashflow.cash_runway_months`)가 실제 엔진 출력에 존재하는지
- 위원회만 Bash가 없고 나머지는 엔진을 호출할 수 있는지
- 권한 설정이 Bash 전체 허용을 하지 않고 `.env`를 막는지

## 남은 확인 (Phase 4)

- 실제 Claude Code에서 `/analyze-stock`을 돌려 에이전트들이 문서대로 동작하는지는 아직 확인하지 않았다. 이 작업 환경은 금융 데이터 호스트에 접속할 수 없어 로컬 환경에서 진행해야 한다.
