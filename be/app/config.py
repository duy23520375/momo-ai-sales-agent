from functools import lru_cache

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    postgres_user: str = "app"
    postgres_password: str = "app"
    postgres_db: str = "sales"
    database_url: str = "postgresql+asyncpg://app:app@db:5432/sales"

    embedder_url: str = "http://embedder:8000"
    embed_dim: int = 384

    llm_mode: str = "auto"  # auto | mock
    glm_api_key: str = ""
    glm_base_url: str = "https://api.z.ai/api/paas/v4/"
    glm_model: str = "glm-5.3-flash"
    glm_thinking: bool = False
    glm_vision_model: str = ""
    # Model vision dự phòng cuối trong chuỗi GLM → Gemini → backup (phải đọc được ảnh).
    glm_vision_backup_model: str = "glm-4.6v"
    google_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    llm_timeout_seconds: float = Field(default=20.0, ge=3.0)
    vision_timeout_seconds: float = Field(default=28.0, ge=5.0)
    llm_max_retries: int = Field(default=1, ge=0, le=3)
    upload_dir: str = ".uploads"
    demo_access_code: SecretStr = SecretStr("")
    auth_secret: SecretStr = SecretStr("")
    auth_rate_per_ip: int = Field(default=10, ge=1)
    owner_username: str = "0909000999"
    owner_name: str = "Chủ shop TechDesk"
    owner_password: SecretStr = SecretStr("")
    allow_owner_demo_login: bool = False
    chat_rate_per_ip: int = Field(default=30, ge=1)
    chat_rate_per_session: int = Field(default=12, ge=1)
    upload_rate_per_ip: int = Field(default=20, ge=1)
    upload_rate_per_session: int = Field(default=6, ge=1)

    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    shop_name: str = "TechDesk"
    shop_bank_id: str = "970422"
    shop_account_no: str = "0000000000"
    shop_account_name: str = "TECHDESK DEMO"
    payment_webhook_api_key: str = ""
    approval_webhook_api_key: SecretStr = SecretStr("")
    allow_demo_vietqr: bool = False
    allow_payment_simulation: bool = False

    cors_origins_raw: str = Field(default="http://localhost:3000", validation_alias="CORS_ORIGINS")

    @property
    def llm_mode_effective(self) -> str:
        if self.llm_mode.strip().lower() == "mock":
            return "mock"
        if not self.glm_api_key.strip() and not self.google_api_key.strip():
            return "mock"
        return "live"

    @property
    def cors_origins(self) -> list[str]:
        return [item.strip() for item in self.cors_origins_raw.split(",") if item.strip()]

    @property
    def is_owner_password_configured(self) -> bool:
        return bool(self.owner_password.get_secret_value().strip())

    @property
    def owner_demo_login_effective(self) -> bool:
        return bool(self.allow_owner_demo_login and not self.is_owner_password_configured)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
