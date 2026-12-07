"""Screen published splicing statistics without converting them into rMATS events."""

from __future__ import annotations

import asyncio
import csv
import html
import json
import math
import re
import shutil
import tempfile
import uuid
import zlib
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Sequence

from epitoperank.splicing.parsers import sources


@dataclass(frozen=True)
class Statistics:
    record_id: str
    comparison: str
    feature: str
    delta_psi: float | None
    metric: str
    value: float | None


def _number(cell: str, low: float = 0, high: float = 1) -> float | None:
    cell = cell.strip()
    if cell.lower() in sources.MISSING_NUMBER:
        return None
    value = float(cell)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"Numeric value falls outside [{low}, {high}]: {cell[:30]}")
    return value


def _vector(cell: str, length: int, low: float = 0) -> list[float | None]:
    if cell.strip().lower() in sources.MISSING_NUMBER:
        return [None] * length
    fields = cell.split(";")
    if len(fields) != length:
        raise ValueError("VOILA metric vector does not match the number of junctions.")
    return [_number(value, low) for value in fields]


def _rows(profile, match):
    identifiers: set[str] = set()
    for row in profile.iter_rows(align=False):
        if match.kind == "voila_dpsi_legacy" and len(row) < profile.width and all(
            name.lower() in {"exons alternative start", "exons alternative end", "ir coords", "voila link"}
            for name in profile.headers[len(row):]
        ):
            row += [""] * (profile.width - len(row))
        if len(row) != profile.width:
            raise ValueError("A data row has a different number of columns than the header.")
        record_id = row[match.id_column].strip()
        if record_id in identifiers or not record_id:
            raise ValueError(f"Missing or duplicate record ID: {record_id[:100]}")
        identifiers.add(record_id)
        yield record_id, dict(zip((column.lower() for column in profile.headers), row))


def _het_comparisons(columns):
    groups = {name.removesuffix("_median_psi") for name in columns if name.endswith("_median_psi")}
    tests = defaultdict(list)
    for column in columns:
        pair, _, test = column.rpartition(" ")
        if test in sources.HET_TESTS:
            tests[pair].append(column)
    for pair, metrics in tests.items():
        options = [(first, pair[len(first) + 1:]) for first in groups if pair.startswith(first + "-")
                   and pair[len(first) + 1:] in groups]
        if len(options) == 1:
            yield pair, *options[0], metrics


def _statistics(profile, match):
    kind = match.kind
    headers = {header.lower(): header for header in profile.headers}
    het_comparisons = list(_het_comparisons(headers)) if kind == "voila_het" else []
    if kind == "voila_het" and not het_comparisons:
        raise ValueError("VOILA HET test columns could not be paired with their group median PSI columns.")
    for record_id, row in _rows(profile, match):
        if kind in {"dpsi", "isoform_dpsi"}:
            for name, value in row.items():
                if name.endswith("_dpsi"):
                    comparison = name.removesuffix("_dpsi")
                    yield Statistics(record_id, headers[name][:-5], "", _number(value, -1),
                                     "suppa_p_val", _number(row[comparison + "_p-val"]))
        elif kind == "cluster_significance":
            value = _number(row["p.adjust"]) if row["status"].strip().lower() == "success" else None
            yield Statistics(record_id, "", "", None, "leafcutter_cluster_p_adjust", value)
        elif kind == "effect_sizes":
            for name, value in row.items():
                if name == "deltapsi" or name.startswith("deltapsi_"):
                    yield Statistics(record_id, name.removeprefix("deltapsi_") if name != "deltapsi" else "",
                                     "", _number(value, -1), "leafcutter_intron_effect", None)
        else:
            junctions = (row.get("junctions_coords") or row.get("junctions coords") or "").split(";")
            if kind == "voila_het":
                for pair, first, second, metrics in het_comparisons:
                    width = len(junctions)
                    left = _vector(row[first + "_median_psi"], width)
                    right = _vector(row[second + "_median_psi"], width)
                    tests = [_vector(row[name], width) for name in metrics]
                    for junction, a, b, *values in zip(junctions, left, right, *tests):
                        # Apply the cutoff to every test column present for this comparison.
                        p = max(values) if all(value is not None for value in values) else None
                        delta = round(a - b, 12) if a is not None and b is not None else None
                        comparison = headers[metrics[0]].rpartition(" ")[0]
                        yield Statistics(record_id, comparison, junction, delta, "voila_het_max_test_p", p)
            else:
                width = len(junctions)
                delta_field = "mean_dpsi_per_lsv_junction" if kind == "voila_dpsi" else "e(dpsi) per lsv junction"
                probability = "probability_changing" if kind == "voila_dpsi" else next(
                    (name for name in row if name.startswith("p(|dpsi|")), ""
                )
                deltas = _vector(row[delta_field], width, -1)
                probabilities = _vector(row.get(probability, ""), width)
                for junction, delta, p in zip(junctions, deltas, probabilities):
                    yield Statistics(record_id, "", junction, delta, "voila_change_probability", p)


def _screen(profile, match, *, min_delta, max_p, min_probability):
    counts = defaultdict(lambda: dict(tested=0, missing=0, selected=0))
    for stat in _statistics(profile, match):
        key = (stat.comparison, stat.metric)
        summary = counts[key]
        summary["tested"] += 1
        has_effect = stat.metric != "leafcutter_cluster_p_adjust"
        has_test = stat.metric != "leafcutter_intron_effect"
        if (has_effect and stat.delta_psi is None) or (has_test and stat.value is None):
            summary["missing"] += 1
            continue
        if has_effect and abs(stat.delta_psi) < min_delta:
            continue
        if has_test and ((stat.value < min_probability) if stat.metric == "voila_change_probability"
                         else (stat.value > max_p)):
            continue
        summary["selected"] += 1
        yield asdict(stat)
    yield [{"comparison": comparison, "metric": metric, **values}
           for (comparison, metric), values in counts.items()]


