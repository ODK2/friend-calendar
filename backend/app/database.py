from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.config import get_settings

settings = get_settings()

database_url = settings.database_url
# Supabase/Render sometimes provides postgres:// instead of postgresql://
if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}

engine = create_engine(
    database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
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
