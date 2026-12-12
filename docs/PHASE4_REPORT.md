# Phase 4 검증 보고서: 통합 실행, 보안 점검, 코드 리뷰

2026-12-12 · 브랜치 `feat/phase4-integration` (Phase 3 브랜치 위에 쌓음)

## 결과 요약

| 항목 | 결과 |
| --- | --- |
| 테스트 | 331개 통과 (Phase 3 대비 +27), 실데이터 테스트 2개 통과(맥) |
| 커버리지 | 95.1% (기준 80%) |
| ruff check / ruff format --check / mypy --strict | 통과 |
| 함수 길이 | 최장 40줄 (`compute_technicals`), 기준 50줄 미만 |
| 종단 실행 | AAPL, 005930.KS 모두 `/analyze-stock` 끝까지 완료, 보고서 7개 검증 통과 |
| 수정한 버그 | 실행 중 발견 10건(B0~B9) 모두 테스트 먼저 작성 후 수정 |

실데이터 실행은 클라우드 컨테이너 네트워크가 Yahoo·SEC·DART를 막아 사용자 맥에서 했다.
맥에는 `claude` CLI가 없어, `.claude/commands/analyze-stock.md` 순서대로 지휘하고 7개 에이전트는 각 정의 파일을 그대로 따르는 서브에이전트로 실행했다.

## 통합 실행

| 단계 | AAPL (1차) | 005930.KS (1차) | 005930.KS (수정 후 재실행) |
| --- | --- | --- | --- |
| fetch | 공시 60건(SEC) | DART 24건(정기 8·주요사항 15·정정 1) | 같음 |
| 애널리스트 5명 검증 | 5/5 (1명 1회 재작성) | 5/5 | 5/5, 모두 첫 시도 |
| 위원회 검증 | 통과 (매수 0·보류 3·회피 3) | 통과 (0·4·2) | 통과 (1·3·2) |
| 최종 판단표 검증 | 통과* | 통과 | 통과 (근거 누락 0, 잘못된 조건 0) |
| 면책 문구 / 5개 기준 | 있음 / 5행 | 있음 / 5행 | 있음 / 5행 |
| 엔진 판정 → 최종 | 보류 → 보류 | 보류(규칙 1) → 보류 | 보류 → 보류 |
| 소요 시간 | 약 6분 | 약 6분 | 약 6분 |

\* 커맨드 문서의 최종 검증 명령으로는 실패했다(B1, 수정함).

삼성전자 재실행에서 가격 점수가 −2(비쌈)에서 +1(PER 기준 쌈, 잠정)로 바뀌었다. 1차의 "비쌈"은 B2(EPS가 최신 실적을 놓침) 때문이었다.
두 종목 모두 계좌의 현금 비중이 20% 하한보다 낮아 허용 매수 금액이 0원이었다. 이것은 버그가 아니라 실제 계좌 상태가 반영된 결과다.

## 발견·수정한 버그

| # | 문제 | 수정 | 테스트 |
| --- | --- | --- | --- |
| B0 | DART `list.json`이 최신 100건만 줘서 대기업은 정기보고서가 밀려남 | 정기공시(A)·주요사항(B)을 나눠 조회, `total_page`를 따라 최대 5쪽, 접수번호로 중복 제거 | `TestDartPaging` 4개 |
| B1 | 최종 검증 명령이 커맨드와 CIO 정의에서 달라 AAPL이 근거 13개 누락으로 실패 | 두 문서의 명령을 하나로 통일(valuation·dcf·sensitivity·macro·position_size·technicals·decision) | `test_agent_refs` |
| B2 | Forward EPS가 마지막 연간만 연장해 최근 분기 급증을 놓침(삼성 6,929원 vs 컨센서스 75,769원) | 최근 연속 4개 분기가 더 새로우면 TTM 기준, `consensus_gap_pct`와 50% 초과 시 `warnings` | `TestTrailingBase`, `TestConsensusGap` |
| B3 | 한국 종목 주식수에 우선주가 섞였다 빠졌다 해 희석률 +11.6% 가짜 신호 | 최저치보다 우선주 수 절반 이상 많은 기간은 우선주를 빼 보통주 기준으로 보정, data_gaps 기록 | `TestKoreanShareClasses` 3개 |
| B4 | 판단 변경 조건(`change_conditions`)을 검증하지 않아 `within_band` 같은 없는 값이 통과 | 경로 존재·타입·Literal 값 목록을 검사해 `invalid_conditions`(+`allowed`)로 보고 | `TestFinalValidation` 4개 |
| B5 | `metrics.json`의 `technicals`와 `engine/technicals.json`이 같은 키라 조용히 덮어씀 | 같은 접두사는 재귀 병합 | `TestEvidenceMerge` |
| B6 | `valuation`에 벤치마크가 필수라 기업 유형을 먼저 볼 수 없음(순서 순환) | `classify` 명령 추가 | `TestClassify` 2개 |
| B7 | 흑자 기업도 턴어라운드 6단계 "통과" | 최근 3기간 손실이 없으면 `applicable=false` | `TestTurnaroundApplicability` 2개 |
| B8 | 참·거짓 값은 변경 조건에 쓸 수 없음 | `threshold`에 bool 허용(`==`만), 지표 타입 검사 | `TestBooleanConditions` 2개 |
| B9 | 현재가가 스윙 저점 아래일 때 피보나치 비율이 7.03처럼 무의미 | 저점 아래면 비율 없이 `broken` | `test_price_below_swing_low_is_broken_without_ratio` |

