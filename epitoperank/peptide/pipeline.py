"""End-to-end peptide prediction pipeline.

Inputs can be either

* splicing events plus an externally reconstructed CDS table
  (``event_id, reference_cds, altered_cds, junction_nt``) — the same contract
  as the neoantigen module, or
* an existing peptide table / FASTA, when peptides were generated elsewhere.

The pipeline never reconstructs ORFs from coordinates.  It translates only the
supplied frame-correct CDS, keeps peptides that cross the novel junction, and
records every assumption in ``manifest.json``.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Sequence

from epitoperank.neoantigen import (CDS_FIELDS, CODONS, _resolve_column_index,
                                   canonical_cds_fields, decode_table_text,
                                   detect_column_map, junction_peptides,
                                   sniff_delimiter, translate)
from epitoperank.neoantigen_evidence import assess_nmd

from . import esm2_client, properties
from .binding_tiers import classify as classify_binding_rank
from .compliance import (
    ERR_OFFLINE_BLOCKED,
    InsecureTransportError,
    OfflineModeError,
    is_offline_mode,
)
from .filters import SelfFilterResult, scan_proteomes
from .hla import HlaAllele, parse_panel, split_by_class
from .iedb import DEFAULT_METHODS, IedbClient, IedbError, METHODS
from .immunopeptidome import filter_peptides as filter_normal_ligandome
from . import remote_predictor
from .scoring import (
    DEFAULT_WEIGHTS,
    dedupe_by_overlap_group,
    describe as describe_scoring,
    overlap_group_for,
    rank as rank_rows,
    rank_by_mhc_class,
)
from .sequences import MHC_I_LENGTHS, file_sha256, normalize_peptide, unique

PEPTIDE_FIELDS = [
    "event_id", "source_table_type", "ijc_sjc_summary", "sample_groups",
    "gene_id", "gene_symbol", "event_type",
    "chromosome", "strand", "genomic_coordinates", "coordinate_system",
    "genome_build", "gtf_version",
    "fdr", "delta_psi",
    "peptide", "length", "mhc_class", "start_aa", "junction_nt", "junction_aa",
    "crosses_novel_junction", "origin_region",
    "transcript_id", "orf_source", "frame_status", "premature_stop", "nmd_risk",
    "isoform_ambiguity_count",
    "molecular_weight_da", "isoelectric_point", "net_charge_ph7", "gravy",
    "aromaticity", "aliphatic_index", "hydrophobic_fraction", "shannon_entropy",
    "low_complexity", "immunogenicity_score", "p2", "p_omega", "p1",
    "self_hit", "self_hit_proteins", "novelty_status",
    "immunopeptidome_status", "immunopeptidome_hit", "immunopeptidome_hla",
    "immunopeptidome_tissues", "immunopeptidome_sources", "immunopeptidome_evidence",
]
PREDICTION_FIELDS = [
    "peptide", "allele", "mhc_class", "method", "method_label", "overlap_group",
    "score", "percentile_rank", "core", "proteasome_score", "tap_score",
    "total_score", "processing_score", "mhcnp_probability", "source",
    "request_id", "raw_json",
]
RANKED_FIELDS = [
    "rank", "class_rank", "mhc_class", "peptide", "length", "start_aa",
    "junction_nt", "junction_aa", "crosses_novel_junction", "origin_region",
    "event_id", "source_table_type", "ijc_sjc_summary", "sample_groups",
    "gene_symbol", "event_type", "chromosome", "strand",
    "genomic_coordinates", "coordinate_system", "genome_build", "gtf_version",
    "transcript_id", "frame_status", "premature_stop", "isoform_ambiguity_count",
    "fdr", "delta_psi", "best_allele", "percentile_rank", "binding_tier",
    "binding_overlap_group", "mhc_class2_allele", "mhc_class2_percentile",
    "processing_total_score", "immunogenicity_score",
    "esm2_status", "esm2_v4_score", "bigmhc_im_score", "esm2_immunogenicity",
    "esm2_fusion_score", "esm2_fusion_tier", "evidence_tier",
    "composite_score", "components_used", "overlap_groups_used",
    "self_hit", "novelty_status", "low_complexity", "nmd_risk",
    "immunopeptidome_status", "immunopeptidome_tissues",
]

LIMITATIONS = [
    "候选肽来自上游提供的 frame-correct 参考/异常 CDS；平台不从剪接坐标重建 ORF。",
    "MHC 结合预测不等于抗原呈递、不等于免疫原性、不等于临床有效性。",
    "IEDB 输出的是 percentile rank（百分位排名），不是实测亲和力 Kd。",
    "novelty 只在所提供的正常蛋白序列范围内成立，缺失不代表肿瘤特异。",
    "MHC-II 预测使用含侧翼序列的窗口，模型报告的是 9-mer core 的排名。",
    "缺少 HLA 免疫肽组质谱与实验验证时，不能声称肽被呈递或具有免疫原性。",
    "正常 HLA 配体组过滤只覆盖被质谱检出过的肽段：未命中不等于不被呈递，"
    "且过滤强度取决于参考库的组织覆盖度与 HLA 分型深度。",
    "复现率与表达量仅作为排序权重，未设为硬门槛。",
]


@dataclass
class PeptideOptions:
    """Everything that influences a peptide run (serialised into the manifest)."""

    alleles: list[str] = field(default_factory=list)
    mhc_class: str = "both"  # class1 | class2 | both
    predictor: str = "auto_local"  # auto_local | local | auto | iedb | none
    methods: dict[int, str] = field(default_factory=lambda: dict(DEFAULT_METHODS))
    processing: bool = True
    stability: bool = False
    mhcnp: bool = False
    lookup_epitopes: bool = False
    self_fastas: list[str] = field(default_factory=list)
    # 正常组织 HLA 配体组（immunopeptidome）参考表；与 GTEx 表达过滤构成双重生物学过滤。
    ligandome_tables: list[str] = field(default_factory=list)
    ligandome_mode: str = "any_allele"  # any_allele | same_allele
    lengths: tuple[int, ...] = MHC_I_LENGTHS
    class2_window: int = 15
    max_predictions: int = 2000
    max_lookup: int = 25
    cache: bool = True
    cache_dir: str | None = None

    def as_dict(self) -> dict[str, object]:
        """把运行参数序列化为字典，写入 manifest 以便复现。"""
        return {
            "alleles": list(self.alleles),
            "mhc_class": self.mhc_class,
            "predictor": self.predictor,
            "methods": {str(key): value for key, value in self.methods.items()},
            "processing": self.processing,
            "stability": self.stability,
            "mhcnp": self.mhcnp,
            "lookup_epitopes": self.lookup_epitopes,
            "self_fastas": list(self.self_fastas),
            "ligandome_tables": list(self.ligandome_tables),
            "ligandome_mode": self.ligandome_mode,
            "lengths": list(self.lengths),
            "class2_window": self.class2_window,
            "max_predictions": self.max_predictions,
            "max_lookup": self.max_lookup,
            "cache": self.cache,
        }

    def validate(self) -> None:
        """校验 MHC 类别、预测器、II 类窗口与等位基因名，非法时抛 ValueError。"""
        if self.mhc_class not in {"class1", "class2", "both"}:
            raise ValueError("mhc_class must be class1, class2 or both")
        if self.predictor not in {"auto_local", "iedb", "local", "auto", "none"}:
            raise ValueError("predictor must be auto_local, local, auto, iedb or none")
        if not self.lengths or any(
            int(item) < 8 or int(item) > 25 for item in self.lengths
        ):
            raise ValueError(
                "lengths must be within 8-25 (MHC-I 8-11, MHC-II 12-25)"
            )
        if not 11 <= int(self.class2_window) <= 30:
            raise ValueError("class2_window must be 11-30")
        if self.ligandome_mode not in {"any_allele", "same_allele"}:
            raise ValueError("ligandome_mode must be any_allele or same_allele")
        if self.alleles:
            parse_panel(self.alleles, allow_mixed_classes=self.mhc_class == "both")
        elif self.predictor != "none":
            raise ValueError("provide at least one HLA allele for prediction")


def _now() -> str:
    """当前 UTC 时间（秒级 ISO 字符串），用作运行时间戳。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: object) -> object:
    """去除字符串首尾空白，其他类型原样返回。"""
    if isinstance(value, str):
        return value.strip()
    return value


