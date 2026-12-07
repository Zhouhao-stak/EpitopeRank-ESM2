"""Build antigen-first candidate neoantigen sections, charts, and HTML/PDF exports."""

from __future__ import annotations

import base64
import csv
import html
import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from io import BytesIO
from itertools import islice
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PRIMARY_SLOT_MARKER = "<!-- ANTIGEN_PRIMARY_SLOT -->"
ROW_LIMIT = 30
PDF_ROW_LIMIT = 25
SCAN_LIMIT = 5000
EPITOPE_LIMIT = 20

HEADERS = (
    "Rank",
    "Peptide (len)",
    "Gene / Splicing Origin",
    "MHC-I (HLA / %Rank)",
    "MHC-II (HLA / %Rank)",
    "Processing / IEDB",
    "ESM-2 / BigMHC",
    "Score & Tier",
)

SAFETY_HEADERS = (
    "Peptide",
    "Gene",
    "Proteome Novelty",
    "Normal Immunopeptidome",
    "Sequence / NMD Flags",
    "Experimental Readiness",
)

EPITOPE_HEADERS = (
    "Candidate Peptide",
    "MHC Class / Restriction",
    "Qualitative / Assay",
    "Source Organism",
    "Antigen",
    "PubMed",
)

LIMITATION = (
    "These are research candidates. HLA binding percentile ranks, processing scores, and ESM-2 / BigMHC "
    "immunogenicity scores are computational evidence. True antigen presentation, tumor specificity, "
    "and T-cell recognition require independent experimental validation (e.g., MS immunopeptidomics, "
    "peptide synthesis, and ELISpot / multimer assays)."
)

# Palette aligned with epitoperank/analysis/visualization.py
_COLOR_PRIMARY = "#145C54"
_COLOR_HIGHLIGHT = "#3C7B70"
_COLOR_TEAL_LIGHT = "#6A9C92"
_COLOR_BLUE = "#2F6B8A"
_COLOR_AMBER = "#A9743F"
_COLOR_ALERT = "#A8493F"
_COLOR_NEUTRAL = "#9BA8B1"
_COLOR_GRID = "#E7EDF0"
_COLOR_AXIS = "#D5DEE3"
_COLOR_TEXT = "#1F2D33"
_COLOR_MUTED = "#55656F"


@dataclass
class AntigenChart:
    name: str
    title: str
    caption: str
    png_bytes: bytes


@dataclass
class CandidateSection:
    title: str
    summary: str
    rows: list[tuple[str, ...]]
    kpis: list[tuple[str, str]] = field(default_factory=list)
    methods_note: str = ""
    alleles: list[str] = field(default_factory=list)
    charts: list[AntigenChart] = field(default_factory=list)
    safety_rows: list[tuple[str, ...]] = field(default_factory=list)
    epitope_rows: list[tuple[str, ...]] = field(default_factory=list)
    total_candidates: int = 0
    strong_count: int = 0
    high_priority_count: int = 0
    is_placeholder: bool = False


def _table(path: Path, limit: int = SCAN_LIMIT) -> list[dict[str, str]]:
    """Read up to ``limit`` rows from a TSV table, returning [] if missing."""
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(islice(csv.DictReader(handle, delimiter="\t"), limit))


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"na", "nan", "none", "-", ""}:
        return None
    try:
        parsed = float(text)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def _fmt_num(value: Any, digits: int = 3) -> str:
    parsed = _to_float(value)
    if parsed is None:
        return "-"
    if abs(parsed) < 1 and parsed != 0:
        return f"{parsed:.{digits}g}"
    return f"{parsed:.{digits}f}".rstrip("0").rstrip(".")


def _is_truthy(value: Any) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "y"}


def _norm_tier(value: Any) -> str:
    text = str(value or "").strip().lower()
    if not text or text in {"-", "na", "none"}:
        return "unknown"
    if "strong" in text or text == "sb":
        return "strong"
    if "weak" in text or text == "wb":
        return "weak"
    if "not" in text or "non" in text or text == "nb":
        return "non-binding"
    return text


def _best_esm2(row: dict[str, str]) -> float | None:
    for key in ("esm2_immunogenicity", "esm2_v4_score", "esm2_fusion_score"):
        val = _to_float(row.get(key))
        if val is not None:
            return val
    return None


def _best_score(row: dict[str, str]) -> float | None:
    for key in ("composite_score", "esm2_fusion_score", "esm2_immunogenicity"):
        val = _to_float(row.get(key))
        if val is not None:
            return val
    return None


def _class1_allele_rank(row: dict[str, str]) -> tuple[str, float | None]:
    allele = (row.get("allele") or row.get("best_allele") or "").strip()
    rank_str = (row.get("percentile_rank") or "").strip()
    c2_allele = (row.get("mhc_class2_allele") or "").strip()
    c2_rank = (row.get("mhc_class2_percentile") or "").strip()
    if allele and (allele, rank_str) == (c2_allele, c2_rank):
        return "", None
    return allele, _to_float(rank_str)


def _format_candidate_row(index: int, row: dict[str, str]) -> tuple[str, ...]:
    peptide = (row.get("peptide") or "-").strip()
    length = (row.get("length") or (str(len(peptide)) if peptide != "-" else "")).strip()
    pep_cell = f"{peptide} ({length}aa)" if length else peptide

    gene = (row.get("gene_symbol") or row.get("gene_id") or "").strip()
    event_type = (row.get("event_type") or "").strip()
    event_id = (row.get("event_id") or "").strip()
    origin_parts = [part for part in (gene, event_type or event_id) if part]
    dpsi = _to_float(row.get("delta_psi"))
    if dpsi is not None:
        origin_parts.append(f"dPSI={_fmt_num(dpsi, 2)}")
    tags: list[str] = []
    if _is_truthy(row.get("crosses_novel_junction")):
        tags.append("Novel-Jxn")
    frame = (row.get("frame_status") or "").strip()
    if frame and frame.lower() not in {"na", "none", "-", "unknown"}:
        tags.append(frame)
    if _is_truthy(row.get("premature_stop")):
        tags.append("PTC")
    if _is_truthy(row.get("nmd_risk")):
        tags.append("NMD-risk")
    origin_cell = " / ".join(origin_parts) if origin_parts else "-"
    if tags:
        origin_cell += f" [{', '.join(tags)}]"

    c1_allele, c1_rank = _class1_allele_rank(row)
    b_tier = (row.get("binding_tier") or "").strip()
    mhc_i_parts = [part for part in (c1_allele, f"{_fmt_num(c1_rank, 2)}%" if c1_rank is not None else "") if part]
    mhc_i = " / ".join(mhc_i_parts) if mhc_i_parts else "-"
    if b_tier and b_tier.lower() not in {"unknown", "-", "na"} and mhc_i != "-":
        mhc_i += f" ({b_tier})"

    c2_allele = (row.get("mhc_class2_allele") or "").strip()
    c2_rank = _to_float(row.get("mhc_class2_percentile"))
    mhc_ii = " / ".join(
        part for part in (c2_allele, f"{_fmt_num(c2_rank, 2)}%" if c2_rank is not None else "") if part
    ) or "-"

    proc = _to_float(row.get("processing_total_score"))
    iedb_im = _to_float(row.get("immunogenicity_score"))
    proc_parts = []
    if proc is not None:
        proc_parts.append(f"Proc={_fmt_num(proc, 2)}")
    if iedb_im is not None:
        proc_parts.append(f"IEDB={_fmt_num(iedb_im, 2)}")
    proc_cell = " / ".join(proc_parts) or "-"

    esm2 = _to_float(row.get("esm2_immunogenicity")) or _to_float(row.get("esm2_v4_score"))
    bigmhc = _to_float(row.get("bigmhc_im_score"))
    im_parts = []
    if esm2 is not None:
        im_parts.append(f"ESM2={_fmt_num(esm2, 3)}")
    if bigmhc is not None:
        im_parts.append(f"BigMHC={_fmt_num(bigmhc, 3)}")
    im_cell = " / ".join(im_parts) or "-"

    comp = _best_score(row)
    tier_label = (row.get("esm2_fusion_tier") or row.get("evidence_tier") or row.get("binding_tier") or "").strip()
    score_parts = []
    if comp is not None:
        score_parts.append(_fmt_num(comp, 3))
    if tier_label and tier_label != "-":
        score_parts.append(tier_label)
    score_cell = " / ".join(score_parts) or "-"

    rank_str = (row.get("rank") or str(index)).strip()
    return (rank_str, pep_cell, origin_cell, mhc_i, mhc_ii, proc_cell, im_cell, score_cell)


