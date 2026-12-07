"""Visualization engine.

Generates publication-style figures with matplotlib (Agg backend) and
saves each figure as both PNG (300 DPI) and SVG, following the output
conventions of the SplicingNexus figure studio. All figures are derived
from computed results only — missing data is reported, never faked.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Sequence

import matplotlib
import matplotlib.colors as mcolors

matplotlib.use("Agg")

matplotlib.rcParams["mathtext.fontset"] = "dejavusans"  # 数学公式复用可随包分发的 DejaVu 字体。

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from epitoperank.analysis.enrichment import EnrichmentResult
from epitoperank.splicing.ranking import RankedCandidate
from epitoperank.splicing.schema import SampleMetadata, StandardEvent

#: 单色系配色（Deep Teal + 中性灰 + 单个暖色强调），与 Web UI 的 ``--chart-*`` 同源。
#: 面向投资人与医院场景：一个主色走到底，多类目用同色深/浅阶梯区分，
#: 暖色只留给"警示/上调"这一种语义，避免五花八门的色相削弱专业感。
COLOR_PRIMARY = "#145C54"      # 主色：结构、主体分布
COLOR_SECONDARY = "#A8493F"    # 强调：显著 / 上调（唯一暖色）
COLOR_NEUTRAL = "#9BA8B1"      # 中性灰：不显著点
COLOR_HIGHLIGHT = "#3C7B70"    # 同色系次强调
COLOR_UP = "#A8493F"           # 上调（暖）
COLOR_DOWN = "#2F6B8A"         # 下调（冷）
COLOR_GRID = "#E7EDF0"
COLOR_AXIS = "#D5DEE3"
COLOR_TEXT = "#1F2D33"
COLOR_TEXT_MUTED = "#55656F"

#: 多类目序列：同色深浅阶梯 + 中性灰 + 暖棕，按顺序取用。
SERIES: tuple[str, ...] = (
    "#145C54",  # teal 900
    "#3C7B70",  # teal 700
    "#6A9C92",  # teal 500
    "#9BBEB5",  # teal 300
    "#C3D7D2",  # teal 100
    "#7E8B95",  # neutral
    "#A9743F",  # warm accent
    "#33566E",  # cool accent
)

#: 同色系深一档，用于描边、误差棒与折线，避免淡色在白底上"发虚"。
SERIES_DEEP: tuple[str, ...] = (
    "#0F4C46",
    "#2C6E64",
    "#548D82",
    "#7FAEA5",
    "#AECFC7",
    "#6E7C86",
    "#8A5C2E",
    "#2A4759",
)

#: 向后兼容别名：旧的多色方案叫 MACARON，现统一为单色系 SERIES。
MACARON = SERIES
MACARON_DEEP = SERIES_DEEP

logger = logging.getLogger(__name__)


def series_cmap(name: str = "mint") -> mcolors.LinearSegmentedColormap:
    """构造同色系连续色带，替代 viridis / Reds 等默认高饱和色带。"""
    stops = {
        "mint": ("#F4F8F7", "#9BBEB5", "#3C7B70", "#145C54"),
        "rose": ("#FAF3F2", "#D8B3AE", "#A8493F", "#7E2F28"),
        "mixed": ("#F5F7F8", "#9BBEB5", "#33566E", "#0C3B36"),
    }.get(name, ("#F4F8F7", "#9BBEB5", "#3C7B70", "#145C54"))
    return mcolors.LinearSegmentedColormap.from_list(f"series_{name}", list(stops))


#: 旧函数名兼容（多色方案时期叫 macaron_cmap）
macaron_cmap = series_cmap


plt.rcParams.update(
    {
        "figure.dpi": 100,
        "savefig.dpi": 300,
        "figure.facecolor": "#FFFFFF",
        "savefig.facecolor": "#FFFFFF",
        "font.size": 10,
        "axes.facecolor": "#FFFFFF",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.edgecolor": COLOR_AXIS,
        "axes.linewidth": 0.8,
        "axes.labelcolor": COLOR_TEXT_MUTED,
        "axes.titlecolor": COLOR_TEXT,
        "axes.titlesize": 11,
        "axes.titleweight": "semibold",
        "axes.grid": True,
        "grid.color": COLOR_GRID,
        "grid.linewidth": 0.7,
        "axes.axisbelow": True,
        "xtick.color": COLOR_TEXT_MUTED,
        "ytick.color": COLOR_TEXT_MUTED,
        "xtick.labelsize": 9,
        "ytick.labelsize": 9,
        "text.color": COLOR_TEXT,
        "legend.frameon": False,
        "legend.fontsize": 8,
        "figure.autolayout": False,
    }
)


@dataclass(frozen=True)
class FigureResult:
    """One generated figure."""

    name: str
    title: str
    png_path: Path
    svg_path: Path
    caption: str


def save_figure_files(fig: Figure, output_dir: Path, name: str) -> tuple[Path, Path]:
    """以原子替换方式将图表保存为 PNG 与 SVG 文件，避免并发读取时看到半截文件。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    FigureCanvasAgg(fig)
    paths = (output_dir / f"{name}.png", output_dir / f"{name}.svg")
    for path in paths:
        with NamedTemporaryFile(dir=output_dir, delete=False) as handle:
            staging = Path(handle.name)
        try:
            fig.savefig(staging, format=path.suffix[1:], bbox_inches="tight", facecolor="white")
            os.replace(staging, path)
        finally:
            staging.unlink(missing_ok=True)
    return paths


