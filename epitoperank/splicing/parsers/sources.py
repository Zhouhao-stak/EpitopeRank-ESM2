"""Deterministic recognition of source-native splicing tables."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Protocol, Sequence

from epitoperank.splicing.schema import CORE_EVENT_FIELDS

from .rmats_source import detect_table


GOALS = ("browse", "differential", "sample_psi", "enrichment", "candidate_peptides", "direct_peptide")
DIRECT_PEPTIDE = ("Use the existing Peptide Prediction workflow with peptide sequences, HLA alleles "
                  "and an available predictor. Splicing files are optional.")


class Profile(Protocol):
    path: Path
    name: str
    supported: bool
    headers: list[str]
    header_row: int
    source_rows: list[list[str]]
    declared_version: str
    error: str
    sample_complete: bool


@dataclass(frozen=True)
class Match:
    kind: str
    evidence: str
    unit: str
    statistic: str = ""
    id_column: int = 0
    comparisons: tuple[str, ...] = ()


SUPPA_ID = re.compile(r"[^;\s]+;(?:SE|SS|MX|RI|FL|AF|AL|A3|A5):[^:\s]+:(?:\d+-\d+:)+[+-]")
SUPPA_ISOFORM_ID = re.compile(r"[^;:\s]+;[^;:\s]+")
INTRON_ID = re.compile(r"[^:\s]+:\d+:\d+:clu_\d+(?:_[+-])?")
CLUSTER_ID = re.compile(r"[^:\s]+:clu_\d+(?:_[+-])?")
VOILA_ID = re.compile(r".+:(?:[stu]:-?\d+--?\d+|-?\d+--?\d+:(?:source|target|unknown))")
VOILA_MODULE_ID = re.compile(r".+_\d+")


def _suffix(path: Path) -> str:
    return Path(path.stem).suffix.lower() if path.suffix.lower() == ".gz" else path.suffix.lower()


def _ids_match(profile: Profile, pattern: re.Pattern[str], index: int = 0) -> bool:
    return bool(profile.source_rows) and all(
        len(row) > index and pattern.fullmatch(row[index].strip()) for row in profile.source_rows
    )


def is_headerless_suppa(rows: Sequence[list[str]], suffix: str) -> bool:
    """Recognize the official headerless event/ΔPSI/p-value layout."""
    if not rows or suffix != ".dpsi":
        return False
    width = len(rows[0])
    return width >= 3 and width % 2 == 1 and all(
        len(row) == width and (SUPPA_ID.fullmatch(row[0]) or SUPPA_ISOFORM_ID.fullmatch(row[0]))
        and all(_number_or_missing(cell, -1 if index % 2 == 0 else 0, 1)
                for index, cell in enumerate(row[1:])) for row in rows
    )


def _suppa(profile: Profile, columns: list[str]) -> Match | None:
    if columns in (
        ["seqname", "gene_id", "event_id", "alternative_transcripts", "total_transcripts"],
        ["seqname", "gene_id", "event_id", "inclusion_transcripts", "total_transcripts"],
    ):
        return Match("ioe", "IOE transcript-membership header", "local event", id_column=2)
    if len(columns) >= 3 and columns[0] in {"event_id", "column_1"}:
        comparisons = {name[:-5] for name in columns[1:] if name.endswith("_dpsi")}
        p_values = {name[:-6] for name in columns[1:] if name.endswith("_p-val")}
        if comparisons and comparisons == p_values and len(columns) == 2 * len(comparisons) + 1:
            isoform = _ids_match(profile, SUPPA_ISOFORM_ID)
            if profile.header_row < 0:
                return Match("isoform_dpsi" if isoform else "dpsi",
                             "Headerless ΔPSI/p-val pairs numbered by position",
                             "transcript isoform" if isoform else "local event",
                             "ΔPSI and upstream p-val; comparison names were not supplied")
            return Match("isoform_dpsi" if isoform else "dpsi",
                         "Paired <comparison>_dPSI and <comparison>_p-val fields",
                         "transcript isoform" if isoform else "local event",
                         "ΔPSI and upstream p-val; correction depends on the SUPPA run options",
                         comparisons=tuple(header[:-5] for header in profile.headers if header.lower().endswith("_dpsi")))
    if (len(columns) >= 2 and columns[0] in {"event_id", "column_1"}
            and _ids_match(profile, SUPPA_ID)
            and (_suffix(profile.path) == ".psi" or all(
                all(_number_or_missing(cell, 0, 1) for cell in row[1:]) for row in profile.source_rows
            ))):
        return Match("psi", "SUPPA local event IDs and sample columns in a PSI result", "local event",
                     "Sample-level PSI")
    return None


def _majiq(profile: Profile, columns: list[str]) -> Match | None:
    if {"module_id", "gene_id", "lsv_id", "module_event_combination"}.issubset(columns):
        return Match("voila_modules", "VOILA modulize summary fields", "splicing module",
                     "Module summaries and LSV membership", columns.index("module_id"))
    if {"lsv id", "gene id", "junctions coords", "lsv type",
        "e(dpsi) per lsv junction"}.issubset(columns):
        return Match("voila_dpsi_legacy", "VOILA legacy named fields with per-junction ΔPSI",
                     "LSV/junction", "Posterior change probability, distinct from FDR", columns.index("lsv id"))
    required = {"lsv_id", "gene_id", "junctions_coords", "lsv_type"}
    if required.issubset(columns):
        index = columns.index("lsv_id")
        if (any(name.endswith("_median_psi") for name in columns)
                and any(name.rsplit(" ", 1)[-1] in HET_TESTS for name in columns)):
            return Match("voila_het", "VOILA HET fields with group medians and comparison tests",
                         "LSV/junction", "Group median PSI and HET test statistics as exported", index)
        if {"mean_dpsi_per_lsv_junction", "probability_changing"}.issubset(columns):
            return Match("voila_dpsi", "VOILA LSV, junction, ΔPSI and probability columns", "LSV/junction",
                         "Posterior probability of change at the configured threshold, distinct from FDR", index,
                         tuple(header[:-9] for header in profile.headers if header.lower().endswith("_mean_psi")))
        if {"mean_psi_per_lsv_junction", "stdev_psi_per_lsv_junction"}.issubset(columns):
            return Match("voila_psi", "VOILA LSV, junction, mean PSI and standard deviation columns",
                         "LSV/junction", "Posterior mean and standard deviation of PSI", index)
    return None


def _leafcutter(profile: Profile, columns: list[str]) -> Match | None:
    if {"cluster", "status", "loglr", "df", "p", "p.adjust"}.issubset(columns):
        return Match("cluster_significance", "LeafCutter cluster test header", "intron cluster",
                     "Cluster-level likelihood-ratio p-value and BH-adjusted p.adjust", columns.index("cluster"))
    if {"intron", "baseline", "perturbed", "deltapsi"}.issubset(columns):
        return Match("effect_sizes", "LeafCutter per-intron effect header", "intron within cluster",
                     "Per-intron perturbed − baseline ΔPSI", columns.index("intron"))
    effect_groups = {column.removeprefix("deltapsi_") for column in columns if column.startswith("deltapsi_")}
    psi_groups = {column.removeprefix("psi_") for column in columns if column.startswith("psi_")}
    if "intron" in columns and len(psi_groups) >= 2 and effect_groups & psi_groups:
        return Match("effect_sizes", "LeafCutter group-specific PSI and intron effect fields",
                     "intron within cluster", "Per-intron fitted group PSI and ΔPSI", columns.index("intron"))
    if len(columns) >= 2 and _ids_match(profile, INTRON_ID) and (
        columns[0] in {"chrom", "column_1"}
    ):
        if all(len(row) == len(columns) and all(re.fullmatch(r"\d+|\d+/\d+", cell) for cell in row[1:])
               for row in profile.source_rows):
            return Match("counts", "LeafCutter intron keys and per-sample counts or count ratios", "intron within cluster",
                         "Counts or inclusion/cluster-total ratios as exported")
    return None


def _rmats(profile: Profile, columns: list[str]) -> Match | None:
    result = detect_table(columns, profile.path)
    if result:
        event_type, count_mode = result
        return Match(count_mode, f"rMATS counting columns; event type {event_type}", "rMATS event",
                     "IncLevelDifference is mean group 1 − mean group 2",
                     columns.index("id") if "id" in columns else 0)
    return None


EXTERNAL = {
    "suppa2": ("SUPPA2 event and isoform layouts", _suppa),
    "majiq": ("VOILA PSI/ΔPSI, HET and module summaries", _majiq),
    "leafcutter": ("LeafCutter count and effect layouts", _leafcutter),
}

FORMAT_HINTS = {
    "suppa2": {".psi", ".dpsi", ".ioe"},
    "majiq": {".voila", ".majiq"},
    "leafcutter": set(),
}
EXTERNAL_SUFFIXES = set().union(*FORMAT_HINTS.values())
DETECTORS = {"rmats": _rmats, **{source: spec[1] for source, spec in EXTERNAL.items()}}
HET_TESTS = {"infoscore", "tnom", "ttest", "wilcoxon"}
ANALYSIS_KINDS = {
    "differential": {"dpsi", "isoform_dpsi", "cluster_significance", "effect_sizes",
                     "voila_dpsi", "voila_dpsi_legacy", "voila_het"},
    "sample_psi": {"psi", "counts", "voila_psi", "voila_het"},
}


def _file_issue(code: str, message: str, name: str = "", severity: str = "warning") -> dict:
    return {"code": code, "message": message, "file": name, "severity": severity}


def identify(
    profiles: Sequence[Profile], legacy_source: str = "", legacy_files: Sequence[str] = (),
) -> tuple[dict, list[dict]]:
    matches: dict[str, list[tuple[Profile, Match]]] = {}
    hints: dict[str, list[str]] = {}
    issues: list[dict] = []
    for profile in profiles:
        suffix = _suffix(profile.path)
        columns = [header.lower() for header in profile.headers]
        if profile.error:
            issues.append(_file_issue("unreadable_file", profile.error, profile.name, "error"))
        if profile.supported and set(map(str.lower, CORE_EVENT_FIELDS)).issubset(columns):
            matches.setdefault("standard", []).append(
                (profile, Match("standard", "Internal AS_event_master schema", "standard event"))
            )
            continue
        for source, detect in DETECTORS.items():
            match = detect(profile, columns) if profile.supported else None
            if match:
                matches.setdefault(source, []).append((profile, match))
            elif (suffix in FORMAT_HINTS.get(source, ()) or (
                source == "leafcutter" and profile.path.name.lower().removesuffix(".gz").endswith(
                    ("_cluster_significance.txt", "_effect_sizes.txt", "_perind.counts.txt")
                )
            )):
                hints.setdefault(source, []).append(profile.name)
    # The BGI adapter validates the vendor layout. Its PSI files can also carry rMATS column names.
    if legacy_source == "bgi":
        bgi_files = set(legacy_files)
        matches["bgi"] = [
            (profile, Match("bgi_single_sample", "BGI vendor header validated by the original adapter",
                            "rMATS event", "Per-sample PSI"))
            for profile in profiles if profile.name in bgi_files
        ]
        if "rmats" in matches:
            remaining = [(profile, match) for profile, match in matches["rmats"] if profile.name not in bgi_files]
            if remaining:
                matches["rmats"] = remaining
            else:
                del matches["rmats"]
    elif legacy_source:
        matches.setdefault(legacy_source, [])
    candidates = []
    for source in dict.fromkeys([*matches, *hints]):
        entries = matches.get(source, [])
        candidates.append({
            "source_id": source,
            "layout": EXTERNAL[source][0] if source in EXTERNAL else None,
            "confidence": "high" if entries or source == legacy_source else "medium",
            "files": [dict(asdict(match), file=profile.name, declared_version=profile.declared_version or None)
                      for profile, match in entries],
            "unverified_files": hints.get(source, []),
        })
    return {"matches": matches, "candidates": candidates}, issues


def external_inputs(detection: dict) -> bool:
    return any(candidate["source_id"] in EXTERNAL for candidate in detection["candidates"])


def capability(status: str, code: str, message: str) -> dict:
    return {"status": status, "code": code, "message": message}


def _number_or_missing(value: str, minimum: float, maximum: float) -> bool:
    if value.lower() in MISSING_NUMBER:
        return True
    try:
        return minimum <= float(value) <= maximum
    except ValueError:
        return False


MISSING_NUMBER = {"", "na", "nan", "."}


def _valid_voila_vectors(profile: Profile, kind: str) -> bool:
    columns = [header.lower() for header in profile.headers]
    junction_column = columns.index("junctions coords" if kind == "voila_dpsi_legacy" else "junctions_coords")
    metrics = [
        (index, -1 if name in {"mean_dpsi_per_lsv_junction", "e(dpsi) per lsv junction"} else 0)
        for index, name in enumerate(columns)
        if name in {"mean_dpsi_per_lsv_junction", "e(dpsi) per lsv junction", "probability_changing",
                    "probability_non_changing", "mean_psi_per_lsv_junction", "stdev_psi_per_lsv_junction"}
        or name.startswith("p(|dpsi|") or name.endswith("_mean_psi")
    ]
    for row in profile.source_rows:
        width = len(row[junction_column].split(";"))
        for index, minimum in metrics:
            cell = row[index]
            if cell.lower() in MISSING_NUMBER:
                continue
            values = cell.split(";")
            if len(values) != width or not all(_number_or_missing(value, minimum, 1) for value in values):
                return False
    return True


def external_inspection(
    source: str, entries: Sequence[tuple[Profile, Match]], profiles: Sequence[Profile],
) -> tuple[dict, list[dict], dict]:
    kinds = {match.kind for _, match in entries}
    issues: list[dict] = []
    tables = {}
    for profile, match in entries:
        rows = profile.source_rows
        if match.kind == "voila_dpsi_legacy":
            # Older VOILA exports may omit the optional annotation fields at the end of a row.
            optional_tail = {"exons alternative start", "exons alternative end", "ir coords", "voila link"}
            rows = [row + [""] * (len(profile.headers) - len(row))
                    if all(header.lower() in optional_tail for header in profile.headers[len(row):])
                    else row for row in rows]
        pattern = {
            "suppa2": SUPPA_ISOFORM_ID if match.kind == "isoform_dpsi" else SUPPA_ID,
            "majiq": VOILA_MODULE_ID if match.kind == "voila_modules" else VOILA_ID,
            "leafcutter": CLUSTER_ID if match.kind == "cluster_significance" else INTRON_ID,
        }[source]
        if not _ids_match(profile, pattern, match.id_column):
            issues.append(_file_issue("invalid_or_missing_ids", "Missing or unexpected record IDs in the preview.",
                                      profile.name, "error"))
            continue
        ids = [row[match.id_column] for row in profile.source_rows]
        if len(set(ids)) != len(ids):
            issues.append(_file_issue("duplicate_ids", "Duplicate record IDs in the preview.", profile.name, "error"))
        elif any(len(row) != len(profile.headers) for row in rows):
            issues.append(_file_issue("row_width", "Record width differs from its header.", profile.name, "error"))
        elif match.kind in {"psi", "dpsi", "isoform_dpsi"} and any(
            not _number_or_missing(cell, -1 if header.lower().endswith("_dpsi") else 0, 1)
            for row in profile.source_rows for header, cell in zip(profile.headers[1:], row[1:])
        ):
            issues.append(_file_issue("invalid_metric", "PSI, ΔPSI or p-val falls outside its expected range.",
                                      profile.name, "error"))
        elif match.kind in {"voila_psi", "voila_dpsi", "voila_dpsi_legacy"} and not _valid_voila_vectors(profile, match.kind):
            issues.append(_file_issue("invalid_voila_vector",
                                      "VOILA statistics must match the number of junctions and their expected ranges.",
                                      profile.name, "error"))
        else:
            tables[profile.name] = {"headers": profile.headers, "rows": rows}

    if source == "suppa2":
        definitions = [profile for profile, match in entries if match.kind == "ioe"]
        if definitions and all(profile.sample_complete for profile in definitions):
            defined = {row[2] for profile in definitions for row in profile.source_rows if len(row) > 2}
            for profile, match in entries:
                if match.kind in {"psi", "dpsi"} and any(row[0] not in defined for row in profile.source_rows):
                    issues.append(_file_issue("event_ids_unmatched", "Some sampled result events are absent from the supplied IOE.",
                                              profile.name))
    if source == "leafcutter":
        tests = [(profile, match) for profile, match in entries if match.kind == "cluster_significance"]
        if tests and all(profile.sample_complete for profile, _ in tests):
            clusters = {row[match.id_column] for profile, match in tests
                        if profile.name in tables for row in profile.source_rows}
            for profile, match in entries:
                if match.kind == "effect_sizes" and profile.name in tables and any(
                    ":".join((parts[0], parts[3])) not in clusters
                    for row in profile.source_rows for parts in [row[match.id_column].split(":")]
                ):
                    issues.append(dict(_file_issue("cluster_ids_unmatched", "Some sampled introns lack a supplied cluster test.",
                                                   profile.name), goal="differential"))
    matrices = [profile for profile, match in entries if match.kind in {"psi", "counts"}]
    if matrices:
        metadata = next((profile for profile in profiles
                         if {"sample_id", "group"}.issubset(profile.headers)), None)
        if not metadata or not metadata.source_rows:
            issues.append(dict(_file_issue("sample_groups_missing", "Supply a sample_id/group metadata table."),
                               goal="sample_psi"))
        elif metadata.sample_complete:
            index = metadata.headers.index("sample_id")
            group_index = metadata.headers.index("group")
            assigned = {row[index] for row in metadata.source_rows if len(row) > max(index, group_index)
                        and row[group_index]}
            for profile in matrices:
                if set(profile.headers[1:]) - assigned:
                    issues.append(dict(_file_issue("sample_ids_unmatched", "Matrix columns lack matching sample groups.",
                                                   profile.name), goal="sample_psi"))

    needs = {
        "suppa2": {
            "differential": [({"dpsi", "isoform_dpsi"}, "suppa_dpsi", "Provide the .dpsi comparison and its run options.")],
            "sample_psi": [({"psi"}, "suppa_psi", "Provide the sample-level .psi file and sample-to-group metadata.")],
            "enrichment": [({"ioe"}, "suppa_ioe", "Provide the matching .ioe gene mapping and an enrichment background.")],
        },
        "majiq": {
            "differential": [({"voila_dpsi", "voila_dpsi_legacy", "voila_het"}, "voila_dpsi",
                              "Export a ΔPSI or HET TSV with the comparison details.")],
            "sample_psi": [(set(), "voila_sample_psi", "Provide per-experiment PSI and experiment-to-group metadata.")],
        },
        "leafcutter": {
            "differential": [
                ({"cluster_significance"}, "leaf_cluster", "Provide the cluster-significance result."),
                ({"effect_sizes"}, "leaf_effects", "Provide the matching per-intron effect sizes and group order."),
            ],
            "sample_psi": [({"counts"}, "leaf_counts", "Provide per-sample intron counts and sample-to-group metadata.")],
            "enrichment": [(set(), "leaf_genes", "Provide a validated cluster-to-gene mapping and enrichment background.")],
        },
    }
    for goal, requirements in needs[source].items():
        for acceptable, code, message in requirements:
            if not acceptable.intersection(kinds):
                issues.append(dict(_file_issue(code, message), goal=goal))
    capabilities = {
        goal: capability("unsupported", "analysis_adapter_unvalidated",
                         "This source can be reviewed in its original format. Downstream analysis awaits a validated adapter.")
        for goal in GOALS if goal not in {"browse", "direct_peptide"}
    }
    capabilities["browse"] = (
        capability("available", "raw_preview", "Review source headers and sampled records in their original format.")
        if tables and not any(issue["severity"] == "error" for issue in issues)
        else capability("needs_input", "readable_export_required", "Provide a readable export with the expected IDs and columns.")
    )
    for goal, analyzable in ANALYSIS_KINDS.items():
        if any(match.kind in analyzable and profile.name in tables for profile, match in entries):
            capabilities[goal] = capability(
                "available", "source_analysis",
                "Run the analysis using the source's original statistics and measurement units."
            )
        elif analyzable.intersection(kinds):
            capabilities[goal] = capability("needs_input", "readable_export_required",
                                            "Supply valid records for the selected source-native analysis.")
    has_annotation = any(
        {"gene_id", "gene_symbol"}.intersection(h.lower() for h in profile.headers)
        and any(h.lower().startswith(("go_", "kegg_", "reactome_")) for h in profile.headers)
        for profile in profiles
    )
    has_gene_mapping = (
        (source == "suppa2" and any(match.kind in {"dpsi", "isoform_dpsi", "ioe"} and profile.name in tables for profile, match in entries))
        or (source == "majiq" and any(profile.name in tables for profile, _ in entries))
        or (source == "leafcutter" and any(
            match.kind == "cluster_significance" and profile.name in tables
            and "genes" in {h.lower() for h in profile.headers}
            for profile, match in entries
        ))
    )
    if tables and (has_gene_mapping or has_annotation):
        capabilities["enrichment"] = capability(
            "available",
            "source_enrichment",
            "Run GO/KEGG/Reactome enrichment using gene_annotation.tsv or online pathway databases.",
        )
    return capabilities, issues, tables
