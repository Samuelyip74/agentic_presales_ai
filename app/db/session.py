from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.db.base import Base


settings = get_settings()
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _repair_sqlite_dev_schema() -> None:
    if not settings.database_url.startswith("sqlite"):
        return

    inspector = inspect(engine)
    if "workspaces" not in inspector.get_table_names():
        return

    existing_columns = {column["name"] for column in inspector.get_columns("workspaces")}
    required_columns = {
        "industry": "TEXT",
        "region": "TEXT",
        "due_date": "TEXT",
    }

    with engine.begin() as connection:
        for column_name, column_type in required_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(f"ALTER TABLE workspaces ADD COLUMN {column_name} {column_type}"))


def init_db() -> None:
    from app.db import models  # noqa: F401

    Path(settings.document_storage_dir).mkdir(parents=True, exist_ok=True)
    Base.metadata.create_all(bind=engine)
    _repair_sqlite_dev_schema()
