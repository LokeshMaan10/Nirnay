"""Settings, read from environment variables and backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    database_url: str | None = None
    frontend_origins: str = "http://localhost:3000"
    load_models: str = "intent,risk,attack,search"  # leave a name out to start without that model
    risk_model_version: int = 2
    # The reviewer page needs both. If one is missing, the page is off and the rest works.
    reviewer_password: str = ""
    session_secret: str = ""
    # The language model that helps to read messages. Without a key it is off.
    groq_api_key: SecretStr = SecretStr("")  # never shown when somebody prints the settings
    llm_reader: str = "on"  # the emergency switch: anything but "on" is off
    # May it also write answers about the rules? Off unless it is "on": they missed a pass mark.
    llm_answers: str = "off"
    llm_a_day: int = 80  # calls for each model
    # "langgraph" lets LangGraph run the steps of a message (app/agent.py). Needs about 21 MB more.
    agent_layer: str = "off"

    @field_validator("llm_reader", mode="before")
    @classmethod
    def _switch(cls, value: str) -> str:
        return str(value).strip().lower() or "on"

    @field_validator("agent_layer", "llm_answers", mode="before")
    @classmethod
    def _off_if_empty(cls, value: str) -> str:
        return str(value).strip().lower() or "off"

    @field_validator("llm_a_day", mode="before")
    @classmethod
    def _number(cls, value: str | int) -> str | int:
        return 80 if value == "" else value  # an empty line in .env

    @property
    def sqlalchemy_url(self) -> str | None:
        """The database URL with the psycopg 3 driver named explicitly.

        Neon hands out plain ``postgresql://`` URLs. SQLAlchemy would pick the
        old psycopg2 driver for those, which we do not install.
        """
        url = (self.database_url or "").strip()
        if not url:
            return None
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.frontend_origins.split(",") if o.strip()]

    @property
    def models(self) -> list[str]:
        return [m.strip() for m in self.load_models.split(",") if m.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