def _save(fig: Figure, output_dir: Path, name: str, title: str, caption: str) -> FigureResult:
    """把图保存为 PNG 与 SVG、关闭画布，并返回含路径、标题和图注的 FigureResult。"""
    png_path, svg_path = save_figure_files(fig, output_dir, name)
    return FigureResult(name=name, title=title, png_path=png_path, svg_path=svg_path, caption=caption)


def _missing_data_hint(events: Sequence[StandardEvent], figure_name: str) -> str:
    """Return actionable companion-file guidance for non-rMATS empty figures."""
    tools = {str(getattr(ev, "source_tool", "") or "").lower() for ev in events}
    tables = {str(getattr(ev, "source_table_type", "") or "").lower() for ev in events}
    if "leafcutter" in tools:
        if figure_name == "volcano":
            if "effect_sizes" in tables and "cluster_significance" not in tables:
                return " Add *_cluster_significance.txt alongside effect_sizes to supply FDR."
            if "cluster_significance" in tables and "effect_sizes" not in tables:
                return " Add *_effect_sizes.txt alongside cluster_significance to supply delta PSI."
            return " Supply both *_cluster_significance.txt and *_effect_sizes.txt."
        if figure_name in {"psi_heatmap", "psi_distribution"}:
            return " Add *_perind.counts.txt (n/d ratios) and sample_metadata.tsv to enable this chart."
    if "suppa2" in tools:
        if figure_name == "volcano":
            return " Supply the matching .dpsi table to enable the volcano plot."
        if figure_name in {"psi_heatmap", "psi_distribution"}:
            return " Add the matching .psi table and sample_metadata.tsv to enable this chart."
    if "majiq" in tools:
        if figure_name == "volcano":
            return " Supply a VOILA delta-PSI or HET TSV export to enable the volcano plot."
        if figure_name in {"psi_heatmap", "psi_distribution"}:
            return " Export group *_mean_psi / *_median_psi columns in VOILA TSV to enable this chart."
    return ""


# 中文备注：统计分析：辅助处理plotvolcano（参数：events、output_dir、fdr_threshold、delta_psi_threshold）
def plot_volcano(
    events: Sequence[StandardEvent],
    output_dir: Path,
    fdr_threshold: float = 0.05,
    delta_psi_threshold: float = 0.1,
) -> FigureResult:
    """Volcano plot of delta PSI vs -log10(FDR) over all events."""
    fig = Figure(figsize=(6.4, 5.0))
    ax = fig.subplots()
    points = [
        (event.delta_psi, event.fdr)
        for event in events
        if event.delta_psi is not None and event.fdr is not None
    ]
    if not points:
        hint = _missing_data_hint(events, "volcano")
        ax.text(
            0.5,
            0.5,
            f"No events with both delta PSI and FDR{chr(10) + hint.strip() if hint else ''}",
            ha="center",
            va="center",
            fontsize=9,
        )
        ax.set_axis_off()
        return _save(
            fig,
            output_dir,
            "volcano",
            "Splicing volcano plot",
            f"No events had both delta PSI and FDR values, so the volcano plot is empty.{hint}",
        )
    deltas = np.array([point[0] for point in points])
    fdrs = np.array([max(point[1], 1e-300) for point in points])
    neg_log_fdr = -np.log10(fdrs)
    significant = (fdrs < fdr_threshold) & (np.abs(deltas) > delta_psi_threshold)
    ax.scatter(deltas[~significant], neg_log_fdr[~significant], s=14, c=COLOR_NEUTRAL, alpha=0.55, label="not significant", linewidths=0)
    ax.scatter(deltas[significant], neg_log_fdr[significant], s=18, c=COLOR_SECONDARY, alpha=0.85, label=f"FDR<{fdr_threshold} & |dPSI|>{delta_psi_threshold}", linewidths=0)
    ax.axhline(-np.log10(fdr_threshold), color=COLOR_PRIMARY, lw=0.9, ls="--")
    ax.axvline(delta_psi_threshold, color=COLOR_PRIMARY, lw=0.9, ls="--")
    ax.axvline(-delta_psi_threshold, color=COLOR_PRIMARY, lw=0.9, ls="--")
    ax.set_xlabel("delta PSI (group2 - group1)")
    ax.set_ylabel("-log10(FDR)")
    ax.set_title(f"Splicing volcano plot (n={len(points)} events)")
    ax.legend(frameon=False, loc="upper right", fontsize=8)
    return _save(
        fig,
        output_dir,
        "volcano",
        "Splicing volcano plot",
        f"Delta PSI versus -log10(FDR) for {len(points)} AS events; "
        f"{int(significant.sum())} events pass FDR<{fdr_threshold} and |delta PSI|>{delta_psi_threshold}.",
    )


