from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    database_url: str
    session_secret: str = Field(min_length=8)
    frontend_origin: str
    cookie_secure: bool = False
    session_ttl_days: int = Field(default=30, ge=1, le=365)
    enable_dev_clock: bool = False
    model_base_url: str = ""
    model_api_key: str = ""
    model_name: str = ""
    model_thinking_mode: Literal["enabled", "disabled"] | None = None
    model_timeout_seconds: int = Field(default=15, ge=1, le=120)
    pet_daily_model_call_limit: int = Field(default=40, ge=1)
    pet_conversation_timeout_minutes: int = Field(default=30, ge=1)
    personality_evolve_hour: int = Field(default=4, ge=0, le=23)
    safety_log_retention_days: int = Field(default=30, ge=1, le=365)

    @model_validator(mode="after")
    def validate_model_configuration(self) -> Self:
        configured = [
            bool(self.model_base_url.strip()),
            bool(self.model_api_key.strip()),
            bool(self.model_name.strip()),
        ]
        if any(configured) and not all(configured):
            raise ValueError(
                "MODEL_BASE_URL, MODEL_API_KEY and MODEL_NAME must be configured together"
            )
        return self


class EnvironmentSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    database_url: str = "sqlite:///./data/hipaw.db"
    session_secret: str
    frontend_origin: str = "http://localhost:3000"
    cookie_secure: bool = False
    session_ttl_days: int = 30
    fake_now: str | None = Field(default=None, validation_alias="HIPAW_FAKE_NOW")
    enable_dev_clock: bool = Field(default=False, validation_alias="HIPAW_ENABLE_DEV_CLOCK")
    model_base_url: str = ""
    model_api_key: str = ""
    model_name: str = ""
    model_thinking_mode: Literal["enabled", "disabled"] | None = None
    model_timeout_seconds: int = 15
    pet_daily_model_call_limit: int = 40
    pet_conversation_timeout_minutes: int = 30
    personality_evolve_hour: int = 4
    safety_log_retention_days: int = 30

    def to_app_config(self) -> AppConfig:
        return AppConfig.model_validate(self.model_dump())
