"""에이전트가 호출하는 유일한 진입점: python -m advisor <명령> → JSON stdout."""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter, ValidationError

from advisor.config import EngineConfig, Settings
from advisor.engine import (
    cashflow,
    dcf,
    decision_rules,
    dilution,
    estimates,
    fundamentals,
    peakout,
    position_sizing,
    sensitivity,
    technicals,
    valuation,
)
from advisor.errors import InvalidInputError, sanitize_error
from advisor.io.cache import load_snapshot, save_snapshot
from advisor.io.dart_source import DartClient
from advisor.io.edgar_source import EdgarClient
from advisor.io.yfinance_source import (
    MarketDataProvider,
    YFinanceProvider,
    build_snapshot,
    fetch_usd_krw,
)
from advisor.schemas.account import AccountProfile
from advisor.schemas.common import Ticker, market_of
from advisor.schemas.financials import FinancialSnapshot
from advisor.schemas.reports import AnalystReport, CommitteeReport, FinalDecision

EXIT_OK, EXIT_INVALID_REPORT, EXIT_ERROR = 0, 1, 2
REPORT_KINDS: dict[str, type[BaseModel]] = {
    "analyst": AnalystReport,
    "committee": CommitteeReport,
    "final": FinalDecision,
}
log = logging.getLogger("advisor")
Handler = Callable[[argparse.Namespace], tuple[int, Any]]


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def make_provider(ticker: str) -> MarketDataProvider:
    return YFinanceProvider(ticker)


def _safe_path(raw: str) -> Path:
    """입력 파일은 현재 작업 폴더 안에 있어야 한다 (임의 파일 읽기 방지)."""
    root = Path.cwd().resolve()
    path = (root / raw).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise InvalidInputError("입력 파일은 프로젝트 폴더 안의 존재하는 파일이어야 합니다")
    return path


