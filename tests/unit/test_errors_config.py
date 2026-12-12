from __future__ import annotations

import pytest

from advisor.config import EngineConfig, Settings
from advisor.errors import AdvisorError, DataUnavailableError, sanitize_error


class TestSanitizeError:
    def test_domain_error_keeps_code_and_safe_message(self) -> None:
        # Arrange
        error = DataUnavailableError("재무제표를 찾을 수 없습니다")
        # Act
        payload = sanitize_error(error)
        # Assert
        assert payload == {
            "error": {"code": "DATA_UNAVAILABLE", "message": "재무제표를 찾을 수 없습니다"}
        }

    def test_unexpected_error_hides_internal_details(self) -> None:
        error = RuntimeError("/home/user/secret path token=abc123 Traceback")
        payload = sanitize_error(error)
        assert payload["error"]["code"] == "INTERNAL_ERROR"
        assert "secret" not in payload["error"]["message"]
        assert "abc123" not in str(payload)

    def test_domain_message_is_scrubbed_of_emails_and_keys(self) -> None:
        error = AdvisorError("요청 실패 me@example.com crtfc_key=ABCDEF123")
        message = sanitize_error(error)["error"]["message"]
        assert "me@example.com" not in message
        assert "ABCDEF123" not in message


class TestSettings:
    def test_reads_secrets_from_env_without_exposing_them(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("SEC_EDGAR_USER_AGENT", "Tester tester@example.com")
        monkeypatch.setenv("DART_API_KEY", "dart-secret")
        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        assert settings.dart_api_key is not None
        assert settings.dart_api_key.get_secret_value() == "dart-secret"
        assert "dart-secret" not in repr(settings)
        assert "tester@example.com" not in repr(settings)

    def test_missing_user_agent_raises_config_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("SEC_EDGAR_USER_AGENT", raising=False)
        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        with pytest.raises(AdvisorError, match="SEC_EDGAR_USER_AGENT"):
            settings.require_edgar_user_agent()

    def test_missing_dart_key_raises_config_error(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DART_API_KEY", raising=False)
        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        with pytest.raises(AdvisorError, match="DART_API_KEY"):
            settings.require_dart_key()


class TestEngineConfig:
    def test_defaults_are_conservative(self) -> None:
        config = EngineConfig()
        assert config.cash_floor == pytest.approx(0.20)
        assert config.breakout_hold_days == 5
        assert 0 < config.assumed_drawdown < 1

    def test_rejects_invalid_drawdown(self) -> None:
        with pytest.raises(ValueError):
            EngineConfig(assumed_drawdown=0)
