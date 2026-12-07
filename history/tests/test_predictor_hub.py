from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from epitoperank.peptide.predictor_hub import (
    AsyncPredictorJobManager,
    CandidateEvidence,
    GateConfig,
    JobConfig,
    JobState,
    PredictionEvidence,
    PredictionRequest,
    PredictorError,
    ScoreUnit,
    ToolSettings,
    TransientJobError,
    adapt_mhctools_backend,
    build_registry,
    deduplicate_and_rank_evidence,
    load_config,
    normalize_score,
    validate_prediction_request,
)

HERE = Path(__file__).parent
CONFIG = load_config(HERE.parents[1] / "config" / "predictor_hub.example.yaml")
CLASS_I = "HLA-A*02:01"
CLASS_II = "HLA-DRB1*01:01"
TOOLS = build_registry({
    tool: ToolSettings("test", (9,), frozenset({CLASS_I, CLASS_II}))
    for tool in build_registry({}) if tool != "esm2_immunogenicity"
})


@pytest.mark.parametrize(("unit", "raw", "expected"), [
    ("percentile_rank", 25.0, 0.75),
    ("percentile_rank", 125.0, 0.0),
    ("ic50_nm", 50000.0 ** 0.5, 0.5),
    ("ic50_nm", 0.0, 1.0),
    ("probability", 1.2, 1.0),
    ("calis_score", -0.5, 0.25),
    ("half_life_hours", 2.0, 0.5),
    ("half_life_hours", 0.0, 0.0),
])
def test_score_normalization(unit: ScoreUnit, raw: float, expected: float) -> None:
    assert normalize_score(raw, unit, CONFIG.scoring) == pytest.approx(expected)


def test_nonfinite_score() -> None:
    with pytest.raises(ValueError, match="ERR_INVALID_SCORE"):
        normalize_score(float("nan"), "probability", CONFIG.scoring)


def test_configuration() -> None:
    assert CONFIG.gates.offline_mode is True
    assert sum(CONFIG.scoring.dimension_weights.values()) == pytest.approx(1.0)
    assert len(TOOLS) == 15


@pytest.mark.parametrize(("tool", "request_data", "expected"), [
    ("iedb_netmhcpan_el", PredictionRequest(CLASS_I, 9), "ERR_OFFLINE_BLOCKED"),
    ("mhcflurry_local", PredictionRequest(CLASS_II, 9), "ERR_CLASS_MISMATCH"),
    ("mhcflurry_local", PredictionRequest(CLASS_I, 10), "ERR_LEN_UNSUPPORTED"),
    ("mhcflurry_local", PredictionRequest("HLA-A*99:99", 9), "ERR_ALLELE_UNSUPPORTED"),
    ("netchop_byob", PredictionRequest(CLASS_I, 9, upstream_flank="x", license_ack=True), "ERR_FLANK_REQUIRED"),
    ("netchop_byob", PredictionRequest(CLASS_I, 9, "x", "y", True), None),
])
def test_gates(tool: str, request_data: PredictionRequest, expected: str | None) -> None:
    assert validate_prediction_request(TOOLS[tool][0], request_data, CONFIG.gates, {CLASS_I}) == expected


@pytest.mark.parametrize("tool", ["bigmhc_el_byob", "bigmhc_im_byob", "netmhcpan_byob"])
def test_academic_gates(tool: str) -> None:
    capability = TOOLS[tool][0]
    request = PredictionRequest(CLASS_I, 9)
    commercial = GateConfig(True, True)
    assert validate_prediction_request(capability, request, commercial, {CLASS_I}) == "ERR_COMMERCIAL_LICENSE_FORBIDDEN"
    request = replace(request, commercial_license_confirmed=True)
    assert validate_prediction_request(capability, request, commercial, {CLASS_I}) == "ERR_LICENSE_ACK_REQUIRED"
    assert validate_prediction_request(capability, replace(request, license_ack=True), commercial, {CLASS_I}) is None
    invalid = replace(capability, compliance=replace(capability.compliance, allow_bundle_in_repo_or_exe=True))
    with pytest.raises(PredictorError, match="ERR_BUNDLE_VIOLATION"):
        validate_prediction_request(invalid, request, commercial, {CLASS_I})