def _read_json(raw: str) -> Any:
    try:
        return json.loads(_safe_path(raw).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise InvalidInputError("입력 파일이 올바른 JSON이 아닙니다") from exc


def _settings() -> Settings:
    return Settings()


def _snapshot(args: argparse.Namespace) -> FinancialSnapshot:
    return load_snapshot(args.snapshot, Path(_settings().cache_dir))


def _runway(snapshot: FinancialSnapshot) -> float | None:
    return cashflow.compute_cashflow(snapshot).cash_runway_months


def _metrics_bundle(snapshot: FinancialSnapshot, config: EngineConfig) -> dict[str, BaseModel]:
    return {
        "fundamentals": fundamentals.compute_fundamentals(snapshot, config),
        "cashflow": cashflow.compute_cashflow(snapshot),
        "estimates": estimates.estimate_earnings(snapshot, config),
        "dilution": dilution.compute_dilution(snapshot, _runway(snapshot)),
        "peakout": peakout.peakout_checklist(snapshot),
        "turnaround": peakout.turnaround_stage(snapshot.annual),
        "technicals": technicals.compute_technicals(snapshot.price, config),
    }


def _metric(name: str) -> Handler:
    def handler(args: argparse.Namespace) -> tuple[int, Any]:
        snapshot, config = _snapshot(args), EngineConfig()
        if name == "technicals":
            return EXIT_OK, technicals.compute_technicals(snapshot.price, config, args.neckline)
        return EXIT_OK, _metrics_bundle(snapshot, config)[name]

    return handler


def _cmd_metrics(args: argparse.Namespace) -> tuple[int, Any]:
    snapshot = _snapshot(args)
    bundle = _metrics_bundle(snapshot, EngineConfig())
    return EXIT_OK, {k: v.model_dump(mode="json") for k, v in bundle.items()}


def _cmd_valuation(args: argparse.Namespace) -> tuple[int, Any]:
    snapshot, config = _snapshot(args), EngineConfig()
    bench = valuation.MultipleBenchmark.model_validate(_read_json(args.benchmark))
    estimate = estimates.estimate_earnings(snapshot, config)
    return EXIT_OK, valuation.value_company(snapshot, estimate, bench, args.force_type)


def _cmd_dcf(args: argparse.Namespace) -> tuple[int, Any]:
    snapshot = _snapshot(args)
    last = snapshot.latest_annual
    if last is None:
        raise InvalidInputError("DCF에는 연간 재무제표가 필요합니다")
    params = _read_json(args.params)
    inputs = dcf.DcfInputs(
        base_fcf=cashflow.free_cash_flow(last),
        net_cash=fundamentals.net_cash(last),
        shares=last.shares_diluted,
        **params,
    )
    return EXIT_OK, dcf.dcf_value(inputs, snapshot.price.last_close)


def _cmd_sensitivity(args: argparse.Namespace) -> tuple[int, Any]:
    snapshot, config = _snapshot(args), EngineConfig()
    estimate = estimates.estimate_earnings(snapshot, config)
    eps = {k: v.forward_eps for k, v in estimate.scenarios.items()}
    return EXIT_OK, sensitivity.valuation_band(eps, args.per, config.per_change_per_100bp)


def _cmd_position(args: argparse.Namespace) -> tuple[int, Any]:
    account = AccountProfile.model_validate(_read_json(args.account))
    ticker = TypeAdapter(Ticker).validate_python(args.ticker)
    return EXIT_OK, position_sizing.allowed_buy_amount(
        account, ticker, args.category, EngineConfig(), args.weight_override
    )


def _cmd_decide(args: argparse.Namespace) -> tuple[int, Any]:
    payload = _read_json(args.input)
    conflict = decision_rules.ConflictInputs.model_validate(payload.get("conflict", {}))
    allowed = Decimal(str(payload.get("allowed_amount", "0")))
    return EXIT_OK, decision_rules.decide(payload.get("scores", {}), conflict, allowed)


def resolve_ref(bundle: Any, ref: str) -> bool:
    """'cashflow.fcf.3' 같은 근거 경로가 지표 묶음 안에 실제로 있는지 확인한다."""
    node = bundle
    for part in ref.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            return False
    return True


def _refs(report: BaseModel) -> list[str]:
    if isinstance(report, AnalystReport):
        return [r for f in report.findings for r in f.evidence_refs]
    if isinstance(report, FinalDecision):
        return list(report.all_evidence_refs())
    return []


def _cmd_validate(args: argparse.Namespace) -> tuple[int, Any]:
    report = REPORT_KINDS[args.kind].model_validate(_read_json(args.file))
    bundle = _read_json(args.metrics) if args.metrics else None
    missing = [r for r in _refs(report) if bundle is not None and not resolve_ref(bundle, r)]
    return (EXIT_OK if not missing else EXIT_INVALID_REPORT), {
        "valid": not missing,
        "missing_refs": missing,
    }


def _filings(ticker: str, settings: Settings) -> tuple[Any, ...]:
    if market_of(ticker) == "KR":
        today = utc_now().date()
        return DartClient(settings.require_dart_key()).recent_filings(
            ticker, start=today - timedelta(days=730), end=today
        )
    return EdgarClient(settings.require_edgar_user_agent()).recent_filings(ticker)


def _cmd_fetch(args: argparse.Namespace) -> tuple[int, Any]:
    settings = _settings()
    ticker = TypeAdapter(Ticker).validate_python(args.ticker)
    filings = () if args.no_filings else _filings(ticker, settings)
    usd_krw = None
    if not args.no_fx:
        usd_krw = fetch_usd_krw()
    overrides = _read_json(args.overrides) if args.overrides else None
    snapshot = build_snapshot(ticker, make_provider(ticker), utc_now(), filings, usd_krw, overrides)
    path = save_snapshot(snapshot, Path(settings.cache_dir))
    return EXIT_OK, {
        "snapshot_id": snapshot.snapshot_id,
        "ticker": ticker,
        "market": market_of(ticker),
        "saved_as": path.name,
        "data_gaps": list(snapshot.data_gaps),
    }


def _add_snapshot(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--snapshot", required=True, help="fetch가 돌려준 snapshot_id")
    return parser


def build_parser() -> tuple[argparse.ArgumentParser, dict[str, Handler]]:
    parser = argparse.ArgumentParser(prog="advisor", description="결정론적 투자 계산 엔진")
    sub = parser.add_subparsers(dest="command", required=True)
    handlers: dict[str, Handler] = {}
    fetch = sub.add_parser("fetch", help="데이터를 받아 스냅샷으로 저장")
    fetch.add_argument("--ticker", required=True)
    fetch.add_argument("--overrides", help="EstimateSet 필드(가이던스 등) JSON 파일")
    fetch.add_argument("--no-filings", action="store_true")
    fetch.add_argument("--no-fx", action="store_true")
    handlers["fetch"] = _cmd_fetch
    for name in ("fundamentals", "cashflow", "estimates", "dilution", "peakout", "turnaround"):
        _add_snapshot(sub.add_parser(name))
        handlers[name] = _metric(name)
    _add_snapshot(sub.add_parser("technicals")).add_argument("--neckline", type=float)
    handlers["technicals"] = _metric("technicals")
    _add_snapshot(sub.add_parser("metrics", help="스냅샷 기반 지표 전체"))
    handlers["metrics"] = _cmd_metrics
    val = _add_snapshot(sub.add_parser("valuation"))
    val.add_argument("--benchmark", required=True, help="MultipleBenchmark JSON 파일")
    val.add_argument("--force-type", choices=sorted(valuation.PRIMARY))
    handlers["valuation"] = _cmd_valuation
    _add_snapshot(sub.add_parser("dcf")).add_argument("--params", required=True)
    handlers["dcf"] = _cmd_dcf
    _add_snapshot(sub.add_parser("sensitivity")).add_argument("--per", type=float, required=True)
    handlers["sensitivity"] = _cmd_sensitivity
    pos = sub.add_parser("position-size")
    pos.add_argument("--account", required=True)
    pos.add_argument("--ticker", required=True)
    pos.add_argument("--category", required=True, choices=sorted(position_sizing.CATEGORY_CAPS))
    pos.add_argument("--weight-override", type=float)
    handlers["position-size"] = _cmd_position
    sub.add_parser("decide").add_argument("--input", required=True)
    handlers["decide"] = _cmd_decide
    vr = sub.add_parser("validate-report")
    vr.add_argument("--kind", required=True, choices=sorted(REPORT_KINDS))
    vr.add_argument("--file", required=True)
    vr.add_argument("--metrics", help="metrics 명령 출력 JSON (근거 경로 검증용)")
    handlers["validate-report"] = _cmd_validate
    return parser, handlers


def _to_json(result: Any) -> str:
    if isinstance(result, BaseModel):
        result = result.model_dump(mode="json")
    return json.dumps(result, ensure_ascii=False, indent=2, default=str)


def _invalid(exc: ValidationError) -> dict[str, Any]:
    """검증 실패 시 필드 위치만 알리고 입력값은 노출하지 않는다."""
    fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
    return {"error": {"code": "INVALID_INPUT", "message": "입력 검증 실패", "fields": fields}}


def main(argv: Sequence[str] | None = None) -> int:
    parser, handlers = build_parser()
    args = parser.parse_args(argv)
    try:
        code, result = handlers[args.command](args)
    except ValidationError as exc:
        code, result = EXIT_ERROR, _invalid(exc)
    except Exception as exc:
        if _settings().advisor_debug:
            logging.basicConfig(filename="advisor-debug.log", level=logging.DEBUG)
            log.exception("command failed")
        code, result = EXIT_ERROR, sanitize_error(exc)
    sys.stdout.write(_to_json(result) + "\n")
    return code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