def _float_or_none(value: object) -> float | None:
    """把输入转为浮点数，无法转换或为 NaN 时返回 None。"""
    try:
        result = float(str(value))
    except (TypeError, ValueError):
        return None
    return result if result == result else None


# ----------------------------------------------------------------------
# Candidate collection
# ----------------------------------------------------------------------
def _event_metadata(event: object, default_sample_groups: str = "") -> dict[str, object]:
    """从剪接事件对象上提取 6 类溯源中的事件/坐标/样本组字段。"""
    inc = getattr(event, "inclusion_reads", None)
    exc = getattr(event, "exclusion_reads", None)
    ijc_sjc = getattr(event, "ijc_sjc_summary", "") or ""
    if not ijc_sjc and (inc is not None or exc is not None):
        ijc_sjc = f"IJC={inc if inc is not None else 0};SJC={exc if exc is not None else 0}"
    return {
        "event_id": getattr(event, "event_id", "") or "",
        "source_table_type": getattr(event, "source_table_type", "") or getattr(event, "source_tool", "") or "",
        "ijc_sjc_summary": ijc_sjc,
        "sample_groups": getattr(event, "sample_groups", "") or default_sample_groups,
        "gene_id": getattr(event, "gene_id", "") or "",
        "gene_symbol": getattr(event, "gene_symbol", "") or "",
        "event_type": getattr(event, "event_type", "") or "",
        "chromosome": getattr(event, "chromosome", "") or "",
        "strand": getattr(event, "strand", "") or "",
        "genomic_coordinates": getattr(event, "genomic_coordinates", "") or "",
        "coordinate_system": getattr(event, "coordinate_system", "") or "",
        "fdr": getattr(event, "fdr", None),
        "delta_psi": getattr(event, "delta_psi", None),
    }


