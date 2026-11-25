from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/api/health").json() == {"status": "ok"}


def test_history_rejects_unknown_window() -> None:
    assert client.get("/api/history", params={"window": "2h"}).status_code == 400
