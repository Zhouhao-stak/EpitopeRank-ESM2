"""Transparent composite ranking for candidate peptides.

No single number can establish that a peptide is a real neoantigen.  The
composite score here is a *triage* aid: it puts the peptides with the best
combination of binding, processing, expression, effect size and novelty at the
top of the table, and it records exactly which components were available for
each row.  Missing evidence is never imputed; the score is renormalised over
the components that exist and the tier drops accordingly.
"""

from __future__ import annotations

import math
from typing import Iterable, Mapping, Sequence

#: 同源底层模型分组：同一组内的多通道预测在综合评分中按组去重，禁止重复叠加计分。
#: 例如 IEDB netmhcpan_el-4.1 与远程/本地 netmhcpan 归入 netmhcpan_family；
#: MHCflurry 内部 BA / Processing / Presentation 归入 mhcflurry_family。
OVERLAP_GROUPS: dict[str, str] = {
    "netmhcpan": "netmhcpan_family",
    "netmhcpan_el": "netmhcpan_family",
    "netmhcpan_el-4.1": "netmhcpan_family",
    "netmhcpan_ba": "netmhcpan_family",
    "netmhcpan_ba-4.1": "netmhcpan_family",
    "netmhciipan": "netmhciipan_family",
    "netmhciipan_el": "netmhciipan_family",
    "netmhciipan_el-4.1": "netmhciipan_family",
    "netmhciipan_ba": "netmhciipan_family",
    "netmhciipan_ba-4.1": "netmhciipan_family",
    "mhcflurry": "mhcflurry_family",
    "mhcflurry_affinity": "mhcflurry_family",
    "mhcflurry_ba": "mhcflurry_family",
    "mhcflurry_processing": "mhcflurry_family",
    "mhcflurry_presentation": "mhcflurry_family",
    "netmhcstabpan": "netmhcstabpan_family",
    "netmhcstabpan-1.0": "netmhcstabpan_family",
    "mixmhcpred": "mixmhcpred_family",
    "mixmhc2pred": "mixmhc2pred_family",
    "prime": "prime_family",
    "bigmhc": "bigmhc_family",
    "bigmhc_el": "bigmhc_family",
    "bigmhc_im": "bigmhc_family",
    "esm2": "esm2_family",
    "esm2_v4": "esm2_family",
    "esm2_v5beta": "esm2_family",
    "esm2_lora": "esm2_family",
    "processing": "iedb_processing_family",
    "iedb_processing": "iedb_processing_family",
    "netchop": "netchop_family",
    "netctlpan": "netmhcpan_family",
    "mhcnp": "mhcnp_family",
    "mhcnuggets": "mhcnuggets_family",
    "deepimmuno": "deepimmuno_family",
}


def overlap_group_for(method: object, source: object = "") -> str:
    """将预测方法或来源归类到同源模型组（``overlap_group``）。"""
    m = str(method or "").strip().lower()
    s = str(source or "").strip().lower()
    if m in OVERLAP_GROUPS:
        return OVERLAP_GROUPS[m]
    for token, group in (
        ("netmhciipan", "netmhciipan_family"),
        ("netmhcstabpan", "netmhcstabpan_family"),
        ("netmhcpan", "netmhcpan_family"),
        ("netctlpan", "netmhcpan_family"),
        ("mhcflurry", "mhcflurry_family"),
        ("mixmhc2pred", "mixmhc2pred_family"),
        ("mixmhcpred", "mixmhcpred_family"),
        ("bigmhc", "bigmhc_family"),
        ("esm2", "esm2_family"),
        ("mhcnuggets", "mhcnuggets_family"),
        ("deepimmuno", "deepimmuno_family"),
        ("netchop", "netchop_family"),
        ("prime", "prime_family"),
        ("mhcnp", "mhcnp_family"),
        ("processing", "iedb_processing_family"),
    ):
        if token in m or token in s:
            return group
    return m or s or "other"


def dedupe_by_overlap_group(predictions: Sequence[Mapping[str, object]]) -> list[dict[str, object]]:
    """按 ``(peptide, allele, mhc_class, overlap_group)`` 对同源预测去重。

    同一底层模型家族（如 IEDB ``netmhcpan_el-4.1`` 与远程/本地 ``netmhcpan``，或
    ``MHCflurry`` 内部 BA/Processing/Presentation）仅保留组内最优一条，防止同源重复叠加计分。
    """
    best: dict[tuple[str, str, int, str], dict[str, object]] = {}
    for raw in predictions:
        row = dict(raw)
        group = str(row.get("overlap_group") or overlap_group_for(row.get("method"), row.get("source")))
        row["overlap_group"] = group
        key = (
            str(row.get("peptide") or "").strip().upper(),
            str(row.get("allele") or "").strip().upper(),
            int(row.get("mhc_class") or 1),
            group,
        )
        held = best.get(key)
        if held is None:
            best[key] = row
            continue
        is_proc = str(row.get("method") or "").strip().lower() == "processing" or group == "iedb_processing_family"
        if is_proc:
            new_v = _number(row.get("total_score"))
            old_v = _number(held.get("total_score"))
            if new_v is not None and (old_v is None or new_v > old_v):
                best[key] = row
            continue
        new_rank = _number(row.get("percentile_rank"))
        old_rank = _number(held.get("percentile_rank"))
        if new_rank is not None:
            if old_rank is None or new_rank < old_rank:
                best[key] = row
            continue
        new_score = _number(row.get("score"))
        old_score = _number(held.get("score"))
        if old_rank is None and new_score is not None and (old_score is None or new_score > old_score):
            best[key] = row
    return list(best.values())

