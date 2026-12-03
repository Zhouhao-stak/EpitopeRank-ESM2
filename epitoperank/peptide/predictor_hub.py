from __future__ import annotations

import asyncio
import json
import logging
import math
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Literal, TypeAlias
from uuid import UUID, uuid4

Dimension = Literal["BA", "PROCESSING", "EL", "STABILITY", "IMMUNOGENICITY"]
MhcClass = Literal["I", "II"]
ScoreUnit = Literal["percentile_rank", "ic50_nm", "probability", "calis_score", "half_life_hours"]
Isolation = Literal["in_process", "subprocess_cli", "container_mount", "remote_https"]
Background = Literal["DETECTED_SELF", "NOT_DETECTED_IN_REF", "NOT_EVALUATED"]
Experiment = Literal["MS_IDENTIFIED", "BINDING_MEASURED", "T_CELL_RESPONSE_MEASURED"]
EvidenceStatus = Literal["PREDICTED", "UNSUPPORTED", "NOT_RUN"]
JsonValue: TypeAlias = "None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]"

_DIMENSIONS = ("EL", "IMMUNOGENICITY", "STABILITY", "BA", "PROCESSING")
_ISOLATIONS = ("in_process", "subprocess_cli", "container_mount", "remote_https")
_LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class ComplianceContract:
    tool_id: str
    license_spdx: str
    redline_tier: Literal["permissive_bundle_ok", "gpl_process_isolated", "academic_byob_only"]
    execution_isolation: Isolation
    allow_bundle_in_repo_or_exe: bool
    allow_commercial_use: bool
    requires_license_ack: bool
    outbound_data_class: Literal[
        "none_local_only", "public_gene_or_query", "hgr_derivative_peptide_hla_coord",
        "forbidden_raw_or_pii",
    ]


@dataclass(frozen=True)
class PredictorCapability:
    tool_id: str
    display_name: str
    dimension: Dimension
    mhc_class: MhcClass
    supported_lengths: tuple[int, ...]
    requires_flanking: bool
    overlap_family: str
    model_version: str
    compliance: ComplianceContract
    score_unit: ScoreUnit


@dataclass(frozen=True)
class ToolSettings:
    model_version: str
    supported_lengths: tuple[int, ...]
    supported_alleles: frozenset[str]
    executable_path: str | None = None


@dataclass(frozen=True)
class PredictionRequest:
    allele: str
    peptide_length: int
    upstream_flank: str | None = None
    downstream_flank: str | None = None
    license_ack: bool = False
    commercial_license_confirmed: bool = False


@dataclass(frozen=True)
class GateConfig:
    offline_mode: bool
    commercial_mode: bool


class PredictorError(Exception):
    # 中文维护说明：初始化 __init__；输入参数：code；具体约束见函数体及原有文档。
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)
# 中文维护说明：处理 _allele_key；输入参数：allele；具体约束见函数体及原有文档。
def _allele_key(allele: str) -> str:
    return allele.strip().upper().removeprefix("HLA-").replace("-HLA-", "-")
# 中文维护说明：处理 _allele_class；输入参数：allele；具体约束见函数体及原有文档。
def _allele_class(allele: str) -> MhcClass | None:
    loci = tuple(part.partition("*")[0] for part in _allele_key(allele).split("-"))
    if len(loci) == 1 and loci[0] in {"A", "B", "C", "E", "F", "G"}:
        return "I"
    if all(locus in {"DRA", "DRB1", "DRB3", "DRB4", "DRB5", "DQA1", "DQB1",
                     "DPA1", "DPB1", "DMA", "DMB", "DOA", "DOB"} for locus in loci):
        return "II"
    return None
