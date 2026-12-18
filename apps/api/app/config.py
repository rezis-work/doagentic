from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    openai_api_key: str = ""
    openai_model: str = "gpt-6-luna"
    openai_embedding_model: str = "text-embedding-3-small"

    tavily_api_key: str = ""
    tmdb_api_key: str = ""

    database_url: str = "postgresql://do_agentic:do_agentic_dev@localhost:5455/do_agentic"
    redis_url: str = ""

    # Tigris S3-compatible storage (injected by `fly storage create`)
    aws_endpoint_url_s3: str = ""
    aws_access_key_id: str = ""
    aws_secret_access_key: str = ""
    bucket_name: str = ""
    aws_region: str = "auto"

    # Secret key for Post-Quantum HMAC lookup & session hardening
    auth_secret_key: str = "dev-do-agentic-secret-change-in-production"

    # Bank of Georgia (BOG) Online Payments API v1
    # Leave blank locally to run interactive BOG Sandbox mode; set both for live BOG checkout!
    bog_client_id: str = ""
    bog_client_secret: str = ""
    public_api_url: str = "http://127.0.0.1:8000"
    public_web_url: str = "http://127.0.0.1:5173"

    # Optional Telegram Bot Bridge
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""

    # Executive Admin Portal credentials (configure via Fly secrets — never hardcode secrets in repo)
    admin_username: str = ""
    admin_password_hash: str = ""
    admin_password: str = ""

    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @property
    def normalized_database_url(self) -> str:
        url = self.database_url.strip()
        if url.startswith("postgres://"):
            return "postgresql://" + url[len("postgres://") :]
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def tigris_enabled(self) -> bool:
        return bool(
            self.aws_endpoint_url_s3
            and self.aws_access_key_id
            and self.aws_secret_access_key
            and self.bucket_name
        )

    @property
    def bog_live_enabled(self) -> bool:
        return bool(self.bog_client_id.strip() and self.bog_client_secret.strip())

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
