"""Central settings, read from environment variables or a .env file."""
import os

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _sanitize_no_proxy() -> None:
    """httpx 0.28.1 cannot parse bracketed IPv6 entries (e.g. ``[::1]``) in
    NO_PROXY/no_proxy: merely constructing any httpx client then raises
    ``InvalidURL: Invalid port: ':1]'``, which kills every crawl before it
    fetches anything. Drop just those entries; the proxy itself and the
    plain ``localhost``/``127.0.0.1`` bypasses are kept."""
    for key in ("NO_PROXY", "no_proxy"):
        val = os.environ.get(key)
        if not val:
            continue
        kept = [e.strip() for e in val.split(",") if e.strip() and "[" not in e]
        if len(kept) != len([e for e in val.split(",") if e.strip()]):
            os.environ[key] = ",".join(kept)


_sanitize_no_proxy()


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Required, no default: there used to be a default database URL with
    # the weak password wat/wat baked in, so any install that forgot .env
    # silently ran on a guessable credential. Set DATABASE_URL in .env
    # (see .env.example); without it Settings() fails fast with a clear
    # "Field required" error instead of connecting anywhere. Tests set a
    # dummy DATABASE_URL in tests/conftest.py (never connected to).
    database_url: str = Field(
        ...,
        description="PostgreSQL URL, e.g. postgresql+psycopg://wat:<password>@localhost:5432/wat. "
        "Required: set DATABASE_URL in .env; there is no default password.",
    )
    redis_url: str = "redis://localhost:6379/0"
    # Run Celery tasks inline (no worker needed). Handy for local testing.
    celery_eager: bool = False
    # Automatic retention (P3-11): finished crawls older than this many days
    # are deleted by the cleanup_old_crawls Celery task. 0 = disabled
    # (default): nothing is ever deleted automatically; delete crawls by
    # hand with DELETE /api/crawls/{id}.
    retention_days: int = 0

    psi_api_key: str = ""
    # Google key for Knowledge Graph + Places (NAP consistency). Falls back
    # to the PageSpeed key when empty: the same Google Cloud key works for
    # all three APIs when they are enabled on the project.
    google_api_key: str = ""
    kg_api_key: str = ""
    # Path to a Google service account JSON key, or the JSON itself
    gsc_service_account: str = ""
    chrome_path: str = ""
    # PDF Studio (bundled Paperform service) used for designed PDF reports
    paperform_url: str = "http://localhost:8001"
    # Analysis chatbot. Any OpenAI-compatible chat endpoint. Default is Google Gemini's
    # OpenAI-compatible endpoint (free tier). With no key the chatbot answers from the crawl
    # data with a rule engine and says so. Same variable names as the PDF Studio backend.
    ai_api_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    ai_api_key: str = ""
    ai_api_model: str = ""

    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36 WebsiteAnalysisTool/1.0"
    )
    mobile_user_agent: str = (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Mobile Safari/537.36 WebsiteAnalysisTool/1.0"
    )
    cors_origins: str = "http://localhost:3000"


settings = Settings()
