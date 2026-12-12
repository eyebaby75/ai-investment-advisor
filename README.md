# AI 투자 자문회사 (Multi-Agent Investment Advisory Firm)

Claude Code 서브에이전트 7개와 Python 결정론적 계산 엔진으로 구성한 개인용 투자 분석 시스템입니다.
모든 수치는 `src/advisor/` 엔진이 계산하고, 에이전트는 엔진 출력만 해석·토론합니다.

- 분석 대상: 미국·한국 상장 종목
- 계좌 금액: 원화(KRW) 입력

## 진행 상황

| Phase | 내용 | 상태 |
| --- | --- | --- |
| 1 | 아키텍처 설계 및 구현 계획 ([docs/PHASE1_PLAN.md](docs/PHASE1_PLAN.md)) | 완료 |
| 2 | 결정론적 계산 엔진 TDD 구현 ([docs/PHASE2_REPORT.md](docs/PHASE2_REPORT.md)) | 검토 중 |
| 3 | 에이전트·슬래시 커맨드 구축 ([docs/PHASE3_REPORT.md](docs/PHASE3_REPORT.md)) | 검토 중 |
| 4 | 통합 검증 및 보안 리뷰 | 대기 |

> 이 시스템의 출력은 개인 의사결정 보조 자료이며 투자 권유가 아닙니다.

## 사용법

```bash
cp examples/account.example.json account.json   # 내 계좌(원화)로 수정, git에 올라가지 않음
cp .env.example .env                             # SEC_EDGAR_USER_AGENT, DART_API_KEY
claude                                           # 프로젝트 폴더에서 Claude Code 실행
> /analyze-stock AAPL
> /analyze-stock 005930.KS
```

결과는 `reports/<TICKER>/<날짜>/final.md`(판단표)와 각 에이전트 JSON으로 남습니다.

## 개발 환경

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env            # SEC_EDGAR_USER_AGENT, DART_API_KEY 입력
pytest --cov                    # 단위·계약·통합 테스트 (네트워크 차단)
pytest -m live                  # 실제 yfinance 호출 확인 (선택)
python -m advisor --help        # 엔진 CLI 명령 목록
```