# 中文维护说明：校验 validate_prediction_request；输入参数：capability、request、config、supported_alleles；具体约束见函数体及原有文档。
def validate_prediction_request(
    capability: PredictorCapability,
    request: PredictionRequest,
    config: GateConfig,
    supported_alleles: Iterable[str],
) -> str | None:
    compliance = capability.compliance
    if compliance.allow_bundle_in_repo_or_exe and compliance.redline_tier != "permissive_bundle_ok":
        raise PredictorError("ERR_BUNDLE_VIOLATION")
    if compliance.outbound_data_class == "forbidden_raw_or_pii":
        return "ERR_OUTBOUND_FORBIDDEN"
    if capability.overlap_family == "mhctools_unbound":
        return "ERR_BACKEND_UNSUPPORTED"
    if (config.offline_mode and compliance.execution_isolation == "remote_https"
            and compliance.outbound_data_class == "hgr_derivative_peptide_hla_coord"):
        return "ERR_OFFLINE_BLOCKED"
    if (config.commercial_mode
            and (not compliance.allow_commercial_use or compliance.redline_tier == "academic_byob_only")
            and not request.commercial_license_confirmed):
        return "ERR_COMMERCIAL_LICENSE_FORBIDDEN"
    if (compliance.requires_license_ack or compliance.redline_tier == "academic_byob_only") and not request.license_ack:
        return "ERR_LICENSE_ACK_REQUIRED"
    allele_class = _allele_class(request.allele)
    if allele_class is None:
        return "ERR_ALLELE_UNSUPPORTED"
    if allele_class != capability.mhc_class:
        return "ERR_CLASS_MISMATCH"
    if request.peptide_length not in capability.supported_lengths:
        return "ERR_LEN_UNSUPPORTED"
    if capability.requires_flanking and not (
        (request.upstream_flank or "").strip() and (request.downstream_flank or "").strip()
    ):
        return "ERR_FLANK_REQUIRED"
    if _allele_key(request.allele) not in {_allele_key(allele) for allele in supported_alleles}:
        return "ERR_ALLELE_UNSUPPORTED"
    return None


@dataclass(frozen=True)
class ScoringConfig:
    dimension_weights: Mapping[Dimension, float]
    ic50_cap_nm: float = 50000.0
    half_life_k_hours: float = 2.0
    # 中文维护说明：处理 __post_init__；输入参数：无显式参数；具体约束见函数体及原有文档。
    def __post_init__(self) -> None:
        if not math.isfinite(self.ic50_cap_nm) or self.ic50_cap_nm <= 1:
            raise ValueError("ERR_SCORING_CONFIG")
        if not math.isfinite(self.half_life_k_hours) or self.half_life_k_hours <= 0:
            raise ValueError("ERR_SCORING_CONFIG")
        if set(self.dimension_weights) != set(_DIMENSIONS) or any(
            not math.isfinite(weight) or not 0 < weight <= 1 for weight in self.dimension_weights.values()
        ):
            raise ValueError("ERR_SCORING_CONFIG")
# 中文维护说明：规范化 normalize_score；输入参数：raw_value、unit、config；具体约束见函数体及原有文档。
def normalize_score(raw_value: float, unit: ScoreUnit, config: ScoringConfig) -> float:
    if not math.isfinite(raw_value):
        raise ValueError("ERR_INVALID_SCORE")
    if unit == "percentile_rank":
        score = 1.0 - raw_value / 100.0
    elif unit == "ic50_nm":
        cap = config.ic50_cap_nm
        score = 1.0 - math.log(max(min(raw_value, cap), 1.0)) / math.log(cap)
    elif unit == "probability":
        score = raw_value
    elif unit == "calis_score":
        score = (raw_value + 1.0) / 2.0
    elif unit == "half_life_hours":
        if raw_value < 0:
            raise ValueError("ERR_INVALID_SCORE")
        score = 0.0 if raw_value == 0 else 1.0 / (1.0 + config.half_life_k_hours / raw_value)
    else:
        raise ValueError("ERR_INVALID_SCORE_UNIT")
    return max(0.0, min(1.0, score))


@dataclass(frozen=True)
class PredictionEvidence:
    capability: PredictorCapability
    allele: str
    raw_value: float | None
    status: EvidenceStatus = "PREDICTED"


@dataclass(frozen=True)
class CandidateEvidence:
    peptide: str
    mhc_class: MhcClass
    predictions: tuple[PredictionEvidence, ...] = ()
    experimental_labels: tuple[Experiment, ...] = ()
    normal_background: Background = "NOT_EVALUATED"


@dataclass(frozen=True)
class ScoredEvidence:
    evidence: PredictionEvidence
    normalized_score: float | None
    included_in_composite: bool = False


