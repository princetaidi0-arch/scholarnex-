import os
from dataclasses import dataclass
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _positive_int(name, default):
    value = os.environ.get(name, str(default))
    try:
        parsed = int(value)
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if parsed < 1:
        raise ValueError(f"{name} must be a positive integer")
    return parsed


@dataclass(frozen=True)
class AppConfig:
    database_path: str
    app_env: str
    site_url: str
    session_days: int
    ai_free_daily_limit: int
    ai_premium_daily_limit: int
    ai_api_key: str
    ai_api_url: str
    ai_model: str
    ai_timeout_seconds: int
    paystack_secret_key: str
    payment_pending_minutes: int

    @property
    def production(self):
        return self.app_env == "production"

    @property
    def secure_cookies(self):
        return self.production

    @classmethod
    def from_env(cls):
        app_env = os.environ.get("APP_ENV", "development").strip().lower()
        if app_env not in ("development", "test", "production"):
            raise ValueError("APP_ENV must be development, test, or production")

        site_url = os.environ.get("SITE_URL", "http://127.0.0.1:4173").rstrip("/")
        if app_env == "production" and not site_url.startswith("https://"):
            raise ValueError("SITE_URL must use HTTPS in production")

        return cls(
            database_path=os.environ.get(
                "DATABASE_PATH", str(PROJECT_ROOT / "data" / "scholarsync.sqlite3")
            ),
            app_env=app_env,
            site_url=site_url,
            session_days=_positive_int("SESSION_DAYS", 7),
            ai_free_daily_limit=_positive_int("AI_FREE_DAILY_LIMIT", 5),
            ai_premium_daily_limit=_positive_int("AI_PREMIUM_DAILY_LIMIT", 50),
            ai_api_key=os.environ.get("AI_API_KEY", "").strip(),
            ai_api_url=os.environ.get(
                "AI_API_URL", "https://api.openai.com/v1/chat/completions"
            ).strip(),
            ai_model=os.environ.get("AI_MODEL", "gpt-4o-mini").strip(),
            ai_timeout_seconds=_positive_int("AI_TIMEOUT_SECONDS", 30),
            paystack_secret_key=os.environ.get("PAYSTACK_SECRET_KEY", "").strip(),
            payment_pending_minutes=_positive_int("PAYMENT_PENDING_MINUTES", 30),
        )
