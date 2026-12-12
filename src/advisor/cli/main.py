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

from advisor.cli.evidence import condition_problems, deep_merge, resolve_ref
from advisor.config import EngineConfig, Settings
from advisor.engine import (
    cashflow,
    dcf,
    decision_rules,
    dilution,
    estimates,
    fundamentals,
    market_context,
    peakout,
    position_sizing,
    sensitivity,
    signals,
    technicals,
    valuation,
)
from advisor.errors import DataUnavailableError, InvalidInputError, sanitize_error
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
from advisor.schemas.financials import FinancialSnapshot, ShareCount
from advisor.schemas.metrics import ValuationResult
from advisor.schemas.reports import AnalystReport, CommitteeReport, FinalDecision

EXIT_OK, EXIT_INVALID_REPORT, EXIT_ERROR = 0, 1, 2
REPORT_KINDS: dict[str, type[BaseModel]] = {
    "analyst": AnalystReport,
    "committee": CommitteeReport,
    "final": FinalDecision,
}
# 피어 멀티플: yfinance info 키와 기준. forward_psr은 yfinance가 주지 않아 --values로 입력
PEER_KEYS: dict[str, tuple[str | None, str]] = {
    "forward_per": ("forwardPE", "forward"),
    "forward_psr": (None, "forward"),
    "pbr": ("priceToBook", "trailing"),
    "ev_ebitda": ("enterpriseToEbitda", "trailing"),
}
MACRO_SYMBOLS = (
    ("^TNX", "미국 10년물 국채금리(%)"),
    ("KRW=X", "USD/KRW 환율"),
    ("^GSPC", "S&P 500"),
    ("^KS11", "KOSPI"),
)
# --out으로 결과를 파일에 저장할 수 있는 명령 (benchmark는 자체 저장)
SAVABLE = frozenset(
    {
        "fundamentals",
        "cashflow",
        "estimates",
        "dilution",
        "peakout",
        "turnaround",
        "technicals",
        "metrics",
        "classify",
        "signals",
        "tally",
        "valuation",
        "dcf",
        "sensitivity",
        "position-size",
        "decide",
        "macro",
    }
)
log = logging.getLogger("advisor")
Handler = Callable[[argparse.Namespace], tuple[int, Any]]


def utc_now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def make_provider(ticker: str) -> MarketDataProvider:
    return YFinanceProvider(ticker)


def peer_info(ticker: str) -> dict[str, Any]:
    return YFinanceProvider(ticker).info()


def history_closes(symbol: str) -> list[float]:
    frame = YFinanceProvider(symbol).history()
    return [float(v) for v in frame["Close"].dropna()] if not frame.empty else []


def _safe_out(raw: str) -> Path:
    """출력 파일도 작업 폴더 안으로 제한한다."""
    root = Path.cwd().resolve()
    path = (root / raw).resolve()
    if not path.is_relative_to(root):
        raise InvalidInputError("출력 경로는 프로젝트 폴더 안이어야 합니다")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _write_out(raw: str, payload: Any) -> dict[str, str]:
    path = _safe_out(raw)
    path.write_text(_to_json(payload), encoding="utf-8")
    return {"saved": path.relative_to(Path.cwd().resolve()).as_posix()}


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


def _peer_values(tickers: list[str], key: str | None) -> tuple[list[float | None], list[str]]:
    if key is None:
        raise InvalidInputError(
            "이 멀티플은 --peers 자동 조회를 지원하지 않습니다. --values를 쓰세요"
        )
    values: list[float | None] = []
    for ticker in tickers:
        raw = peer_info(ticker).get(key)
        values.append(float(raw) if isinstance(raw, int | float) else None)
    missing = [t for t, v in zip(tickers, values, strict=True) if v is None]
    return values, missing


def _cmd_benchmark(args: argparse.Namespace) -> tuple[int, Any]:
    key, basis = PEER_KEYS[args.multiple]
    tickers = (
        [TypeAdapter(Ticker).validate_python(t) for t in args.peers.split(",")]
        if args.peers
        else []
    )
    values, missing = _peer_values(tickers, key) if tickers else ([], [])
    if args.values:
        values += [float(v) for v in args.values.split(",")]
    peer_avg, count = market_context.average_multiple(values) if values else (None, 0)
    bench = valuation.MultipleBenchmark(
        peer_avg=peer_avg, history_5y_avg=args.history_avg, basis=basis
    )
    result = {
        "benchmark": bench.model_dump(mode="json"),
        "peer_count": count,
        "missing_peers": missing,
    }
    if args.out:
        _write_out(args.out, bench)
    return EXIT_OK, result


def _cmd_macro(_: argparse.Namespace) -> tuple[int, Any]:
    indicators = [
        market_context.macro_indicator(s, label, history_closes(s)) for s, label in MACRO_SYMBOLS
    ]
    return EXIT_OK, {"indicators": [i.model_dump(mode="json") for i in indicators]}