def _format_safety_row(row: dict[str, str]) -> tuple[str, ...]:
    peptide = (row.get("peptide") or "-").strip()
    gene = (row.get("gene_symbol") or row.get("gene_id") or "-").strip()

    novelty = (row.get("novelty_status") or "").strip()
    self_hit_raw = (row.get("self_hit") or "").strip()
    self_hit = _is_truthy(self_hit_raw)
    if self_hit:
        novelty_cell = f"Self-hit ({novelty})" if novelty else "Self-hit"
    elif novelty:
        novelty_cell = novelty
    elif self_hit_raw.lower() in {"0", "false", "no"}:
        novelty_cell = "Novel (no self-hit)"
    else:
        novelty_cell = "Not evaluated"

    imm_status = (row.get("immunopeptidome_status") or "").strip()
    imm_tissues = (row.get("immunopeptidome_tissues") or "").strip()
    if imm_status:
        imm_cell = f"{imm_status} ({imm_tissues})" if imm_tissues else imm_status
    else:
        imm_cell = "Not evaluated"

    flags: list[str] = []
    if _is_truthy(row.get("low_complexity")):
        flags.append("Low-complexity")
    if _is_truthy(row.get("nmd_risk")):
        flags.append("NMD-risk")
    if _is_truthy(row.get("premature_stop")):
        flags.append("PTC")
    flag_cell = ", ".join(flags) if flags else "Clean"

    # Experimental readiness verdict derived strictly from saved flags
    blockers: list[str] = []
    cautions: list[str] = []
    if self_hit or novelty.lower() in {"self", "self_hit", "known_self", "matched_reference"}:
        blockers.append("Self-proteome hit")
    if imm_status.lower() in {"hit", "normal_hit", "matched", "present_in_normal"} or imm_tissues:
        blockers.append("Normal-tissue MS hit")
    if _is_truthy(row.get("low_complexity")):
        cautions.append("Low-complexity")
    if _is_truthy(row.get("nmd_risk")):
        cautions.append("NMD-risk")
    if blockers:
        readiness = "Filter: " + ", ".join(blockers)
    elif cautions:
        readiness = "Caution: " + ", ".join(cautions)
    elif novelty_cell == "Not evaluated" and imm_cell == "Not evaluated":
        readiness = "Unchecked"
    else:
        readiness = "Pass"

    return (peptide, gene, novelty_cell, imm_cell, flag_cell, readiness)


def _format_epitope_rows(path: Path) -> list[tuple[str, ...]]:
    records = _table(path, limit=EPITOPE_LIMIT)
    rows: list[tuple[str, ...]] = []
    for row in records:
        peptide = (row.get("candidate_peptide") or "-").strip()
        mhc = " / ".join(filter(None, ((row.get("mhc_class") or "").strip(), (row.get("mhc_restriction") or "").strip())))
        assay = " / ".join(filter(None, ((row.get("qualitative_measure") or "").strip(), (row.get("assay") or "").strip())))
        organism = (row.get("source_organism") or "-").strip()
        antigen = (row.get("antigen") or "-").strip()
        pubmed = (row.get("pubmed_id") or "-").strip()
        rows.append((peptide, mhc or "-", assay or "-", organism, antigen, pubmed))
    return rows


# ---------------------------------------------------------------------------
# Matplotlib visualizations (thread-safe FigureCanvasAgg, 180 DPI PNG bytes)
# ---------------------------------------------------------------------------


def _render_figure_png(fig: Any, dpi: int = 180) -> bytes:
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    FigureCanvasAgg(fig)
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", facecolor="white")
    return buf.getvalue()


def _style_axis(ax: Any) -> None:
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(_COLOR_AXIS)
    ax.spines["bottom"].set_color(_COLOR_AXIS)
    ax.tick_params(colors=_COLOR_TEXT, labelsize=8.5)
    ax.grid(axis="x", color=_COLOR_GRID, linewidth=0.7, linestyle="--", alpha=0.8)
    ax.set_axisbelow(True)


