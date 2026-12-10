"""Seed test so CI is green from minute one. Member 3 owns tests/ from here on."""
from fastapi.testclient import TestClient

from app.main import app


def test_health_exact():
    r = TestClient(app).get("/health")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_malformed_json():
    r = TestClient(app).post("/decide", content=b"not json")
    assert r.status_code == 400 and r.json() == {"error": "MALFORMED_JSON"}