# 中文备注：统计分析：辅助处理plot事件typecounts（参数：events、output_dir）
def plot_event_type_counts(events: Sequence[StandardEvent], output_dir: Path) -> FigureResult:
    """Bar chart of event counts per AS event type."""
    fig = Figure(figsize=(5.6, 4.2))
    ax = fig.subplots()
    counts: dict[str, int] = {}
    for event in events:
        counts[event.event_type] = counts.get(event.event_type, 0) + 1
    if not counts:
        ax.text(0.5, 0.5, "No events", ha="center", va="center")
        ax.set_axis_off()
        return _save(fig, output_dir, "event_type_counts", "Event type composition", "No AS events were available for the event-type composition.")
    labels = sorted(counts)
    values = [counts[label] for label in labels]
    ax.bar(labels, values, color=[SERIES[i % len(SERIES)] for i in range(len(labels))],
           edgecolor="#FFFFFF", linewidth=0.8, width=0.62)
    for index, value in enumerate(values):
        ax.text(index, value, str(value), ha="center", va="bottom", fontsize=9)
    ax.set_xlabel("Event type")
    ax.set_ylabel("Event count")
    ax.set_title("Alternative splicing event composition")
    return _save(
        fig,
        output_dir,
        "event_type_counts",
        "Event type composition",
        "Counts of detected AS events by event type (SE/MXE/A5SS/A3SS/RI).",
    )


# 中文备注：统计分析：辅助处理plotPSIheatmap（参数：events、samples、output_dir、top_n）
def plot_psi_heatmap(
    events: Sequence[StandardEvent],
    samples: Sequence[SampleMetadata],
    output_dir: Path,
    top_n: int = 25,
) -> FigureResult:
    """Heatmap of per-sample PSI for the top |delta PSI| events."""
    fig = Figure(figsize=(7.6, 6.4))
    ax = fig.subplots()
    sample_ids = [sample.sample_id for sample in samples]
    group_by_sample = {sample.sample_id: sample.group for sample in samples}
    ranked = sorted(
        (event for event in events if event.psi_by_sample),
        key=lambda event: abs(event.delta_psi or 0.0),
        reverse=True,
    )[:top_n]
    if not ranked or not sample_ids:
        hint = _missing_data_hint(events, "psi_heatmap")
        ax.text(
            0.5,
            0.5,
            f"No per-sample PSI values available{chr(10) + hint.strip() if hint else ''}",
            ha="center",
            va="center",
            fontsize=9,
        )
        ax.set_axis_off()
        return _save(
            fig,
            output_dir,
            "psi_heatmap",
            "PSI heatmap",
            f"No events with PSI values were available for the heatmap.{hint}",
        )
    matrix = np.full((len(ranked), len(sample_ids)), np.nan)
    for row, event in enumerate(ranked):
        for column, sample_id in enumerate(sample_ids):
            matrix[row, column] = event.psi_by_sample.get(sample_id, np.nan)
    masked = np.ma.masked_invalid(matrix)
    cmap = series_cmap("mint").with_extremes(bad="#F1F4F5")
    image = ax.imshow(masked, aspect="auto", cmap=cmap, vmin=0.0, vmax=1.0)
    ax.set_xticks(range(len(sample_ids)))
    ax.set_xticklabels(sample_ids, rotation=45, ha="right", fontsize=8)
    ax.set_yticks(range(len(ranked)))
    ax.set_yticklabels(
        [f"{event.gene_symbol or event.gene_id} ({event.event_type})" for event in ranked],
        fontsize=7,
    )
    for column, sample_id in enumerate(sample_ids):
        group = group_by_sample.get(sample_id, "")
        ax.text(
            column,
            -0.9,
            group,
            rotation=45,
            ha="right",
            fontsize=7,
            color=COLOR_SECONDARY if group else COLOR_NEUTRAL,
        )
    ax.set_title(f"PSI heatmap (top {len(ranked)} events by |delta PSI|)", pad=52)
    ax.grid(False)
    bar = fig.colorbar(image, ax=ax, shrink=0.7)
    bar.set_label("PSI")
    return _save(
        fig,
        output_dir,
        "psi_heatmap",
        "PSI heatmap",
        f"Per-sample PSI values for the top {len(ranked)} events ranked by |delta PSI|; "
        "sample group labels are shown above the columns.",
    )


