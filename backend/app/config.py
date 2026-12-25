"""Runtime configuration. Every value can be set with a ROOTLINE_ environment variable."""
from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ROOTLINE_", env_file=".env", extra="ignore")

    product_name: str = "Rootline"
    environment: str = "development"  # development | production
    version: str = "development"  # set in the image when a release is built
    data_dir: Path = BACKEND_DIR / ".data"
    database_url: str = ""

    # Comma-separated. The first key encrypts; the rest still decrypt, which is how keys are rotated.
    secret_keys: str = ""
    session_hours: int = 12
    cookie_secure: bool = False
    allowed_origins: str = ""

    # Run collection, detection, investigation and delivery inside the API process.
    # Set to false and run `python -m app.worker` to host them separately.
    run_worker: bool = True
    detection_interval_s: float = 2.0

    # Printed by the installer. It opens the page that creates the first administrator, and stops working once one exists.
    setup_code: str = ""

    # Demonstration workspace. When set, the UI offers the simulator's failure scenarios.
    demo_mode: bool = False
    simulator_control_url: str = ""

    # Webhooks may not target private networks unless this is on (on-premises installs).
    allow_private_webhooks: bool = False

    # AI investigation defaults; organisations can override them in Settings.
    ai_provider: str = "none"  # none | ollama | openai_compatible | anthropic
    ai_model: str = ""
    ai_base_url: str = ""
    ai_api_key: str = ""
    ai_timeout_s: float = 180
    ai_max_attempts: int = 2

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    smtp_starttls: bool = True

    # Meta's WhatsApp Cloud API. Set by whoever runs the server, never by a workspace.
    whatsapp_api_url: str = "https://graph.facebook.com/v26.0"

    frontend_dist: Path = BACKEND_DIR.parent / "frontend" / "dist"

    @model_validator(mode="after")
    def _keep_demo_apart(self):
        if self.environment == "production" and (self.demo_mode or self.simulator_control_url):
            raise ValueError("The demonstration cannot run in production. Remove ROOTLINE_DEMO_MODE and ROOTLINE_SIMULATOR_CONTROL_URL.")
        return self

    @property
    def db_url(self) -> str:
        if self.database_url:
            return self.database_url
        self.data_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{self.data_dir / 'rootline.db'}"

    def encryption_keys(self) -> list[str]:
        keys = [k.strip() for k in self.secret_keys.split(",") if k.strip()]
        if keys:
            return keys
        if self.environment == "production":
            raise RuntimeError("ROOTLINE_SECRET_KEYS must be set in production.")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = self.data_dir / "dev-secret.key"
        if not path.exists():
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(secrets.token_urlsafe(32))
        return [path.read_text().strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