def _chart_tier_overview(records: list[dict[str, str]]) -> AntigenChart | None:
    from matplotlib.figure import Figure

    binding_counts = Counter(_norm_tier(row.get("binding_tier")) for row in records)
    fusion_counts = Counter(
        (row.get("esm2_fusion_tier") or row.get("evidence_tier") or "Unranked").strip() or "Unranked"
        for row in records
    )
    if not records:
        return None

    fig = Figure(figsize=(9.2, 3.5), facecolor="white")
    ax1 = fig.add_subplot(1, 2, 1)
    ax2 = fig.add_subplot(1, 2, 2)

    # Panel A: Binding tiers
    order = ["strong", "weak", "non-binding", "unknown"]
    labels_map = {"strong": "Strong Binder", "weak": "Weak Binder", "non-binding": "Non-binding", "unknown": "Unknown"}
    color_map = {
        "strong": _COLOR_PRIMARY,
        "weak": _COLOR_HIGHLIGHT,
        "non-binding": _COLOR_NEUTRAL,
        "unknown": "#CBD5DB",
    }
    b_keys = [k for k in order if binding_counts.get(k, 0) > 0]
    b_vals = [binding_counts[k] for k in b_keys]
    b_labels = [labels_map[k] for k in b_keys]
    b_colors = [color_map[k] for k in b_keys]

    y_pos = list(range(len(b_keys)))
    bars1 = ax1.barh(y_pos, b_vals, color=b_colors, height=0.58, edgecolor="none")
    ax1.set_yticks(y_pos)
    ax1.set_yticklabels(b_labels)
    ax1.invert_yaxis()
    ax1.set_xlabel("Candidate peptides", fontsize=9, color=_COLOR_MUTED)
    ax1.set_title("A. HLA Binding Tier Distribution", fontsize=10.5, fontweight="bold", color=_COLOR_TEXT, loc="left")
    _style_axis(ax1)
    total = max(len(records), 1)
    max_b = max(b_vals) if b_vals else 1
    ax1.set_xlim(0, max_b * 1.28)
    for bar, val in zip(bars1, b_vals):
        ax1.text(
            val + max_b * 0.03,
            bar.get_y() + bar.get_height() / 2,
            f"{val} ({100.0 * val / total:.1f}%)",
            va="center",
            fontsize=8.2,
            color=_COLOR_TEXT,
        )

    # Panel B: Fusion / Evidence tiers
    f_items = fusion_counts.most_common(6)
    f_labels = [item[0] for item in f_items]
    f_vals = [item[1] for item in f_items]
    palette = [_COLOR_PRIMARY, _COLOR_BLUE, _COLOR_HIGHLIGHT, _COLOR_AMBER, _COLOR_NEUTRAL, "#CBD5DB"]
    f_colors = [palette[idx % len(palette)] for idx in range(len(f_items))]
    y_pos2 = list(range(len(f_items)))
    bars2 = ax2.barh(y_pos2, f_vals, color=f_colors, height=0.58, edgecolor="none")
    ax2.set_yticks(y_pos2)
    ax2.set_yticklabels(f_labels)
    ax2.invert_yaxis()
    ax2.set_xlabel("Candidate peptides", fontsize=9, color=_COLOR_MUTED)
    ax2.set_title("B. ESM-2 Fusion / Evidence Tier", fontsize=10.5, fontweight="bold", color=_COLOR_TEXT, loc="left")
    _style_axis(ax2)
    max_f = max(f_vals) if f_vals else 1
    ax2.set_xlim(0, max_f * 1.28)
    for bar, val in zip(bars2, f_vals):
        ax2.text(
            val + max_f * 0.03,
            bar.get_y() + bar.get_height() / 2,
            f"{val} ({100.0 * val / total:.1f}%)",
            va="center",
            fontsize=8.2,
            color=_COLOR_TEXT,
        )

    fig.tight_layout(pad=1.6)
    return AntigenChart(
        name="tier_overview",
        title="Candidate Binding & Priority Tier Distribution",
        caption=(
            f"Distribution of {len(records)} ranked candidate peptides across HLA binding tiers (left) "
            "and ESM-2 fusion / composite evidence tiers (right)."
        ),
        png_bytes=_render_figure_png(fig),
    )


def _chart_top_candidates_profile(records: list[dict[str, str]]) -> AntigenChart | None:
    from matplotlib.figure import Figure

    top = records[:15]
    if not top:
        return None

    labels: list[str] = []
    comp_vals: list[float] = []
    esm2_vals: list[float] = []
    proc_vals: list[float] = []
    annotations: list[str] = []

    has_comp = False
    has_esm2 = False
    has_proc = False

    for row in top:
        pep = (row.get("peptide") or "-").strip()
        gene = (row.get("gene_symbol") or row.get("gene_id") or "").strip()
        labels.append(f"{pep} ({gene})" if gene else pep)

        comp = _best_score(row)
        esm2 = _best_esm2(row)
        proc = _to_float(row.get("processing_total_score"))

        if comp is not None:
            has_comp = True
        if esm2 is not None:
            has_esm2 = True
        if proc is not None:
            has_proc = True

        comp_vals.append(max(0.0, comp) if comp is not None else 0.0)
        esm2_vals.append(max(0.0, esm2) if esm2 is not None else 0.0)
        proc_vals.append(max(0.0, proc) if proc is not None else 0.0)

        allele, rank = _class1_allele_rank(row)
        if allele and rank is not None:
            annotations.append(f"{allele} ({_fmt_num(rank, 2)}%)")
        elif allele:
            annotations.append(allele)
        else:
            annotations.append("")

    series: list[tuple[str, list[float], str]] = []
    if has_comp:
        series.append(("Composite Score", comp_vals, _COLOR_PRIMARY))
    if has_esm2:
        series.append(("ESM-2 Immunogenicity", esm2_vals, _COLOR_BLUE))
    if has_proc:
        series.append(("Processing Score", proc_vals, _COLOR_AMBER))

    if not series:
        return None

    fig_height = max(3.6, 0.38 * len(top) + 1.2)
    fig = Figure(figsize=(9.4, fig_height), facecolor="white")
    ax = fig.add_subplot(1, 1, 1)

    n_series = len(series)
    bar_h = 0.72 / n_series
    base_y = list(range(len(top)))

    max_val = max((max(vals) for _, vals, _ in series), default=1.0)
    max_val = max(max_val, 1.0)

    for s_idx, (name, vals, color) in enumerate(series):
        offset = (s_idx - (n_series - 1) / 2.0) * bar_h
        ys = [y + offset for y in base_y]
        ax.barh(ys, vals, height=bar_h * 0.9, label=name, color=color, alpha=0.92)

    for idx, note in enumerate(annotations):
        if note:
            row_max = max(vals[idx] for _, vals, _ in series)
            ax.text(
                row_max + max_val * 0.02,
                idx,
                note,
                va="center",
                fontsize=7.6,
                color=_COLOR_MUTED,
            )

    ax.set_yticks(base_y)
    ax.set_yticklabels(labels, fontsize=8.0, family="monospace")
    ax.invert_yaxis()
    ax.set_xlim(0, max_val * 1.35)
    ax.set_xlabel("Score", fontsize=9, color=_COLOR_MUTED)
    ax.set_title(
        f"Top {len(top)} Candidate Neoantigens — Multi-Dimensional Score Profile",
        fontsize=10.5,
        fontweight="bold",
        color=_COLOR_TEXT,
        loc="left",
    )
    ax.legend(frameon=False, loc="lower right", fontsize=8.2)
    _style_axis(ax)
    fig.tight_layout(pad=1.3)

    return AntigenChart(
        name="top_candidates_profile",
        title=f"Top {len(top)} Candidate Neoantigens Score Profile",
        caption=(
            "Side-by-side comparison of composite ranking score, ESM-2 immunogenicity, and antigen processing "
            "scores for the highest-ranked candidates, annotated with best MHC-I HLA allele and %Rank."
        ),
        png_bytes=_render_figure_png(fig),
    )


