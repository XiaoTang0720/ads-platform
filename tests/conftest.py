"""Shared test fixtures. The `session` fixture needs the database up and migrated; otherwise tests skip.

Each test runs inside a transaction that is rolled back at the end, so no data is left behind.
"""

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.config import database_url


def database_url_or_skip():
    try:
        return database_url()
    except KeyError:
        pytest.skip("POSTGRES_PASSWORD is not set (create .env from .env.example)")


@pytest.fixture
def session():
    engine = create_engine(database_url_or_skip())
    try:
        connection = engine.connect()
    except OperationalError as exc:
        engine.dispose()
        pytest.skip(f"database not reachable (docker compose up -d?): {type(exc).__name__}")
    # Begin first: inspect() or any query would auto-begin a transaction, and a second begin() fails.
    transaction = connection.begin()
    if not inspect(connection).has_table("daily_metrics"):
        transaction.rollback()
        connection.close()
        engine.dispose()
        pytest.skip("tables missing: run `alembic upgrade head` first")
    # create_savepoint: when a test hits an IntegrityError, only the savepoint rolls back,
    # not the outer transaction we use for cleanup.
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield db
    db.close()
    transaction.rollback()
    connection.close()
    engine.dispose()