def _sample_summary(profile, match):
    """Summarize export columns in their native units, keeping missing observations out of means."""
    totals = defaultdict(lambda: [0, 0.0])
    for _, row in _rows(profile, match):
        if match.kind == "counts":
            for sample in list(row)[1:]:
                numerator, delimiter, denominator = row[sample].strip().partition("/")
                if numerator.lower() in sources.MISSING_NUMBER:
                    continue
                n = int(numerator)
                d = int(denominator) if delimiter else None
                if n < 0 or (d is not None and not 0 <= n <= d):
                    raise ValueError("LeafCutter contains an invalid count or count ratio.")
                metric = "leafcutter_intron_fraction" if delimiter else "leafcutter_intron_count"
                if d != 0:
                    count = totals[(sample, metric)]
                    count[0] += 1
                    count[1] += n / d if delimiter else n
        else:
            if match.kind == "psi":
                series = ((name, "sample_psi", [_number(row[name])]) for name in list(row)[1:])
            else:
                width = len(row["junctions_coords"].split(";"))
                series = ((name, "junction_group_psi", _vector(value, width)) for name, value in row.items()
                          if name.endswith("_median_psi") or name == "mean_psi_per_lsv_junction")
            for name, metric, values in series:
                count = totals[(name, metric)]
                present = [value for value in values if value is not None]
                count[0] += len(present)
                count[1] += sum(present)
    return [dict(series=name, metric=metric, observations=count, mean=round(total / count, 10) if count else None)
            for (name, metric), (count, total) in totals.items()]


def _source_inputs(path, source_id):
    from epitoperank.data.ingestion import _profile_directory, profile_file

    profiles = _profile_directory(path, count_rows=False) if path.is_dir() else [profile_file(path, count_rows=False)]
    detection, _ = sources.identify(profiles)
    candidates = detection["candidates"]
    if source_id in {"rmats", "standard", "bgi"}:
        return "", []
    if source_id not in {"", *sources.EXTERNAL}:
        raise ValueError("Unknown source-native analysis source.")
    if not source_id:
        if not sources.external_inputs(detection):
            return "", []
        if len(candidates) != 1:
            raise ValueError("Multiple splicing sources found. Select the source to analyze.")
        source_id = candidates[0]["source_id"]
    if source_id not in sources.EXTERNAL:
        return "", []
    return source_id, detection["matches"].get(source_id, [])


def analyze_if_external(input_path, output_root, *, source_id="", goal="differential",
                        min_delta=0.1, max_p=0.05, min_probability=0.95):
    """Run and publish an external-source screen, or return None for legacy input."""
    source_id, entries = _source_inputs(Path(input_path), source_id)
    if not source_id:
        return None
    if goal not in sources.ANALYSIS_KINDS:
        raise ValueError("Choose differential screening or a PSI/count summary for this source.")
    if not all(math.isfinite(value) and 0 <= value <= 1 for value in (min_delta, max_p, min_probability)):
        raise ValueError("Thresholds must be finite numbers between 0 and 1.")
    choices = [(profile, match) for profile, match in entries if match.kind in sources.ANALYSIS_KINDS[goal]]
    if not choices:
        raise ValueError(f"The selected {source_id} input has no supported {goal} statistics.")
    run_id = uuid.uuid4().hex
    output_root = Path(output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    target = output_root / run_id
    files, example_rows = [], []
    fields = ["record_id", "comparison", "feature", "delta_psi", "metric", "value"] if goal == "differential" else [
        "series", "metric", "observations", "mean"
    ]
    with tempfile.TemporaryDirectory(dir=output_root) as staging:
        folder = Path(staging) / run_id
        folder.mkdir()
        table = folder / "results.tsv"
        with table.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["file", "unit", *fields], delimiter="\t")
            writer.writeheader()
            for profile, match in choices:
                try:
                    rows = (_screen(profile, match, min_delta=min_delta, max_p=max_p, min_probability=min_probability)
                            if goal == "differential" else _sample_summary(profile, match))
                    summaries = []
                    for row in rows:
                        if isinstance(row, list):
                            summaries = row
                            continue
                        result = {"file": profile.name, "unit": match.unit, **row}
                        writer.writerow(result)
                        if len(example_rows) < 20:
                            example_rows.append(result)
                    files.append({"file": profile.name, "unit": match.unit, "kind": match.kind,
                                  "statistics": match.statistic, "summaries": summaries})
                except (OSError, EOFError, zlib.error, ValueError, csv.Error) as error:
                    raise ValueError(f"{profile.name}: {error}") from error
        summary = {
            "analysis_type": "source_native", "run_id": run_id, "source_id": source_id, "goal": goal,
            "thresholds": {"min_delta": min_delta, "max_p": max_p, "min_probability": min_probability}
            if goal == "differential" else {},
            "files": files, "rows": example_rows, "output_dir": str(target),
        }
        (folder / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "report.html").write_text(_report(summary), encoding="utf-8")
        folder.rename(target)
    return summary


