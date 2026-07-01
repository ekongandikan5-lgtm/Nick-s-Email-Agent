"""Quick local-dev table creation.

For PRODUCTION use Alembic instead:
    python -m alembic upgrade head

This script uses Base.metadata.create_all which is fine for SQLite + early dev
but skips migration history. The Alembic setup at backend/alembic/ is the
source of truth for the schema once you're past the prototype stage.

Usage:
    python -m scripts.init_db
"""

from app.db import models  # noqa: F401  registers models on Base.metadata
from app.db.session import Base, engine


def main() -> None:
    Base.metadata.create_all(engine)
    print("OK tables created at", engine.url)
    print("Note: for production, run `python -m alembic upgrade head` instead.")


if __name__ == "__main__":
    main()
