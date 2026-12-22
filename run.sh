#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "📦 프론트엔드 빌드 중..."
npm run build --prefix "$ROOT_DIR/frontend"

echo "🔥 집착 캘린더 단일 서버 실행: http://localhost:8000"
cd "$ROOT_DIR/backend"
exec .venv/bin/uvicorn app.main:app --reload --port 8000