@dataclass(frozen=True)
class RankedCandidate:
    peptide: str
    mhc_class: MhcClass
    composite_score: float | None
    dimension_scores: dict[Dimension, float]
    raw_evidence: list[ScoredEvidence]
    deduped_sources: list[str]
    experimental_labels: tuple[Experiment, ...]
    normal_background: Background
    self_filtered: bool
# 中文维护说明：处理 _priority；输入参数：evidence；具体约束见函数体及原有文档。
def _priority(evidence: PredictionEvidence) -> tuple[int, int, str]:
    capability = evidence.capability
    return (_DIMENSIONS.index(capability.dimension),
            _ISOLATIONS.index(capability.compliance.execution_isolation), capability.tool_id)
# 中文维护说明：处理 deduplicate_and_rank_evidence；输入参数：candidates、config；具体约束见函数体及原有文档。
def deduplicate_and_rank_evidence(
    candidates: Iterable[CandidateEvidence], config: ScoringConfig,
) -> dict[MhcClass, list[RankedCandidate]]:
    grouped: dict[tuple[str, MhcClass], list[CandidateEvidence]] = defaultdict(list)
    for candidate in candidates:
        grouped[candidate.peptide, candidate.mhc_class].append(candidate)
    ranked: dict[MhcClass, list[RankedCandidate]] = {"I": [], "II": []}
    for (peptide, mhc_class), records in grouped.items():
        raw: list[ScoredEvidence] = []
        families: dict[tuple[str, str], list[int]] = defaultdict(list)
        for record in records:
            for evidence in record.predictions:
                capability = evidence.capability
                if capability.mhc_class != mhc_class or _allele_class(evidence.allele) != mhc_class:
                    raise PredictorError("ERR_CLASS_MISMATCH")
                score = None
                if evidence.status == "PREDICTED":
                    if evidence.raw_value is None:
                        raise PredictorError("ERR_INVALID_SCORE")
                    score = normalize_score(evidence.raw_value, capability.score_unit, config)
                    families[_allele_key(evidence.allele), capability.overlap_family].append(len(raw))
                raw.append(ScoredEvidence(evidence, score))
        deduped: list[str] = []
        dimension_values: dict[Dimension, list[float]] = defaultdict(list)
        for indices in families.values():
            indices.sort(key=lambda index: _priority(raw[index].evidence))
            winner, *folded = indices
            if folded and _priority(raw[winner].evidence) == _priority(raw[folded[0]].evidence):
                for index in folded:
                    if (_priority(raw[index].evidence) == _priority(raw[winner].evidence)
                            and raw[index].normalized_score != raw[winner].normalized_score):
                        raise PredictorError("ERR_CONFLICTING_EVIDENCE")
            raw[winner] = replace(raw[winner], included_in_composite=True)
            score = raw[winner].normalized_score
            if score is not None:
                dimension_values[raw[winner].evidence.capability.dimension].append(score)
            deduped.extend(raw[index].evidence.capability.tool_id for index in folded)
        dimensions = {dimension: math.fsum(values) / len(values)
                      for dimension, values in dimension_values.items()}
        weight_sum = math.fsum(config.dimension_weights[dimension] for dimension in dimensions)
        composite = (math.fsum(config.dimension_weights[dimension] * score
                               for dimension, score in dimensions.items()) / weight_sum if weight_sum else None)
        backgrounds = {record.normal_background for record in records}
        background: Background = ("DETECTED_SELF" if "DETECTED_SELF" in backgrounds
                                  else "NOT_DETECTED_IN_REF" if "NOT_DETECTED_IN_REF" in backgrounds
                                  else "NOT_EVALUATED")
        labels = tuple(sorted({label for record in records for label in record.experimental_labels}))
        ranked[mhc_class].append(RankedCandidate(
            peptide, mhc_class, composite, dimensions, raw, sorted(deduped), labels,
            background, background == "DETECTED_SELF",
        ))
    for track in ranked.values():
        track.sort(key=lambda item: (
            not item.self_filtered, item.composite_score if item.composite_score is not None else -1.0,
            item.peptide,
        ), reverse=True)
    return ranked