def _cmd_classify(args: argparse.Namespace) -> tuple[int, Any]:
    snapshot = _snapshot(args)
    last = snapshot.latest_annual
    if last is None:
        raise InvalidInputError("기업 유형 분류에는 연간 재무제표가 필요합니다")
    kind, reason = valuation.classify_company(snapshot.sector, last.net_income, args.force_type)
    name, basis = valuation.PRIMARY[kind]
    return EXIT_OK, {
        "company_type": kind,
        "classification_reason": reason,
        "primary_multiple": name,
        "benchmark_basis": basis,
    }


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
    manual = payload.get("conflict", {})
    derived: tuple[str, ...] = ()
    if args.signals:
        found = signals.DerivedSignals.model_validate(_read_json(args.signals))
        manual, derived = decision_rules.merge_derived(manual, found.values)
    conflict = decision_rules.ConflictInputs.model_validate(manual)
    allowed = Decimal(str(payload.get("allowed_amount", "0")))
    return EXIT_OK, decision_rules.decide(payload.get("scores", {}), conflict, allowed, derived)


def _cmd_signals(args: argparse.Namespace) -> tuple[int, Any]:
    snapshot, config = _snapshot(args), EngineConfig()
    bundle = _metrics_bundle(snapshot, config)
    val = None
    if args.valuation:
        val = ValuationResult.model_validate(_read_json(args.valuation))
    inputs = signals.SignalInputs(
        fund=bundle["fundamentals"],
        cash=bundle["cashflow"],
        peak=bundle["peakout"],
        tech=bundle["technicals"],
        val=val,
    )
    return EXIT_OK, signals.derive_signals(inputs)


def _refs(report: BaseModel) -> list[str]:
    if isinstance(report, AnalystReport):
        return [r for f in report.findings for r in f.evidence_refs]
    if isinstance(report, FinalDecision):
        return list(report.all_evidence_refs())
    if isinstance(report, CommitteeReport):
        return [r for v in report.votes for r in v.evidence_refs]
    return []


def _cmd_tally(args: argparse.Namespace) -> tuple[int, Any]:
    report = CommitteeReport.model_validate(_read_json(args.file))
    return EXIT_OK, {**report.tally(), "majority": report.majority()}


def _evidence_bundle(paths: list[str]) -> dict[str, Any]:
    """metrics.json은 최상위에, 다른 엔진 출력은 파일 이름(예: valuation)을 키로 합친다.

    같은 키(예: metrics.json의 technicals와 engine/technicals.json)는 덮어쓰지 않고 합친다.
    """
    bundle: dict[str, Any] = {}
    for raw in paths:
        data = _read_json(raw)
        stem = Path(raw).stem.replace("-", "_")
        layer = data if stem == "metrics" and isinstance(data, dict) else {stem: data}
        bundle = deep_merge(bundle, layer)
    return bundle


def _cmd_validate(args: argparse.Namespace) -> tuple[int, Any]:
    report = REPORT_KINDS[args.kind].model_validate(_read_json(args.file))
    bundle = _evidence_bundle(args.metrics) if args.metrics else None
    missing = [r for r in _refs(report) if bundle is not None and not resolve_ref(bundle, r)]
    result: dict[str, Any] = {"valid": not missing, "missing_refs": missing}
    if isinstance(report, FinalDecision) and bundle is not None:
        problems = condition_problems(bundle, report.change_conditions)
        result = {**result, "valid": not missing and not problems, "invalid_conditions": problems}
    return (EXIT_OK if result["valid"] else EXIT_INVALID_REPORT), result


def korean_filings(ticker: str, settings: Settings) -> tuple[tuple[Any, ...], ShareCount | None]:
    """DART 공시 목록과 주식총수 현황. 주식총수는 없어도 수집을 멈추지 않는다."""
    today = utc_now().date()
    client = DartClient(settings.require_dart_key())
    filings = client.recent_filings(ticker, start=today - timedelta(days=730), end=today)
    try:
        return filings, client.share_count(ticker, today)
    except DataUnavailableError:
        return filings, None


def _filings(ticker: str, settings: Settings) -> tuple[tuple[Any, ...], ShareCount | None]:
    if market_of(ticker) == "KR":
        return korean_filings(ticker, settings)
    return EdgarClient(settings.require_edgar_user_agent()).recent_filings(ticker), None


def _cmd_fetch(args: argparse.Namespace) -> tuple[int, Any]:
    settings = _settings()
    ticker = TypeAdapter(Ticker).validate_python(args.ticker)
    filings, shares = ((), None) if args.no_filings else _filings(ticker, settings)
    usd_krw = None
    if not args.no_fx:
        usd_krw = fetch_usd_krw()
    overrides = _read_json(args.overrides) if args.overrides else None
    snapshot = build_snapshot(
        ticker, make_provider(ticker), utc_now(), filings, usd_krw, overrides, shares
    )
    path = save_snapshot(snapshot, Path(settings.cache_dir))
    return EXIT_OK, {
        "snapshot_id": snapshot.snapshot_id,
        "ticker": ticker,
        "market": market_of(ticker),
        "saved_as": path.name,
        "share_count_source": "DART" if shares is not None else None,
        "data_gaps": list(snapshot.data_gaps),
    }


