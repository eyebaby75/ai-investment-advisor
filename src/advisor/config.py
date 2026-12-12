"""환경변수 설정과 엔진 파라미터. 비밀값은 SecretStr로만 다룬다."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from advisor.errors import ConfigError
from advisor.schemas.common import FrozenModel

Fraction = Annotated[float, Field(gt=0, lt=1)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    sec_edgar_user_agent: SecretStr | None = None
    dart_api_key: SecretStr | None = None
    advisor_debug: bool = False
    cache_dir: str = "data/cache"
    reports_dir: str = "reports"

    def require_edgar_user_agent(self) -> str:
        if self.sec_edgar_user_agent is None:
            raise ConfigError("SEC_EDGAR_USER_AGENT 환경변수가 필요합니다 (.env.example 참고)")
        return self.sec_edgar_user_agent.get_secret_value()

    def require_dart_key(self) -> str:
        if self.dart_api_key is None:
            raise ConfigError("DART_API_KEY 환경변수가 필요합니다 (.env.example 참고)")
        return self.dart_api_key.get_secret_value()


class EngineConfig(FrozenModel):
    """하드코딩 대신 주입하는 계산 파라미터."""

    assumed_drawdown: Fraction = 0.30  # 투자 상한 공식의 가정 하락률
    cash_floor: Fraction = 0.20  # 최소 현금 비중
    scenario_growth_delta: Fraction = 0.05  # 상향/하향 시나리오 매출 성장률 가감
    per_change_per_100bp: Annotated[float, Field(ge=-0.5, le=0)] = -0.10
    breakout_volume_multiple: Annotated[float, Field(ge=1)] = 1.5
    breakout_hold_days: Annotated[int, Field(ge=1)] = 5
    trend_flat_tolerance: Fraction = 0.01  # 마진 추세 보합 판정 허용폭 (1%p)
    default_tax_rate: Fraction = 0.21  # 미국 연방 법인세율
    # 한국: 2026년 법인세 최고세율 25%(2025년 세법개정, 1%p 인상) + 지방소득세 10% = 27.5%
    kr_tax_rate: Fraction = 0.275
    consensus_gap_warning: Fraction = 0.50  # 엔진 EPS가 컨센서스와 이만큼 벌어지면 경고

    def tax_rate_for(self, market: str) -> float:
        return self.kr_tax_rate if market == "KR" else self.default_tax_rate