# 中文维护说明：构建 build_registry；输入参数：settings；具体约束见函数体及原有文档。
def build_registry(settings: Mapping[str, ToolSettings]) -> dict[str, tuple[PredictorCapability, ...]]:
    registry: dict[str, tuple[PredictorCapability, ...]] = {}
    for tool_id, name, mhc_class, dimensions, family, policy, flanking in _CATALOG:
        setup = settings.get(tool_id, ToolSettings("unconfigured", (), frozenset()))
        if tool_id == "esm2_immunogenicity" and setup.supported_alleles and (
            len({_allele_key(allele) for allele in setup.supported_alleles}) != 18
            or any(_allele_class(allele) != "I" for allele in setup.supported_alleles)
        ):
            raise PredictorError("ERR_SCORING_CONFIG")
        license_spdx, tier, isolation, bundle, commercial, ack, outbound = _POLICIES[policy]
        compliance = ComplianceContract(tool_id, license_spdx, tier, isolation, bundle, commercial, ack, outbound)
        registry[tool_id] = tuple(
            PredictorCapability(tool_id, name, dimension, mhc_class, setup.supported_lengths,
                                flanking, family, setup.model_version, compliance, unit)
            for dimension, unit in dimensions
        )
    return registry
# 中文维护说明：处理 adapt_mhctools_backend；输入参数：backend；具体约束见函数体及原有文档。
def adapt_mhctools_backend(backend: PredictorCapability) -> PredictorCapability:
    if backend.compliance.execution_isolation not in {"in_process", "subprocess_cli"}:
        raise PredictorError("ERR_BACKEND_UNSUPPORTED")
    return replace(backend, tool_id="mhctools_adapter", display_name="mhctools / " + backend.display_name,
                   compliance=replace(backend.compliance, tool_id="mhctools_adapter"))


_POLICIES = {
    "apache": ("Apache-2.0", "permissive_bundle_ok", "in_process", True, True, False, "none_local_only"),
    "byob": ("NOASSERTION", "academic_byob_only", "subprocess_cli", False, False, True, "none_local_only"),
    "jhu": ("LicenseRef-JHU-academic", "academic_byob_only", "subprocess_cli", False, False, True, "none_local_only"),
    "dtu": ("LicenseRef-DTU-academic", "academic_byob_only", "subprocess_cli", False, False, True, "none_local_only"),
    "remote": ("NOASSERTION", "academic_byob_only", "remote_https", False, False, True,
               "hgr_derivative_peptide_hla_coord"),
    "unbound": ("NOASSERTION", "academic_byob_only", "in_process", False, False, True, "none_local_only"),
}

_CATALOG = (
    ("mhcflurry_local", "MHCflurry", "I",
     (("BA", "ic50_nm"), ("PROCESSING", "probability"), ("EL", "probability")), "mhcflurry_class1", "apache", False),
    ("mhctools_adapter", "mhctools (Apache-2.0 wrapper; unbound)", "I",
     (("BA", "ic50_nm"),), "mhctools_unbound", "unbound", False),
    ("iedb_netmhcpan_el", "IEDB NetMHCpan EL", "I", (("EL", "percentile_rank"),), "netmhcpan_el", "remote", False),
    ("netmhcpan_byob", "NetMHCpan EL", "I", (("EL", "percentile_rank"),), "netmhcpan_el", "dtu", False),
    ("iedb_netmhciipan_el", "IEDB NetMHCIIpan EL", "II", (("EL", "percentile_rank"),), "netmhciipan_el", "remote", False),
    ("netmhciipan_byob", "NetMHCIIpan EL", "II", (("EL", "percentile_rank"),), "netmhciipan_el", "dtu", False),
    ("mixmhcpred_byob", "MixMHCpred", "I", (("EL", "percentile_rank"),), "mixmhcpred", "byob", False),
    ("mixmhc2pred_byob", "MixMHC2pred", "II", (("EL", "percentile_rank"),), "mixmhc2pred", "byob", False),
    ("netchop_byob", "NetChop", "I", (("PROCESSING", "probability"),), "netchop", "dtu", True),
    ("netmhcstabpan_byob", "NetMHCstabpan", "I", (("STABILITY", "half_life_hours"),), "netmhcstabpan", "dtu", False),
    ("prime_byob", "PRIME", "I", (("IMMUNOGENICITY", "percentile_rank"),), "prime", "byob", False),
    ("deepimmuno_local", "DeepImmuno", "I", (("IMMUNOGENICITY", "probability"),), "deepimmuno", "unbound", False),
    ("bigmhc_el_byob", "BigMHC EL", "I", (("EL", "probability"),), "bigmhc", "jhu", False),
    ("bigmhc_im_byob", "BigMHC IM", "I", (("IMMUNOGENICITY", "probability"),), "bigmhc", "jhu", False),
    ("esm2_immunogenicity", "ESM2 immunogenicity", "I", (("IMMUNOGENICITY", "probability"),), "esm2", "remote", False),
)