# 中文备注：肽预测：辅助处理上下文（参数：protein、start、length、window）
def _context(protein: str, start: int, length: int, window: int) -> str:
    """Centre a class-II window on the peptide, clamped to the protein."""
    if len(protein) <= window:
        return protein
    midpoint = start + length // 2
    left = max(0, midpoint - window // 2)
    right = min(len(protein), left + window)
    left = max(0, right - window)
    return protein[left:right]
# 中文维护说明：处理 _nmd_flag；输入参数：altered_cds、declared_stop、last_junction_nt；具体约束见函数体及原有文档。
def _nmd_flag(altered_cds: str, declared_stop: str, last_junction_nt: str) -> tuple[str, str]:
    """Infer premature stop and heuristic NMD risk (never claims experimental NMD)."""
    cds = altered_cds.strip().upper().replace("U", "T")
    stops = [idx for idx in range(0, len(cds) - (len(cds) % 3), 3) if CODONS.get(cds[idx:idx + 3]) == "*"]
    internal_stop = bool(stops and stops[0] < len(cds) - 3)
    declared = declared_stop.strip().lower()
    if declared in {"yes", "true", "1"}:
        premature = "yes"
    elif declared in {"no", "false", "0"} and not internal_stop:
        premature = "no"
    else:
        premature = "yes" if internal_stop else "no"
    if premature != "yes":
        return premature, "none"
    if last_junction_nt.strip():
        try:
            verdict = assess_nmd(cds, "yes", last_junction_nt.strip())
            status = str(verdict.get("status") or "unknown")
            if status in {"candidate", "not_predicted"}:
                return premature, status
        except ValueError:
            pass
    return premature, "possible"


# 中文备注：肽预测：辅助处理候选CDS（参数：input_dir、cds_table、lengths、class2_window）
def candidates_from_cds(input_dir: str | Path, cds_table: str | Path, *,
                        lengths: Sequence[int] = MHC_I_LENGTHS,
                        class2_window: int = 15,
                        column_map: dict[str, str] | None = None) -> dict[str, object]:
    """Translate supplied CDS pairs and keep junction-crossing peptides."""
    from epitoperank.data.loader import load_dataset

    dataset = load_dataset(input_dir)
    events: dict[str, object] = {}
    duplicated: set[str] = set()
    for event in dataset.events:
        if event.event_id in events:
            duplicated.add(event.event_id)
        events[event.event_id] = event

    # 汇总数据集样本分组标签（供溯源字段 ① 回填）
    group_counts: dict[str, int] = {}
    for sample in getattr(dataset, "samples", []) or []:
        grp = str(getattr(sample, "group", "") or "").strip()
        if grp:
            group_counts[grp] = group_counts.get(grp, 0) + 1
    default_sample_groups = ";".join(f"{g}({n})" for g, n in group_counts.items())

    candidates: list[dict[str, object]] = []
    skipped: list[dict[str, object]] = []
    table = Path(cds_table)
    # 若存在同目录 .manifest.json，则提取 genome_build / gtf_version / provenance 回填旧格式 4 列 CDS 表
    manifest_genome_build = ""
    manifest_gtf_version = ""
    manifest_prov_by_event: dict[str, dict[str, object]] = {}
    sibling_manifest = Path(str(table) + ".manifest.json")
    if sibling_manifest.is_file():
        try:
            mdata = json.loads(sibling_manifest.read_text(encoding="utf-8"))
            manifest_genome_build = str(mdata.get("genome_build") or mdata.get("reference") or "")
            manifest_gtf_version = str(mdata.get("gtf_version") or "")
            for item in mdata.get("provenance") or []:
                if isinstance(item, dict) and item.get("event_id"):
                    manifest_prov_by_event[str(item["event_id"])] = item
        except (OSError, ValueError):
            pass

    text = decode_table_text(table)
    first_line = text.splitlines()[0] if text.strip() else ""
    reader = csv.reader(io.StringIO(text), delimiter=sniff_delimiter(first_line))
    header = next(reader, [])
    columns = canonical_cds_fields(header)
    position: dict[str, int] = {}
    for offset, name in enumerate(columns):
        position.setdefault(name, offset)
    missing = [name for name in CDS_FIELDS if name not in position]
    if column_map or missing:
        detected = detect_column_map(table, set(events)) if missing else {"map": {}}
        resolved = _resolve_column_index(header, column_map, detected.get("map"))
        position.update(resolved)

    def cell(row: list[str], name: str) -> str:
        """按列名安全读取当前行的单元格文本，越界时返回空串。"""
        index = position[name]
        return (row[index] if index < len(row) else "").strip()

    extra_cols = (
        "orf_source", "frame_status", "premature_stop", "last_junction_nt",
        "transcript_id", "chromosome", "strand", "genomic_coordinates",
        "coordinate_system", "genome_build", "gtf_version",
        "source_table_type", "ijc_sjc_summary", "sample_groups",
        "isoform_ambiguity_count",
    )

    for line, row in enumerate(reader, start=2):
        if not any(str(item).strip() for item in row):
            continue
        event_id = cell(row, "event_id")
        if event_id in duplicated:
            skipped.append({"line": line, "event_id": event_id,
                            "reason_code": "ambiguous_event_id",
                            "reason": "event_id is ambiguous in the event table"})
            continue
        event = events.get(event_id)
        if event is None:
            skipped.append({"line": line, "event_id": event_id,
                            "reason_code": "event_id_not_found",
                            "reason": "event_id not found"})
            continue
        extra = {name: cell(row, name) if name in position else "" for name in extra_cols}
        prov = manifest_prov_by_event.get(event_id, {})
        frame_status = extra["frame_status"].strip() or str(prov.get("frame_status") or "").strip()
        try:
            ref_cds = cell(row, "reference_cds")
            alt_cds = cell(row, "altered_cds")
            junction_nt_val = int(cell(row, "junction_nt") or "")
            peptides = junction_peptides(
                ref_cds, alt_cds,
                junction_nt_val,
                lengths=tuple(int(item) for item in lengths),
                frame_status=frame_status,
            )
            protein = translate(alt_cds)
        except (ValueError, TypeError) as error:
            skipped.append({"line": line, "event_id": event_id,
                            "reason_code": "invalid_cds_or_junction",
                            "reason": str(error)})
            continue
        premature_stop, nmd_risk = _nmd_flag(
            alt_cds, extra["premature_stop"] or str(prov.get("premature_stop") or ""),
            extra["last_junction_nt"],
        )
        ev_meta = _event_metadata(event, default_sample_groups=default_sample_groups)
        transcript_id = extra["transcript_id"].strip() or str(prov.get("transcript_id") or "")
        genome_build = extra["genome_build"].strip() or str(prov.get("genome_build") or manifest_genome_build)
        gtf_version = extra["gtf_version"].strip() or str(prov.get("gtf_version") or manifest_gtf_version)
        iso_ambig_raw = extra["isoform_ambiguity_count"].strip() or str(prov.get("isoform_ambiguity_count") or "")
        try:
            isoform_ambiguity_count: int | None = int(iso_ambig_raw) if iso_ambig_raw else 1
        except ValueError:
            isoform_ambiguity_count = 1
        for item in peptides:
            start = int(item["start_aa"]) - 1
            candidates.append({
                **ev_meta,
                "source_table_type": extra["source_table_type"].strip() or str(prov.get("source_table_type") or "") or ev_meta["source_table_type"],
                "ijc_sjc_summary": extra["ijc_sjc_summary"].strip() or str(prov.get("ijc_sjc_summary") or "") or ev_meta["ijc_sjc_summary"],
                "sample_groups": extra["sample_groups"].strip() or ev_meta["sample_groups"],
                "chromosome": extra["chromosome"].strip() or str(prov.get("chromosome") or "") or ev_meta["chromosome"],
                "strand": extra["strand"].strip() or str(prov.get("strand") or "") or ev_meta["strand"],
                "genomic_coordinates": extra["genomic_coordinates"].strip() or str(prov.get("genomic_coordinates") or "") or ev_meta["genomic_coordinates"],
                "coordinate_system": extra["coordinate_system"].strip() or str(prov.get("coordinate_system") or "") or ev_meta["coordinate_system"],
                "genome_build": genome_build,
                "gtf_version": gtf_version,
                "transcript_id": transcript_id,
                "peptide": item["peptide"],
                "length": item["length"],
                # 8-11 是 1（I 类）、12-25 是 2（II 类）；写进表里，下游不必靠长度反推
                "mhc_class": item.get("mhc_class", 1),
                "start_aa": item["start_aa"],
                "junction_nt": junction_nt_val,
                "junction_aa": item["junction_aa"],
                "crosses_novel_junction": bool(item.get("crosses_novel_junction", True)),
                "origin_region": str(item.get("origin_region") or "junction_spanning"),
                "orf_source": extra["orf_source"].strip() or str(prov.get("orf_source") or "") or "supplied_cds",
                "frame_status": frame_status,
                "premature_stop": premature_stop,
                "nmd_risk": nmd_risk,
                "isoform_ambiguity_count": isoform_ambiguity_count,
                "class2_context": _context(protein, start, int(item["length"]), class2_window),
                "altered_protein": protein,
            })
    return {
        "candidates": candidates,
        "skipped": skipped,
        "events": len(dataset.events),
        "input_rows": len(candidates) + len(skipped),
    }


# 中文备注：肽预测：加载肽段表（参数：path）
def load_peptide_table(path: str | Path) -> list[dict[str, object]]:
    """Read a peptide table (TSV/CSV) or a peptide FASTA.

    A table must contain a ``peptide`` column; all other columns are carried
    through as candidate metadata (``event_id``, ``gene_symbol``, ``expression``…).
    """
    path = Path(path)
    if path.suffix.lower() in {".fa", ".fasta", ".faa"}:
        from .sequences import read_fasta

        return [{"peptide": sequence, "record_id": name}
                for name, sequence in read_fasta(path, kind="peptide")]
    delimiter = "," if path.suffix.lower() == ".csv" else "\t"
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        if not reader.fieldnames:
            raise ValueError(f"peptide table {path.name} has no header")
        reader.fieldnames = [name.strip() for name in reader.fieldnames]
        lower = {name.lower(): name for name in reader.fieldnames}
        if "peptide" not in lower:
            raise ValueError("peptide table requires a 'peptide' column")
        rows: list[dict[str, object]] = []
        for row in reader:
            peptide = (row.get(lower["peptide"]) or "").strip()
            if not peptide:
                continue
            item: dict[str, object] = {key: _clean(value) for key, value in row.items()}
            item["peptide"] = normalize_peptide(peptide)
            rows.append(item)
    if not rows:
        raise ValueError(f"peptide table {path.name} contains no peptides")
    return rows


# ----------------------------------------------------------------------
# Prediction
# ----------------------------------------------------------------------
# 中文备注：肽预测：辅助处理客户端（参数：options）
def _client(options: PeptideOptions) -> IedbClient:
    """Build the IEDB client, keeping the default on-disk cache enabled.

    Passing ``cache_dir=None`` explicitly would disable caching entirely
    (dataclass default factories only apply when the field is omitted), which
    turns every API call into a fresh multi-second IEDB request.
    """
    kwargs: dict[str, object] = {
        "cache_read": options.cache,
        "cache_write": options.cache,
    }
    if options.cache_dir:
        kwargs["cache_dir"] = Path(options.cache_dir)
    return IedbClient(**kwargs)  # type: ignore[arg-type]


# 中文备注：肽预测：辅助处理class2contexts（参数：candidates）
def _class2_contexts(candidates: Sequence[dict]) -> tuple[list[str], int]:
    """Collect MHC-II windows long enough for the model (11-30 aa)."""
    contexts = unique([str(item["class2_context"]) for item in candidates
                       if len(str(item.get("class2_context") or "")) >= 11])
    skipped = sum(1 for item in candidates
                  if item.get("class2_context")
                  and len(str(item["class2_context"])) < 11)
    return contexts, skipped


def _run_iedb(candidates: Sequence[dict], alleles: Sequence[HlaAllele],
              options: PeptideOptions, *, class2_length: int | str | None = None,
              progress_cb: Callable[[int, int, str], None] | None = None) -> dict[str, object]:
    """经 IEDB 联网预测 I/II 类结合（可选加工、稳定性、MHC-NP）。"""
    client = _client(options)
    client.progress_cb = progress_cb
    grouped = split_by_class(list(alleles))
    predictions: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    methods_used: dict[int, str] = {}

    class1 = [str(item["peptide"]) for item in candidates if 8 <= int(item["length"]) <= 11]
    class1 = unique(class1)
    class1_alleles = [item.name for item in grouped[1]]
    class2_alleles = [item.name for item in grouped[2]]

    def attempt(label: str, func, *args, **kwargs) -> None:
        """执行一个预测阶段，把 IedbError 记入 errors 而不中断整体流程。"""
        try:
            predictions.extend(func(*args, **kwargs))
        except IedbError as error:
            errors.append({"stage": label, "error": str(error)[:500]})

    if options.mhc_class in {"class1", "both"} and class1_alleles and class1:
        method = options.methods.get(1, DEFAULT_METHODS[1])
        methods_used[1] = method
        attempt("mhc_i_binding", client.predict_mhci, class1, class1_alleles,
                lengths=options.lengths, method=method)
        if options.processing:
            attempt("mhc_i_processing", client.predict_processing, class1,
                    class1_alleles, lengths=options.lengths)
        if options.stability:
            attempt("mhc_i_stability", client.predict_stability, class1, class1_alleles)
        if options.mhcnp:
            attempt("mhc_np", client.predict_mhcnp, class1, class1_alleles,
                    lengths=options.lengths)

    contexts, short_contexts = _class2_contexts(candidates)
    if options.mhc_class in {"class2", "both"} and class2_alleles and contexts:
        method = options.methods.get(2, DEFAULT_METHODS[2])
        methods_used[2] = method
        attempt("mhc_ii_binding", client.predict_mhcii, contexts, class2_alleles,
                length=class2_length if class2_length is not None else options.class2_window,
                method=method)
    if short_contexts and options.mhc_class in {"class2", "both"}:
        errors.append({"stage": "mhc_ii_binding",
                       "error": f"{short_contexts} 条候选的 MHC-II 上下文短于 11 aa，未提交 II 类预测"})

    return {"predictions": predictions, "errors": errors,
            "methods": methods_used, "calls": list(client.calls)}


def _run_local(candidates: Sequence[dict], alleles: Sequence[HlaAllele]) -> dict[str, object]:
    """用本地 MHCflurry 离线预测 I 类结合，不联网；异常记入 errors。

    仅处理 8-11 aa 的 I 类肽段，II 类不支持时结果中不会出现相应记录。
    """
    from . import local_models

    grouped = split_by_class(list(alleles))
    peptides = unique([str(item["peptide"]) for item in candidates if 8 <= int(item["length"]) <= 11])
    predictions: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    if grouped[1] and peptides:
        try:
            predictions.extend(local_models.predict_mhci(peptides, [item.name for item in grouped[1]]))
        except Exception as error:  # noqa: BLE001 - surfaced to the manifest
            errors.append({"stage": "mhcflurry", "error": str(error)[:500]})
    return {"predictions": predictions, "errors": errors,
            "methods": {1: "mhcflurry_affinity"} if predictions else {}, "calls": []}


# ----------------------------------------------------------------------
# Aggregation
# ----------------------------------------------------------------------
# 中文备注：肽预测：辅助处理best（参数：rows、key、maximize）
def _best(rows: Iterable[dict], key: str, *, maximize: bool = False) -> dict | None:
    """Pick the best row by a numeric key (lower is better unless ``maximize``)."""
    best = None
    for row in rows:
        value = row.get(key)
        if value is None:
            continue
        if best is None:
            best = row
            continue
        current = float(best[key])
        candidate = float(value)
        if (candidate > current) if maximize else (candidate < current):
            best = row
    return best


# 中文备注：肽预测：去重predictions（参数：predictions）
def dedupe_predictions(predictions: Sequence[dict]) -> list[dict]:
    """Keep one row per (peptide, allele, mhc_class, overlap_group), preferring the best score.

    先为每条预测标注 ``overlap_group``（同源底层模型家族，如 IEDB ``netmhcpan_el-4.1``
    与远程/本地 ``netmhcpan``、或 ``MHCflurry`` 内部 BA/Processing/Presentation），
    再按组去重，防止同源模型在后续聚合与综合排序中被重复叠加计分。
    """
    return dedupe_by_overlap_group(predictions)


# 中文备注：肽预测：聚合aggregate（参数：candidates、predictions）
def aggregate(candidates: Sequence[dict], predictions: Sequence[dict]) -> list[dict[str, object]]:
    """Collapse long-form predictions into one row per peptide."""
    by_peptide: dict[str, list[dict]] = {}
    for row in predictions:
        by_peptide.setdefault(str(row["peptide"]), []).append(row)

    rows: list[dict[str, object]] = []
    for candidate in candidates:
        peptide = str(candidate["peptide"])
        rows_for = by_peptide.get(peptide, [])
        binding = [row for row in rows_for if row.get("mhc_class") == 1
                   and row.get("percentile_rank") is not None]
        class2 = [row for row in rows_for if row.get("mhc_class") == 2
                  and row.get("percentile_rank") is not None]
        processing = [row for row in rows_for if row.get("method") == "processing"]
        best = _best(binding, "percentile_rank")
        best_class2 = _best(class2, "percentile_rank")
        # A higher processing total score means a better-processed peptide.
        best_processing = _best(processing, "total_score", maximize=True)
        explicit_cls = candidate.get("mhc_class")
        if explicit_cls in (2, "2", "II", "class2", "CLASS2"):
            ranked_by = best_class2
        elif explicit_cls in (1, "1", "I", "class1", "CLASS1"):
            ranked_by = best
        else:
            ranked_by = best or best_class2
        binding_group = (
            str(ranked_by.get("overlap_group") or overlap_group_for(ranked_by.get("method"), ranked_by.get("source")))
            if ranked_by else ""
        )
        proc_group = (
            str(best_processing.get("overlap_group") or overlap_group_for(best_processing.get("method"), best_processing.get("source")))
            if best_processing else ""
        )
        merged = dict(candidate)
        merged.update({
            "best_allele": ranked_by["allele"] if ranked_by else "",
            "percentile_rank": ranked_by["percentile_rank"] if ranked_by else None,
            "mhc_method": ranked_by.get("method_label", "") if ranked_by else "",
            "binding_overlap_group": binding_group,
            "mhc_class2_allele": best_class2["allele"] if best_class2 else "",
            "mhc_class2_percentile": best_class2["percentile_rank"] if best_class2 else None,
            "processing_total_score": best_processing.get("total_score") if best_processing else None,
            "processing_allele": best_processing["allele"] if best_processing else "",
            "processing_method": best_processing.get("method", "") if best_processing else "",
            "processing_overlap_group": proc_group,
        })
        rows.append(merged)
    return rows


def _class_number(row: dict) -> int:
    """判断候选行的 MHC 类别编号（1 / 2）。

    优先用行里显式的 ``mhc_class``（可能是 ``1/2`` 或 ``I/II``）；没有时按长度推断，
    长度 > 11 视为 II 类。``annotate_properties`` 早先固定按 I 类调用
    ``properties.describe``，会把 12–25mer 的类别覆盖成 1，并给它算 I 类的
    p2 / p_omega anchor——在候选全是 8–11mer 时看不出来，加入 CD4 长度后才暴露。
    """
    value = row.get("mhc_class")
    if isinstance(value, str):
        text = value.strip().upper()
        if text in {"II", "2", "CLASS2"}:
            return 2
        if text in {"I", "1", "CLASS1"}:
            return 1
    elif value in (1, 2):
        return int(value)
    try:
        length = int(row.get("length") or len(str(row.get("peptide") or "")))
    except (TypeError, ValueError):
        return 1
    return 2 if length > 11 else 1


def _attach_esm2_scores(
    rows: list[dict[str, object]],
    *,
    errors: list[dict[str, object]] | None = None,
) -> int:
    """批量调用 ESM-2 v4 + v5-beta 推理服务并将结果合入候选行，返回命中条数。

    对 ESM-2 不支持的等位基因明确标注 ``esm2_status="UNSUPPORTED_ALLELE"``，
    绝不伪造或回填 ``0.0``；离线模式下记录 ``ERR_OFFLINE_BLOCKED`` 而不外发。
    """
    for row in rows:
        hla = str(row.get("allele") or row.get("best_allele") or "").strip().upper()
        if not hla:
            row.setdefault("esm2_status", "NO_ALLELE")
        elif hla not in esm2_client.SUPPORTED_HLAS:
            row["esm2_status"] = "UNSUPPORTED_ALLELE"

    if is_offline_mode():
        if esm2_client.configured():
            for row in rows:
                if row.get("esm2_status") not in {"UNSUPPORTED_ALLELE", "NO_ALLELE"}:
                    row["esm2_status"] = ERR_OFFLINE_BLOCKED
            if errors is not None:
                errors.append({
                    "stage": "esm2",
                    "error": f"{ERR_OFFLINE_BLOCKED}: EPITOPERANK_OFFLINE_MODE blocked remote ESM-2",
                })
        return 0

    try:
        esm2_map = esm2_client.score_candidates(rows)
    except (OfflineModeError, InsecureTransportError) as exc:
        if errors is not None:
            errors.append({"stage": "esm2", "error": str(exc)[:300]})
        for row in rows:
            if row.get("esm2_status") not in {"UNSUPPORTED_ALLELE", "NO_ALLELE"}:
                row["esm2_status"] = exc.code
        return 0

    if not esm2_map:
        for row in rows:
            row.setdefault("esm2_status", "UNAVAILABLE")
        return 0
    matched = 0
    for row in rows:
        pep = str(row.get("peptide") or "").strip().upper()
        hla = str(row.get("allele") or row.get("best_allele") or "").strip().upper()
        hit = esm2_map.get((pep, hla))
        if not hit:
            if hla and hla in esm2_client.SUPPORTED_HLAS:
                row.setdefault("esm2_status", "UNAVAILABLE")
            continue
        matched += 1
        row["esm2_status"] = "SCORED"
        row["esm2_v4_score"] = hit.get("esm2_v4_score")
        if hit.get("bigmhc_im_score") is not None:
            row["bigmhc_im_score"] = hit.get("bigmhc_im_score")
        coop_score = hit.get("coop_immunogenicity_score")
        v5_score = hit.get("v5beta_score")
        if coop_score is not None:
            row["coop_immunogenicity"] = coop_score
        row["esm2_immunogenicity"] = (
            coop_score
            if coop_score is not None
            else (v5_score if v5_score is not None else hit.get("immunogenicity_score"))
        )
        row["esm2_residue_weights"] = hit.get("residue_weights")
        row["esm2_mut_wt_detail"] = hit.get("mut_wt_detail")
        fusion = hit.get("clinical_fusion")
        if isinstance(fusion, dict):
            row["esm2_fusion_score"] = fusion.get("fusion_score")
            row["esm2_fusion_tier"] = fusion.get("fusion_tier")
    return matched


#: 云端预测器 -> 附加到候选行的字段名。只收"能补充证据、不改动现有 5 维打分"的工具。
REMOTE_FIELD_MAP: dict[str, str] = {
    "mhcflurry": "mhcflurry_score",
    "netchop": "netchop_cleavage_score",
    "netctlpan": "netctlpan_score",
    "netmhcstabpan": "stability_hours_remote",
    "mixmhcpred": "mixmhcpred_percentile",
    "prime": "prime_score",
    "deepimmuno": "deepimmuno_score",
}
#: 数值越低越好的远程预测器（如 %Rank 百分位），多等位基因聚合时取最小值。
REMOTE_LOWER_IS_BETTER: frozenset[str] = frozenset({"mixmhcpred"})


def apply_remote_predictors(
    candidates: list[dict[str, object]],
    options: "PeptideOptions",
) -> dict[str, object]:
    """把已配置的云端预测器结果附加到候选行。

    只在 ``EPITOPERANK_REMOTE_*`` 配了端点时才动作；任一工具失败都只是这一列留空，
    不影响主流程——与平台"缺证据写缺证据、不伪造分数"的一贯规则一致。
    """
    configured = remote_predictor.endpoints()
    active = [tool for tool in REMOTE_FIELD_MAP if tool in configured]
    summary: dict[str, object] = {
        "configured": sorted(configured),
        "applied": [],
        "skipped": sorted(tool for tool in configured if tool not in REMOTE_FIELD_MAP),
    }
    if not active or not candidates:
        return {"rows": candidates, "summary": summary}

    peptides = [str(item.get("peptide") or "") for item in candidates]
    for tool in active:
        try:
            records = remote_predictor.predict(tool, peptides, options.alleles, mhc_class=1)
        except Exception as error:  # noqa: BLE001 - 云端失败不该阻断本地流程
            summary["applied"].append({"tool": tool, "error": str(error)[:160]})
            continue
        if not records:
            summary["applied"].append({"tool": tool, "scored": 0})
            continue
        lower_better = tool in REMOTE_LOWER_IS_BETTER
        best: dict[str, float] = {}
        for record in records:
            peptide = str(record.get("peptide") or "")
            score = record.get("score")
            if not peptide or score is None:
                continue
            value = float(score)
            if peptide not in best or (value < best[peptide] if lower_better else value > best[peptide]):
                best[peptide] = value
        field = REMOTE_FIELD_MAP[tool]
        for item in candidates:
            item[field] = best.get(str(item.get("peptide") or ""))
        summary["applied"].append({"tool": tool, "field": field, "scored": len(best)})
    return {"rows": candidates, "summary": summary}


def annotate_properties(rows: Sequence[dict]) -> list[dict[str, object]]:
    """为每条候选合并本地理化特征（分子量、pI、GRAVY 等），纯离线计算。"""
    annotated = []
    for row in rows:
        info = properties.describe(str(row["peptide"]), mhc_class=_class_number(row))
        annotated.append({**row, **{key: value for key, value in info.items() if key != "peptide"}})
    return annotated


# ----------------------------------------------------------------------
# Output helpers
# ----------------------------------------------------------------------
def _write_tsv(path: Path, rows: Sequence[dict], preferred: Sequence[str],
               *, allow_extra: bool = False) -> None:
    """按首选列顺序写出 UTF-8 制表符表格；可选追加未列出的标量字段。"""
    keys: list[str] = list(preferred)
    if allow_extra:
        for row in rows:
            for key in row:
                if key not in keys and not isinstance(row.get(key), (dict, list)):
                    keys.append(key)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys, delimiter="\t", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _format(row.get(key)) for key in keys})


