"""App environment configuration settings powered by Pydantic Settings."""

import os
from typing import List, Optional, Union
from urllib.parse import urlsplit, urlunsplit
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_database_url_value(raw_url: str) -> str:
    """Normalize PostgreSQL URLs to use psycopg2 while preserving SQLite URLs."""
    url = (raw_url or "").strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


def redact_database_url(raw_url: Optional[str]) -> str:
    """Mask embedded credentials in database URLs before logging or error reporting."""
    if not raw_url:
        return "<empty>"
    try:
        parts = urlsplit(raw_url)
        if parts.password is None:
            return raw_url
        user = parts.username or ""
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
        netloc = f"{user}:***@{host}{port}" if user else f"***@{host}{port}"
        return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))
    except Exception:
        return "<redacted-db-url>"


class Settings(BaseSettings):
    """Global configuration settings for Agry-Key backend."""
    
    ENVIRONMENT: str = Field(default="production")
    ALLOW_MOCK_PAYMENT: bool = Field(default=False)
    PROJECT_NAME: str = "Agry-Key Backend"
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = Field(
        default="c8b0e7d5f32a4e9b8f1d6c7b5a3e2f1d9a8c7b6e5d4c3b2a1f0e9d8c7b6a5f4e",
        min_length=32,
    )
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 43200

    DATABASE_URL: str = "sqlite:///./agry_key.db"
    DATABASE_POOL_SIZE: int = Field(default=5, ge=1, le=50)
    DATABASE_MAX_OVERFLOW: int = Field(default=5, ge=0, le=50)
    DATABASE_POOL_TIMEOUT: int = Field(default=15, ge=1, le=120)
    DATABASE_POOL_RECYCLE: int = Field(default=300, ge=30, le=3600)
    DATABASE_SSL_MODE: Optional[str] = Field(default=None)
    CORS_ORIGINS: Union[str, List[str]] = "*"

    @property
    def is_deployed(self) -> bool:
        """True for any deployed environment (staging, production, etc.); False only for local development/test."""
        return str(self.ENVIRONMENT).lower() not in ("development", "dev", "test", "testing", "local")

    @property
    def data_dir(self) -> str:
        """Directory that holds operator-supplied ingestion datasets."""
        if self.DATA_DIR:
            return self.DATA_DIR
        return os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, "data"))

    def _resolve_dataset_path(self, explicit: Optional[str], filename: str) -> Optional[str]:
        """Prefer an explicitly configured path; otherwise fall back to a file of
        the conventional name inside ``data_dir`` when one exists."""
        if explicit:
            return explicit
        candidate = os.path.normpath(os.path.join(self.data_dir, filename))
        return candidate if os.path.exists(candidate) else None

    def resolve_market_history_csv(self) -> Optional[str]:
        """Resolved path to the AGMARKNET historical market export, or None."""
        return self._resolve_dataset_path(self.MARKET_HISTORY_CSV_PATH, "market_history.csv")

    def resolve_crop_production_csv(self) -> Optional[str]:
        """Resolved path to the DES/UPAg crop production export, or None."""
        return self._resolve_dataset_path(self.CROP_PRODUCTION_CSV_PATH, "crop_production.csv")

    def resolve_cultivation_cost_csv(self) -> Optional[str]:
        """Resolved path to the verified cultivation cost export, or None."""
        return self._resolve_dataset_path(self.CULTIVATION_COST_CSV_PATH, "cultivation_costs.csv")

    @model_validator(mode="after")
    def validate_production_guards(self) -> "Settings":
        is_render = bool(os.environ.get("RENDER") or os.environ.get("RENDER_SERVICE_ID"))
        if is_render and str(self.ENVIRONMENT).lower() in ("development", "dev", "test", "testing", "local"):
            raise ValueError(
                f"Security Violation: Deployed services on Render cannot run with ENVIRONMENT='{self.ENVIRONMENT}'. "
                "ENVIRONMENT must be 'staging' or 'production'."
            )
        if str(self.ENVIRONMENT).lower() == "production" and self.DEVELOPER_AUTH_ENABLED:
            raise ValueError("DEVELOPER_AUTH_ENABLED cannot be True in production.")
        if self.is_deployed:
            if self.ALLOW_MOCK_PAYMENT:
                raise ValueError("ALLOW_MOCK_PAYMENT cannot be True in a deployed environment.")
            if self.OTP_PROVIDER.lower() in ("development", "dev", "mock"):
                raise ValueError(
                    f"OTP_PROVIDER cannot be '{self.OTP_PROVIDER}' in a deployed environment. "
                    "A verified carrier SMS integration (Twilio / Fast2SMS) must be configured."
                )
            if self.OTP_PROVIDER.lower() == "twilio":
                has_dev_auth_override = bool(
                    self.DEVELOPER_AUTH_ENABLED
                    and getattr(self, "TEST_LOGIN_NUMBERS", "")
                    and getattr(self, "TEST_LOGIN_CODE", "")
                )
                is_prod = str(self.ENVIRONMENT).lower() == "production"
                if (is_prod or not has_dev_auth_override) and not (self.TWILIO_VERIFY_SERVICE_SID or (self.TWILIO_ACCOUNT_SID and self.TWILIO_AUTH_TOKEN)):
                    raise ValueError(
                        "In a deployed environment, Twilio credentials (TWILIO_VERIFY_SERVICE_SID or "
                        "TWILIO_ACCOUNT_SID + TWILIO_AUTH_TOKEN) must be provided."
                    )
            if self.OTP_PROVIDER.lower() in ("msg91", "sms") or (self.SMS_PROVIDER and self.SMS_PROVIDER.lower() == "msg91"):
                auth_key = self.SMS_API_KEY or getattr(self, "MSG91_AUTH_KEY", "") or os.environ.get("MSG91_AUTHKEY", "") or os.environ.get("MSG91_AUTH_KEY", "")
                if not auth_key:
                    raise ValueError(
                        "In a deployed environment, MSG91 auth key (SMS_API_KEY or MSG91_AUTH_KEY) must be provided."
                    )
        return self

    @field_validator("SECRET_KEY")
    @classmethod
    def validate_secret_key(cls, v: str, info) -> str:
        known_defaults = {
            "c8b0e7d5f32a4e9b8f1d6c7b5a3e2f1d9a8c7b6e5d4c3b2a1f0e9d8c7b6a5f4e",
            "replace-with-a-random-secret-at-least-32-characters-long",
        }
        env = str(info.data.get("ENVIRONMENT", "development")).lower()
        is_deployed = env not in ("development", "dev", "test", "testing", "local")
        if is_deployed and v in known_defaults:
            raise ValueError(
                "In a deployed environment, SECRET_KEY must be a cryptographically secure value "
                "provided via the SECRET_KEY environment variable, not the default repository placeholder."
            )
        return v

    WEATHER_API_KEY: str = Field(default="sample_weather_key")
    GEMINI_CHAT_MODEL: str = "gemini-3.1-flash-lite"
    GEMINI_AUDIO_MODEL: str = "gemini-2.5-flash"
    GEMINI_LIVE_VOICE_ENABLED: bool = Field(default=False)
    GEMINI_LIVE_MODEL: str = Field(default="gemini-2.5-flash-native-audio")
    GEMINI_LIVE_SESSION_TTL_SECONDS: int = Field(default=300, ge=60, le=900)
    GEMINI_LIVE_NEW_SESSION_WINDOW_SECONDS: int = Field(default=60, ge=15, le=120)
    GEMINI_LIVE_MAX_CONCURRENT_PER_USER: int = Field(default=1, ge=1, le=3)
    GEMINI_LIVE_TOKEN_RATE_LIMIT_PER_WINDOW: int = Field(default=6, ge=1, le=60)
    GEMINI_LIVE_TOKEN_RATE_WINDOW_SECONDS: int = Field(default=600, ge=60, le=3600)
    GEMINI_API_KEY: str = Field(default="sample_gemini_key", repr=False)
    DATA_GOV_IN_API_KEY: str = Field(default="")
    DATA_GOV_IN_RESOURCE_ID: str = Field(default="9ef84268-d588-465a-a308-a864a43d0070")
    DATA_GOV_IN_BASE_URL: str = Field(default="https://api.data.gov.in/resource")
    DATA_GOV_IN_TIMEOUT_SECONDS: float = Field(default=6.0)
    DATA_GOV_IN_PAGE_SIZE: int = Field(default=100)
    DATA_GOV_IN_MAX_PAGES: int = Field(default=25)
    DATA_GOV_IN_RATE_LIMIT_DELAY_SECONDS: float = Field(default=0.25)
    OPEN_METEO_FORECAST_URL: str = Field(default="https://api.open-meteo.com/v1/forecast")
    OPEN_METEO_ARCHIVE_URL: str = Field(default="https://archive-api.open-meteo.com/v1/archive")

    # Automated Data Ingestion & Background Scheduler Settings
    # Conventional directory where operators drop official ingestion datasets
    # (market_history.csv, crop_production.csv, cultivation_costs.csv). When the
    # explicit *_CSV_PATH settings below are unset, a file of the conventional
    # name found here is used. Defaults to app/data when left empty.
    DATA_DIR: str = Field(default="")
    MARKET_HISTORY_CSV_PATH: str | None = None
    CROP_PRODUCTION_CSV_PATH: str | None = None
    CULTIVATION_COST_CSV_PATH: str | None = None
    ENABLE_BACKGROUND_SCHEDULER: bool = Field(default=False)
    # Run a single ingestion cycle as soon as the process starts. Off by default
    # because it performs outbound network fetches; enable it per environment.
    RUN_INGESTION_ON_STARTUP: bool = Field(default=False)
    # Load bundled crop suitability/cost templates on startup when the catalog is
    # empty. A strict no-op when the shipped templates carry no rows (the default).
    BOOTSTRAP_CROP_DATA_ON_STARTUP: bool = Field(default=True)
    MARKET_INGESTION_INTERVAL_MINUTES: int = Field(default=360)
    WEATHER_INGESTION_INTERVAL_MINUTES: int = Field(default=180)
    COST_INGESTION_INTERVAL_MINUTES: int = Field(default=1440)
    MARKET_STALE_ALERT_COUNT: int = Field(default=1, ge=1)
    MARKET_STALE_HOURS: int = Field(default=48)
    PRIORITY_DISTRICTS: str = Field(default="Palakkad,Thrissur,Ernakulam,Coimbatore")
    OTP_PROVIDER: str = Field(default="twilio")
    DEVELOPER_AUTH_ENABLED: bool = Field(default=False)
    TEST_LOGIN_NUMBERS: str = Field(default="")
    TEST_LOGIN_CODE: str = Field(default="")
    OTP_VERIFY_RATE_LIMIT_MAX_ATTEMPTS: int = Field(default=10, ge=1, le=100)
    OTP_VERIFY_RATE_LIMIT_WINDOW_SECONDS: int = Field(default=600, ge=10, le=3600)
    SMS_API_KEY: str = Field(default="")
    SMS_OTP_TEMPLATE_ID: str = Field(default="")
    MSG91_AUTH_KEY: str = Field(default="")
    MSG91_TEMPLATE_ID: str = Field(default="")
    SMS_PROVIDER: str = Field(default="twilio")
    TWILIO_ACCOUNT_SID: str = Field(default="")
    TWILIO_AUTH_TOKEN: str = Field(default="")
    TWILIO_FROM_NUMBER: str = Field(default="")
    TWILIO_VERIFY_SERVICE_SID: str = Field(default="")
    
    # Hugging Face API keys, Microservice URLs, and GPU LLM Endpoints
    HUGGINGFACE_API_KEY: str = Field(default="sample_hf_key")
    DL_FORECAST_SERVICE_URL: str = Field(default="https://agry-key-dl-space.hf.space/api/predict")
    DL_FORECAST_SERVICE_TOKEN: str = Field(default="secret-service-token-123")
    
    # LLM Configuration (supports Hugging Face Serverless/GPU, Gemini, or local Ollama)
    LLM_PROVIDER: str = Field(default="huggingface")
    CLOUDFLARE_ACCOUNT_ID: str = Field(default="", repr=False)
    CLOUDFLARE_API_TOKEN: str = Field(default="", repr=False)
    CLOUDFLARE_MODEL: str = "@cf/google/gemma-4-26b-a4b-it"
    HF_INFERENCE_ENDPOINT_URL: str = Field(default="https://router.huggingface.co/v1")
    HF_MODEL_ID: str = Field(default="Qwen/Qwen2.5-72B-Instruct")
    LOCAL_LLM_URL: str = Field(default="http://localhost:11434/v1")

    # Payment Gateway (Razorpay)
    RAZORPAY_KEY_ID: str = Field(default="")
    RAZORPAY_KEY_SECRET: str = Field(default="")

    # Push Notifications
    FCM_SERVER_KEY: str = Field(default="")


    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def assemble_cors_origins(cls, v: Union[str, List[str]]) -> List[str]:
        """Parses CORS origins string or list into a clean list of allowed origins."""
        if isinstance(v, str):
            if v == "*":
                return ["*"]
            return [i.strip() for i in v.split(",")]
        return v

    @model_validator(mode="after")
    def validate_cors_for_deployed_env(self) -> "Settings":
        """Wildcard CORS is strictly forbidden in deployed environments (staging/production)."""
        if self.is_deployed:
            origins = self.CORS_ORIGINS if isinstance(self.CORS_ORIGINS, list) else [self.CORS_ORIGINS]
            if "*" in origins:
                raise ValueError("Wildcard CORS ('*') is strictly forbidden in deployed environments (staging/production). Set explicit allowed origins.")
        return self

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, v: str) -> str:
        """Accept common PostgreSQL URLs while keeping SQLite as the dev default."""
        return normalize_database_url_value(v)

    model_config = SettingsConfigDict(
        env_file=None if os.environ.get("ENVIRONMENT", "").lower() in ("test", "testing") else (".env", "backend/.env", "../backend/.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore"
    )


settings = Settings()