@dataclass(frozen=True)
class JobConfig:
    timeout_sec: float
    max_retries: int
    retry_backoff_sec: float
    max_concurrent: int
    seed: int
    # 中文维护说明：处理 __post_init__；输入参数：无显式参数；具体约束见函数体及原有文档。
    def __post_init__(self) -> None:
        if (not math.isfinite(self.timeout_sec) or self.timeout_sec <= 0
                or not math.isfinite(self.retry_backoff_sec) or self.retry_backoff_sec < 0
                or self.max_retries < 0 or self.max_concurrent < 1):
            raise PredictorError("ERR_JOB_CONFIG")


@dataclass(frozen=True)
class HubConfig:
    scoring: ScoringConfig
    gates: GateConfig
    jobs: JobConfig
    tools: dict[str, ToolSettings]
# 中文维护说明：加载 load_config；输入参数：path；具体约束见函数体及原有文档。
def load_config(path: Path) -> HubConfig:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return HubConfig(
            ScoringConfig(**data["scoring"]), GateConfig(**data["gates"]), JobConfig(**data["jobs"]),
            {tool_id: ToolSettings(entry["model_version"], tuple(entry["supported_lengths"]),
                                   frozenset(entry["supported_alleles"]), entry.get("executable_path"))
             for tool_id, entry in data["tools"].items()},
        )
    except (OSError, ValueError, TypeError, AttributeError, KeyError):
        raise PredictorError("ERR_CONFIG_INVALID") from None


