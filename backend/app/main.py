from contextlib import asynccontextmanager
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import Base, apply_lightweight_migrations, engine
from app.models import now_kst
from app.routers import auth, events, interrogation, push, schedule
from app.security import BodySizeLimitMiddleware
from app.services.scheduler import start_scheduler, stop_scheduler

logging.basicConfig(level=logging.INFO)
settings = get_settings()


def _check_secrets() -> None:
    """기본 JWT 시크릿은 소스에 공개돼 있어 누구나 토큰을 위조할 수 있다. 운영 DB에선 기동 거부."""
    if not settings.uses_default_jwt_secret:
        return
    if settings.database_url.startswith("sqlite"):
        logging.getLogger(__name__).warning(
            "⚠️ 기본 JWT_SECRET 사용 중 (로컬 개발용). 배포 시 반드시 긴 랜덤 값으로 설정하세요."
        )
        return
    raise RuntimeError(
        "JWT_SECRET이 기본값이거나 너무 짧습니다. 누구나 로그인 토큰을 위조할 수 있으니 "
        "16자 이상 랜덤 값으로 설정하세요. (예: python -c \"import secrets;print(secrets.token_urlsafe(48))\")"
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    _check_secrets()
    Base.metadata.create_all(bind=engine)
    apply_lightweight_migrations()
    if settings.enable_scheduler:
        start_scheduler()
    yield
    stop_scheduler()


app = FastAPI(
    title="🔥 집착 캘린더 (Obsessive Calendar) API",
    description="퇴근 3분 전 자동 취조 & 핵불닭맛 투표 집착 알림 0원 PWA 백엔드",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if settings.enable_docs else None,
    redoc_url="/redoc" if settings.enable_docs else None,
    openapi_url="/openapi.json" if settings.enable_docs else None,
)

app.add_middleware(BodySizeLimitMiddleware, max_bytes=64 * 1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth.router)
app.include_router(schedule.router)
app.include_router(interrogation.router)
app.include_router(events.router)
app.include_router(push.router)


@app.get("/health", tags=["health"])
def health_check():
    """Render 무료 티어 슬립 방지용 헬스체크 (UptimeRobot / Cron-job.org 10분 핑)."""
    return {
        "status": "ok",
        "service": "obsessive-calendar",
        "kst_time": now_kst().isoformat(),
    }


# 로컬 단일 포트 실행 편의: frontend/dist 빌드 결과물이 있으면 FastAPI(:8000)에서 함께 서빙
FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.is_dir() and (FRONTEND_DIST / "index.html").is_file():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and FRONTEND_DIST.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