def test_adapter_inherits_local_policy() -> None:
    local = TOOLS["netmhcpan_byob"][0]
    bound = adapt_mhctools_backend(local)
    assert bound.compliance == replace(local.compliance, tool_id="mhctools_adapter")
    assert bound.overlap_family == local.overlap_family
    assert validate_prediction_request(bound, PredictionRequest(CLASS_I, 9), CONFIG.gates, {CLASS_I}) == "ERR_LICENSE_ACK_REQUIRED"
    with pytest.raises(PredictorError, match="ERR_BACKEND_UNSUPPORTED"):
        adapt_mhctools_backend(TOOLS["iedb_netmhcpan_el"][0])


def test_configured_esm2_unsupported_is_not_a_score() -> None:
    alleles = frozenset(f"HLA-A*99:{number:02}" for number in range(1, 19))
    settings = ToolSettings("test", (9,), alleles)
    capability = build_registry({"esm2_immunogenicity": settings})["esm2_immunogenicity"][0]
    request = PredictionRequest(CLASS_I, 9, license_ack=True)
    assert validate_prediction_request(capability, request, GateConfig(False, False), alleles) == "ERR_ALLELE_UNSUPPORTED"


def test_mhcflurry_retains_el_and_does_not_count_missing_evidence() -> None:
    ba, processing, el = TOOLS["mhcflurry_local"]
    unsupported = TOOLS["esm2_immunogenicity"][0]
    candidate = CandidateEvidence("fixture", "I", (
        PredictionEvidence(ba, CLASS_I, 1.0),
        PredictionEvidence(processing, CLASS_I, 1.0),
        PredictionEvidence(el, CLASS_I, 0.25),
        PredictionEvidence(unsupported, CLASS_I, None, "UNSUPPORTED"),
    ), ("BINDING_MEASURED",))
    result = deduplicate_and_rank_evidence([candidate], CONFIG.scoring)["I"][0]
    assert result.composite_score == pytest.approx(0.25)
    assert result.experimental_labels == ("BINDING_MEASURED",)
    assert [item.included_in_composite for item in result.raw_evidence] == [False, False, True, False]
    assert result.deduped_sources == ["mhcflurry_local", "mhcflurry_local"]


def test_local_precedence_and_lexical_tiebreak() -> None:
    local = TOOLS["netmhcpan_byob"][0]
    remote = TOOLS["iedb_netmhcpan_el"][0]
    earlier = replace(local, tool_id="aaa")
    candidate = CandidateEvidence("fixture", "I", (
        PredictionEvidence(remote, CLASS_I, 1.0),
        PredictionEvidence(local, CLASS_I, 10.0),
        PredictionEvidence(earlier, CLASS_I, 50.0),
    ))
    result = deduplicate_and_rank_evidence([candidate], CONFIG.scoring)["I"][0]
    assert result.composite_score == pytest.approx(0.5)
    assert result.deduped_sources == ["iedb_netmhcpan_el", "netmhcpan_byob"]


def test_rank_tracks_background_and_reweight() -> None:
    el = TOOLS["netmhcpan_byob"][0]
    im = TOOLS["bigmhc_im_byob"][0]
    class_ii = TOOLS["netmhciipan_byob"][0]
    results = deduplicate_and_rank_evidence([
        CandidateEvidence("same", "I", (PredictionEvidence(el, CLASS_I, 0.0),),
                          normal_background="DETECTED_SELF"),
        CandidateEvidence("same", "II", (PredictionEvidence(class_ii, CLASS_II, 25.0),)),
        CandidateEvidence("other", "I", (PredictionEvidence(el, CLASS_I, 75.0),
                                         PredictionEvidence(im, CLASS_I, 0.5)),
                          normal_background="NOT_DETECTED_IN_REF"),
    ], CONFIG.scoring)
    assert [item.peptide for item in results["I"]] == ["other", "same"]
    assert results["I"][1].self_filtered
    assert results["I"][0].normal_background == "NOT_DETECTED_IN_REF"
    assert results["I"][0].composite_score == pytest.approx((0.40 * 0.25 + 0.25 * 0.5) / 0.65)
    assert results["II"][0].composite_score == pytest.approx(0.75)


