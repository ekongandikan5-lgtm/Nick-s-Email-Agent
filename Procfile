web: alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT
worker: python -m scripts.awareness_worker
release: alembic upgrade head
