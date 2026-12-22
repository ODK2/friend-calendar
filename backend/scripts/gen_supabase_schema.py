"""app.models 기준으로 supabase_schema.sql을 다시 만든다 (손으로 고치지 말 것).

    cd backend && .venv/bin/python scripts/gen_supabase_schema.py

- 서버가 기동할 때도 같은 테이블을 자동 생성하므로, 이 SQL은 Supabase에서 미리 만들어 보고 싶을 때만 쓴다.
- 모든 테이블에 RLS를 켠다: Supabase는 public 스키마를 anon 키 REST API(Data API)로 노출하는데,
  정책 없이 RLS만 켜두면 그 경로는 전부 막히고, 테이블 소유자(postgres)로 접속하는 이 서버는 그대로 동작한다.
"""

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from sqlalchemy.dialects import postgresql  # noqa: E402
from sqlalchemy.schema import CreateIndex, CreateTable  # noqa: E402

from app.database import Base  # noqa: E402
import app.models  # noqa: E402,F401

dialect = postgresql.dialect()
out = [
    "-- 🔥 집착 캘린더 Supabase(PostgreSQL) 스키마",
    "-- 자동 생성 파일: backend/scripts/gen_supabase_schema.py (app/models.py 기준). 여러 번 실행해도 안전.",
    "-- 참고: 서버가 처음 뜰 때도 같은 테이블을 자동으로 만든다.",
    "",
]
for table in Base.metadata.sorted_tables:
    out.append(str(CreateTable(table, if_not_exists=True).compile(dialect=dialect)).strip() + ";")
    for idx in sorted(table.indexes, key=lambda i: i.name or ""):
        out.append(str(CreateIndex(idx, if_not_exists=True).compile(dialect=dialect)).strip() + ";")
    out.append("")
out.append("-- Supabase Data API(anon 키)로 직접 읽고 쓰는 것을 차단 (서버는 소유자 권한이라 영향 없음)")
for table in Base.metadata.sorted_tables:
    out.append(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY;")
out.append("")

(BACKEND.parent / "supabase_schema.sql").write_text("\n".join(out), encoding="utf-8")
print(f"wrote supabase_schema.sql ({len(Base.metadata.sorted_tables)} tables)")
