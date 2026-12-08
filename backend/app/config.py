import logging
import os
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
    database_provider: str = "firestore"
    firebase_mode: str = "emulator"
    firebase_project_id: str = "demo-lifeline-ai"
    firestore_emulator_host: str = "127.0.0.1:8081"
    firebase_credentials_path: str = ""
    redis_url: str = ""
    jwt_secret: str = DEFAULT_DEV_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 12
    cors_origins: str = "http://localhost:5173,http://localhost:3000"

    openai_api_key: str = ""
    openai_model: str = "gpt-4o-mini"
    openai_embedding_model: str = "text-embedding-3-small"

    llm_provider: str = "ollama"
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_model: str = "qwen2.5:1.5b"
    ollama_timeout_seconds: int = 120
    ollama_temperature: float = 0
    ollama_num_ctx: int = 2048
    ollama_max_output_tokens: int = 768
    llm_max_concurrent: int = 2
    llm_retry_attempts: int = 2
    embedding_provider: str = "hashing"
    ollama_embedding_model: str = "nomic-embed-text"

    geoapify_api_key: str = ""
    google_maps_api_key: str = ""
    storage_backend: str = "local"  # local | firebase
    upload_dir: str = str(ROOT / "backend" / "uploads")
    firebase_storage_bucket: str = "lifeline-ai-cdabc.firebasestorage.app"
    twilio_account_sid: str = ""  # SMS is mocked (logged) unless all three are set AND SMS_LIVE=true
    twilio_auth_token: str = ""
    twilio_from_number: str = ""

    @model_validator(mode="after")
    def validate_jwt_and_security(self) -> "Settings":
        if self.database_provider != "firestore":
            raise ValueError("DATABASE_PROVIDER must be firestore")
        mode = self.firebase_mode.lower()
        if mode not in {"emulator", "live"}:
            raise ValueError("FIREBASE_MODE must be emulator or live")
        if mode == "live" and self.firestore_emulator_host:
            # Live mode may retain this setting in .env, but it must not leak into SDK startup.
            os.environ.pop("FIRESTORE_EMULATOR_HOST", None)
        if mode == "emulator" and not self.firestore_emulator_host:
            raise ValueError("FIRESTORE_EMULATOR_HOST is required in emulator mode")
        provider = self.llm_provider.strip().lower()
        if provider not in {"ollama", "openai", "deterministic"}:
            raise ValueError("LLM_PROVIDER must be one of: ollama, openai, deterministic")
        if provider == "openai" and not self.openai_api_key.strip():
            raise ValueError("OPENAI_API_KEY is required when LLM_PROVIDER=openai")
        if self.ollama_timeout_seconds < 1:
            raise ValueError("OLLAMA_TIMEOUT_SECONDS must be at least 1")
        if self.ollama_num_ctx < 256:
            raise ValueError("OLLAMA_NUM_CTX must be at least 256")
        if self.llm_retry_attempts < 1:
            raise ValueError("LLM_RETRY_ATTEMPTS must be at least 1")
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
