import logging
from functools import lru_cache
from pathlib import Path

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
logger = logging.getLogger(__name__)

DEFAULT_DEV_JWT_SECRET = "lifeline-insecure-dev-secret-key-min-32-chars-long-abc123"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", str(ROOT / ".env")), extra="ignore")

    app_env: str = "development"
    database_url: str = f"sqlite:///{ROOT / 'backend' / 'lifeline.db'}"
    redis_url: str = ""
    jwt_secret: str = DEFAULT_DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 12
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    geoapify_api_key: str = ""
    google_maps_api_key: str = ""
    storage_backend: str = "local"  # local | firebase
    upload_dir: str = str(ROOT / "backend" / "uploads")
    firebase_project_id: str = "lifeline-ai-cdabc"
    firebase_storage_bucket: str = "lifeline-ai-cdabc.firebasestorage.app"
    firebase_credentials_path: str = ""
    twilio_account_sid: str = ""  # SMS is mocked (logged) unless all three are set AND SMS_LIVE=true
    twilio_auth_token: str = ""
    twilio_from_number: str = ""

    @model_validator(mode="after")
    def validate_jwt_and_security(self) -> "Settings":
        secret_bytes = len(self.jwt_secret.encode("utf-8"))
        is_production = self.app_env.lower() in ("production", "prod")

        if is_production:
            disallowed_secrets = {
                DEFAULT_DEV_JWT_SECRET,
                "lifeline-dev-secret-key-min-32-chars-long-abc123-secure",
                "REPLACE_WITH_SECURE_RANDOM_32_BYTE_SECRET",
                "change-me-in-production",
                "",
            }
            if self.jwt_secret in disallowed_secrets:
                raise ValueError(
                    "Production environment requires a custom, non-default JWT_SECRET. "
                    "Do not use development or template placeholders in production."
                )
            if secret_bytes < 32:
                raise ValueError(
                    f"Production environment requires JWT_SECRET to be at least 32 bytes (256 bits) for HS256 security. "
                    f"Current length: {secret_bytes} bytes."
                )
        else:
            if secret_bytes < 32:
                logger.warning(
                    "JWT_SECRET is shorter than 32 bytes (%s bytes). HMAC-SHA256 requires >=32 bytes.",
                    secret_bytes,
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
