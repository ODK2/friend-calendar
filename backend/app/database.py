from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

settings = get_settings()

database_url = settings.database_url
# Supabase/Render sometimes provides postgres:// instead of postgresql://
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

is_sqlite = database_url.startswith("sqlite")
connect_args = {"check_same_thread": False} if is_sqlite else {}
# Supabase 무료 Session pooler는 동시 접속이 15개 안팎이라 풀을 작게 잡는다 (친구 모임 규모엔 충분)
pool_args = {} if is_sqlite else {"pool_size": 5, "max_overflow": 5, "pool_recycle": 300}

engine = create_engine(
    database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    **pool_args,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# create_all은 기존 테이블에 새 컬럼을 추가하지 않으므로, 추가된 nullable 컬럼만 직접 보정한다.
# (컬럼 변경이 잦아지면 Alembic 도입 권장)
_ADDED_COLUMNS = {
    "users": {"pin_hash": "VARCHAR(200)"},
    "rooms": {
        "interrogate_weekday": "VARCHAR(5) NOT NULL DEFAULT '18:00'",
        "interrogate_weekend": "VARCHAR(5) NOT NULL DEFAULT '12:00'",
    },
}


def apply_lightweight_migrations() -> None:
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table, columns in _ADDED_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {c["name"] for c in inspector.get_columns(table)}
            for name, ddl_type in columns.items():
                if name not in present:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl_type}"))

        # Supabase는 public 테이블을 anon 키 REST API로 노출한다. RLS를 켜두면(정책 없음) 그 경로는 막히고,
        # 테이블 소유자로 접속하는 이 서버는 영향 없다. 매 기동마다 실행해도 안전(idempotent).
        if engine.dialect.name == "postgresql":
            for table in Base.metadata.sorted_tables:
                conn.execute(text(f"ALTER TABLE {table.name} ENABLE ROW LEVEL SECURITY"))