def _chart_affinity_immunogenicity_scatter(records: list[dict[str, str]]) -> AntigenChart | None:
    from matplotlib.figure import Figure

    points: list[dict[str, Any]] = []
    use_esm2 = any(_best_esm2(row) is not None for row in records)
    y_label = "ESM-2 Immunogenicity Score" if use_esm2 else "Composite Priority Score"

    for row in records:
        _, rank = _class1_allele_rank(row)
        y_val = _best_esm2(row) if use_esm2 else _best_score(row)
        if rank is None or rank <= 0 or y_val is None:
            continue
        dpsi = abs(_to_float(row.get("delta_psi")) or 0.15)
        tier = _norm_tier(row.get("binding_tier"))
        points.append({
            "x": math.log10(max(rank, 0.01)),
            "rank": rank,
            "y": y_val,
            "size": 30 + min(dpsi, 1.0) * 110,
            "tier": tier,
            "label": (row.get("peptide") or "").strip(),
            "gene": (row.get("gene_symbol") or row.get("gene_id") or "").strip(),
            "score": _best_score(row) or y_val,
        })

    if len(points) < 2:
        return None

    fig = Figure(figsize=(8.8, 4.4), facecolor="white")
    ax = fig.add_subplot(1, 1, 1)

    tier_style = {
        "strong": ("Strong Binder (<0.5%)", _COLOR_PRIMARY, 0.85),
        "weak": ("Weak Binder (0.5–2%)", _COLOR_HIGHLIGHT, 0.78),
        "non-binding": ("Non-binding (>2%)", _COLOR_NEUTRAL, 0.55),
        "unknown": ("Unclassified", "#CBD5DB", 0.55),
    }

    # Priority zone shading: strong binder (%Rank <= 0.5) & upper immunogenicity half
    ys = [p["y"] for p in points]
    y_min, y_max = min(ys), max(ys)
    y_span = max(y_max - y_min, 0.2)
    y_cut = max(0.5, y_min + y_span * 0.5) if y_max <= 1.05 else (y_min + y_span * 0.55)
    x_min = min(p["x"] for p in points) - 0.25
    x_max = max(p["x"] for p in points) + 0.25

    ax.axvspan(x_min, math.log10(0.5), ymin=0.5, ymax=1.0, color="#E8F4F1", alpha=0.55, zorder=0)
    ax.axvline(math.log10(0.5), color=_COLOR_PRIMARY, linestyle="--", linewidth=1.0, alpha=0.75)
    ax.axvline(math.log10(2.0), color=_COLOR_AMBER, linestyle=":", linewidth=1.0, alpha=0.75)

    for tier_key in ("non-binding", "unknown", "weak", "strong"):
        subset = [p for p in points if p["tier"] == tier_key]
        if not subset:
            continue
        label, color, alpha = tier_style[tier_key]
        ax.scatter(
            [p["x"] for p in subset],
            [p["y"] for p in subset],
            s=[p["size"] for p in subset],
            c=color,
            alpha=alpha,
            edgecolors="white",
            linewidths=0.6,
            label=label,
            zorder=3,
        )

    # Annotate top 8 priority candidates
    top_pts = sorted(points, key=lambda p: (p["tier"] != "strong", -p["score"]))[:8]
    for idx, pt in enumerate(top_pts):
        dy = 6 if idx % 2 == 0 else -11
        tag = f"{pt['label']} ({pt['gene']})" if pt["gene"] else pt["label"]
        ax.annotate(
            tag,
            (pt["x"], pt["y"]),
            xytext=(5, dy),
            textcoords="offset points",
            fontsize=7.3,
            color=_COLOR_TEXT,
            bbox={"boxstyle": "round,pad=0.18", "fc": "white", "ec": _COLOR_AXIS, "alpha": 0.85},
            zorder=4,
        )

    tick_ranks = [0.05, 0.2, 0.5, 2.0, 10.0, 50.0]
    visible_ticks = [r for r in tick_ranks if x_min <= math.log10(r) <= x_max]
    if visible_ticks:
        ax.set_xticks([math.log10(r) for r in visible_ticks])
        ax.set_xticklabels([f"{r:g}%" for r in visible_ticks])

    ax.set_xlim(x_min, x_max)
    ax.set_ylim(y_min - y_span * 0.12, y_max + y_span * 0.18)
    ax.set_xlabel("MHC-I Binding Percentile Rank (log10 scale; lower = stronger binding)", fontsize=9, color=_COLOR_MUTED)
    ax.set_ylabel(y_label, fontsize=9, color=_COLOR_MUTED)
    ax.set_title(
        "Neoantigen Priority Landscape — Binding Affinity vs. Immunogenicity",
        fontsize=10.5,
        fontweight="bold",
        color=_COLOR_TEXT,
        loc="left",
    )
    ax.text(
        x_min + 0.05,
        y_max + y_span * 0.10,
        "High-priority zone (Strong binder + High score)",
        fontsize=7.8,
        color=_COLOR_PRIMARY,
        fontweight="bold",
    )
    ax.grid(True, color=_COLOR_GRID, linewidth=0.7, linestyle="--", alpha=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(_COLOR_AXIS)
    ax.spines["bottom"].set_color(_COLOR_AXIS)
    ax.legend(frameon=True, facecolor="white", edgecolor=_COLOR_AXIS, fontsize=8.0, loc="lower left")
    fig.tight_layout(pad=1.3)

    return AntigenChart(
        name="affinity_immunogenicity_scatter",
        title="Binding Affinity vs. Immunogenicity Priority Landscape",
        caption=(
            "Scatter landscape mapping MHC-I binding %Rank (lower is stronger; dashed lines at 0.5% Strong "
            "and 2.0% Weak thresholds) against immunogenicity / composite priority score. Point size scales "
            "with splicing |delta PSI|; top-left shaded quadrant highlights top validation candidates."
        ),
        png_bytes=_render_figure_png(fig),
    )


def _chart_hla_and_safety_overview(records: list[dict[str, str]]) -> AntigenChart | None:
    from matplotlib.figure import Figure

    if not records:
        return None

    # Panel A: HLA allele coverage (Strong vs Weak)
    strong_by_hla: Counter[str] = Counter()
    weak_by_hla: Counter[str] = Counter()
    all_by_hla: Counter[str] = Counter()
    for row in records:
        allele, _ = _class1_allele_rank(row)
        if not allele:
            allele = (row.get("mhc_class2_allele") or "").strip()
        if not allele:
            continue
        tier = _norm_tier(row.get("binding_tier"))
        all_by_hla[allele] += 1
        if tier == "strong":
            strong_by_hla[allele] += 1
        elif tier == "weak":
            weak_by_hla[allele] += 1

    # Panel B: Experimental safety & origin gate counts
    total = len(records)
    binders = sum(1 for r in records if _norm_tier(r.get("binding_tier")) in {"strong", "weak"})
    novel_jxn = sum(1 for r in records if _is_truthy(r.get("crosses_novel_junction")))
    novel_prot = sum(
        1 for r in records
        if not _is_truthy(r.get("self_hit"))
        and (r.get("novelty_status") or "").strip().lower() not in {"self", "self_hit", "known_self", "matched_reference"}
    )
    imm_clear = sum(
        1 for r in records
        if (r.get("immunopeptidome_status") or "").strip().lower() not in {"hit", "normal_hit", "matched", "present_in_normal"}
        and not (r.get("immunopeptidome_tissues") or "").strip()
    )
    flag_clean = sum(1 for r in records if not _is_truthy(r.get("low_complexity")) and not _is_truthy(r.get("nmd_risk")))

    funnel_items = [
        ("Total ranked", total, _COLOR_NEUTRAL),
        ("HLA binder (SB/WB)", binders, _COLOR_BLUE),
        ("Novel-junction", novel_jxn, _COLOR_TEAL_LIGHT),
        ("No self-proteome hit", novel_prot, _COLOR_HIGHLIGHT),
        ("Normal MS clear", imm_clear, _COLOR_PRIMARY),
        ("No NMD / low-cplx", flag_clean, "#0F4C46"),
    ]

    fig = Figure(figsize=(9.4, 3.8), facecolor="white")
    ax1 = fig.add_subplot(1, 2, 1)
    ax2 = fig.add_subplot(1, 2, 2)

    # Left: HLA coverage
    top_hla = [a for a, _ in all_by_hla.most_common(10)]
    if top_hla:
        s_vals = [strong_by_hla[a] for a in top_hla]
        w_vals = [weak_by_hla[a] for a in top_hla]
        other_vals = [max(0, all_by_hla[a] - strong_by_hla[a] - weak_by_hla[a]) for a in top_hla]
        ys = list(range(len(top_hla)))
        ax1.barh(ys, s_vals, color=_COLOR_PRIMARY, height=0.6, label="Strong")
        ax1.barh(ys, w_vals, left=s_vals, color=_COLOR_HIGHLIGHT, height=0.6, label="Weak")
        left_other = [s + w for s, w in zip(s_vals, w_vals)]
        if any(other_vals):
            ax1.barh(ys, other_vals, left=left_other, color="#CBD5DB", height=0.6, label="Other")
        ax1.set_yticks(ys)
        ax1.set_yticklabels(top_hla, fontsize=8.0)
        ax1.invert_yaxis()
        ax1.set_xlabel("Candidate peptides", fontsize=9, color=_COLOR_MUTED)
        ax1.legend(frameon=False, fontsize=7.8, loc="lower right")
        _style_axis(ax1)
    else:
        ax1.text(0.5, 0.5, "No HLA allele data saved", ha="center", va="center", color=_COLOR_MUTED, fontsize=9)
        ax1.set_axis_off()
    ax1.set_title("A. HLA Allele Coverage", fontsize=10.5, fontweight="bold", color=_COLOR_TEXT, loc="left")

    # Right: Experimental safety gates
    f_labels = [item[0] for item in funnel_items]
    f_vals = [item[1] for item in funnel_items]
    f_colors = [item[2] for item in funnel_items]
    ys2 = list(range(len(funnel_items)))
    bars = ax2.barh(ys2, f_vals, color=f_colors, height=0.58)
    ax2.set_yticks(ys2)
    ax2.set_yticklabels(f_labels, fontsize=8.2)
    ax2.invert_yaxis()
    max_v = max(f_vals) if f_vals else 1
    ax2.set_xlim(0, max_v * 1.28)
    for bar, val in zip(bars, f_vals):
        ax2.text(
            val + max_v * 0.03,
            bar.get_y() + bar.get_height() / 2,
            f"{val} ({100.0 * val / max(total, 1):.0f}%)",
            va="center",
            fontsize=8.0,
            color=_COLOR_TEXT,
        )
    ax2.set_xlabel("Candidates passing criterion", fontsize=9, color=_COLOR_MUTED)
    ax2.set_title("B. Experimental Safety & Origin Gates", fontsize=10.5, fontweight="bold", color=_COLOR_TEXT, loc="left")
    _style_axis(ax2)

    fig.tight_layout(pad=1.6)
    return AntigenChart(
        name="hla_and_safety_overview",
        title="HLA Allele Coverage & Experimental Safety Profile",
        caption=(
            "Left: number of strong and weak binding candidates per HLA allele. Right: candidate retention "
            "across key experimental triage gates (HLA binding, novel splice-junction origin, proteome novelty, "
            "normal-tissue immunopeptidome clearance, and absence of NMD / low-complexity flags)."
        ),
        png_bytes=_render_figure_png(fig),
    )


def _build_charts(records: list[dict[str, str]]) -> list[AntigenChart]:
    charts: list[AntigenChart] = []
    for builder in (
        _chart_tier_overview,
        _chart_top_candidates_profile,
        _chart_affinity_immunogenicity_scatter,
        _chart_hla_and_safety_overview,
    ):
        try:
            chart = builder(records)
            if chart is not None:
                charts.append(chart)
        except Exception:  # noqa: BLE001 - chart failure must never block report export
            logger.warning("Antigen chart %s failed", builder.__name__, exc_info=True)
    return charts


# ---------------------------------------------------------------------------
# Section loader
# ---------------------------------------------------------------------------


def load_sections(project_dir: Path, input_dir: Path | None) -> list[CandidateSection]:
    """Load saved neoantigen and peptide workbench results into rich report sections."""
    sections: list[CandidateSection] = []
    roots = [project_dir]
    if input_dir is not None:
        roots.append(input_dir)

    for folder, filename, title in (
        ("neoantigen_results", "neoantigen_manifest.json", "Splice-Derived Neoantigen Candidates"),
        ("peptide_results", "manifest.json", "Peptide Workbench Candidates"),
    ):
        manifest = next(
            (root / folder / filename for root in roots if (root / folder / filename).is_file()),
            None,
        )
        if manifest is None:
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            predictions = data.get("prediction_summary") or {}
            count = data.get("candidate_count", "unknown")
            predicted = predictions.get("prediction_count", data.get("prediction_count", 0))
            errors = predictions.get("error_count", len(data.get("prediction_errors") or []))
            methods = predictions.get("method_labels") or [data.get("prediction_method") or ""]
            method_label = ", ".join(filter(None, methods))
            alleles_raw = data.get("alleles") or predictions.get("alleles") or (data.get("options") or {}).get("alleles") or []
            alleles = [str(a).strip() for a in alleles_raw if str(a).strip()]

            records = _table(manifest.parent / "ranked_candidates.tsv", limit=SCAN_LIMIT)
            if not records:
                records = _table(manifest.parent / "splice_peptides.tsv", limit=SCAN_LIMIT)
            epitope_rows = _format_epitope_rows(manifest.parent / "epitope_matches.tsv")

            # Compute rich KPIs from scanned records + manifest
            total_ranked = len(records)
            strong_n = sum(1 for r in records if _norm_tier(r.get("binding_tier")) == "strong")
            weak_n = sum(1 for r in records if _norm_tier(r.get("binding_tier")) == "weak")
            high_fusion_n = sum(
                1 for r in records
                if "high" in str(r.get("esm2_fusion_tier") or r.get("evidence_tier") or "").lower()
                or str(r.get("esm2_fusion_tier") or "").strip().lower() in {"tier1", "tier 1", "t1"}
            )
            novel_jxn_n = sum(1 for r in records if _is_truthy(r.get("crosses_novel_junction")))
            mhc1_n = sum(1 for r in records if _class1_allele_rank(r)[0])
            mhc2_n = sum(1 for r in records if (r.get("mhc_class2_allele") or "").strip())

            rows = [_format_candidate_row(idx, row) for idx, row in enumerate(records[:ROW_LIMIT], start=1)]
            safety_rows = [_format_safety_row(row) for row in records[:PDF_ROW_LIMIT]]
            safety_pass_n = sum(1 for r in safety_rows if r[-1] == "Pass")

            summary = f"Candidate rows: {count}. Prediction records: {predicted}. Prediction errors: {errors}."
            if method_label:
                summary += f" Methods: {method_label}."
            tiers = data.get("binding_tiers") or predictions.get("tiers") or {}
            if folder == "neoantigen_results":
                tiers = {
                    label: tiers[key]
                    for label, key in (
                        ("strong", "strong_count"),
                        ("weak", "weak_count"),
                        ("non-binding", "not_binding_count"),
                        ("unknown", "unknown_count"),
                    )
                    if key in tiers
                }
            if isinstance(tiers, dict) and tiers:
                counts = ", ".join(f"{label}={total}" for label, total in sorted(tiers.items()))
                summary += f" Saved tiers: {counts}."
            if data.get("prediction_truncated"):
                summary += f" Combinations beyond the prediction limit: {data['prediction_truncated']}."
            if not predicted:
                requested = bool(alleles)
                if (data.get("options") or {}).get("predictor") == "none":
                    requested = False
                summary += (
                    " No prediction results were returned."
                    if requested
                    else " HLA binding was not evaluated."
                )
            if any(row.get("mhc_class2_percentile") for row in records[:ROW_LIMIT]):
                summary += " MHC-II ranks refer to the predicted 9-mer core in the submitted window."

            kpis: list[tuple[str, str]] = [
                ("Ranked Candidates", str(total_ranked or count)),
                ("Strong / Weak Binders", f"{strong_n} / {weak_n}"),
                ("High-Priority / Tier 1", str(high_fusion_n)),
                ("MHC-I / MHC-II Scored", f"{mhc1_n} / {mhc2_n}"),
                ("Novel-Junction Peptides", str(novel_jxn_n)),
                ("Safety-Pass (Top 25)", f"{safety_pass_n} / {len(safety_rows)}" if safety_rows else "-"),
            ]

            methods_parts = []
            if method_label:
                methods_parts.append(f"HLA binding & presentation predictors: {method_label}.")
            if alleles:
                shown = ", ".join(alleles[:12]) + (f" (+{len(alleles) - 12} more)" if len(alleles) > 12 else "")
                methods_parts.append(f"Evaluated HLA alleles ({len(alleles)}): {shown}.")
            if any(_best_esm2(r) is not None for r in records[:ROW_LIMIT]):
                methods_parts.append(
                    "Immunogenicity prioritization combines HLA binding percentile rank with ESM-2-650M LoRA "
                    "(and BigMHC / IEDB processing when enabled) into a fused candidate score."
                )
            if folder == "neoantigen_results":
                methods_parts.append("Sequence novelty was checked against the supplied reference CDS / proteome.")
            else:
                methods_parts.append("Reference proteome novelty, normal immunopeptidome filtering, and known IEDB epitope lookups are recorded in manifest.json.")

            charts = _build_charts(records)

            sections.append(
                CandidateSection(
                    title=title,
                    summary=summary,
                    rows=rows,
                    kpis=kpis,
                    methods_note=" ".join(methods_parts),
                    alleles=alleles,
                    charts=charts,
                    safety_rows=safety_rows,
                    epitope_rows=epitope_rows,
                    total_candidates=total_ranked,
                    strong_count=strong_n,
                    high_priority_count=high_fusion_n,
                    is_placeholder=False,
                )
            )
        except (OSError, ValueError, TypeError, AttributeError, csv.Error):
            logger.warning("Could not read candidate results at %s", manifest, exc_info=True)
            sections.append(
                CandidateSection(title, "Saved result files could not be read.", [], is_placeholder=True)
            )
    return sections


def _blocks(sections: list[CandidateSection]) -> list[CandidateSection]:
    return sections or [
        CandidateSection(
            "Candidate Neoantigen Status",
            "No candidate neoantigen run is saved for this project yet. Run Splice Neoantigens or the "
            "Peptide Workbench and re-open or export this report to populate full scoring, visualizations, "
            "and safety triage tables.",
            [],
            is_placeholder=True,
        )
    ]


# ---------------------------------------------------------------------------
# HTML rendering (promotes neoantigens to primary section)
# ---------------------------------------------------------------------------

_ANTIGEN_CSS = """
<style id="antigen-report-style">
  #candidate-neoantigens { background: #ffffff; border: 1px solid #d7e4e2; border-radius: 12px; padding: 1.2rem 1.4rem; margin: 1.4rem 0 2rem; box-shadow: 0 2px 10px rgba(20,92,84,0.05); }
  #candidate-neoantigens h2 { margin-top: .2rem; border-bottom: 2px solid #145c54; padding-bottom: .35rem; }
  .antigen-status-banner { background: #f3f8f7; border: 1px solid #d5e4e1; border-left: 4px solid #145c54; border-radius: 8px; padding: .75rem 1rem; margin: 1.2rem 0 1.6rem; font-size: .9rem; color: #1f2d33; }
  .antigen-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: .7rem; margin: 1rem 0 1.2rem; }
  .antigen-kpi { background: #f3f8f7; border: 1px solid #d5e4e1; border-radius: 9px; padding: .65rem .8rem; }
  .antigen-kpi .kpi-val { font-size: 1.22rem; font-weight: 700; color: #145c54; line-height: 1.2; }
  .antigen-kpi .kpi-lbl { font-size: .78rem; color: #55656f; margin-top: .2rem; }
  .antigen-charts { display: grid; grid-template-columns: 1fr; gap: 1.1rem; margin: 1.1rem 0 1.4rem; }
  .antigen-charts figure { margin: 0; background: #fcfdfd; border: 1px solid #e4e8ea; border-radius: 10px; padding: .7rem; }
  .antigen-charts figure img { max-width: 100%; border: none; border-radius: 6px; }
  .antigen-table-wrap { overflow-x: auto; margin: .6rem 0 1.2rem; }
  table.antigen-table { font-size: .82rem; width: 100%; border-collapse: collapse; }
  table.antigen-table th { background: #eaf3f1; color: #145c54; white-space: nowrap; }
  table.antigen-table td.pep { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-weight: 600; color: #0f4c46; white-space: nowrap; }
  .badge-pass { display: inline-block; padding: 1px 7px; border-radius: 999px; font-size: .75rem; font-weight: 600; background: #e3f4ec; color: #145c54; }
  .badge-warn { display: inline-block; padding: 1px 7px; border-radius: 999px; font-size: .75rem; font-weight: 600; background: #fbf1df; color: #8c6220; }
  .badge-fail { display: inline-block; padding: 1px 7px; border-radius: 999px; font-size: .75rem; font-weight: 600; background: #fbeae8; color: #a8493f; }
  .antigen-methods { background: #f5f8fa; border-left: 3px solid #2f6b8a; padding: .7rem .9rem; border-radius: 6px; font-size: .88rem; margin: .8rem 0; }
  .antigen-caveat { background: #f8f2e7; border-left: 3px solid #8c6220; padding: .7rem .9rem; border-radius: 6px; font-size: .86rem; margin: .8rem 0 0; }
  @media (max-width: 640px) {
    body { padding: 0 .75rem; }
    table { display: block; overflow-x: auto; max-width: 100%; }
    td, th { overflow-wrap: anywhere; }
  }
</style>
"""


def _readiness_badge(value: str) -> str:
    escaped = html.escape(value)
    if value == "Pass":
        return f'<span class="badge-pass">{escaped}</span>'
    if value.startswith("Filter:"):
        return f'<span class="badge-fail">{escaped}</span>'
    if value.startswith("Caution:"):
        return f'<span class="badge-warn">{escaped}</span>'
    return escaped


def append_html(original: str, sections: list[CandidateSection]) -> str:
    """Inject the primary neoantigen & candidate peptide section into the HTML report."""
    has_primary_slot = PRIMARY_SLOT_MARKER in original
    blocks = _blocks(sections)
    all_placeholder = all(sec.is_placeholder for sec in blocks)

    if all_placeholder:
        msg = " ".join(html.escape(sec.summary) for sec in blocks)
        block = (
            f"{_ANTIGEN_CSS}\n"
            '<div id="candidate-neoantigens" class="antigen-status-banner">'
            f"<b>Predicted Neoantigens &amp; Candidate Peptides:</b> {msg}</div>"
        )
    else:
        heading = (
            "2. Predicted Neoantigens &amp; Candidate Peptides"
            if has_primary_slot
            else "Predicted Neoantigens &amp; Candidate Peptides"
        )
        parts = [_ANTIGEN_CSS, '<section id="candidate-neoantigens">']
        parts.append(f"<h2>{heading}</h2>")

        for section in blocks:
            parts.append(f"<h3>{html.escape(section.title)}</h3>")
            parts.append(f"<p>{html.escape(section.summary)}</p>")

            if section.kpis:
                kpi_cards = "".join(
                    f'<div class="antigen-kpi"><div class="kpi-val">{html.escape(val)}</div>'
                    f'<div class="kpi-lbl">{html.escape(lbl)}</div></div>'
                    for lbl, val in section.kpis
                )
                parts.append(f'<div class="antigen-kpis">{kpi_cards}</div>')

            if section.charts:
                parts.append("<h4>Visualizations &amp; Priority Landscape</h4>")
                parts.append('<div class="antigen-charts">')
                for chart in section.charts:
                    b64 = base64.b64encode(chart.png_bytes).decode("ascii")
                    parts.append(
                        f'<figure><img src="data:image/png;base64,{b64}" alt="{html.escape(chart.title)}"/>'
                        f"<figcaption><b>{html.escape(chart.title)}.</b> {html.escape(chart.caption)}</figcaption></figure>"
                    )
                parts.append("</div>")

            if section.rows:
                parts.append(
                    f"<h4>Top Candidate Peptides (Experimental Selection Table)</h4>"
                    f"<p class=\"meta\">Showing top {len(section.rows)} of {section.total_candidates or len(section.rows)} "
                    "ranked candidates. Complete tables are archived in <code>ranked_candidates.tsv</code>.</p>"
                )
                parts.append('<div class="antigen-table-wrap"><table class="antigen-table"><thead><tr>')
                parts.append("".join(f"<th>{html.escape(h)}</th>" for h in HEADERS))
                parts.append("</tr></thead><tbody>")
                for row in section.rows:
                    cells = []
                    for idx, cell in enumerate(row):
                        cls = ' class="pep"' if idx == 1 else ""
                        cells.append(f"<td{cls}>{html.escape(cell)}</td>")
                    parts.append("<tr>" + "".join(cells) + "</tr>")
                parts.append("</tbody></table></div>")

            if section.safety_rows:
                parts.append(
                    "<h4>Safety, Proteome Novelty &amp; Immunopeptidome Risk Triage</h4>"
                    '<div class="antigen-table-wrap"><table class="antigen-table"><thead><tr>'
                )
                parts.append("".join(f"<th>{html.escape(h)}</th>" for h in SAFETY_HEADERS))
                parts.append("</tr></thead><tbody>")
                for row in section.safety_rows:
                    cells = [
                        f'<td class="pep">{html.escape(row[0])}</td>',
                        f"<td>{html.escape(row[1])}</td>",
                        f"<td>{html.escape(row[2])}</td>",
                        f"<td>{html.escape(row[3])}</td>",
                        f"<td>{html.escape(row[4])}</td>",
                        f"<td>{_readiness_badge(row[5])}</td>",
                    ]
                    parts.append("<tr>" + "".join(cells) + "</tr>")
                parts.append("</tbody></table></div>")

            if section.epitope_rows:
                parts.append(
                    "<h4>Known Epitope Matches (IEDB Reference)</h4>"
                    '<div class="antigen-table-wrap"><table class="antigen-table"><thead><tr>'
                )
                parts.append("".join(f"<th>{html.escape(h)}</th>" for h in EPITOPE_HEADERS))
                parts.append("</tr></thead><tbody>")
                for row in section.epitope_rows:
                    parts.append("<tr>" + "".join(f"<td>{html.escape(cell)}</td>" for cell in row) + "</tr>")
                parts.append("</tbody></table></div>")

            if section.methods_note:
                parts.append(f'<div class="antigen-methods"><b>Antigen Prediction Methods:</b> {html.escape(section.methods_note)}</div>')

        parts.append(f'<div class="antigen-caveat"><b>Scientific Limitations:</b> {html.escape(LIMITATION)}</div>')
        parts.append("</section>")
        block = "\n".join(parts)

    if has_primary_slot:
        return original.replace(PRIMARY_SLOT_MARKER, block, 1)

    # Legacy cached report fallback: insert before section 2 heading if present
    sec2 = re.search(r"<h2\b[^>]*>\s*2\.", original, re.IGNORECASE)
    if sec2:
        return original[:sec2.start()] + block + "\n" + original[sec2.start():]

    end = re.search(r"</body\s*>", original, re.IGNORECASE)
    return original[:end.start()] + block + original[end.start():] if end else original + block


# ---------------------------------------------------------------------------
# PDF rendering (places antigen primary pages first when results exist)
# ---------------------------------------------------------------------------


def append_pdf(original: Path, sections: list[CandidateSection]) -> bytes:
    """Build the rich neoantigen PDF section and merge with the splicing PDF."""
    from pypdf import PdfWriter
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("AntigenTitle", parent=styles["Heading1"], textColor=colors.HexColor(_COLOR_PRIMARY), fontSize=15, spaceAfter=6)
    h2_style = ParagraphStyle("AntigenH2", parent=styles["Heading2"], textColor=colors.HexColor(_COLOR_PRIMARY), fontSize=11.5, spaceBefore=8, spaceAfter=4)
    h3_style = ParagraphStyle("AntigenH3", parent=styles["Heading3"], textColor=colors.HexColor("#2F6B8A"), fontSize=9.5, spaceBefore=6, spaceAfter=3)
    body_style = ParagraphStyle("AntigenBody", parent=styles["BodyText"], fontSize=8.5, leading=11.5)
    cell_style = ParagraphStyle("AntigenCell", parent=styles["BodyText"], fontSize=6.8, leading=8.5)
    header_cell_style = ParagraphStyle("AntigenHeaderCell", parent=cell_style, fontName="Helvetica-Bold", textColor=colors.HexColor(_COLOR_PRIMARY))

    story: list[Any] = [
        Paragraph("Predicted Neoantigens &amp; Candidate Peptides", title_style),
        Paragraph(html.escape(LIMITATION), body_style),
        Spacer(1, 3 * mm),
    ]

    blocks = _blocks(sections)
    has_real_candidates = any(not sec.is_placeholder and (sec.rows or sec.kpis) for sec in blocks)

    for section in blocks:
        story.append(Paragraph(html.escape(section.title), h2_style))
        story.append(Paragraph(html.escape(section.summary), body_style))

        if section.kpis:
            story.append(Spacer(1, 2 * mm))
            kpi_headers = [Paragraph(html.escape(lbl), header_cell_style) for lbl, _ in section.kpis]
            kpi_values = [Paragraph(f"<b>{html.escape(val)}</b>", body_style) for _, val in section.kpis]
            col_w = 487.0 / max(len(section.kpis), 1)
            kpi_table = Table([kpi_headers, kpi_values], colWidths=[col_w] * len(section.kpis))
            kpi_table.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF3F1")),
                    ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor("#F8FBFA")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D5E4E1")),
                    ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ])
            )
            story.append(kpi_table)

        if section.charts:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph("Antigen Visualizations &amp; Priority Landscape", h3_style))
            for chart in section.charts:
                story.append(Spacer(1, 2 * mm))
                story.append(Paragraph(f"<b>{html.escape(chart.title)}</b>", body_style))
                story.append(Image(BytesIO(chart.png_bytes), width=170 * mm, height=90 * mm, kind="proportional"))
                story.append(Paragraph(html.escape(chart.caption), styles["Italic"]))

        if section.rows:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph("Top Candidate Peptides (Experimental Selection Table)", h3_style))
            pdf_rows = section.rows[:PDF_ROW_LIMIT]
            story.append(
                Paragraph(
                    f"Showing top {len(pdf_rows)} of {section.total_candidates or len(pdf_rows)} ranked candidates.",
                    body_style,
                )
            )
            story.append(Spacer(1, 1.5 * mm))
            cells = [[Paragraph(html.escape(h), header_cell_style) for h in HEADERS]]
            cells.extend(
                [Paragraph(html.escape(cell), cell_style) for cell in row]
                for row in pdf_rows
            )
            # A4 width 595pt - 2*54pt margins = 487pt
            story.append(
                Table(
                    cells,
                    colWidths=[24, 72, 90, 68, 56, 56, 61, 60],
                    repeatRows=1,
                    style=[
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF3F1")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFBFB")]),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DCE3E6")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ],
                )
            )

        if section.safety_rows:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph("Safety, Proteome Novelty &amp; Immunopeptidome Risk Triage", h3_style))
            s_cells = [[Paragraph(html.escape(h), header_cell_style) for h in SAFETY_HEADERS]]
            s_cells.extend(
                [Paragraph(html.escape(cell), cell_style) for cell in row]
                for row in section.safety_rows[:PDF_ROW_LIMIT]
            )
            story.append(
                Table(
                    s_cells,
                    colWidths=[74, 58, 86, 102, 82, 85],
                    repeatRows=1,
                    style=[
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF3F1")),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#FAFBFB")]),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DCE3E6")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ],
                )
            )

        if section.epitope_rows:
            story.append(Spacer(1, 3 * mm))
            story.append(Paragraph("Known Epitope Matches (IEDB Reference)", h3_style))
            e_cells = [[Paragraph(html.escape(h), header_cell_style) for h in EPITOPE_HEADERS]]
            e_cells.extend(
                [Paragraph(html.escape(cell), cell_style) for cell in row]
                for row in section.epitope_rows[:15]
            )
            story.append(
                Table(
                    e_cells,
                    colWidths=[76, 86, 95, 86, 92, 52],
                    repeatRows=1,
                    style=[
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EAF3F1")),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#DCE3E6")),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 3),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
                    ],
                )
            )

        if section.methods_note:
            story.append(Spacer(1, 2 * mm))
            story.append(Paragraph(f"<b>Antigen Prediction Methods:</b> {html.escape(section.methods_note)}", body_style))

    supplement = BytesIO()
    SimpleDocTemplate(supplement, pagesize=A4, leftMargin=54, rightMargin=54, topMargin=42, bottomMargin=42).build(story)
    supplement.seek(0)

    output = BytesIO()
    with PdfWriter() as writer:
        with original.open("rb") as source:
            if has_real_candidates:
                # Lead with neoantigen report, followed by condensed splicing overview
                writer.append(supplement)
                writer.append(source)
            else:
                writer.append(source)
                writer.append(supplement)
            writer.write(output)
    return output.getvalue()