def _report(summary):
    title = html.escape(f"{summary['source_id']} · {summary['goal']}")
    tables = [
        {"file": file["file"], "unit": file["unit"], **entry}
        for file in summary["files"] for entry in file["summaries"]
    ]
    tables = tables or summary["rows"]
    headings = list(tables[0]) if tables else []
    header = "".join(f'<th scope="col">{html.escape(field)}</th>' for field in headings)
    rows = "".join("<tr>" + "".join(
        f"<td>{html.escape(str(row[field])) if row.get(field) is not None else '—'}</td>" for field in headings
    ) + "</tr>" for row in tables)
    parameters = "".join(f"<li>{html.escape(name)} = {value}</li>"
                         for name, value in summary["thresholds"].items())
    files = "".join(f'<li><strong>{html.escape(file["file"])}</strong> · {html.escape(file["statistics"])}</li>'
                    for file in summary["files"])
    return (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>{title}</title>'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<style>body{font:16px system-ui;margin:2rem auto;padding:0 1rem;max-width:80rem;color:#172f39}'
            'table{border-collapse:collapse;text-align:left} th,td{border-bottom:1px solid #d9e3e6;padding:.5rem}'
            '.table{overflow:auto}</style>'
            f'<body><main><h1>{title}</h1><p><a href="results.tsv">Download results TSV</a> · '
            f'<a href="summary.json">Download summary JSON</a></p><ul>{files}</ul>'
            + (f'<h2>Thresholds</h2><ul>{parameters}</ul>' if parameters else '')
            + (f'<div class="table"><table><thead><tr>{header}</tr></thead><tbody>{rows}</tbody></table></div>'
               if tables else '<p>No records to display.</p>') + '</main></body></html>')


# ---------------------------------------------------------------------------
# Full-workspace project materialization for non-rMATS sources
# ---------------------------------------------------------------------------

_SUPPA_EVENT_MAP: dict[str, str] = {
    "SE": "SE",
    "A3": "A3SS",
    "A5": "A5SS",
    "MX": "MXE",
    "RI": "RI",
    "AF": "AFE",
    "AL": "ALE",
}

#: Cap stored background (non-significant) rows so multi-file 400k+ row uploads
#: stay fast in SQLite while preserving full volcano / distribution shapes.
_MAX_SIGNIFICANT_STORE = 50_000
_MAX_BACKGROUND_STORE = 15_000


def _parse_external_record_meta(
    source_id: str,
    kind: str,
    record_id: str,
    feature: str = "",
) -> tuple[str, str, str, str, str, str]:
    """Extract (gene_id, gene_symbol, event_type, chromosome, strand, coords)."""
    if source_id == "suppa2":
        gene_part, sep, rest = record_id.partition(";")
        if sep:
            gene_id = gene_part.strip() or record_id
            if kind == "isoform_dpsi" or ":" not in rest:
                return gene_id, gene_id, "ISOFORM", "", "", rest.strip()
            parts = rest.split(":")
            raw_type = parts[0].strip().upper()
            event_type = _SUPPA_EVENT_MAP.get(raw_type, raw_type or "AS")
            chrom = parts[1].strip() if len(parts) > 1 else ""
            strand = parts[-1].strip() if len(parts) > 2 and parts[-1].strip() in {"+", "-"} else ""
            coord_parts = parts[2:-1] if strand else parts[2:]
            coords = ":".join(coord_parts)
            return gene_id, gene_id, event_type, chrom, strand, coords
        etype = "ISOFORM" if kind == "isoform_dpsi" else "AS"
        return record_id, record_id, etype, "", "", ""

    if source_id == "leafcutter":
        parts = record_id.split(":")
        chrom = parts[0] if len(parts) >= 2 else ""
        strand = "+" if record_id.endswith("_+") else ("-" if record_id.endswith("_-") else "")
        cluster = parts[-1] if parts else record_id
        coords = ":".join(parts[1:-1]) if len(parts) >= 3 else (parts[1] if len(parts) == 2 else "")
        etype = "CLUSTER" if kind == "cluster_significance" else "INTRON"
        return cluster, cluster, etype, chrom, strand, coords

    if source_id == "majiq":
        gene_id = record_id.split(":")[0].strip() or record_id
        return gene_id, gene_id, "LSV", "", "", feature or record_id

    return record_id, record_id, "AS", "", "", feature


def _unique_event_id(
    base_parts: list[str],
    seen: set[str],
) -> str:
    candidate = "|".join(part for part in base_parts if part)
    if candidate not in seen:
        seen.add(candidate)
        return candidate
    index = 2
    while f"{candidate}#{index}" in seen:
        index += 1
    unique = f"{candidate}#{index}"
    seen.add(unique)
    return unique


def _load_external_samples(input_path: Path) -> dict[str, Any]:
    """Load optional sample_metadata.tsv/.csv from an input directory."""
    if not input_path.is_dir():
        return {}
    from epitoperank.data.loader import METADATA_FILENAMES, _find_file
    from epitoperank.splicing.schema import load_sample_metadata

    meta_path = _find_file(input_path, METADATA_FILENAMES)
    if meta_path is None:
        return {}
    try:
        loaded = load_sample_metadata(meta_path)
    except Exception:
        return {}
    return {sample.sample_id: sample for sample in loaded}