DEFAULT_WEIGHTS: dict[str, float] = {
    "binding": 0.30,         # best MHC-I/II percentile rank
    "immunogenicity": 0.25,  # ESM-2-650M LoRA (v4 + v5-beta) T-cell immunogenicity
    "processing": 0.15,      # IEDB proteasome + TAP + MHC score
    "expression": 0.12,      # measured event/gene expression (TPM)
    "effect": 0.10,          # |ΔPSI| of the source splicing event
    "novelty": 0.08,         # absent from the supplied normal proteomes
}

#: Splicing-neoantigen optimized preset validated via 10-paper LOPO-CV
#: (relative binding:immunogenicity = 0.15:0.40 ≈ 27:73, boosting splicing
#: neoantigen AUROC and 10-paper macro AUROC without hurting general cohorts).
SPLICING_WEIGHTS: dict[str, float] = {
    "binding": 0.15,         # MHC-I presentation gate
    "immunogenicity": 0.40,  # ESM-2-650M LoRA T-cell immunogenicity (dominant signal for mis-splicing)
    "processing": 0.13,      # IEDB proteasome + TAP + MHC score
    "expression": 0.12,      # measured event/gene expression (TPM)
    "effect": 0.12,          # |ΔPSI| of the source splicing event
    "novelty": 0.08,         # absent from the supplied normal proteomes
}

WEIGHT_PRESETS: dict[str, dict[str, float]] = {
    "default": DEFAULT_WEIGHTS,
    "splicing": SPLICING_WEIGHTS,
}

#: Human-readable definition of what each component measures.
COMPONENT_DEFINITIONS: dict[str, str] = {
    "binding": "1 / (1 + percentile_rank / 0.5); higher for lower (better) percentile rank",
    "immunogenicity": "ESM-2-650M LoRA (v4 + v5-beta Mut-WT) 5-fold ensemble T-cell immunogenicity probability [0, 1]",
    "processing": "logistic transform of the IEDB processing total score",
    "expression": "log1p(expression) / log1p(100), capped at 1 (unit-dependent)",
    "effect": "min(1, |ΔPSI| / 0.5)",
    "novelty": "1 when the peptide is absent from the supplied normal proteomes, else 0",
}

#: Evidence tiers: which components must be present for each tier.
TIER_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("A", ("binding", "processing", "novelty", "expression")),
    ("B", ("binding", "novelty")),
    ("C", ("binding",)),
)


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    """把分量得分限制在 [low, high] 区间内。"""
    return max(low, min(high, value))


