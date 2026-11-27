from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = (
        "postgresql+psycopg://tendermatch:change-this-local-password@"
        "127.0.0.1:55433/tendermatch"
    )
    openai_api_key: SecretStr | None = None
    llm_classification_enabled: bool = False
    llm_classification_model: str = "gpt-6-luna"
    llm_classification_timeout_seconds: float = Field(default=20.0, gt=0, le=120)
    llm_classification_max_output_tokens: int = Field(default=128, ge=32, le=512)
    llm_classification_max_calls_per_minute: int = Field(default=20, ge=1, le=120)
    llm_classification_max_calls_per_evaluation: int = Field(default=50, ge=1, le=50)
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")


settings = Settings()