추가로 적정가 중간값이 현재가의 2배를 넘으면 `valuation.warnings`에 "경기 정점 실적 연장 위험"을 남긴다(삼성 재실행에서 PER 적정가가 현재가의 약 3.8배였다. 매출총이익률 0.39→0.69 급등을 그대로 연장한 결과다).

## 보안 점검표 (ECC Security-First)

| 점검 항목 | 결과 | 근거 |
| --- | --- | --- |
| API 키·User-Agent 하드코딩 없음 | 통과 | 추적 파일·전체 git 이력에서 비밀값 패턴 0건. 실제 DART 키와 UA 이메일은 `.env` 밖(캐시·보고서 포함) 어디에도 없음 |
| `.env`·`account.json`·캐시·보고서 git 제외 | 통과 | `.gitignore`에 포함, 추적 파일 0건 |
| 비밀값은 환경변수로만 로드 | 통과 | `Settings`가 `SecretStr`로 읽고, 필요할 때 `require_*`로만 꺼낸다 |
| 경계 검증(티커·계좌·외부 응답) | 통과 | Pydantic `Ticker` 패턴, `AccountProfile`(합계 ±1%·중복·20종목·손실 한도), 엔진 출력·보고서 모두 `frozen, extra="forbid"` |
| 오류 메시지 정제 | 통과 | `scrub()`이 이메일·`crtfc_key=`·경로 제거, 예상 못 한 예외는 `INTERNAL_ERROR`로 숨김, 검증 실패는 필드 위치만 출력(값 없음) |
| 임의 파일 읽기·쓰기 차단 | 통과 | 입출력 경로는 작업 폴더 안만 허용(`_safe_path`, `_safe_out`). `.env`를 `--file`로 넘겨도 "JSON 아님" 오류만 나고 내용은 출력되지 않음 |
| 에이전트 권한 | 통과 | `settings.json`이 `.env` 읽기, `env`·`printenv`·`curl`·`rm -rf` 차단. 위원회는 Bash 없음(Read·Write·Glob) |
| 외부 텍스트 = 데이터 | 통과 | CLAUDE.md 절대 규칙 5, 공시 제목은 300자로 자르고 분류 키워드만 사용 |
| 의존성 취약점 | 통과 | `pip-audit` 0건(맥, 2026-12-12) |
| 판단표에 계좌 원본 없음 | 통과 | 허용 매수 금액·현금 비중 비율만 기록, 보유 종목·금액 목록 없음 |
| SEC 요청 제한 | 통과 | `RateLimiter`로 초당 10회 이하, 429/5xx 재시도·백오프 |

남은 위험(낮음): `reports/`의 판단표에는 허용 매수 금액이 들어가므로, 이 폴더를 공유할 때는 주의가 필요하다.

## 코드 리뷰

잘 된 점
- 계산이 전부 `engine/`의 순수 함수이고 에이전트는 CLI JSON만 인용한다. 이번 실행에서 에이전트가 직접 계산한 수치는 없었다.
- 근거 경로 검증이 실제로 오류를 잡았다(AAPL의 근거 누락 13개, `within_band` 조건).
- 스키마가 에이전트 간 계약 역할을 해서 보고서 형식 오류가 재작성 1회 안에 해결됐다.

개선 권장(이번 Phase에서는 하지 않음)
1. **CIO `quality_good` 기준.** 펀더멘털 점수 ≥ 1이라 "좋지만 비싼" 경우에도 규칙 1이 안 걸릴 수 있다. 품질 판정을 점수가 아니라 엔진 지표(GP 마진 추세·순현금·FCF)로 정하는 방안을 Phase 5 후보로 둔다.
2. **변경 조건 AND 조합 없음.** 조건은 하나씩만 표현된다. 복합 조건이 필요하면 스키마 확장이 필요하다.
3. **위원회 집계 명령 없음.** 투표 집계를 CIO가 읽어서 옮긴다. `CommitteeReport.tally()`를 CLI로 노출하면 숫자 규칙을 더 엄격히 지킬 수 있다.
4. **위원회 투표에 `evidence_refs` 없음.** 지금은 rationale 안에 경로를 괄호로 적게 했다. 필드로 만들면 검증할 수 있다.
5. **경기순환 업종 적정가.** TTM 기준으로 바꾸면서 반도체처럼 정점 실적이 그대로 연장될 수 있다. 지금은 경고만 낸다. 정규화 마진(5년 평균) 시나리오를 추가하는 방안을 검토할 만하다.
6. **한국 주식수 원천.** 우선주 보정은 yfinance 값 패턴에 기댄 휴리스틱이다. OpenDART 주식총수 현황 API(`stockTotqySttus`)로 보통주·우선주를 직접 받는 편이 더 정확하다.
7. **세율.** 기본 세율 21%(미국)를 한국 종목에도 쓴다. 시장별 세율을 `EngineConfig`에 두는 것이 좋다.

## 문서 개선(이번에 반영)

- 실행 경로(`.venv/bin/python`), `--out` 출력 형식, 근거 경로 접두사 규칙, `--metrics` 하나씩 적기(zsh)
- 점수 ±1·0 기준, `estimates.warnings`·`valuation.warnings`·`turnaround.applicable` 처리
- `macro.indicators` 순서, `fib_zone` 값 의미, 적정가 유형과 투자 한도 유형의 대응
- 위원회: Glob으로 엔진 파일 목록 확인, "엔진 미지원" 표기, 유형별 비중 한도
- 위험 분석: overrides 제안은 red_flags에만, 파일은 지휘자가 만든다