def _compute_group_means(
    psi_by_sample: dict[str, float],
    samples_map: dict[str, Any],
) -> tuple[float | None, float | None]:
    """Compute (mean_group1, mean_group2) when at least two groups have values."""
    if not psi_by_sample or not samples_map:
        return None, None
    grouped: dict[str, list[float]] = defaultdict(list)
    for sample_id, val in psi_by_sample.items():
        meta = samples_map.get(sample_id)
        if meta is not None and getattr(meta, "group", ""):
            grouped[meta.group].append(val)
    labels = sorted(grouped)
    if len(labels) < 2:
        return None, None
    g1_vals = grouped[labels[0]]
    g2_vals = grouped[labels[-1]]
    m1 = round(sum(g1_vals) / len(g1_vals), 6) if g1_vals else None
    m2 = round(sum(g2_vals) / len(g2_vals), 6) if g2_vals else None
    return m1, m2


def _parse_majiq_row_extras(
    profile: Any,
    match: Any,
) -> dict[tuple[str, str], tuple[str, dict[str, float]]]:
    """Extract per-(record_id, junction) (gene_name, {group: psi}) for MAJIQ/VOILA."""
    kind = match.kind
    headers = {header.lower(): header for header in profile.headers}
    psi_cols: list[tuple[str, str]] = []
    if kind in {"voila_dpsi", "voila_dpsi_legacy"}:
        for low, orig in headers.items():
            if low.endswith("_mean_psi"):
                psi_cols.append((low, orig[:-9]))
    elif kind == "voila_het":
        for low, orig in headers.items():
            if low.endswith("_median_psi"):
                psi_cols.append((low, orig[:-11]))

    extras: dict[tuple[str, str], tuple[str, dict[str, float]]] = {}
    for record_id, row in _rows(profile, match):
        raw_gene = (
            row.get("gene_name")
            or row.get("gene name")
            or row.get("#gene name")
            or ""
        ).strip()
        if raw_gene.lower() in sources.MISSING_NUMBER:
            raw_gene = ""
        junctions = (row.get("junctions_coords") or row.get("junctions coords") or "").split(";")
        width = len(junctions)
        col_vectors: list[tuple[str, list[float | None]]] = []
        for low, group_label in psi_cols:
            try:
                col_vectors.append((group_label, _vector(row.get(low, ""), width)))
            except ValueError:
                continue
        for idx, junction in enumerate(junctions):
            group_psi: dict[str, float] = {}
            for group_label, vec in col_vectors:
                if idx < len(vec) and vec[idx] is not None:
                    group_psi[group_label] = round(float(vec[idx]), 6)
            extras[(record_id, junction)] = (raw_gene, group_psi)
    return extras


