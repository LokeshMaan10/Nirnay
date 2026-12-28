"""Settings, read from environment variables and backend/.env."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8", extra="ignore")

    database_url: str | None = None
    frontend_origins: str = "http://localhost:3000"
    load_models: str = "intent,risk"  # leave a name out to start without that model
    risk_model_version: int = 2
    # The reviewer page needs both. If one is missing, the page is off and the rest works.
    reviewer_password: str = ""
    session_secret: str = ""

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
