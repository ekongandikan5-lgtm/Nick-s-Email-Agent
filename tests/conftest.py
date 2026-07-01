"""
Pytest fixtures. Each test gets a fresh in-memory SQLite DB so they can't
pollute each other.
"""

import os
from collections.abc import Iterator

# Use in-memory SQLite BEFORE the app config is imported anywhere
os.environ["DATABASE_URL"] = "sqlite:///./_test.db"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.session import Base, get_db
from app.main import app


@pytest.fixture()
def db() -> Iterator:
    """Per-test DB, dropped at the end."""
    engine = create_engine("sqlite:///./_test.db", connect_args={"check_same_thread": False})
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = TestingSessionLocal()

    def override_get_db():
        try:
            yield db
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    yield db
    db.close()
    Base.metadata.drop_all(engine)
    app.dependency_overrides.clear()


@pytest.fixture()
def client(db) -> TestClient:
    return TestClient(app)