def _add_snapshot(parser: argparse.ArgumentParser) -> argparse.ArgumentParser:
    parser.add_argument("--snapshot", required=True, help="fetch가 돌려준 snapshot_id")
    return parser


def _snapshot_commands(sub: Any, handlers: dict[str, Handler]) -> None:
    for name in ("fundamentals", "cashflow", "estimates", "dilution", "peakout", "turnaround"):
        _add_snapshot(sub.add_parser(name))
        handlers[name] = _metric(name)
    _add_snapshot(sub.add_parser("technicals")).add_argument("--neckline", type=float)
    handlers["technicals"] = _metric("technicals")
    _add_snapshot(sub.add_parser("metrics", help="스냅샷 기반 지표 전체"))
    handlers["metrics"] = _cmd_metrics
    cls = _add_snapshot(
        sub.add_parser("classify", help="기업 유형과 핵심 멀티플 (벤치마크 불필요)")
    )
    cls.add_argument("--force-type", choices=sorted(valuation.PRIMARY))
    handlers["classify"] = _cmd_classify
    val = _add_snapshot(sub.add_parser("valuation"))
    val.add_argument("--benchmark", required=True, help="MultipleBenchmark JSON 파일")
    val.add_argument("--force-type", choices=sorted(valuation.PRIMARY))
    handlers["valuation"] = _cmd_valuation
    _add_snapshot(sub.add_parser("dcf")).add_argument("--params", required=True)
    handlers["dcf"] = _cmd_dcf
    _add_snapshot(sub.add_parser("sensitivity")).add_argument("--per", type=float, required=True)
    handlers["sensitivity"] = _cmd_sensitivity


def _data_commands(sub: Any, handlers: dict[str, Handler]) -> None:
    fetch = sub.add_parser("fetch", help="데이터를 받아 스냅샷으로 저장")
    fetch.add_argument("--ticker", required=True)
    fetch.add_argument("--overrides", help="EstimateSet 필드(가이던스 등) JSON 파일")
    fetch.add_argument("--no-filings", action="store_true")
    fetch.add_argument("--no-fx", action="store_true")
    handlers["fetch"] = _cmd_fetch
    bench = sub.add_parser("benchmark", help="피어 멀티플 평균으로 MultipleBenchmark 생성")
    bench.add_argument("--multiple", required=True, choices=sorted(PEER_KEYS))
    bench.add_argument("--peers", help="같은 섹터 피어 티커, 쉼표 구분")
    bench.add_argument("--values", help="출처에서 확인한 피어 멀티플 값, 쉼표 구분")
    bench.add_argument("--history-avg", type=float, help="출처에서 확인한 과거 5년 평균")
    bench.add_argument("--out")
    handlers["benchmark"] = _cmd_benchmark
    sub.add_parser("macro", help="금리·환율·지수 변화율")
    handlers["macro"] = _cmd_macro


def _decision_commands(sub: Any, handlers: dict[str, Handler]) -> None:
    pos = sub.add_parser("position-size")
    pos.add_argument("--account", required=True)
    pos.add_argument("--ticker", required=True)
    pos.add_argument("--category", required=True, choices=sorted(position_sizing.CATEGORY_CAPS))
    pos.add_argument("--weight-override", type=float)
    handlers["position-size"] = _cmd_position
    dec = sub.add_parser("decide")
    dec.add_argument("--input", required=True)
    dec.add_argument("--signals", help="signals 명령 결과: 엔진 판정이 수동 충돌 입력보다 우선")
    handlers["decide"] = _cmd_decide
    sig = _add_snapshot(sub.add_parser("signals", help="충돌 규칙 입력을 엔진 지표로 판정"))
    sig.add_argument("--valuation", help="valuation 결과 JSON (없으면 가격 판정은 null)")
    handlers["signals"] = _cmd_signals
    vr = sub.add_parser("validate-report")
    vr.add_argument("--kind", required=True, choices=sorted(REPORT_KINDS))
    vr.add_argument("--file", required=True)
    vr.add_argument(
        "--metrics", action="append", help="근거로 쓸 엔진 출력 JSON (여러 번 지정 가능)"
    )
    handlers["validate-report"] = _cmd_validate
    sub.add_parser("tally", help="투자위원회 투표 집계").add_argument("--file", required=True)
    handlers["tally"] = _cmd_tally


def build_parser() -> tuple[argparse.ArgumentParser, dict[str, Handler]]:
    parser = argparse.ArgumentParser(prog="advisor", description="결정론적 투자 계산 엔진")
    sub = parser.add_subparsers(dest="command", required=True)
    handlers: dict[str, Handler] = {}
    _data_commands(sub, handlers)
    _snapshot_commands(sub, handlers)
    _decision_commands(sub, handlers)
    for name, command in sub.choices.items():
        if name in SAVABLE:
            command.add_argument("--out", help="결과를 저장할 JSON 경로 (프로젝트 폴더 안)")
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
        if code == EXIT_OK and args.command in SAVABLE and args.out:
            result = _write_out(args.out, result)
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