def test_cross_class_evidence_rejected() -> None:
    evidence = PredictionEvidence(TOOLS["netmhciipan_byob"][0], CLASS_II, 0.0)
    with pytest.raises(PredictorError, match="ERR_CLASS_MISMATCH"):
        deduplicate_and_rank_evidence([CandidateEvidence("fixture", "I", (evidence,))], CONFIG.scoring)


def test_job_transient_retry_checkpoint_and_log_redaction(caplog: pytest.LogCaptureFixture) -> None:
    async def run(result_dir: Path) -> None:
        seeds: list[int] = []
        async def operation(seed: int) -> dict[str, int]:
            seeds.append(seed)
            if len(seeds) == 1:
                raise TransientJobError("fixture-secret")
            return {"count": 1}

        config = JobConfig(1.0, 2, 0.0, 1, 321)
        manager = AsyncPredictorJobManager(config, result_dir)
        job = manager.submit(operation, idempotent=True)
        assert manager.status(job).state == JobState.QUEUED
        snapshot = await manager.wait(job)
        assert snapshot.state == JobState.SUCCEEDED
        assert snapshot.attempts == 2
        assert seeds == [321, 321]
        assert manager.result_path(job).name == f"{job}_result.json"
        assert AsyncPredictorJobManager(config, result_dir).load_result(job) == {"count": 1}

    caplog.set_level("INFO")
    with TemporaryDirectory(dir=HERE) as directory:
        asyncio.run(run(Path(directory)))
    assert "state=SUCCEEDED attempts=2" in caplog.text
    assert "fixture-secret" not in caplog.text


@pytest.mark.parametrize(("idempotent", "attempts"), [(False, 1), (True, 2)])
def test_job_timeout(idempotent: bool, attempts: int) -> None:
    async def run() -> None:
        async def operation(seed: int) -> None:
            await asyncio.Event().wait()

        manager = AsyncPredictorJobManager(JobConfig(0.01, 1, 0.0, 1, 42), HERE)
        job = manager.submit(operation, idempotent=idempotent)
        snapshot = await manager.wait(job)
        assert snapshot.state == JobState.TIMED_OUT
        assert snapshot.attempts == attempts
        assert not manager.result_path(job).exists()

    asyncio.run(run())


def test_err_input_does_not_retry() -> None:
    async def run() -> None:
        async def operation(seed: int) -> None:
            raise PredictorError("ERR_ALLELE_UNSUPPORTED")

        manager = AsyncPredictorJobManager(JobConfig(1.0, 3, 0.0, 1, 42), HERE)
        snapshot = await manager.wait(manager.submit(operation, idempotent=True))
        assert snapshot.state == JobState.FAILED
        assert snapshot.error_code == "ERR_ALLELE_UNSUPPORTED"
        assert snapshot.attempts == 1

    asyncio.run(run())


def test_running_and_queued_cancellation() -> None:
    async def run() -> None:
        started = asyncio.Event()

        async def operation(seed: int) -> None:
            started.set()
            await asyncio.Event().wait()

        manager = AsyncPredictorJobManager(JobConfig(1.0, 0, 0.0, 1, 42), HERE)
        active = manager.submit(operation)
        queued = manager.submit(operation)
        await asyncio.wait_for(started.wait(), timeout=1)
        assert manager.status(active).state == JobState.RUNNING
        assert manager.status(queued).state == JobState.QUEUED
        assert manager.cancel(queued)
        assert manager.cancel(active)
        assert (await manager.wait(active)).state == JobState.CANCELED
        assert (await manager.wait(queued)).state == JobState.CANCELED
        assert not manager.result_path(active).exists()

    asyncio.run(run())
