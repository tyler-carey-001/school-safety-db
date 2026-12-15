"""Configuration management using pydantic-settings."""

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"  # "development" | "production"

    database_url: str = "sqlite:///./data/school_safety.db"

    cors_origins: str = "*"  # comma-separated allowed origins

    # Which CRDC / NCES CCD collection year the loaded data represents.
    crdc_school_year: str = "2021-22"
    ccd_school_year: str = "2021-22"

    def database_path(self) -> Path:
        """Resolve database_url (sqlite:/// or sqlite:////) to a filesystem path."""
        if self.database_url.startswith("sqlite:////"):
            return Path("/" + self.database_url[len("sqlite:////") :])
        if self.database_url.startswith("sqlite:///"):
            return Path(self.database_url[len("sqlite:///") :])
        raise ValueError(f"Unsupported database_url: {self.database_url}")

    def ensure_directories(self) -> None:
        """Create required directories if they don't exist."""
        self.database_path().parent.mkdir(parents=True, exist_ok=True)


settings = Settings()