def _collect_external_events(
    source_id: str,
    goal: str,
    choices: list[tuple[Any, Any]],
    *,
    min_delta: float,
    max_p: float,
    min_probability: float,
    all_entries: list[tuple[Any, Any]] | None = None,
    metadata_by_sample: dict[str, Any] | None = None,
) -> tuple[list[Any], set[str], list[Any], int, int]:
    """Convert external-source files into StandardEvent + SampleMetadata lists.

    Returns ``(events, significant_ids, samples, total_tested, total_selected)``.
    """
    from epitoperank.splicing.schema import SampleMetadata, StandardEvent

    companion_entries = all_entries if all_entries is not None else choices
    meta_lookup = metadata_by_sample or {}
    meta_lower = {k.lower(): v for k, v in meta_lookup.items()}
    multi_file = len(choices) > 1
    seen_ids: set[str] = set()
    significant_events: list[StandardEvent] = []
    significant_ids: set[str] = set()
    background_events: list[StandardEvent] = []
    bg_seen = 0
    total_tested = 0
    total_selected = 0
    samples_map: dict[str, SampleMetadata] = {}

    def _register_sample(sample_id: str, fallback_group: str) -> str:
        meta = meta_lookup.get(sample_id) or meta_lower.get(sample_id.lower())
        canonical_id = meta.sample_id if meta is not None else sample_id
        if canonical_id not in samples_map:
            samples_map[canonical_id] = (
                meta if meta is not None else SampleMetadata(sample_id=canonical_id, group=fallback_group)
            )
        return canonical_id

    # Companion indices for cross-file fusion within the same source
    suppa_psi_map: dict[str, dict[str, float]] = {}
    suppa_ioe_map: dict[str, tuple[str, str]] = {}
    suppa_dpsi_map: dict[str, tuple[float | None, float | None]] = {}

    lc_cluster_fdr: dict[str, float | None] = {}
    lc_cluster_gene: dict[str, str] = {}
    lc_counts_psi_map: dict[str, dict[str, float]] = {}
    lc_effect_map: dict[str, float | None] = {}

    majiq_extras_by_file: dict[str, dict[tuple[str, str], tuple[str, dict[str, float]]]] = {}

    if source_id == "suppa2":
        for profile, match in companion_entries:
            if match.kind == "ioe":
                for _, row in _rows(profile, match):
                    eid = (row.get("event_id") or "").strip()
                    gid = (row.get("gene_id") or "").strip()
                    seq = (row.get("seqname") or "").strip()
                    if eid:
                        suppa_ioe_map[eid] = (gid, seq)
            elif match.kind == "psi" and goal == "differential":
                stem = Path(profile.name).stem
                header_map = {h.lower(): h for h in profile.headers}
                for record_id, row in _rows(profile, match):
                    row_psi: dict[str, float] = {}
                    for col in list(row)[1:]:
                        orig_col = header_map.get(col, col)
                        canon_id = _register_sample(orig_col, stem or "samples")
                        val = _number(row[col])
                        if val is not None:
                            row_psi[canon_id] = round(val, 6)
                    if row_psi:
                        suppa_psi_map[record_id] = row_psi
            elif match.kind in {"dpsi", "isoform_dpsi"} and goal == "sample_psi":
                for stat in _statistics(profile, match):
                    if stat.record_id not in suppa_dpsi_map and stat.delta_psi is not None:
                        suppa_dpsi_map[stat.record_id] = (stat.delta_psi, stat.value)

    if source_id == "leafcutter":
        for profile, match in companion_entries:
            if match.kind == "cluster_significance":
                for record_id, row in _rows(profile, match):
                    p_adj = _number(row["p.adjust"]) if row.get("status", "").strip().lower() == "success" else None
                    cluster_key = record_id.split(":")[-1]
                    lc_cluster_fdr[record_id] = p_adj
                    lc_cluster_fdr[cluster_key] = p_adj
                    genes_val = (row.get("genes") or "").strip()
                    if genes_val and genes_val.lower() not in sources.MISSING_NUMBER:
                        lc_cluster_gene[record_id] = genes_val
                        lc_cluster_gene[cluster_key] = genes_val
            elif match.kind == "counts" and goal == "differential":
                stem = Path(profile.name).stem
                header_map = {h.lower(): h for h in profile.headers}
                for record_id, row in _rows(profile, match):
                    row_psi = {}
                    for col in list(row)[1:]:
                        num_s, delim, den_s = row[col].strip().partition("/")
                        if not delim or num_s.lower() in sources.MISSING_NUMBER:
                            continue
                        n = int(num_s)
                        d = int(den_s)
                        if d > 0 and 0 <= n <= d:
                            orig_col = header_map.get(col, col)
                            canon_id = _register_sample(orig_col, stem or "samples")
                            row_psi[canon_id] = round(n / d, 6)
                    if row_psi:
                        lc_counts_psi_map[record_id] = row_psi
            elif match.kind == "effect_sizes" and goal == "sample_psi":
                for stat in _statistics(profile, match):
                    if stat.record_id not in lc_effect_map and stat.delta_psi is not None:
                        lc_effect_map[stat.record_id] = stat.delta_psi

    if source_id == "majiq":
        for profile, match in choices:
            if match.kind in {"voila_dpsi", "voila_dpsi_legacy", "voila_het", "voila_psi"}:
                majiq_extras_by_file[profile.name] = _parse_majiq_row_extras(profile, match)

    def _add_background(event: StandardEvent) -> None:
        nonlocal bg_seen
        bg_seen += 1
        if len(background_events) < _MAX_BACKGROUND_STORE:
            background_events.append(event)
        else:
            # Deterministic stride replacement (keeps uniform coverage without RNG)
            slot = ((bg_seen * 2654435761) & 0xFFFFFFFF) % bg_seen
            if slot < _MAX_BACKGROUND_STORE:
                background_events[slot] = event

    if goal == "sample_psi":
        for profile, match in choices:
            stem = Path(profile.name).stem
            header_map = {h.lower(): h for h in profile.headers}
            for record_id, row in _rows(profile, match):
                total_tested += 1
                psi_by_sample: dict[str, float] = {}
                if match.kind == "psi":
                    for col in list(row)[1:]:
                        orig_col = header_map.get(col, col)
                        canon_id = _register_sample(orig_col, stem or "samples")
                        val = _number(row[col])
                        if val is not None:
                            psi_by_sample[canon_id] = val
                elif match.kind == "counts":
                    for col in list(row)[1:]:
                        num_s, delim, den_s = row[col].strip().partition("/")
                        if not delim or num_s.lower() in sources.MISSING_NUMBER:
                            continue
                        n = int(num_s)
                        d = int(den_s)
                        if d > 0 and 0 <= n <= d:
                            orig_col = header_map.get(col, col)
                            canon_id = _register_sample(orig_col, stem or "samples")
                            psi_by_sample[canon_id] = round(n / d, 6)
                else:
                    width = len((row.get("junctions_coords") or "").split(";"))
                    for col, raw in row.items():
                        if col.endswith("_median_psi") or col == "mean_psi_per_lsv_junction":
                            vals = [v for v in _vector(raw, width) if v is not None]
                            if vals:
                                orig_col = header_map.get(col, col)
                                label = orig_col[:-11] if col.endswith("_median_psi") else orig_col
                                canon_id = _register_sample(label, label)
                                psi_by_sample[canon_id] = round(sum(vals) / len(vals), 6)

                gene_id, gene_symbol, event_type, chrom, strand, coords = _parse_external_record_meta(
                    source_id, match.kind, record_id
                )
                delta_psi: float | None = None
                p_val: float | None = None
                fdr: float | None = None
                if source_id == "suppa2":
                    if record_id in suppa_ioe_map:
                        ioe_gene, ioe_seq = suppa_ioe_map[record_id]
                        if ioe_gene:
                            gene_symbol = ioe_gene
                        if ioe_seq and not chrom:
                            chrom = ioe_seq
                    if record_id in suppa_dpsi_map:
                        delta_psi, p_val = suppa_dpsi_map[record_id]
                        fdr = p_val
                elif source_id == "leafcutter":
                    cluster_key = record_id.split(":")[-1]
                    mapped_gene = lc_cluster_gene.get(record_id) or lc_cluster_gene.get(cluster_key)
                    if mapped_gene:
                        gene_symbol = mapped_gene
                    delta_psi = lc_effect_map.get(record_id)
                    fdr = lc_cluster_fdr.get(record_id, lc_cluster_fdr.get(cluster_key))
                    p_val = fdr
                elif source_id == "majiq":
                    raw_gene = (row.get("gene_name") or row.get("gene name") or "").strip()
                    if raw_gene and raw_gene.lower() not in sources.MISSING_NUMBER:
                        gene_symbol = raw_gene

                m1, m2 = _compute_group_means(psi_by_sample, samples_map)
                if m1 is None and psi_by_sample:
                    m1 = round(sum(psi_by_sample.values()) / len(psi_by_sample), 6)
                event_id = _unique_event_id([stem if multi_file else "", record_id], seen_ids)
                ev = StandardEvent(
                    event_id=event_id,
                    gene_id=gene_id,
                    gene_symbol=gene_symbol,
                    event_type=event_type,
                    chromosome=chrom,
                    strand=strand,
                    genomic_coordinates=coords,
                    coordinate_system="source_native",
                    source_tool=source_id,
                    mean_psi_group1=m1,
                    mean_psi_group2=m2,
                    delta_psi=delta_psi,
                    p_value=p_val,
                    fdr=fdr,
                    psi_by_sample=psi_by_sample,
                    source_file=profile.name,
                    source_table_type=match.kind,
                )
                _add_background(ev)
        return background_events, significant_ids, list(samples_map.values()), total_tested, total_selected

    # Differential screening goal
    for profile, match in choices:
        stem = Path(profile.name).stem
        file_majiq_extras = majiq_extras_by_file.get(profile.name, {})
        for stat in _statistics(profile, match):
            total_tested += 1
            has_effect = stat.metric != "leafcutter_cluster_p_adjust"
            has_test = stat.metric != "leafcutter_intron_effect"
            if (has_effect and stat.delta_psi is None) or (has_test and stat.value is None):
                continue

            # Map source-native statistic into unified (delta_psi, p_value, fdr)
            delta_psi = stat.delta_psi
            if stat.metric == "voila_change_probability":
                fdr = round(max(0.0, 1.0 - float(stat.value)), 6) if stat.value is not None else None
                p_val = fdr
            elif stat.metric == "leafcutter_intron_effect":
                cluster_key = stat.record_id.split(":")[-1]
                fdr = lc_cluster_fdr.get(stat.record_id, lc_cluster_fdr.get(cluster_key))
                p_val = fdr
            else:
                p_val = stat.value
                fdr = stat.value

            is_sig = True
            if has_effect and (delta_psi is None or abs(delta_psi) < min_delta):
                is_sig = False
            if has_test:
                if stat.metric == "voila_change_probability":
                    if stat.value is None or stat.value < min_probability:
                        is_sig = False
                elif stat.value is None or stat.value > max_p:
                    is_sig = False

            gene_id, gene_symbol, event_type, chrom, strand, coords = _parse_external_record_meta(
                source_id, match.kind, stat.record_id, stat.feature
            )
            psi_by_sample: dict[str, float] = {}
            mean_psi_group1: float | None = None
            mean_psi_group2: float | None = None

            if source_id == "suppa2":
                if stat.record_id in suppa_ioe_map:
                    ioe_gene, ioe_seq = suppa_ioe_map[stat.record_id]
                    if ioe_gene:
                        gene_symbol = ioe_gene
                    if ioe_seq and not chrom:
                        chrom = ioe_seq
                if stat.record_id in suppa_psi_map:
                    psi_by_sample = dict(suppa_psi_map[stat.record_id])
                    mean_psi_group1, mean_psi_group2 = _compute_group_means(psi_by_sample, samples_map)
            elif source_id == "leafcutter":
                cluster_key = stat.record_id.split(":")[-1]
                mapped_gene = lc_cluster_gene.get(stat.record_id) or lc_cluster_gene.get(cluster_key)
                if mapped_gene:
                    gene_symbol = mapped_gene
                if stat.record_id in lc_counts_psi_map:
                    psi_by_sample = dict(lc_counts_psi_map[stat.record_id])
                    mean_psi_group1, mean_psi_group2 = _compute_group_means(psi_by_sample, samples_map)
            elif source_id == "majiq":
                extra = file_majiq_extras.get((stat.record_id, stat.feature))
                if extra is not None:
                    majiq_gene, group_psi = extra
                    if majiq_gene:
                        gene_symbol = majiq_gene
                    if group_psi:
                        psi_by_sample = dict(group_psi)
                        for grp in group_psi:
                            _register_sample(grp, grp)
                        group_values = list(group_psi.values())
                        if len(group_values) >= 2:
                            mean_psi_group1 = group_values[0]
                            mean_psi_group2 = group_values[1]
                        elif len(group_values) == 1:
                            mean_psi_group1 = group_values[0]

            event_id = _unique_event_id(
                [stem if multi_file else "", stat.comparison, stat.record_id, stat.feature],
                seen_ids,
            )
            ev = StandardEvent(
                event_id=event_id,
                gene_id=gene_id,
                gene_symbol=gene_symbol,
                event_type=event_type,
                chromosome=chrom,
                strand=strand,
                genomic_coordinates=coords,
                coordinate_system="source_native",
                source_tool=source_id,
                mean_psi_group1=mean_psi_group1,
                mean_psi_group2=mean_psi_group2,
                delta_psi=delta_psi,
                p_value=p_val,
                fdr=fdr,
                psi_by_sample=psi_by_sample,
                source_file=profile.name,
                source_table_type=match.kind,
                sample_groups=stat.comparison,
            )
            if is_sig:
                total_selected += 1
                if len(significant_events) < _MAX_SIGNIFICANT_STORE:
                    significant_events.append(ev)
                    significant_ids.add(ev.event_id)
            else:
                _add_background(ev)

    all_events = significant_events + background_events
    return all_events, significant_ids, list(samples_map.values()), total_tested, total_selected


