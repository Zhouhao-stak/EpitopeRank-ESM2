"""Removed development endpoints stay gone; encoded traversal is rejected."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from epitoperank.api.app import create_app


@pytest.fixture
def client():
    return TestClient(create_app())


@pytest.mark.parametrize("path", [
    "/api/understand",
    "/api/skills/list",
    "/api/skills/execute",
    "/api/neoantigen/audit",
    "/api/cloud/upload",
    "/api/mcp/servers",
    "/api/plan/preview",
    "/api/projects/SPN-test/upload",
    "/api/projects/SPN-test/upload",
])
def test_removed_legacy_endpoints_return_404(client, path):
    assert client.post(path, json={}).status_code == 404


def test_local_only_endpoints_reject_forwarded_requests(client):
    for headers in (
        {"X-Forwarded-For": "203.0.113.10"},
        {"Forwarded": "for=203.0.113.10"},
    ):
        assert client.get("/api/storage", headers=headers).status_code == 403
        assert client.post("/api/neoantigen/reveal", json={"input_dir": "."}, headers=headers).status_code == 403
        assert client.post("/api/llm/config", json={"MODEL_NAME": "gpt-4o-mini"}, headers=headers).status_code == 403
        assert client.post("/api/esm2/config", json={"url": "http://127.0.0.1:9999"}, headers=headers).status_code == 403


@pytest.mark.parametrize("bad_value", [
    "gpt-4o\nEPITOPERANK_WEB_FETCH_ALLOW_ALL=true",
    "gpt-4o\rEPITOPERANK_WEB_FETCH_ALLOW_ALL=true",
    "gpt-4o\u2028EPITOPERANK_WEB_FETCH_ALLOW_ALL=true",
    "gpt-4o\x00evil",
])
def test_env_config_rejects_newline_and_control_injection(client, bad_value):
    assert client.post("/api/llm/config", json={"MODEL_NAME": bad_value}).status_code == 400
    assert client.post("/api/esm2/config", json={"url": f"https://example.com/{bad_value}"}).status_code == 400


def test_analyze_blocks_external_and_cwd_directories_without_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("EPITOPERANK_INGEST_ALLOW_EXTERNAL", raising=False)
    app_client = TestClient(create_app())
    assert app_client.post("/api/analyze", json={"query": "compare", "input_dir": str(tmp_path)}).status_code == 400
    assert app_client.post("/api/analyze", json={"query": "compare", "input_dir": "."}).status_code == 400


def test_upload_enforces_per_file_and_total_size_limits(tmp_path, monkeypatch):
    monkeypatch.setenv("EPITOPERANK_RUNTIME_ROOT", str(tmp_path))
    monkeypatch.setenv("EPITOPERANK_MAX_UPLOAD_MB", "1")
    app_client = TestClient(create_app())
    oversized = b"A" * (1024 * 1024 + 128)
    resp = app_client.post(
        "/api/upload",
        files=[("files", ("big.tsv", oversized, "text/tab-separated-values"))],
    )
    assert resp.status_code == 413
    assert "per-file" in resp.json()["detail"]
    assert list(tmp_path.glob("epitoperank_upload_*")) == []

    chunk = b"B" * (800 * 1024)
    resp_total = app_client.post(
        "/api/upload",
        files=[
            ("files", ("a.tsv", chunk, "text/tab-separated-values")),
            ("files", ("b.tsv", chunk, "text/tab-separated-values")),
            ("files", ("c.tsv", chunk, "text/tab-separated-values")),
        ],
    )
    assert resp_total.status_code == 413
    assert "Total upload" in resp_total.json()["detail"]
    assert list(tmp_path.glob("epitoperank_upload_*")) == []


@pytest.mark.parametrize("path", [
    "/api/report/..%2F..%2Fetc",
    "/api/projects/..%2Fetc/events",
    "/api/figure/..%2Fsecret/volcano.png",
    "/api/status/..%2F..%2Fwindows",
])
def test_encoded_parent_segments_are_rejected(client, path):
    assert client.get(path).status_code == 400


def test_live_endpoints_still_work(client):
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/peptide/capabilities").status_code == 200