def _format(value: object) -> object:
    """把单元格值格式化为写入 TSV 的文本（布尔转 yes/no、浮点保留 6 位有效数字）。"""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (list, tuple)):
        return ";".join(str(_format(item)) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return "" if value is None else value


def _prediction_rows(predictions: Sequence[dict]) -> list[dict[str, object]]:
    """把预测记录中的原始行转成 JSON 字符串（截断到 2000 字符）以便落表。"""
    rows = []
    for row in predictions:
        item = {key: value for key, value in row.items() if key != "raw"}
        item["raw_json"] = json.dumps(row.get("raw", {}), ensure_ascii=False)[:2000]
        rows.append(item)
    return rows


def _summary_markdown(manifest: dict, ranked: Sequence[dict]) -> str:
    """生成 summary.md 的 Markdown 文本：运行信息、前 10 名表格与局限性。"""
    lines = [
        "# 候选肽预测摘要",
        "",
        f"- 生成时间：{manifest['created_at']}",
        f"- 输入候选肽：{manifest['candidate_count']} 条",
        f"- 预测方式：{manifest['prediction_summary']['method_labels'] or '未执行'}",
        f"- 证据分层：{json.dumps(manifest['prediction_summary']['tiers'], ensure_ascii=False)}",
        "",
        "## 排名前 10 的候选肽",
        "",
        "| rank | peptide | length | gene | allele | percentile | tier | score |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in ranked[:10]:
        lines.append(
            "| {rank} | {peptide} | {length} | {gene} | {allele} | {pct} | {tier} | {score} |".format(
                rank=row.get("rank", ""), peptide=row.get("peptide", ""),
                length=row.get("length", ""),
                gene=row.get("gene_symbol") or row.get("gene_id") or "",
                allele=row.get("best_allele") or "",
                pct=("" if row.get("percentile_rank") is None else row["percentile_rank"]),
                tier=row.get("evidence_tier", ""), score=row.get("composite_score", ""),
            )
        )
    lines += ["", "## 局限性", ""]
    lines += [f"- {item}" for item in manifest["limitations"]]
    lines += ["", "> 本表用于候选排序，不能证明抗原呈递、免疫原性或临床有效性。", ""]
    return "\n".join(lines)


# ----------------------------------------------------------------------
# Orchestration
# ----------------------------------------------------------------------
# 中文备注：肽预测：执行run（参数：output_dir、input_dir、cds_table、peptides）
def run(*, output_dir: str | Path,
        input_dir: str | Path | None = None,
        cds_table: str | Path | None = None,
        peptides: str | Path | Sequence[str] | None = None,
        options: PeptideOptions | None = None,
        client: IedbClient | None = None,
        column_map: dict[str, str] | None = None,
        progress_cb: Callable[[str, int, int, str], None] | None = None) -> dict[str, object]:
    """Run candidate generation, prediction, filtering, ranking and output."""
    options = options or PeptideOptions()
    options.validate()
    target = Path(output_dir).resolve()
    target.mkdir(parents=True, exist_ok=True)
    if progress_cb is not None:
        progress_cb("candidates", 0, 1, "正在提取跨剪接连接点候选肽段…")

    skipped: list[dict[str, object]] = []
    inputs: dict[str, object] = {}
    if peptides is not None and cds_table is not None:
        raise ValueError("provide either peptides or a CDS table, not both")

    if cds_table is not None:
        if input_dir is None:
            raise ValueError("input_dir is required together with cds_table")
        result = candidates_from_cds(input_dir, cds_table, lengths=options.lengths,
                                     class2_window=options.class2_window,
                                     column_map=column_map)
        candidates = result["candidates"]
        skipped = list(result["skipped"])
        inputs = {
            "mode": "cds_table",
            "input_dir": str(Path(input_dir).resolve()),
            "cds_table": str(Path(cds_table).resolve()),
            "cds_table_sha256": file_sha256(cds_table),
            "event_count": result["events"],
        }
    elif peptides is not None:
        if isinstance(peptides, (str, Path)):
            rows = load_peptide_table(peptides)
            inputs = {"mode": "peptide_table", "peptide_table": str(Path(peptides).resolve()),
                      "peptide_table_sha256": file_sha256(peptides)}
        else:
            rows = [{"peptide": normalize_peptide(item)} for item in peptides]
            inputs = {"mode": "peptide_list", "count": len(rows)}
        candidates = []
        for row in rows:
            peptide = normalize_peptide(str(row["peptide"]))
            length = len(peptide)
            # Peptide-table mode accepts any IEDB-compatible length (8-30 aa):
            # MHC-II peptides are naturally 13-25 aa and must not be dropped
            # by the class-I default length tuple.
            if not 8 <= length <= 30:
                skipped.append({"peptide": peptide,
                                "reason": f"length {length} outside the supported 8-30 aa range"})
                continue
            context = str(row.get("class2_context") or "")
            candidates.append({
                **row,
                "peptide": peptide,
                "length": length,
                "start_aa": row.get("start_aa") or 1,
                "junction_aa": row.get("junction_aa") or "",
                "class2_context": context or peptide,
                "orf_source": row.get("orf_source") or "external",
            })
    else:
        raise ValueError("provide peptides or a CDS table")

    # Deduplicate identical peptide/event pairs while preserving order.
    seen: set[tuple[str, str]] = set()
    unique_candidates = []
    for candidate in candidates:
        key = (str(candidate["peptide"]), str(candidate.get("event_id", "")))
        if key in seen:
            continue
        seen.add(key)
        unique_candidates.append(candidate)
    candidates = unique_candidates

    novelty: dict[str, object] = {"input_count": len(candidates), "novel_count": 0,
                                  "shared_count": 0, "databases": [], "limitations": []}
    if options.self_fastas:
        scan: SelfFilterResult = scan_proteomes([str(item["peptide"]) for item in candidates],
                                                options.self_fastas)
        candidates = [{**item, **scan.annotate(str(item["peptide"]))} for item in candidates]
        novelty = {**scan.as_dict(), "peptides": None}
    else:
        candidates = [{**item, **{"self_hit": None, "self_hit_proteins": "",
                                  "self_hit_count": None,
                                  "novelty_status": "NOT_EVALUATED"}} for item in candidates]
        novelty["limitations"] = ["未提供正常蛋白 FASTA，未执行 self/novelty 过滤。"]

    # 呈递层过滤：正常组织 HLA 配体组（immunopeptidome）。
    # 与上游 GTEx 表达层合成"双重生物学过滤"——表达说明可能有，呈递说明确实有。
    # 未提供参考表时状态为 no_reference，绝不默认放行，报告里必须写明未执行。
    ligandome_result = filter_normal_ligandome(
        [str(item["peptide"]) for item in candidates],
        alleles=options.alleles,
        paths=options.ligandome_tables,
        mode=options.ligandome_mode,
    )
    candidates = [
        {**item, **ligandome_result.annotate(str(item["peptide"]), str(item.get("allele", "")))}
        for item in candidates
    ]
    normal_ligandome = ligandome_result.as_dict()

    candidates = annotate_properties(candidates)

    # 云端预测器：受 predictor != "none" 与全局离线总闸 EPITOPERANK_OFFLINE_MODE 严格管控。
    if options.predictor != "none" and not is_offline_mode():
        remote_result = apply_remote_predictors(candidates, options)
        candidates = remote_result["rows"]
        remote_predictors = remote_result["summary"]
    else:
        configured_remote = sorted(remote_predictor.endpoints())
        remote_predictors = {
            "configured": configured_remote,
            "applied": [],
            "skipped": configured_remote,
            "blocked_reason": (
                ERR_OFFLINE_BLOCKED if is_offline_mode() else "predictor_none"
            ),
        }

    alleles = parse_panel(options.alleles, allow_mixed_classes=True) if options.alleles else []
    if alleles and options.predictor != "none":
        grouped_for_limit = split_by_class(alleles)
        class1_peptides = {str(item["peptide"]) for item in candidates
                           if 8 <= int(item["length"]) <= 11}
        class2_contexts = {str(item["class2_context"]) for item in candidates
                           if len(str(item.get("class2_context") or "")) >= 11}
        estimated = (len(class1_peptides) * len(grouped_for_limit[1])
                     + len(class2_contexts) * len(grouped_for_limit[2]))
        if options.processing:
            estimated += len(class1_peptides) * len(grouped_for_limit[1])
        if estimated > options.max_predictions:
            raise ValueError(
                f"estimation of {estimated} peptide-HLA predictions exceeds "
                f"max_predictions={options.max_predictions}; narrow the input, "
                "the allele panel, or raise the cap explicitly"
            )
    prediction_result: dict[str, object] = {"predictions": [], "errors": [],
                                            "methods": {}, "calls": []}
    # 中文维护说明：处理 _iedb_progress；输入参数：done、total、msg；具体约束见函数体及原有文档。
    def _iedb_progress(done: int, total: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb("iedb", done, total, msg)

    if options.predictor != "none" and alleles:
        if progress_cb is not None:
            progress_cb("iedb", 0, max(1, len(alleles)), f"正在请求 HLA 结合与加工预测（{len(candidates)} 条候选肽 × {len(alleles)} 个 HLA）…")
        if options.predictor == "local":
            prediction_result = _run_local(candidates, alleles)
        elif options.predictor in {"auto_local", "auto"}:
            prediction_result = _run_local(candidates, alleles)
            if not prediction_result["predictions"]:
                if is_offline_mode() and client is None:
                    prediction_result["errors"].append({
                        "stage": "iedb",
                        "error": f"{ERR_OFFLINE_BLOCKED}: 本地 MHCflurry 不可用且已开启 EPITOPERANK_OFFLINE_MODE，已阻断回退 IEDB",
                    })
                else:
                    prediction_result = (_run_iedb(candidates, alleles, options, progress_cb=_iedb_progress) if client is None
                                         else _run_iedb_with(client, candidates, alleles, options))
        else:
            prediction_result = (_run_iedb(candidates, alleles, options, progress_cb=_iedb_progress) if client is None
                                 else _run_iedb_with(client, candidates, alleles, options))
    predictions = dedupe_predictions(prediction_result["predictions"])

    aggregated = aggregate(candidates, predictions)
    # same_allele 模式下需要在聚合获得每条候选肽的最优 HLA 后再逐行注释，
    # 避免预测前缺少 allele 字段导致全部落入 indeterminate。
    if options.ligandome_mode == "same_allele" and ligandome_result.loaded:
        aggregated = [
            {**row, **ligandome_result.annotate(str(row["peptide"]), str(row.get("allele") or ""))}
            for row in aggregated
        ]
    esm2_scored_count = 0
    if options.predictor != "none":
        if progress_cb is not None:
            progress_cb("ranking", 0, 1, "正在执行 ESM-2 免疫原性评分与综合排序…")
        esm2_scored_count = _attach_esm2_scores(aggregated, errors=prediction_result["errors"])
    # MHC-I 与 MHC-II 分轨独立评分排序，杜绝跨类混排比较
    ranked_by_class = rank_by_mhc_class(aggregated, weights=DEFAULT_WEIGHTS)
    ranked: list[dict[str, object]] = []
    for cls in (1, 2):
        for item in ranked_by_class[cls]:
            ranked.append(item)
    for global_rank, item in enumerate(ranked, start=1):
        item["rank"] = global_rank
    binding_counts = {"strong_count": 0, "weak_count": 0, "not_binding_count": 0, "unknown_count": 0, "total": len(ranked)}
    for row in ranked:
        tier, _ = classify_binding_rank(row.get("percentile_rank"))
        row["binding_tier"] = tier
        if tier == "strong":
            binding_counts["strong_count"] += 1
        elif tier == "weak":
            binding_counts["weak_count"] += 1
        elif tier == "none":
            binding_counts["not_binding_count"] += 1
        else:
            binding_counts["unknown_count"] += 1

    epitopes: list[dict[str, object]] = []
    if options.lookup_epitopes and predictions and alleles:
        lookup_client = client or _client(options)
        try:
            found = lookup_client.lookup_epitopes(
                [str(item["peptide"]) for item in ranked[:options.max_lookup]])
            for peptide, hits in found.items():
                for hit in hits:
                    epitopes.append({"candidate_peptide": peptide, **hit})
        except IedbError as error:
            prediction_result["errors"].append({"stage": "epitope_lookup", "error": str(error)[:500]})

    tiers: dict[str, int] = {}
    for row in ranked:
        tiers[str(row["evidence_tier"])] = tiers.get(str(row["evidence_tier"]), 0) + 1

    manifest = {
        "created_at": _now(),
        "inputs": inputs,
        "options": options.as_dict(),
        "candidate_count": len(candidates),
        "skipped": skipped[:200],
        "skipped_count": len(skipped),
        "novelty": {key: value for key, value in novelty.items() if key != "peptides"},
        "normal_ligandome": normal_ligandome,
        "remote_predictors": remote_predictors,
        "binding_tiers": binding_counts,
        "prediction_summary": {
            "method_labels": sorted({row.get("method_label", "") for row in predictions
                                     if row.get("method_label")}),
            "prediction_count": len(predictions),
            "esm2_scored_count": esm2_scored_count,
            "error_count": len(prediction_result["errors"]),
            "errors": prediction_result["errors"][:50],
            "tiers": tiers,
            "request_ids": sorted({row.get("request_id", "") for row in predictions
                                   if row.get("request_id")}),
            "alleles": [item.as_dict() for item in alleles],
        },
        "references": None,
        "scoring": describe_scoring(),
        "limitations": list(LIMITATIONS),
    }
    try:
        from . import reference

        manifest["references"] = reference.summary().as_dict()
    except Exception:  # noqa: BLE001 - reference bundle is optional
        manifest["references"] = None

    remote_fields = [
        field
        for field in REMOTE_FIELD_MAP.values()
        if any(item.get(field) is not None for item in candidates)
    ]
    _write_tsv(target / "splice_peptides.tsv", candidates, [*PEPTIDE_FIELDS, *remote_fields])
    _write_tsv(target / "mhc_predictions.tsv", _prediction_rows(predictions), PREDICTION_FIELDS)
    _write_tsv(target / "ranked_candidates.tsv", ranked, [*RANKED_FIELDS, *remote_fields])
    if ranked_by_class[1]:
        _write_tsv(target / "ranked_candidates_class1.tsv", ranked_by_class[1], [*RANKED_FIELDS, *remote_fields])
    if ranked_by_class[2]:
        _write_tsv(target / "ranked_candidates_class2.tsv", ranked_by_class[2], [*RANKED_FIELDS, *remote_fields])
    if epitopes:
        _write_tsv(target / "epitope_matches.tsv", epitopes,
                   ["candidate_peptide", "mhc_class", "mhc_restriction",
                    "qualitative_measure", "assay", "source_organism", "antigen", "pubmed_id"])
    (target / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    (target / "summary.md").write_text(_summary_markdown(manifest, ranked), encoding="utf-8")
    ranked_preview = [
        {
            **{key: row.get(key) for key in RANKED_FIELDS},
            **(
                {"esm2_residue_weights": row["esm2_residue_weights"]}
                if row.get("esm2_residue_weights") is not None
                else {}
            ),
            **(
                {"esm2_mut_wt_detail": row["esm2_mut_wt_detail"]}
                if row.get("esm2_mut_wt_detail") is not None
                else {}
            ),
        }
        for row in ranked[:500]
    ]
    return {
        "output_dir": str(target),
        "candidate_count": len(candidates),
        "prediction_count": len(predictions),
        "ranked_count": len(ranked),
        "ranked_rows": ranked_preview,
        "ranked_by_class": {
            "1": len(ranked_by_class[1]),
            "2": len(ranked_by_class[2]),
        },
        "epitope_matches": epitopes[:50],
        "binding_tiers": binding_counts,
        "tiers": tiers,
        "errors": prediction_result["errors"],
        "files": [path.name for path in sorted(target.iterdir()) if path.is_file()],
        "manifest": manifest,
    }
# 中文维护说明：加载 load_saved_result；输入参数：output_dir；具体约束见函数体及原有文档。
def load_saved_result(output_dir: str | Path) -> dict[str, object] | None:
    """Reload a previously saved ``peptide_results`` directory for UI restore."""
    target = Path(output_dir)
    manifest_path = target / "manifest.json"
    ranked_path = target / "ranked_candidates.tsv"
    if not manifest_path.is_file() or not ranked_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    # 中文维护说明：处理 _bool_opt；输入参数：raw；具体约束见函数体及原有文档。
    def _bool_opt(raw: str) -> bool | None:
        v = (raw or "").strip().lower()
        if v in {"yes", "true", "1"}:
            return True
        if v in {"no", "false", "0"}:
            return False
        return None
    # 中文维护说明：处理 _num_opt；输入参数：raw；具体约束见函数体及原有文档。
    def _num_opt(raw: str) -> float | int | None:
        v = (raw or "").strip()
        if not v:
            return None
        try:
            f = float(v)
            return int(f) if v.isdigit() else f
        except ValueError:
            return None

    num_keys = {
        "rank", "length", "fdr", "delta_psi", "percentile_rank",
        "mhc_class2_percentile", "processing_total_score", "immunogenicity_score",
        "esm2_v4_score", "bigmhc_im_score", "esm2_immunogenicity", "esm2_fusion_score", "composite_score",
    }
    bool_keys = {"self_hit", "low_complexity"}
    ranked_rows: list[dict[str, object]] = []
    try:
        with ranked_path.open(encoding="utf-8-sig", newline="") as handle:
            for idx, raw_row in enumerate(csv.DictReader(handle, delimiter="\t")):
                if idx >= 500:
                    break
                parsed_row: dict[str, object] = {}
                for k, val in raw_row.items():
                    if k in num_keys:
                        parsed_row[k] = _num_opt(val)
                    elif k in bool_keys:
                        parsed_row[k] = _bool_opt(val)
                    else:
                        parsed_row[k] = (val or "").strip()
                ranked_rows.append(parsed_row)
    except (OSError, csv.Error):
        return None

    epitopes: list[dict[str, object]] = []
    epi_path = target / "epitope_matches.tsv"
    if epi_path.is_file():
        try:
            with epi_path.open(encoding="utf-8-sig", newline="") as handle:
                for idx, row in enumerate(csv.DictReader(handle, delimiter="\t")):
                    if idx >= 50:
                        break
                    epitopes.append(dict(row))
        except (OSError, csv.Error):
            pass

    pred_summary = manifest.get("prediction_summary") or {}
    return {
        "output_dir": str(target),
        "created_at": manifest.get("created_at", ""),
        "candidate_count": int(manifest.get("candidate_count") or len(ranked_rows)),
        "prediction_count": int(pred_summary.get("prediction_count") or 0),
        "ranked_count": len(ranked_rows),
        "ranked_rows": ranked_rows,
        "epitope_matches": epitopes,
        "binding_tiers": manifest.get("binding_tiers") or {},
        "tiers": pred_summary.get("tiers") or {},
        "errors": pred_summary.get("errors") or [],
        "files": [p.name for p in sorted(target.iterdir()) if p.is_file()],
        "manifest": manifest,
    }


def _run_iedb_with(client: IedbClient, candidates: Sequence[dict],
                   alleles: Sequence[HlaAllele], options: PeptideOptions, *,
                   class2_length: int | str | None = None) -> dict[str, object]:
    """Same as :func:`_run_iedb` but reusing an injected client (tests/API).

    ``class2_length`` 语义同 :func:`_run_iedb`；默认沿用 CDS 窗口长度。
    """
    grouped = split_by_class(list(alleles))
    predictions: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    methods_used: dict[int, str] = {}
    class1 = unique([str(item["peptide"]) for item in candidates if 8 <= int(item["length"]) <= 11])
    class1_alleles = [item.name for item in grouped[1]]
    class2_alleles = [item.name for item in grouped[2]]
    contexts, short_contexts = _class2_contexts(candidates)

    def attempt(label: str, func, *args, **kwargs) -> None:
        """执行一个预测阶段，把 IedbError 记入 errors 而不中断整体流程。"""
        try:
            predictions.extend(func(*args, **kwargs))
        except IedbError as error:
            errors.append({"stage": label, "error": str(error)[:500]})

    if options.mhc_class in {"class1", "both"} and class1_alleles and class1:
        method = options.methods.get(1, DEFAULT_METHODS[1])
        methods_used[1] = method
        attempt("mhc_i_binding", client.predict_mhci, class1, class1_alleles,
                lengths=options.lengths, method=method)
        if options.processing:
            attempt("mhc_i_processing", client.predict_processing, class1,
                    class1_alleles, lengths=options.lengths)
    if options.mhc_class in {"class2", "both"} and class2_alleles and contexts:
        method = options.methods.get(2, DEFAULT_METHODS[2])
        methods_used[2] = method
        attempt("mhc_ii_binding", client.predict_mhcii, contexts, class2_alleles,
                length=class2_length if class2_length is not None else options.class2_window,
                method=method)
    if short_contexts and options.mhc_class in {"class2", "both"}:
        errors.append({"stage": "mhc_ii_binding",
                       "error": f"{short_contexts} 条候选的 MHC-II 上下文短于 11 aa，未提交 II 类预测"})
    return {"predictions": predictions, "errors": errors, "methods": methods_used,
            "calls": list(client.calls)}


def predict_peptides(peptides: Sequence[str], alleles: Sequence[str], *,
                     mhc_class: str = "class1", predictor: str = "auto_local",
                     processing: bool | None = None) -> dict[str, object]:
    """Predict a bare peptide list without writing files (API convenience).

    与 CDS/CLI 模式不同，这里的每条序列就是用户提交的肽本身，MHC-II 必须用
    ``length="asis"`` 提交：否则 IEDB 会把长肽切成固定长度窗口，返回的 peptide
    不再等于提交序列，在 :meth:`IedbClient._binding_records` 的精确序列过滤中
    被全部丢弃，表现为「预测完成，0 条」且无任何错误。长度/型别不匹配的输入
    一律写入 ``errors``，不再静默返回空结果。
    """
    options = PeptideOptions(
        alleles=list(alleles),
        mhc_class=mhc_class,
        predictor=predictor,
        processing=True if processing is None else processing,
        lookup_epitopes=False,
    )
    options.validate()
    cleaned = [normalize_peptide(item) for item in peptides]
    candidates = [{"peptide": peptide, "length": len(peptide),
                   "class2_context": peptide} for peptide in cleaned]
    parsed = parse_panel(options.alleles, allow_mixed_classes=True)
    grouped = split_by_class(list(parsed))

    if predictor == "none":
        result: dict[str, object] = {"predictions": [], "errors": [], "methods": {}, "calls": []}
    elif predictor == "local":
        from . import local_models

        if not local_models.available():
            raise ValueError(
                "本地预测器 MHCflurry 未安装，无法完成预测。请改用「IEDB（在线）」或 auto，"
                "或在本机执行 pip install mhcflurry 后重试。"
            )
        result = _run_local(candidates, parsed)
    elif predictor in {"auto_local", "auto"}:
        from . import local_models

        # auto_local / auto：本地模型可用且只做 I 类时优先离线，失败再回退 IEDB（受离线总闸管控）。
        if options.mhc_class == "class1" and local_models.available():
            local_result = _run_local(candidates, parsed)
            if not local_result["errors"]:
                result = local_result
            elif is_offline_mode():
                result = {
                    **local_result,
                    "errors": list(local_result["errors"]) + [{
                        "stage": "iedb",
                        "error": f"{ERR_OFFLINE_BLOCKED}: EPITOPERANK_OFFLINE_MODE blocked IEDB fallback",
                    }],
                }
            else:
                result = _run_iedb(candidates, parsed, options, class2_length="asis")
        elif is_offline_mode():
            result = {
                "predictions": [],
                "errors": [{
                    "stage": "iedb",
                    "error": f"{ERR_OFFLINE_BLOCKED}: 本地 MHCflurry 不可用且已开启 EPITOPERANK_OFFLINE_MODE",
                }],
                "methods": {},
                "calls": [],
            }
        else:
            result = _run_iedb(candidates, parsed, options, class2_length="asis")
    else:
        result = _run_iedb(candidates, parsed, options, class2_length="asis")

    notes: list[dict[str, object]] = []
    if options.mhc_class == "class1":
        too_long = [item for item in cleaned if len(item) > 11]
        if too_long:
            notes.append({"stage": "input_length", "error": (
                f"{len(too_long)} 条肽长于 11 aa（MHC-I 只支持 8–11 aa），未提交结合预测；"
                "长肽请把「MHC 类别」改成 class2 或 both。例：" + "、".join(too_long[:3])
            )})
    if options.mhc_class in {"class2", "both"} and not grouped[2] and any(
            len(item) >= 11 for item in cleaned):
        notes.append({"stage": "alleles", "error": (
            "未检测到 MHC-II 型别（如 HLA-DRB1*15:01），长肽无法做 II 类预测；"
            "请填写 HLA-II 等位基因，或改选 class1 并只提交 8–11 aa 的肽。"
        )})

    predictions = dedupe_predictions(result["predictions"])
    if predictor != "none" and predictions:
        class1_rows = [row for row in predictions if row.get("mhc_class") == 1]
        if class1_rows:
            _attach_esm2_scores(class1_rows)
    for row in predictions:
        if isinstance(row.get("raw"), dict):
            row["raw"] = {key: row["raw"][key] for key in list(row["raw"])[:12]}
    return {
        "predictions": predictions,
        "errors": list(result["errors"]) + notes,
        "methods": {str(key): METHODS[value].label if value in METHODS else value
                    for key, value in result["methods"].items()},
    }