_CLUSTER_ONLY_RE = re.compile(r"^(?:[^:\s]+:)?clu_\d+(?:_[+-])?$", re.IGNORECASE)


def _extract_enrichment_genes(events: Sequence[Any]) -> list[str]:
    """Extract deduplicated biological gene symbols/IDs, excluding LeafCutter cluster IDs."""
    genes: list[str] = []
    seen: set[str] = set()
    for ev in events:
        raw_sym = str(getattr(ev, "gene_symbol", "") or "").strip()
        raw_gid = str(getattr(ev, "gene_id", "") or "").strip()
        candidate_raw = raw_sym if raw_sym and raw_sym.lower() not in sources.MISSING_NUMBER else raw_gid
        if not candidate_raw:
            continue
        for token in re.split(r"[,;]", candidate_raw):
            gene = token.strip()
            if not gene or gene.lower() in sources.MISSING_NUMBER:
                continue
            if _CLUSTER_ONLY_RE.fullmatch(gene):
                continue
            if gene not in seen:
                seen.add(gene)
                genes.append(gene)
    return genes


def _run_coroutine_sync(coro: Any) -> Any:
    """Execute an async coroutine safely whether or not an event loop is already running."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=30)


def _run_external_enrichment(
    input_path: Path,
    events: Sequence[Any],
    settings: Any,
) -> list[Any]:
    """Run GO/KEGG/Reactome enrichment: local gene_annotation first, optional online fallback."""
    from epitoperank.analysis.enrichment import (
        EnrichmentResult,
        load_gene_annotation,
        run_enrichment,
    )
    from epitoperank.data.loader import ANNOTATION_FILENAMES, _find_file
    from epitoperank.peptide.compliance import is_offline_mode

    genes = _extract_enrichment_genes(events)
    if not genes:
        return []

    alpha = float(getattr(getattr(settings, "analysis", None), "enrichment_alpha", 0.05))
    if input_path.is_dir():
        ann_path = _find_file(input_path, ANNOTATION_FILENAMES)
        if ann_path is not None:
            try:
                annotations = load_gene_annotation(ann_path)
                return run_enrichment(genes, annotations, alpha=alpha)
            except Exception:
                return []

    if is_offline_mode() or len(genes) < 2:
        return []

    try:
        from epitoperank.skills.pathway_enrichment import PathwayEnrichmentSkill

        skill = PathwayEnrichmentSkill()
        skill_res = _run_coroutine_sync(
            skill.execute(
                genes=genes[:100],
                ontologies=["GO", "KEGG", "Reactome"],
                fdr_threshold=alpha,
                min_gene_count=2,
            )
        )
        if not skill_res or not getattr(skill_res, "success", False):
            return []
        raw_items = (getattr(skill_res, "data", None) or {}).get("results") or []
        converted: list[EnrichmentResult] = []
        for item in raw_items:
            if not isinstance(item, dict) or not item.get("term"):
                continue
            item_genes = item.get("genes") or ()
            converted.append(
                EnrichmentResult(
                    ontology=str(item.get("ontology") or "Pathway"),
                    term=str(item["term"]),
                    gene_count=int(item.get("gene_count") or len(item_genes)),
                    background_count=int(item.get("background_count") or 0),
                    fold_enrichment=float(item.get("fold_enrichment") or 1.0),
                    p_value=float(item.get("p_value") if item.get("p_value") is not None else 1.0),
                    fdr=float(item.get("fdr") if item.get("fdr") is not None else 1.0),
                    genes=tuple(str(g) for g in item_genes),
                )
            )
        return converted
    except Exception:
        return []


def materialize_external_project(
    input_path: str | Path,
    summary: dict[str, Any],
    settings: Any,
    *,
    project_name: str = "",
    query: str = "",
) -> dict[str, Any]:
    """Persist a non-rMATS source-native analysis into ProjectMemory with full
    workspace support (Dashboard, Explorer, Visualization, HTML/PDF Report, Project Detail).
    """
    from epitoperank.analysis import visualization
    from epitoperank.data.loader import Dataset
    from epitoperank.knowledge.rag import KnowledgeService
    from epitoperank.memory.project_memory import ProjectMemory
    from epitoperank.report.generator import ReportGenerator, build_interpretation
    from epitoperank.splicing.filtering import FilterReport
    from epitoperank.splicing.ranking import rank_candidates
    from epitoperank.tools.context import RunContext

    source_id = str(summary.get("source_id") or "")
    goal = str(summary.get("goal") or "differential")
    thresholds = summary.get("thresholds") or {}
    min_delta = float(thresholds.get("min_delta", settings.analysis.delta_psi_threshold))
    max_p = float(thresholds.get("max_p", settings.analysis.fdr_threshold))
    min_probability = float(thresholds.get("min_probability", 0.95))

    resolved_id, entries = _source_inputs(Path(input_path), source_id)
    choices = [(profile, match) for profile, match in entries if match.kind in sources.ANALYSIS_KINDS.get(goal, ())]
    if not choices:
        return {}

    metadata_by_sample = _load_external_samples(Path(input_path))
    events, significant_ids, samples, total_tested, total_selected = _collect_external_events(
        resolved_id,
        goal,
        choices,
        min_delta=min_delta,
        max_p=max_p,
        min_probability=min_probability,
        all_entries=entries,
        metadata_by_sample=metadata_by_sample,
    )
    significant_events = [ev for ev in events if ev.event_id in significant_ids]

    project_id = f"SPN-{uuid.uuid4().hex[:8].upper()}"
    first_stem = Path(choices[0][0].name).stem
    if first_stem.endswith(".dpsi") or first_stem.endswith(".psi"):
        first_stem = Path(first_stem).stem
    clean_name = (project_name or "").strip()[:120] or f"{resolved_id.upper()} · {first_stem}"
    clean_query = (query or "").strip() or f"{resolved_id.upper()} {goal}"

    memory = ProjectMemory(settings.paths.memory_db)
    memory.create_project(
        project_id,
        name=clean_name,
        query=clean_query,
        source_dir=str(input_path),
        source_format=resolved_id,
        species="",
    )
    if samples:
        memory.save_samples(project_id, samples)
    memory.save_events(project_id, events, significant_ids)

    ranking_pool = significant_events if significant_events else events[:200]
    candidates = rank_candidates(ranking_pool)[:100]
    memory.save_candidates(project_id, candidates)

    project_dir = Path(settings.paths.runtime_root) / "projects" / project_id
    figures_dir = project_dir / "figures"
    tables_dir = project_dir / "tables"
    figures_dir.mkdir(parents=True, exist_ok=True)
    tables_dir.mkdir(parents=True, exist_ok=True)

    # Record effective filter thresholds so lazy figure rebuilds use them
    uses_voila_prob = any(match.kind in {"voila_dpsi", "voila_dpsi_legacy"} for _, match in choices)
    effective_fdr = round(1.0 - min_probability, 6) if uses_voila_prob else max_p
    (project_dir / "agent_state.json").write_text(
        json.dumps(
            {
                "source_format": resolved_id,
                "goal": goal,
                "facts": {"filtered_with": {"fdr": effective_fdr, "delta_psi": min_delta}},
                "params": {"fdr": effective_fdr, "delta_psi": min_delta},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # Copy source-native TSV into project tables/ so export & ZIP include it
    raw_native_dir = str(summary.get("output_dir") or "").strip()
    if raw_native_dir:
        native_dir = Path(raw_native_dir)
        native_tsv = native_dir / "results.tsv"
        native_html = native_dir / "report.html"
        if native_tsv.is_file():
            dst_tsv = tables_dir / "results.tsv"
            shutil.copy2(native_tsv, dst_tsv)
            memory.save_artifact(project_id, "source_native:tsv", dst_tsv)
        if native_html.is_file():
            memory.save_artifact(project_id, "source_native:html", native_html)

    # Run functional enrichment (local gene_annotation.tsv first, online fallback when permitted)
    enrichment_pool = significant_events if significant_events else events[:200]
    enrichment_results = _run_external_enrichment(Path(input_path), enrichment_pool, settings)
    if enrichment_results:
        memory.save_enrichment(project_id, enrichment_results)

    # Generate standard figures (volcano, event_type_counts, candidate_ranking, enrichment, etc.)
    figures = visualization.generate_all_figures(
        events,
        samples,
        candidates,
        enrichment_results,
        figures_dir,
        fdr_threshold=effective_fdr,
        delta_psi_threshold=min_delta,
    )
    for fig in figures:
        memory.save_artifact(project_id, f"figure:{fig.name}", fig.png_path)

    # Build RunContext and generate full HTML + PDF scientific reports
    dataset = Dataset(
        name=clean_name,
        source_dir=Path(input_path),
        source_format=resolved_id,
        events=events,
        samples=samples,
    )
    filter_report = FilterReport(
        input_count=total_tested,
        output_count=total_selected,
        fdr_threshold=effective_fdr,
        delta_psi_threshold=min_delta,
        min_support_reads=0,
        min_valid_samples=0,
        excluded={"below_threshold": max(0, total_tested - total_selected)},
    )
    knowledge = KnowledgeService(store_path=settings.paths.literature_db, enable_pubmed=False)
    context = RunContext(
        project_id=project_id,
        query=clean_query,
        dataset=dataset,
        settings=settings,
        memory=memory,
        knowledge=knowledge,
        output_dir=project_dir,
        filter_report=filter_report,
        significant_events=significant_events,
        candidates=candidates,
        enrichment=enrichment_results,
        figures=figures,
        evidence={},
    )
    file_names = ", ".join(profile.name for profile, _ in choices)
    context.log("IngestAgent", "detect_source", "ok", f"source={resolved_id}, goal={goal}, files={file_names}")
    context.log(
        "StatisticsAgent",
        "screen_events",
        "ok",
        f"tested={total_tested}, selected={total_selected}, stored={len(events)} "
        f"(|dPSI|>={min_delta}, p/FDR<={effective_fdr})",
    )
    context.log("RankingAgent", "rank_candidates", "ok", f"ranked={len(candidates)} candidates")
    context.log("VisualizationAgent", "generate_figures", "ok", f"generated={len(figures)} standard figures")

    report_paths = ReportGenerator(context).generate(str(project_dir), formats=("html", "pdf"))
    for fmt, path in report_paths.items():
        memory.save_artifact(project_id, f"report:{fmt}", path)
    context.log("ReportAgent", "generate_report", "ok", f"formats={','.join(sorted(report_paths))}")
    memory.save_interpretation(project_id, "InterpreterAgent", build_interpretation(context))

    return {
        "project_id": project_id,
        "project_name": clean_name,
        "event_count": len(events),
        "significant_count": len(significant_ids),
        "candidate_count": len(candidates),
        "total_tested": total_tested,
        "total_selected": total_selected,
    }