# 中文备注：统计分析：辅助处理plotPSIdistribution（参数：events、samples、output_dir、top_n）
def plot_psi_distribution(
    events: Sequence[StandardEvent],
    samples: Sequence[SampleMetadata],
    output_dir: Path,
    top_n: int = 8,
) -> FigureResult:
    """Per-event PSI distributions split by group (box + strip)."""
    fig = Figure(figsize=(9.6, 4.6))
    axes = fig.subplots(1, 2, sharey=False)
    sample_ids = [sample.sample_id for sample in samples]
    groups = sorted({sample.group for sample in samples})
    group_colors = {groups[0]: COLOR_DOWN, groups[-1]: COLOR_UP} if groups else {}
    ranked = sorted(
        (event for event in events if event.psi_by_sample),
        key=lambda event: abs(event.delta_psi or 0.0),
        reverse=True,
    )[:top_n]
    if not ranked or len(groups) < 2:
        hint = _missing_data_hint(events, "psi_distribution")
        for idx, ax in enumerate(axes):
            msg = f"Insufficient data{chr(10) + hint.strip() if (hint and idx == 0) else ''}"
            ax.text(0.5, 0.5, msg, ha="center", va="center", fontsize=9)
            ax.set_axis_off()
        return _save(
            fig,
            output_dir,
            "psi_distribution",
            "PSI distribution",
            f"No PSI values were available for the distribution plot.{hint}",
        )
    for ax, group in zip(axes, groups[:2]):
        group_samples = [sample.sample_id for sample in samples if sample.group == group]
        data = []
        labels = []
        for event in ranked:
            values = [event.psi_by_sample[sample] for sample in group_samples if sample in event.psi_by_sample]
            if values:
                data.append(values)
                labels.append(f"{event.gene_symbol or event.gene_id}\n{event.event_type}")
        if data:
            box = ax.boxplot(data, patch_artist=True, widths=0.55, showfliers=False)
            for patch in box["boxes"]:
                patch.set_facecolor(group_colors.get(group, COLOR_NEUTRAL))
                patch.set_alpha(0.45)
            for index, values in enumerate(data, start=1):
                ax.scatter(
                    [index + (index % 2) * 0.12 - 0.12] * len(values),
                    values,
                    s=16,
                    color=group_colors.get(group, COLOR_NEUTRAL),
                    alpha=0.9,
                    zorder=3,
                    linewidths=0,
                )
        ax.set_xticks(range(1, len(labels) + 1))
        ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=7)
        ax.set_ylim(-0.05, 1.05)
        ax.set_title(f"Group: {group}")
        ax.set_ylabel("PSI")
    fig.suptitle("PSI distribution of top differential events by group", y=1.02)
    fig.tight_layout()
    return _save(
        fig,
        output_dir,
        "psi_distribution",
        "PSI distribution",
        "Per-sample PSI distributions for the top differential events, split by experimental group.",
    )


