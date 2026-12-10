import os
from typing import Annotated, List, Optional, Union

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

_DEV_CORS_ORIGINS = ("http://localhost:3000", "http://127.0.0.1:3000", "http://localhost:8000")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=[".env", "../.env"],
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore"
    )

    ENVIRONMENT: str = "development"
    DEBUG: bool = False
    PROJECT_NAME: str = "RADAR Web Intelligence Platform"
    API_V1_PREFIX: str = "/api/v1"

    # Security & JWT
    SECRET_KEY: str = "change_this_to_a_secure_random_secret_in_production_radar_2026_xyz"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7

    # Registration & sessions
    # None = allowed outside production, disabled in production unless set explicitly.
    ALLOW_PUBLIC_REGISTRATION: Optional[bool] = None
    # Auth cookies for the web app. COOKIE_SECURE=None -> Secure flag only in production.
    COOKIE_SECURE: Optional[bool] = None
    COOKIE_SAMESITE: str = "lax"
    ACCESS_COOKIE_NAME: str = "radar_access"
    REFRESH_COOKIE_NAME: str = "radar_refresh"
    # Carries no secret: lets the web app's edge middleware know a session exists, since the
    # refresh cookie is path-scoped to the auth routes and never sent with page requests.
    SESSION_HINT_COOKIE_NAME: str = "radar_session"

    # Abuse protection
    LOGIN_RATE_LIMIT_PER_MINUTE: int = 5
    REGISTER_RATE_LIMIT_PER_HOUR: int = 5
    TRUST_PROXY_HEADERS: bool = False  # honour X-Forwarded-For only behind a trusted proxy

    # CORS. Only needed when a browser calls the API from another origin; when the frontend
    # proxies /api (Next.js rewrites, e.g. on Vercel) none is needed. In production the local
    # development defaults below are dropped unless set explicitly.
    BACKEND_CORS_ORIGINS: Annotated[List[str], NoDecode] = list(_DEV_CORS_ORIGINS)

    # Database URLs (Using 127.0.0.1:5433 to avoid collision with any existing local Windows PostgreSQL service)
    # Any Postgres URL works (postgres://, postgresql://, postgresql+asyncpg://, as hosting
    # providers such as Render hand out). The async URL and DATABASE_SYNC_URL are derived from
    # it unless DATABASE_SYNC_URL is set explicitly.
    DATABASE_URL: str = "postgresql+asyncpg://radar_user:radar_secure_pass@127.0.0.1:5433/radar_db"
    DATABASE_SYNC_URL: str = ""

    # Redis & Celery. Broker and result backend default to REDIS_URL, so one Redis/Valkey
    # instance (e.g. a Render Key Value) is enough.
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = ""
    CELERY_RESULT_BACKEND: str = ""

    # SSRF & Scraping Politeness
    ENFORCE_SSRF_PROTECTION: bool = True
    ALLOWED_OUTBOUND_PORTS: Annotated[List[int], NoDecode] = [80, 443]
    HTTP_USER_AGENT: str = "RadarBot/1.0 (+https://radar-intel.local/bot; bot@radar-intel.local)"
    MAX_REDIRECT_HOPS: int = 5
    DEFAULT_REQUEST_TIMEOUT: float = 20.0
    MAX_RESPONSE_BYTES: int = 5 * 1024 * 1024  # hard cap on any fetched body

    # Observability
    LOG_FORMAT: Optional[str] = None   # "json" | "text"; default: json in production, text otherwise
    LOG_LEVEL: Optional[str] = None    # default: DEBUG when DEBUG=true, else INFO
    METRICS_ENABLED: bool = True
    METRICS_TOKEN: Optional[str] = None  # if set, GET /metrics requires "Authorization: Bearer <token>"
    SENTRY_DSN: Optional[str] = None
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0
    APP_RELEASE: Optional[str] = None  # e.g. git SHA; tagged on Sentry events and the metrics build info

    # Job execution
    PIPELINE_SOFT_TIME_LIMIT_SECONDS: int = 1500  # raises inside the task so it can record FAILED
    PIPELINE_TIME_LIMIT_SECONDS: int = 1800       # hard kill; the reaper cleans up after it
    QUEUED_RUN_STALE_AFTER_SECONDS: int = 6 * 3600  # QUEUED this long = never picked up
    TASK_DISPATCH_TIMEOUT_SECONDS: float = 5.0

    @field_validator("ALLOWED_OUTBOUND_PORTS", mode="before")
    @classmethod
    def assemble_allowed_ports(cls, v: Union[str, List[int]]) -> List[int]:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                import json
                try:
                    return json.loads(v)
                except Exception:
                    pass
            return [int(p.strip()) for p in v.split(",") if p.strip()]
        return v

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                import json
                try:
                    return json.loads(v)
                except Exception:
                    pass
            return [origin.strip() for origin in v.split(",") if origin.strip()]
        return v

    # AI Configuration
    AI_ENABLED: bool = False
    DEFAULT_AI_PROVIDER: str = "gemini"
    GEMINI_API_KEY: str | None = None
    OPENAI_API_KEY: str | None = None
    LOCAL_LLM_BASE_URL: str = "http://localhost:11434/v1"
    LOCAL_LLM_MODEL: str = "llama3.2"

    # Optional 3rd Party API keys
    GOOGLE_PLACES_API_KEY: str | None = None
    GOOGLE_LOOKUPS_PER_MINUTE: int = 20  # live "Look up on Google" calls per user

    # Data retention in days, applied daily (app/modules/scraping/retention.py); 0 = keep forever.
    RAW_PAYLOAD_RETENTION_DAYS: int = 30
    SESSION_RETENTION_DAYS: int = 30
    DEAD_LETTER_RETENTION_DAYS: int = 90
    AUDIT_LOG_RETENTION_DAYS: int = 365
    WEB_SEARCH_API_KEY: str | None = None
    GOOGLE_CSE_ID: str | None = None
    HUNTER_API_KEY: str | None = None
    KAGGLE_USERNAME: str | None = None
    KAGGLE_KEY: str | None = None
    EVENTBRITE_PRIVATE_TOKEN: str | None = None

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.lower() in ("production", "prod")

    @property
    def public_registration_enabled(self) -> bool:
        if self.ALLOW_PUBLIC_REGISTRATION is None:
            return not self.is_production
        return self.ALLOW_PUBLIC_REGISTRATION

    @property
    def cookie_secure(self) -> bool:
        return self.is_production if self.COOKIE_SECURE is None else self.COOKIE_SECURE

    @model_validator(mode="after")
    def _drop_dev_cors_defaults_in_production(self) -> "Settings":
        if self.is_production and "BACKEND_CORS_ORIGINS" not in self.model_fields_set:
            self.BACKEND_CORS_ORIGINS = []
        return self

    @model_validator(mode="after")
    def _derive_connection_urls(self) -> "Settings":
        self.DATABASE_URL = async_database_url(self.DATABASE_URL)
        self.DATABASE_SYNC_URL = sync_database_url(self.DATABASE_SYNC_URL or self.DATABASE_URL)
        self.CELERY_BROKER_URL = self.CELERY_BROKER_URL or self.REDIS_URL
        self.CELERY_RESULT_BACKEND = self.CELERY_RESULT_BACKEND or self.REDIS_URL
        return self

    @model_validator(mode="after")
    def _refuse_unsafe_production_config(self) -> "Settings":
        if not self.is_production:
            return self
        problems = []
        if self.SECRET_KEY in _KNOWN_DEFAULT_SECRETS or len(self.SECRET_KEY) < 32:
            problems.append("SECRET_KEY must be a unique random value of at least 32 characters")
        if self.DEBUG:
            problems.append("DEBUG must be false")
        if not self.ENFORCE_SSRF_PROTECTION:
            problems.append("ENFORCE_SSRF_PROTECTION must be true")
        local_origins = [o for o in self.BACKEND_CORS_ORIGINS if "localhost" in o or "127.0.0.1" in o]
        if local_origins:
            problems.append(f"BACKEND_CORS_ORIGINS must not include local origins {local_origins}")
        if "radar_secure_pass" in self.DATABASE_URL:
            problems.append("DATABASE_URL uses the default development password")
        if problems:
            raise ValueError("Refusing to start in production: " + "; ".join(problems))
        return self