def _number(value: object) -> float | None:
    """把输入转成有限浮点数；布尔、None、非数值和 NaN/inf 均返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(result):
        return None
    return result


# 中文备注：肽预测：辅助处理component分数（参数：row）
def component_scores(row: Mapping[str, object]) -> dict[str, float]:
    """Compute the available components for one candidate row."""
    components: dict[str, float] = {}
    percentile = _number(row.get("percentile_rank"))
    if percentile is not None:
        components["binding"] = _clamp(1.0 / (1.0 + max(percentile, 0.0) / 0.5))

    total = _number(row.get("processing_total_score"))
    if total is not None:
        components["processing"] = _clamp(1.0 / (1.0 + math.exp(-1.5 * total)))

    expression = _number(row.get("expression"))
    if expression is not None and expression >= 0:
        components["expression"] = _clamp(math.log1p(expression) / math.log1p(100.0))

    delta_psi = _number(row.get("delta_psi"))
    if delta_psi is not None:
        components["effect"] = _clamp(abs(delta_psi) / 0.5)

    if isinstance(row.get("self_hit"), bool):
        components["novelty"] = 0.0 if row.get("self_hit") else 1.0

    imm = _number(row.get("esm2_immunogenicity"))
    if imm is not None:
        components["immunogenicity"] = _clamp(imm)

    return components


def evidence_tier(components: Mapping[str, float]) -> str:
    """按已有分量判定证据等级 A/B/C，均不满足则归为 D（无结合预测）。"""
    for tier, required in TIER_RULES:
        if all(name in components for name in required):
            return tier
    return "D"


# 中文备注：肽预测：辅助处理composite（参数：row、weights）
def composite(row: Mapping[str, object], weights: Mapping[str, float] | None = None) -> dict[str, object]:
    """Attach score, tier, overlap-group deduplication and provenance to one candidate row."""
    weights = dict(weights or DEFAULT_WEIGHTS)
    components = component_scores(row)
    deduplicated_groups: list[str] = []
    # 同源底层模型去重：例如 MHCflurry 内部 BA + Processing/Presentation 归属同一
    # overlap_group 时，不重复计入 binding 与 processing 两个维度。
    binding_group = str(
        row.get("binding_overlap_group")
        or (overlap_group_for(row.get("mhc_method") or row.get("method") or "") if "binding" in components else "")
    )
    processing_group = str(
        row.get("processing_overlap_group")
        or (overlap_group_for(row.get("processing_method") or "processing") if "processing" in components else "")
    )
    if (
        "binding" in components
        and "processing" in components
        and binding_group
        and processing_group
        and binding_group == processing_group
    ):
        components.pop("processing", None)
        deduplicated_groups.append(binding_group)

    overlap_groups_used: list[str] = []
    if "binding" in components and binding_group:
        overlap_groups_used.append(binding_group)
    if "processing" in components and processing_group and processing_group not in overlap_groups_used:
        overlap_groups_used.append(processing_group)
    if "immunogenicity" in components:
        overlap_groups_used.append("esm2_family")

    available = {name: value for name, value in components.items() if name in weights}
    total_weight = sum(weights[name] for name in available)
    score = (sum(weights[name] * value for name, value in available.items()) / total_weight
             if total_weight else 0.0)
    missing = [name for name in weights if name not in available]
    return {
        **dict(row),
        "composite_score": round(score, 4),
        "components": {name: round(value, 4) for name, value in components.items()},
        "components_used": sorted(available),
        "components_missing": sorted(missing),
        "overlap_groups_used": overlap_groups_used,
        "deduplicated_overlap_groups": deduplicated_groups,
        "evidence_tier": evidence_tier(components),
    }


def _row_mhc_class(row: Mapping[str, object]) -> int:
    """推断候选行的 MHC 类别（1 或 2），用于 I/II 类分轨排序。"""
    value = row.get("mhc_class")
    if isinstance(value, str):
        text = value.strip().upper()
        if text in {"2", "II", "CLASS2"}:
            return 2
        if text in {"1", "I", "CLASS1"}:
            return 1
    elif value in (1, 2):
        return int(value)
    length = _number(row.get("length"))
    if length is None:
        pep = str(row.get("peptide") or "")
        length = float(len(pep)) if pep else 9.0
    return 2 if length > 11 else 1


# 中文备注：肽预测：排序rank（参数：rows、weights、limit）
def rank(rows: Iterable[Mapping[str, object]], *, weights: Mapping[str, float] | None = None,
         limit: int | None = None) -> list[dict[str, object]]:
    """Score and sort candidate rows, best first."""
    scored = [composite(row, weights) for row in rows]
    scored.sort(
        key=lambda item: (
            -float(item["composite_score"]),
            _number(item.get("percentile_rank")) if _number(item.get("percentile_rank")) is not None else 1000.0,
            str(item.get("peptide", "")),
        )
    )
    for index, item in enumerate(scored, start=1):
        item["rank"] = index
    return scored[:limit] if limit else scored


def rank_by_mhc_class(
    rows: Iterable[Mapping[str, object]],
    *,
    weights: Mapping[str, float] | None = None,
    limit: int | None = None,
) -> dict[int, list[dict[str, object]]]:
    """MHC-I 与 MHC-II 分轨独立评分排序，杜绝跨类混排比较。"""
    buckets: dict[int, list[Mapping[str, object]]] = {1: [], 2: []}
    for row in rows:
        buckets[_row_mhc_class(row)].append(row)
    result: dict[int, list[dict[str, object]]] = {}
    for cls in (1, 2):
        ranked_cls = rank(buckets[cls], weights=weights, limit=limit)
        for idx, item in enumerate(ranked_cls, start=1):
            item["mhc_class"] = cls
            item["class_rank"] = idx
        result[cls] = ranked_cls
    return result


# 中文备注：肽预测：描述describe（参数：无）
def describe() -> dict[str, object]:
    """Machine-readable description used by the API and the report."""
    return {
        "weights": dict(DEFAULT_WEIGHTS),
        "presets": {name: dict(w) for name, w in WEIGHT_PRESETS.items()},
        "definitions": dict(COMPONENT_DEFINITIONS),
        "tiers": {tier: list(required) for tier, required in TIER_RULES} | {"D": ["no binding prediction"]},
        "overlap_groups": dict(OVERLAP_GROUPS),
        "separate_mhc_class_tracks": True,
        "note": "Composite score is a triage aid, not evidence of presentation or immunogenicity.",
    }