# 中文备注：统计分析：辅助处理plot候选排名（参数：candidates、output_dir、top_n）
def plot_candidate_ranking(
    candidates: Sequence[RankedCandidate],
    output_dir: Path,
    top_n: int = 15,
) -> FigureResult:
    """Horizontal bar chart of composite candidate scores."""
    fig = Figure(figsize=(7.2, 5.6))
    ax = fig.subplots()
    top = list(candidates)[:top_n]
    if not top:
        ax.text(0.5, 0.5, "No candidates", ha="center", va="center")
        ax.set_axis_off()
        return _save(fig, output_dir, "candidate_ranking", "Candidate ranking", "No ranked candidates were available.")
    labels = [f"{item.gene_symbol or item.gene_id} ({item.event_type})" for item in top][::-1]
    scores = [item.score for item in top][::-1]
    # 达标候选（>=0.6）用深一档薄荷，其余用淡薄荷，保持整体柔和但主次分明。
    colors = [SERIES[1] if item.score >= 0.6 else SERIES[3] for item in top][::-1]
    ax.barh(labels, scores, color=colors, height=0.62, edgecolor="#FFFFFF", linewidth=0.8)
    for index, score in enumerate(scores):
        ax.text(score + 0.005, index, f"{score:.3f}", va="center", fontsize=8)
    ax.set_xlim(0, max(scores) * 1.18 + 0.02)
    ax.set_xlabel("Composite score (0.4 significance + 0.3 effect + 0.2 biology + 0.1 literature)")
    ax.set_title(f"Top {len(top)} candidate splicing events")
    return _save(
        fig,
        output_dir,
        "candidate_ranking",
        "Candidate ranking",
        f"Composite ranking scores for the top {len(top)} candidate splicing events.",
    )


# 中文备注：统计分析：辅助处理plot富集（参数：results、output_dir、top_n）
def plot_enrichment(
    results: Sequence[EnrichmentResult],
    output_dir: Path,
    top_n: int = 12,
) -> FigureResult:
    """Dot plot of enriched terms (fold enrichment vs FDR)."""
    fig = Figure(figsize=(7.0, 5.2))
    ax = fig.subplots()
    top = list(results)[:top_n]
    if not top:
        ax.text(0.5, 0.5, "No enriched terms", ha="center", va="center")
        ax.set_axis_off()
        return _save(fig, output_dir, "enrichment", "Functional enrichment", "No enriched terms: supply a gene annotation table to enable functional enrichment.")
    labels = [f"{item.term} [{item.ontology}]" for item in top][::-1]
    fold = [min(item.fold_enrichment, 50.0) for item in top][::-1]
    fdr = [max(item.fdr, 1e-6) for item in top][::-1]
    sizes = [max(30, item.gene_count * 45) for item in top][::-1]
    scatter = ax.scatter(fold, range(len(top)), s=sizes, c=-np.log10(fdr), cmap=series_cmap("rose"), alpha=0.95, edgecolors="#D5DEE3", linewidths=0.5)
    ax.set_yticks(range(len(top)))
    ax.set_yticklabels(labels, fontsize=8)
    ax.set_xlabel("Fold enrichment (capped at 50x)")
    ax.set_title("Enriched functional terms")
    ax.grid(axis="y", visible=False)
    bar = fig.colorbar(scatter, ax=ax, shrink=0.7)
    bar.set_label("-log10(FDR)")
    return _save(
        fig,
        output_dir,
        "enrichment",
        "Functional enrichment",
        "Enriched GO/KEGG terms among candidate genes; dot size = overlapping gene count.",
    )


#: (name, builder) pairs used by :func:`generate_all_figures`.
FIGURE_SPECS: dict[str, str] = {
    "volcano": "delta PSI vs significance",
    "event_type_counts": "event composition",
    "psi_heatmap": "per-sample PSI heatmap",
    "psi_distribution": "PSI distribution by group",
    "candidate_ranking": "candidate composite scores",
    "enrichment": "functional enrichment",
}


# 中文备注：统计分析：生成图表（参数：events、samples、candidates、enrichment）
def generate_all_figures(
    events: Sequence[StandardEvent],
    samples: Sequence[SampleMetadata],
    candidates: Sequence[RankedCandidate],
    enrichment: Sequence[EnrichmentResult],
    output_dir: str | Path,
    *,
    fdr_threshold: float = 0.05,
    delta_psi_threshold: float = 0.1,
) -> list[FigureResult]:
    """Generate the full figure set into ``output_dir`` and return results."""
    directory = Path(output_dir)
    figures = []
    for build, args in (
        (plot_volcano, (events, directory, fdr_threshold, delta_psi_threshold)),
        (plot_event_type_counts, (events, directory)),
        (plot_psi_heatmap, (events, samples, directory)),
        (plot_psi_distribution, (events, samples, directory)),
        (plot_candidate_ranking, (candidates, directory)),
        (plot_enrichment, (enrichment, directory)),
    ):
        try:
            figures.append(build(*args))
        except Exception:
            logger.exception("Could not generate %s", build.__name__)
    return figures