class JobState(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELED = "CANCELED"


class TransientJobError(Exception):
    pass


@dataclass(frozen=True)
class JobSnapshot:
    job_id: UUID
    state: JobState
    attempts: int = 0
    error_code: str | None = None


class AsyncPredictorJobManager:
    # 中文维护说明：初始化 __init__；输入参数：config、result_dir；具体约束见函数体及原有文档。
    def __init__(self, config: JobConfig, result_dir: Path) -> None:
        self._config = config
        self._result_dir = result_dir
        self._slots = asyncio.Semaphore(config.max_concurrent)
        self._jobs: dict[UUID, JobSnapshot] = {}
        self._tasks: dict[UUID, asyncio.Task[None]] = {}
    # 中文维护说明：处理 submit；输入参数：operation、idempotent；具体约束见函数体及原有文档。
    def submit(self, operation: Callable[[int], Awaitable[JsonValue]], *, idempotent: bool = False) -> UUID:
        job_id = uuid4()
        self._jobs[job_id] = JobSnapshot(job_id, JobState.QUEUED)
        task = asyncio.create_task(self._run(job_id, operation, idempotent))
        self._tasks[job_id] = task
        return job_id
    # 中文维护说明：处理 status；输入参数：job_id；具体约束见函数体及原有文档。
    def status(self, job_id: UUID) -> JobSnapshot:
        try:
            return self._jobs[job_id]
        except KeyError:
            raise PredictorError("ERR_JOB_UNKNOWN") from None
    # 中文维护说明：处理 wait；输入参数：job_id；具体约束见函数体及原有文档。
    async def wait(self, job_id: UUID) -> JobSnapshot:
        self.status(job_id)
        try:
            await asyncio.shield(self._tasks[job_id])
        except asyncio.CancelledError:
            if not self._tasks[job_id].cancelled():
                raise
        return self.status(job_id)
    # 中文维护说明：处理 cancel；输入参数：job_id；具体约束见函数体及原有文档。
    def cancel(self, job_id: UUID) -> bool:
        snapshot = self.status(job_id)
        if snapshot.state not in {JobState.QUEUED, JobState.RUNNING}:
            return False
        self._jobs[job_id] = replace(snapshot, state=JobState.CANCELED, error_code="ERR_JOB_CANCELED")
        self._tasks[job_id].cancel()
        return True
    # 中文维护说明：处理 result_path；输入参数：job_id；具体约束见函数体及原有文档。
    def result_path(self, job_id: UUID) -> Path:
        if not isinstance(job_id, UUID):
            raise PredictorError("ERR_JOB_UNKNOWN")
        return self._result_dir / f"{job_id}_result.json"
    # 中文维护说明：加载 load_result；输入参数：job_id；具体约束见函数体及原有文档。
    def load_result(self, job_id: UUID) -> JsonValue:
        try:
            return json.loads(self.result_path(job_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            raise PredictorError("ERR_RESULT_NOT_FOUND") from None
        except (OSError, ValueError):
            raise PredictorError("ERR_RESULT_READ_FAILED") from None
    # 中文维护说明：执行 _run；输入参数：job_id、operation、idempotent；具体约束见函数体及原有文档。
    async def _run(self, job_id: UUID, operation: Callable[[int], Awaitable[JsonValue]], idempotent: bool) -> None:
        try:
            async with self._slots:
                snapshot = replace(self.status(job_id), state=JobState.RUNNING)
                self._jobs[job_id] = snapshot
                for attempt in range(1, self._config.max_retries + 2 if idempotent else 2):
                    snapshot = replace(snapshot, attempts=attempt)
                    self._jobs[job_id] = snapshot
                    error: str | None
                    try:
                        async with asyncio.timeout(self._config.timeout_sec) as deadline:
                            result = await operation(self._config.seed)
                        if deadline.expired():
                            raise TimeoutError
                    except TimeoutError:
                        error = "ERR_JOB_TIMEOUT"
                    except PredictorError as exc:
                        self._finish(job_id, JobState.FAILED, exc.code)
                        return
                    except TransientJobError:
                        self._raise_if_canceled(job_id)
                        error = "ERR_JOB_TRANSIENT"
                    except Exception:
                        self._finish(job_id, JobState.FAILED, "ERR_JOB_EXECUTION")
                        return
                    else:
                        self._raise_if_canceled(job_id)
                        try:
                            self._persist(job_id, result)
                        except (OSError, TypeError, ValueError, OverflowError, RecursionError):
                            self._finish(job_id, JobState.FAILED, "ERR_RESULT_WRITE_FAILED")
                        else:
                            self._finish(job_id, JobState.SUCCEEDED)
                        return
                    if idempotent and attempt <= self._config.max_retries:
                        self._raise_if_canceled(job_id)
                        await asyncio.sleep(self._config.retry_backoff_sec * (2 ** (attempt - 1)))
                        continue
                    self._finish(job_id, JobState.TIMED_OUT if error == "ERR_JOB_TIMEOUT" else JobState.FAILED, error)
                    return
        except asyncio.CancelledError:
            self._finish(job_id, JobState.CANCELED, "ERR_JOB_CANCELED")
            raise
    # 中文维护说明：处理 _raise_if_canceled；输入参数：job_id；具体约束见函数体及原有文档。
    def _raise_if_canceled(self, job_id: UUID) -> None:
        if self.status(job_id).state == JobState.CANCELED:
            raise asyncio.CancelledError
    # 中文维护说明：处理 _finish；输入参数：job_id、state、error；具体约束见函数体及原有文档。
    def _finish(self, job_id: UUID, state: JobState, error: str | None = None) -> None:
        snapshot = self.status(job_id)
        if snapshot.state == JobState.CANCELED:
            return
        self._jobs[job_id] = replace(snapshot, state=state, error_code=error)
        _LOG.info("prediction job state=%s attempts=%d", state, snapshot.attempts)
    # 中文维护说明：处理 _persist；输入参数：job_id、result；具体约束见函数体及原有文档。
    def _persist(self, job_id: UUID, result: JsonValue) -> None:
        path = self.result_path(job_id)
        temporary = path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(result, ensure_ascii=True, allow_nan=False), encoding="utf-8")
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