_SSL_MODES_REQUIRING_TLS = {"require", "verify-ca", "verify-full"}


def async_database_url(url: str) -> str:
    """Any Postgres URL -> postgresql+asyncpg://, translating libpq's sslmode into asyncpg's ssl."""
    from sqlalchemy.engine import make_url

    u = make_url(url.replace("postgres://", "postgresql://", 1) if url.startswith("postgres://") else url)
    query = dict(u.query)
    sslmode = query.pop("sslmode", None)
    if sslmode in _SSL_MODES_REQUIRING_TLS and "ssl" not in query:
        query["ssl"] = "require"
    return u.set(drivername="postgresql+asyncpg", query=query).render_as_string(hide_password=False)


def sync_database_url(url: str) -> str:
    """Any Postgres URL -> postgresql:// (psycopg2), translating asyncpg's ssl back into sslmode."""
    from sqlalchemy.engine import make_url

    u = make_url(url.replace("postgres://", "postgresql://", 1) if url.startswith("postgres://") else url)
    query = dict(u.query)
    ssl = query.pop("ssl", None)
    if ssl and "sslmode" not in query:
        query["sslmode"] = "require" if str(ssl).lower() in ("require", "true", "1") else str(ssl)
    return u.set(drivername="postgresql", query=query).render_as_string(hide_password=False)


# Secrets that have shipped in this repo's defaults/examples and must never be used in production.
_KNOWN_DEFAULT_SECRETS = {
    "change_this_to_a_secure_random_secret_in_production_radar_2026_xyz",
    "radar_dev_super_secret_key_32bytes_min_2026",
}

settings = Settings()


def get_credential(name: str) -> Optional[str]:
    """
    A source credential by env-var name: a real environment variable wins, otherwise the value
    loaded from the .env files into settings. Adapters must use this rather than os.environ,
    which never sees values that only live in .env.
    """
    value = os.environ.get(name) or getattr(settings, name, None)
    return str(value) if value else None


def missing_credentials(names: "List[str] | tuple[str, ...]") -> List[str]:
    return [n for n in names if not get_credential(n)]
