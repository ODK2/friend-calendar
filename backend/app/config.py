from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


DEFAULT_JWT_SECRET = "obsessive-calendar-dev-secret-change-me"


class Settings(BaseSettings):
    database_url: str = f"sqlite:///{BASE_DIR / 'obsessive_calendar.db'}"
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_claims_email: str = "mailto:admin@obsessive-calendar.app"
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173,http://localhost:4173"
    enable_scheduler: bool = True
    # 앞단 리버스 프록시 개수 (Render=1). 0이면 X-Forwarded-For를 신뢰하지 않음.
    trusted_proxy_count: int = 0
    # API 문서(/docs, /redoc, /openapi.json) 노출 여부. 운영에서는 false 권장
    enable_docs: bool = True

    model_config = SettingsConfigDict(
        env_file=str(BASE_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def uses_default_jwt_secret(self) -> bool:
        return self.jwt_secret == DEFAULT_JWT_SECRET or len(self.jwt_secret) < 16

    @property
    def cors_origin_list(self) -> List[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["*"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
