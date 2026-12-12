"""`.claude/agents`, 슬래시 커맨드, 권한 설정 파일의 형식 계약."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from advisor.cli.main import build_parser

ROOT = Path(__file__).resolve().parents[2]
AGENTS_DIR = ROOT / ".claude" / "agents"
COMMAND = ROOT / ".claude" / "commands" / "analyze-stock.md"
SETTINGS = ROOT / ".claude" / "settings.json"
EXPECTED_AGENTS = {
    "cio-orchestrator",
    "fundamental-analyst",
    "risk-forensic-analyst",
    "valuation-strategist",
    "macro-portfolio-manager",
    "technical-timing-trader",
    "investment-committee",
}
ALLOWED_TOOLS = {"Read", "Write", "Bash", "Grep", "Glob", "WebFetch", "WebSearch"}
ALLOWED_MODELS = {"sonnet", "opus", "haiku", "inherit"}
CLI_CALL = re.compile(r"python -m advisor ([a-z-]+)")


def frontmatter(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.DOTALL)
    assert match, f"{path.name}: YAML frontmatter가 없습니다"
    fields = {}
    for line in match.group(1).splitlines():
        key, _, value = line.partition(":")
        fields[key.strip()] = value.strip()
    return fields, match.group(2)


def cli_commands() -> set[str]:
    _, handlers = build_parser()
    return set(handlers)


def agent_files() -> list[Path]:
    return sorted(AGENTS_DIR.glob("*.md"))


def test_exactly_seven_agents() -> None:
    assert {p.stem for p in agent_files()} == EXPECTED_AGENTS


@pytest.mark.parametrize("path", agent_files(), ids=lambda p: p.stem)
class TestAgentFile:
    def test_frontmatter_fields(self, path: Path) -> None:
        fields, body = frontmatter(path)
        assert fields["name"] == path.stem
        assert len(fields["description"]) >= 30
        tools = {t.strip() for t in fields["tools"].split(",")}
        assert tools <= ALLOWED_TOOLS
        assert fields["model"] in ALLOWED_MODELS
        assert len(body.strip()) > 200

    def test_cli_calls_exist(self, path: Path) -> None:
        _, body = frontmatter(path)
        assert set(CLI_CALL.findall(body)) <= cli_commands()

    def test_forbids_mental_math(self, path: Path) -> None:
        _, body = frontmatter(path)
        assert "직접 계산하지" in body

    def test_declares_output_schema(self, path: Path) -> None:
        _, body = frontmatter(path)
        assert re.search(r"AnalystReport|CommitteeReport|FinalDecision", body)


def test_calculating_agents_have_bash_but_committee_does_not() -> None:
    for path in agent_files():
        fields, _ = frontmatter(path)
        tools = {t.strip() for t in fields["tools"].split(",")}
        if path.stem == "investment-committee":
            assert "Bash" not in tools
        else:
            assert "Bash" in tools


def test_analyze_stock_command() -> None:
    fields, body = frontmatter(COMMAND)
    assert fields["description"]
    assert fields["argument-hint"]
    assert "$ARGUMENTS" in body
    for agent in EXPECTED_AGENTS:
        assert agent in body
    assert set(CLI_CALL.findall(body)) <= cli_commands()
    assert "validate-report" in body


def test_settings_restrict_bash_and_protect_secrets() -> None:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    allow = settings["permissions"]["allow"]
    deny = settings["permissions"]["deny"]
    assert any(rule.startswith("Bash(python -m advisor") for rule in allow)
    assert not any(rule in {"Bash", "Bash(*)"} for rule in allow)
    assert any(".env" in rule for rule in deny)


def test_claude_md_states_core_rules() -> None:
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    for phrase in ("python -m advisor", "직접 계산하지", "80", "투자 권유가 아닙니다", "pytest"):
        assert phrase in text


def test_example_inputs_are_valid() -> None:
    from advisor.schemas.account import AccountProfile

    example = json.loads((ROOT / "examples" / "account.example.json").read_text(encoding="utf-8"))
    assert AccountProfile.model_validate(example).currency == "KRW"
