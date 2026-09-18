from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import settings

engine = create_engine(
    settings.database_url, connect_args={"check_same_thread": False}
)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after a database was first created. create_all() only creates missing TABLES, so an
# existing medibot.db would keep the old shape and every query would fail.
# ponytail: a stand-in for migrations; Phase 5 replaces this with Alembic when Postgres lands.
ADDED_COLUMNS = {"chat_messages": {"image": "VARCHAR", "run_id": "VARCHAR"}}


def ensure_columns() -> None:
    with engine.begin() as conn:
        for table, columns in ADDED_COLUMNS.items():
            present = {row[1] for row in conn.exec_driver_sql(f"PRAGMA table_info({table})")}
            if not present:
                continue  # table doesn't exist yet: create_all will build it with every column
            for name, sql_type in columns.items():
                if name not in present:
                    conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")
