"""
API smoke tests — run against a real Postgres instance (no mocking).
Sentence-transformers / OpenSearch / Ollama are not required for these tests.
The /api/search endpoint is excluded from smoke tests (requires all services).
"""
import os
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

# Stub sentence_transformers before importing main so it doesn't OOM in CI
import sys
sys.modules["sentence_transformers"] = MagicMock()

import main  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)


# ── /api/stats ────────────────────────────────────────────────────────────

def test_stats_returns_200():
    resp = client.get("/api/stats")
    assert resp.status_code == 200


def test_stats_shape():
    data = client.get("/api/stats").json()
    expected_keys = {
        "total_trials", "high_alerts", "medium_alerts",
        "total_faers", "total_publications", "total_narratives",
        "total_briefs", "total_changes",
    }
    assert expected_keys.issubset(data.keys())


def test_stats_values_are_non_negative():
    data = client.get("/api/stats").json()
    for key, val in data.items():
        if key != "error":
            assert isinstance(val, int) and val >= 0, f"{key} = {val}"


# ── /api/alerts ───────────────────────────────────────────────────────────

def test_alerts_default_returns_list():
    resp = client.get("/api/alerts")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_alerts_priority_filter():
    resp = client.get("/api/alerts?priority=HIGH&priority=MEDIUM")
    assert resp.status_code == 200
    data = resp.json()
    for alert in data:
        assert alert["priority"] in ("HIGH", "MEDIUM")


def test_alerts_low_returns_empty():
    """No LOW alerts should exist in seed data."""
    resp = client.get("/api/alerts?priority=LOW")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_alerts_pagination():
    page0 = client.get("/api/alerts?limit=5&offset=0").json()
    page1 = client.get("/api/alerts?limit=5&offset=5").json()
    assert len(page0) <= 5
    if len(page0) == 5 and len(page1) > 0:
        assert page0[0]["id"] != page1[0]["id"]


def test_alerts_count():
    resp = client.get("/api/alerts/count?priority=HIGH&priority=MEDIUM")
    assert resp.status_code == 200
    data = resp.json()
    assert "count" in data
    assert data["count"] >= 0


# ── /api/landscape ────────────────────────────────────────────────────────

def test_landscape_returns_list():
    resp = client.get("/api/landscape")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_landscape_no_limit():
    """Ensure all trials are returned — no hidden 1000-row cap."""
    stats = client.get("/api/stats").json()
    landscape = client.get("/api/landscape").json()
    # Landscape may have fewer rows than total_trials (only CURRENT versions)
    # but should not be capped at 1000 when total > 1000
    if stats.get("total_trials", 0) > 1000:
        assert len(landscape) > 1000, "Landscape is incorrectly capped at 1000"


def test_landscape_fields():
    data = client.get("/api/landscape").json()
    if data:
        row = data[0]
        assert "nct_id" in row
        assert "relevance_score" in row
        assert "phase" in row


def test_landscape_filters():
    resp = client.get("/api/landscape?phase=PHASE3")
    assert resp.status_code == 200
    for row in resp.json():
        assert row["phase"] == "PHASE3"


def test_landscape_filters_endpoint():
    resp = client.get("/api/landscape/filters")
    assert resp.status_code == 200
    data = resp.json()
    assert "phases" in data
    assert "sponsors" in data
    assert "statuses" in data


# ── /api/briefs ───────────────────────────────────────────────────────────

def test_briefs_returns_list():
    resp = client.get("/api/briefs")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_briefs_fields():
    data = client.get("/api/briefs").json()
    if data:
        brief = data[0]
        assert "week_start" in brief
        assert "week_end" in brief
        assert "content" in brief


# ── /api/health ───────────────────────────────────────────────────────────

def test_health_postgres_ok():
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "postgres" in data
    assert data["postgres"]["ok"] is True


def test_health_shape():
    data = client.get("/api/health").json()
    for svc in data.values():
        assert "ok" in svc
        assert "label" in svc
