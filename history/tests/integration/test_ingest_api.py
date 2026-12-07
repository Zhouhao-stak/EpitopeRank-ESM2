"""Integration tests for /api/ingest preview and apply."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from epitoperank.api.app import create_app
from epitoperank.data.loader import load_dataset

VENDOR_CSV = """Gene Name,Gene ID,Event Type,PSI Control,PSI Treatment,Delta PSI,p-value,q-value
GeneA,ENSG000001,Exon Skipping,80,35,-45,0.0001,0.0002
GeneB,ENSG000002,Retained Intron,20,75,55,<0.001,0.002
"""


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("EPITOPERANK_INGEST_ALLOW_EXTERNAL", "1")
    return TestClient(create_app())


def test_preview_then_apply(tmp_path, client):
    (tmp_path / "vendor.csv").write_text(VENDOR_CSV, encoding="utf-8")

    preview = client.post(
        "/api/ingest/preview", json={"input_dir": str(tmp_path), "use_llm": False}
    )
    assert preview.status_code == 200
    data = preview.json()
    assert data["status"] in {"mapped", "needs_review"}
    assert data["preview"]["valid_events"] == 2

    applied = client.post(
        "/api/ingest/apply",
        json={"input_dir": str(tmp_path), "mapping": data["mapping"]},
    )
    assert applied.status_code == 200
    result = applied.json()
    assert result["preview"]["valid_events"] == 2
    assert (tmp_path / "standardized" / "AS_event_master.csv").is_file()


def test_empty_mapping_is_rejected(tmp_path, client):
    (tmp_path / "vendor.csv").write_text(VENDOR_CSV, encoding="utf-8")

    response = client.post(
        "/api/ingest/apply", json={"input_dir": str(tmp_path), "mapping": {}}
    )

    assert response.status_code == 400


def test_external_directory_is_blocked_without_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("EPITOPERANK_INGEST_ALLOW_EXTERNAL", raising=False)
    (tmp_path / "vendor.csv").write_text(VENDOR_CSV, encoding="utf-8")
    client = TestClient(create_app())

    response = client.post(
        "/api/ingest/preview", json={"input_dir": str(tmp_path), "use_llm": False}
    )

    assert response.status_code == 400
    assert "inside the runtime" in response.json()["detail"]


def test_uploaded_expression_xls_is_read_but_not_mapped_to_splicing(tmp_path, monkeypatch):
    monkeypatch.setenv("EPITOPERANK_RUNTIME_ROOT", str(tmp_path))
    client = TestClient(create_app())
    content = b"gene_id\tfpkm_OC_001\tfpkm_OC_002\ttpm_OC_001\ttpm_OC_002\nG1\t1\t2\t3\t4\n"
    uploaded = client.post("/api/upload", files={"files": ("rna_expression.xls", content, "application/octet-stream")})
    assert uploaded.status_code == 200
    response = client.post("/api/ingest/preview", json={"input_dir": uploaded.json()["upload_dir"], "use_llm": False})
    assert response.status_code == 200
    assert response.json()["detected_format"] == "expression_quantification"
    assert response.json()["preview"]["sample_count"] == 2


def test_source_native_analysis_export_and_orf_guard(tmp_path, client):
    path = tmp_path / "effect_sizes.tsv"
    path.write_text(
        "intron\tbaseline\tperturbed\tdeltapsi\nchr1:1:10:clu_1\t0.2\t0.5\t0.3\n",
        encoding="utf-8",
    )
    response = client.post("/api/ingest/preview", json={"input_file": str(path), "goal": "browse"})
    assert response.status_code == 200
    assert response.json()["source_id"] == "leafcutter"
    assert response.json()["capabilities"]["browse"]["status"] == "available"
    assert response.json()["capabilities"]["candidate_peptides"]["status"] == "unsupported"

    applied = client.post("/api/ingest/apply", json={
        "input_dir": str(tmp_path), "mapping": {"event_file": path.name, "source_tool": "rMATS"},
    })
    assert applied.status_code == 422
    analyzed = client.post("/api/analyze", json={"input_dir": str(tmp_path), "query": "compare groups"})
    assert analyzed.status_code == 200
    result = analyzed.json()
    assert result["analysis_type"] == "source_native"
    assert result["rows"][0]["metric"] == "leafcutter_intron_effect"
    assert result["rows"][0]["value"] is None
    artifact = client.get(f"/api/splicing/source-results/{result['run_id']}/results.tsv")
    assert artifact.status_code == 200
    assert "chr1:1:10:clu_1" in artifact.text
    assert client.post("/api/analyze", json={
        "input_dir": str(tmp_path), "query": "candidate peptides", "goal": "candidate_peptides",
    }).status_code == 422
    orf = client.post("/api/orf/build", json={"input_dir": str(tmp_path), "source": "local"})
    assert orf.status_code == 422
    assert "original rMATS" in orf.json()["detail"]
    assert not (tmp_path / "splice_orfs.tsv").exists()
    assert not (tmp_path / "splice_orfs.tsv.manifest.json").exists()


def test_rmats_validates_positions_and_keeps_missing_slots(tmp_path, client):
    path = tmp_path / "SE.MATS.JC.txt"
    path.write_text(
        "ID\tGeneID\tgeneSymbol\tchr\tstrand\texonStart_0base\texonEnd\tupstreamES\tupstreamEE"
        "\tdownstreamES\tdownstreamEE\tIncLevel1\tIncLevel2\tPValue\tFDR\n"
        "1\tG1\tGENE1\tchr1\t+\t10\t20\t1\t8\t25\t30\tNA,0.2\t0.7,0.8\t0.01\t0.02\n",
        encoding="utf-8",
    )
    metadata = tmp_path / "sample_metadata.tsv"
    partial = "sample_id\tgroup\nA2\tControl\nB2\tTreatment\n"
    metadata.write_text(partial, encoding="utf-8")
    payload = {"input_dir": str(tmp_path), "goal": "sample_psi", "use_llm": False}
    response = client.post("/api/ingest/preview", json=payload)
    assert response.status_code == 200
    result = response.json()
    assert result["capabilities"]["sample_psi"]["status"] == "needs_input"
    assert result["capabilities"]["sample_psi"]["code"] == "rmats_sample_mismatch"
    for goal in ("sample_psi", ""):
        analyzed = client.post("/api/analyze", json={**payload, "goal": goal, "query": "compare groups"})
        assert analyzed.status_code == 422
        assert "2 PSI positions" in analyzed.json()["detail"]

    complete = "sample_id\tgroup\nA2\tControl\nA1\tControl\nB2\tTreatment\nB1\tTreatment\n"
    metadata.write_text(complete, encoding="utf-8")
    expected_psi = {"A1": 0.2, "B2": 0.7, "B1": 0.8}
    assert load_dataset(tmp_path).events[0].psi_by_sample == expected_psi
    assert load_dataset(path).events[0].psi_by_sample == expected_psi
    readiness = client.post("/api/ingest/preview", json=payload).json()
    assert readiness["capabilities"]["sample_psi"]["status"] == "available"
    group_payload = {"input_dir": str(tmp_path), "sample_groups": {
        "A2": "Control", "A1": "Control", "B2": "Treatment", "B1": "Treatment",
    }}
    assert client.post("/api/ingest/groups", json=group_payload).status_code == 200
    group_payload["sample_groups"].update(A1="Treatment", B1="Control")
    assert client.post("/api/ingest/groups", json=group_payload).status_code == 422
    assert metadata.read_text(encoding="utf-8") == complete
    metadata.write_text("sample_id\tgroup\nA2\tControl\nA1\tControl\n", encoding="utf-8")
    assert client.post("/api/ingest/preview", json=payload).json()["capabilities"]["sample_psi"]["code"] == (
        "rmats_sample_mismatch"
    )


def test_scripted_analysis_uses_offline_policy_when_model_is_disabled(tmp_path, monkeypatch):
    monkeypatch.setenv("EPITOPERANK_RUNTIME_ROOT", str(tmp_path))
    monkeypatch.setenv("EPITOPERANK_RESULTS_ROOT", str(tmp_path / "results"))
    monkeypatch.setenv("EPITOPERANK_AGENT_MODE", "scripted")
    monkeypatch.setenv("EPITOPERANK_LLM_ENABLED", "false")
    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "1")
    monkeypatch.setenv("EPITOPERANK_ENABLE_PUBMED", "false")
    monkeypatch.setenv("MODEL_API_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("MODEL_API_KEY", "disabled-test-key")
    monkeypatch.setenv("MODEL_NAME", "disabled-test-model")
    attempted = []

    def forbid_model(*args, **kwargs):
        attempted.append(True)
        raise AssertionError("Disabled model client was created")

    monkeypatch.setattr("epitoperank.team.build_model_client", forbid_model)
    response = TestClient(create_app()).post("/api/analyze", json={
        "input_dir": "examples/demo_rmats", "goal": "differential", "query": "compare groups",
    })
    assert response.status_code == 200
    assert response.json()["mode"] == "deterministic"
    assert response.json()["tool_calls"] > 0
    assert not attempted


def test_direct_peptide_preflight_omits_input_directory(client):
    response = client.post("/api/ingest/preview", json={"goal": "direct_peptide"})
    assert response.status_code == 200
    assert response.json()["source_candidates"] == []
    assert response.json()["capabilities"]["direct_peptide"]["code"] == "peptide_hla_predictor"
