"""Agentic ingestion for messy alternative-splicing tables.

EpitopeRank takes rMATS input. The strict loader accepts rMATS JC tables or a
fully standardized ``AS_event_master`` table. Real vendor exports rarely
match either exactly: headers are renamed, separators differ, PSI is written
as percentages, p-values carry ``<`` prefixes, sample groups live in a
second file, and event types use long English labels.

This module closes that gap with the same pattern the rest of EpitopeRank
uses for model assistance:

1. **profile** every delimited file deterministically (encoding, delimiter,
   header row, columns, sample rows);
2. **propose a mapping** from headers to the standard schema. A configured
   model may suggest the mapping (it sees headers plus three sample rows,
   never the full table), but a synonym-based heuristic always provides a
   baseline and a fallback;
3. **sanitize** the proposal — file names, headers and event types must
   exist in the profiled data, so a hallucinated mapping cannot be applied;
4. **convert** deterministically into :class:`StandardEvent` objects and a
   sample metadata table, dropping unusable rows and recording every
   transformation as a reviewable issue;
5. **preview** the result through the same validator the pipeline uses, so
   the UI can show what will happen before the analysis starts.

Nothing here writes to disk during preview. :func:`apply_ingestion` writes
a self-contained directory that the existing :func:`load_dataset` accepts.
"""

from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import os
import re
import time
from itertools import islice
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Sequence

from epitoperank.data.loader import Dataset, load_dataset
from epitoperank.data.validator import validate_dataset
from epitoperank.peptide.compliance import ERR_OFFLINE_BLOCKED, is_local_url, is_offline_mode
from epitoperank.splicing.parsers import sources
from epitoperank.splicing.parsers.rmats import RmatsSampleMismatchError
from epitoperank.splicing.schema import (
    AS_EVENT_TYPES,
    CORE_EVENT_FIELDS,
    QUALITY_EVENT_FIELDS,
    PSI_COLUMN_PREFIX,
    SampleMetadata,
    StandardEvent,
)

#: Size of the head window used for encoding/delimiter/header detection.
HEAD_BYTES = 256 * 1024
#: Rows inspected when picking the header line.
HEADER_SCAN_ROWS = 15
#: Sample rows kept in a profile (sent to the model and shown in the UI).
SAMPLE_ROWS = 3
#: Rows scanned when collecting distinct values (event types, groups).
VALUE_SCAN_ROWS = 20000
#: Upper bound for row counting; keeps profiling fast on huge exports.
MAX_COUNT_ROWS = 500000
#: Values longer than this are truncated before being sent to a model.
MAX_CELL_CHARS = 64
SUPPORTED_SUFFIXES = {".csv", ".tsv", ".txt", ".tab", ".xls", ".xlsx", ".xlsm",
                      ".counts", ".counts_sample"} | sources.EXTERNAL_SUFFIXES
COMPRESSED_TABLE_SUFFIXES = tuple(f"{suffix}.gz" for suffix in
                                 {".csv", ".tsv", ".txt", ".tab", ".xls", ".counts", ".counts_sample"}
                                 | sources.EXTERNAL_SUFFIXES)
MAX_PROFILE_COUNT_BYTES = 25 * 1024 * 1024
MAX_PROFILE_FILES = 256

#: Standard fields the mapping UI exposes, with bilingual labels.
MAPPING_FIELDS: tuple[tuple[str, str, str, bool], ...] = (
    ("gene_symbol", "基因符号", "Gene symbol", True),
    ("gene_id", "基因 ID", "Gene ID", False),
    ("event_type", "剪接类型", "Event type", False),
    ("delta_PSI", "ΔPSI", "Delta PSI", True),
    ("mean_PSI_group1", "组1平均 PSI", "Group 1 mean PSI", False),
    ("mean_PSI_group2", "组2平均 PSI", "Group 2 mean PSI", False),
    ("FDR", "FDR / q 值", "FDR / q value", False),
    ("p_value", "p 值", "p value", False),
    ("chromosome", "染色体", "Chromosome", False),
    ("strand", "链方向", "Strand", False),
    ("start", "起始坐标", "Start", False),
    ("end", "终止坐标", "End", False),
    ("genomic_coordinates", "基因组坐标", "Coordinates", False),
)

#: Header synonyms. Values are matched after :func:`_norm`, so punctuation
#: and case never matter. Greek letters are spelled out first.
COLUMN_SYNONYMS: dict[str, tuple[str, ...]] = {
    "event_id": (
        "eventid", "event", "asid", "aseventid", "splicingid", "spliceeventid",
        "eventname", "事件id", "事件编号", "事件",
    ),
    "gene_id": (
        "geneid", "ensembl", "ensemblgeneid", "ensemblid", "gene", "基因id",
        "基因编号",
    ),
    "gene_symbol": (
        "genesymbol", "symbol", "genename", "genesym", "gene", "hgnc",
        "基因名", "基因符号",
    ),
    "event_type": (
        "eventtype", "astype", "splicingtype", "splicetype", "type", "类型",
        "剪接类型",
    ),
    "chromosome": ("chromosome", "chrom", "chr", "seqname", "seqid", "染色体"),
    "strand": ("strand", "方向", "链"),
    "genomic_coordinates": (
        "genomiccoordinates", "coordinates", "coordinate", "coord", "region",
        "genomicregion", "坐标", "基因组坐标",
    ),
    "coordinate_system": ("coordinatesystem", "坐标系统", "坐标系"),
    "start": (
        "start", "begin", "startposition", "chromstart", "exonstart",
        "exonstart0base", "upstreames", "upstreames", "longexonstart0base",
        "riexonstart0base", "起点", "起始",
    ),
    "end": (
        "end", "stop", "endposition", "chromend", "exonend", "exonend0base",
        "downstreames", "downstreames", "longexonend0base", "riexonend0base",
        "终点", "终止",
    ),
    "mean_PSI_group1": (
        "meanpsigroup1", "meangroup1psi", "psigroup1", "group1psi", "psi1",
        "meanpsi1", "avgpsi1", "avgpsigroup1", "controlpsi", "ctrlpsi",
        "psictrl", "psicontrol", "psicontrolgroup", "inclevel1", "inclvl1",
        "组1psi", "对照组psi", "对照psi",
    ),
    "mean_PSI_group2": (
        "meanpsigroup2", "meangroup2psi", "psigroup2", "group2psi", "psi2",
        "meanpsi2", "avgpsi2", "avgpsigroup2", "treatpsi", "casepsi",
        "psitreat", "psitreatment", "psitreated", "inclevel2", "inclvl2",
        "组2psi", "实验组psi", "处理组psi",
    ),
    "delta_PSI": (
        "deltapsi", "deltaps", "dpsi", "dpsidelta", "psidifference", "psidelta",
        "psidiff", "delta", "差异psi", "psidelta值",
    ),
    "p_value": ("pvalue", "pval", "pvalues", "p", "p值", "显著性"),
    "FDR": (
        "fdr", "qvalue", "qval", "q", "padj", "adjp", "adjustedp",
        "adjustedpvalue", "fdrbh", "bh", "校正p值", "fdr值",
    ),
    "inclusion_reads": (
        "inclusionreads", "inclusionreadcount", "inclusioncount", "ijc",
        "inclusion", "包含reads", "包含读数",
    ),
    "exclusion_reads": (
        "exclusionreads", "exclusionreadcount", "exclusioncount", "sjc",
        "exclusion", "排除reads", "排除读数",
    ),
    "total_support_reads": (
        "totalsupportreads", "totalreads", "supportreads", "totalcount",
        "总reads", "支持reads",
    ),
    "valid_sample_count": (
        "validsamplecount", "validsamples", "nvalid", "有效样本数",
    ),
    "psi_missing_rate": ("psimissingrate", "missingrate", "missrate", "缺失率"),
    "single_sample_driven": ("singlesampledriven", "单样本驱动"),
    "mapping_ambiguity": ("mappingambiguity", "multimapping", "比对歧义"),
    "confidence_level": ("confidencelevel", "confidence", "置信度"),
}

METADATA_SYNONYMS: dict[str, tuple[str, ...]] = {
    "sample_id": (
        "sampleid", "sample", "samplename", "id", "runsampleid", "样本id",
        "样本编号", "样本",
    ),
    "group": (
        "group", "condition", "treatment", "groupname", "class", "status",
        "分组", "组别", "条件",
    ),
    "condition": ("condition", "disease", "phenotype", "条件", "疾病"),
    "tissue": ("tissue", "organ", "组织"),
    "batch": ("batch", "plate", "run", "批次"),
}

EVENT_TYPE_ALIASES: dict[str, tuple[str, ...]] = {
    "SE": (
        "se", "skippedexon", "exonskipping", "skippingexon", "skippedexons",
        "cassetteexon", "cassette", "es", "外显子跳跃", "外显子跳过",
    ),
    "MXE": (
        "mxe", "mutuallyexclusiveexons", "mutuallyexclusive", "exclusiveexons",
        "mutualexclusion", "互斥外显子",
    ),
    "A5SS": (
        "a5ss", "alt5", "alternative5", "alternative5splicesite", "5ss",
        "donor", "alternativedonor", "可变5剪接位点",
    ),
    "A3SS": (
        "a3ss", "alt3", "alternative3", "alternative3splicesite", "3ss",
        "acceptor", "alternativeacceptor", "可变3剪接位点",
    ),
    "RI": (
        "ri", "retainedintron", "intronretention", "retention", "intron",
        "内含子保留",
    ),
}

CONTROL_HINTS = (
    "ctrl", "control", "untreated", "vehicle", "wildtype", "wt", "normal",
    "mock", "igg", "group1", "grp1", "对照", "正常", "未处理", "野生", "组1",
)
TREAT_HINTS = (
    "treat", "trt", "treatment", "case", "ko", "knockout", "kd", "knockdown",
    "overexpr", "overexpression", "oe", "drug", "disease", "tumor", "cancer",
    "patient", "mutant", "group2", "grp2", "处理", "实验", "疾病", "肿瘤",
    "过表达", "敲除", "组2",
)

_NA_VALUES = {
    "", "na", "n/a", "nan", "none", "null", "nil", "-", "--", ".", "inf",
    "+inf", "-inf", "notavailable", "missing",
}

VALIDATION_ZH: dict[str, str] = {
    "no_events": "数据集中没有任何剪接事件。",
    "missing_event_id": "{n} 个事件缺少 event_id。",
    "duplicate_event_id": "{n} 个 event_id 重复。",
    "missing_gene": "{n} 个事件缺少基因标识。",
    "unknown_event_type": "存在标准之外的剪接类型（SE/MXE/A5SS/A3SS/RI）。",
    "no_fdr": "未检测到 FDR/q 值；显著性筛选将选不出事件。",
    "partial_fdr": "{n} 个事件缺少 FDR。",
    "missing_delta_psi": "{n} 个事件缺少 ΔPSI。",
    "psi_out_of_range": "{n} 个 PSI 值超出 [0,1]。",
    "single_group": "样本元数据少于两组，差异分析无法进行。",
    "psi_sample_mismatch": "每样本 PSI 列与元数据样本 ID 不匹配。",
}


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


# 中文备注：数据接入：辅助处理norm（参数：value）
def _norm(value: Any) -> str:
    """Lowercase, spell out Greek letters, drop punctuation and spaces."""
    text = str(value or "").strip().lower()
    for source, target in (
        ("δ", "delta"),
        ("Δ", "delta"),
        ("ψ", "psi"),
        ("Ψ", "psi"),
        ("σ", "sigma"),
        ("α", "alpha"),
        ("β", "beta"),
    ):
        text = text.replace(source, target)
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", text)


def _truncate(value: Any, limit: int = MAX_CELL_CHARS) -> str:
    """截断过长的单元格文本：超出上限时保留前 limit-1 个字符并补省略号，用于展示与送入模型。"""
    text = str(value if value is not None else "").strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"


# 中文备注：数据接入：辅助处理scrub（参数：text）
def _scrub(text: str) -> str:
    """Remove anything that looks like a credential from surfaced errors."""
    cleaned = re.sub(r"(sk-[A-Za-z0-9_\-]{8,})", "sk-****", str(text or ""))
    cleaned = re.sub(r"(?i)(api[_\-]?key\s*[=:]\s*)\S+", r"\1****", cleaned)
    return cleaned[:300]


def _issue(severity: str, code: str, message_zh: str, message_en: str) -> dict[str, str]:
    """构造一条中英双语问题记录（severity / code / message / message_en），供预览与报告展示。"""
    return {
        "severity": severity,
        "code": code,
        "message": message_zh,
        "message_en": message_en,
    }


def _unique_headers(headers: Sequence[str]) -> list[str]:
    """规范化表头：空表头补成 column_<序号>，重名依次追加 _2、_3 等后缀，保证列名唯一。"""
    seen: Counter[str] = Counter()
    result: list[str] = []
    for index, raw in enumerate(headers):
        name = str(raw or "").strip() or f"column_{index + 1}"
        seen[name] += 1
        result.append(name if seen[name] == 1 else f"{name}_{seen[name]}")
    return result


# ---------------------------------------------------------------------------
# profiling
# ---------------------------------------------------------------------------


@dataclass
class FileProfile:
    """Deterministic description of one delimited input file."""

    path: Path
    name: str
    supported: bool = True
    encoding: str = ""
    delimiter: str = ","
    file_kind: str = "delimited"
    header_row: int = 0
    headers: list[str] = field(default_factory=list)
    sample_rows: list[list[str]] = field(default_factory=list)
    row_count: int = 0
    truncated: bool = False
    notes: list[str] = field(default_factory=list)
    error: str = ""
    source_rows: list[list[str]] = field(default_factory=list)
    declared_version: str = ""
    sample_complete: bool = False

    @property
    def suffix(self) -> str:
        """返回文件扩展名（小写，含点）。"""
        return self.path.suffix.lower()

    @property
    def width(self) -> int:
        """返回表头列数，即数据行的标准宽度。"""
        return len(self.headers)

    # 中文备注：数据接入：辅助处理列值（参数：header、limit）
    def column_values(self, header: str, limit: int = 40) -> list[str]:
        """Distinct non-empty values for ``header`` (capped scan)."""
        try:
            index = self.headers.index(header)
        except ValueError:
            return []
        values: list[str] = []
        seen: set[str] = set()
        for count, row in enumerate(self.iter_rows()):
            if count >= VALUE_SCAN_ROWS:
                break
            value = row[index].strip() if index < len(row) else ""
            if not value or value in seen or _norm(value) in _NA_VALUES:
                continue
            seen.add(value)
            values.append(value)
            if len(values) >= limit:
                break
        return values

    # 中文备注：数据接入：辅助处理iter行（参数：无）
    def iter_rows(self, *, align: bool = True) -> Iterator[list[str]]:
        """Yield data rows after the detected header, aligned to its width."""
        for index, row in enumerate(_raw_table_rows(self.path, self.file_kind, self.encoding, self.delimiter)):
            if index <= self.header_row:
                continue
            if not any(str(cell).strip() for cell in row):
                continue
            if align and len(row) < self.width:
                row = list(row) + [""] * (self.width - len(row))
            elif align and len(row) > self.width:
                row = row[: self.width]
            yield row

    def to_dict(self) -> dict[str, Any]:
        """导出文件画像的可序列化字典（编码、分隔符、表头、行数等），供前端与处理日志展示。"""
        return {
            "name": self.name,
            "supported": self.supported,
            "encoding": self.encoding,
            "delimiter": self.delimiter,
            "file_kind": self.file_kind,
            "header_row": self.header_row,
            "headers": self.headers,
            "column_count": self.width,
            "row_count": self.row_count,
            "truncated": self.truncated,
            "notes": self.notes,
            "error": self.error,
        }


# 中文备注：数据接入：辅助处理decodehead（参数：raw）
def _decode_head(raw: bytes) -> tuple[str, str]:
    """Return ``(encoding, text)`` for a byte sample, tolerating Excel exports."""
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        try:
            return "utf-16", raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        if text.count("\ufffd") <= max(1, len(text) // 2000):
            return encoding, text
    return "latin-1", raw.decode("latin-1", errors="replace")


def _head_text(path: Path) -> tuple[bytes, str, str]:
    """读取文件头部若干字节（自动处理 .gz），解码为文本并丢弃可能被截断的末行，返回 (原始字节, 编码, 文本)。"""
    opener = gzip.open if path.name.lower().endswith(".gz") else Path.open
    with opener(path, "rb") as handle:
        raw = handle.read(HEAD_BYTES)
    encoding, text = _decode_head(raw)
    if len(raw) >= HEAD_BYTES and "\n" in text:
        text = text.rsplit("\n", 1)[0]
    return raw, encoding, text


# 中文备注：数据接入：辅助处理raw表行（参数：path、kind、encoding、delimiter）
def _raw_table_rows(path: Path, kind: str, encoding: str, delimiter: str) -> Iterator[list[str]]:
    """Read a real spreadsheet or delimited text without trusting its suffix."""
    if kind == "xlsx":
        from openpyxl import load_workbook

        with path.open("rb") as source:
            workbook = load_workbook(source, read_only=True, data_only=True)
            try:
                for row in workbook.active.iter_rows(values_only=True):
                    yield ["" if cell is None else str(cell) for cell in row]
            finally:
                workbook.close()
    elif kind == "xls":
        import xlrd

        workbook = xlrd.open_workbook(str(path), on_demand=True)
        try:
            sheet = workbook.sheet_by_index(0)
            for index in range(sheet.nrows):
                yield ["" if cell is None else str(cell) for cell in sheet.row_values(index)]
        finally:
            workbook.release_resources()
    else:
        opener = gzip.open if path.name.lower().endswith(".gz") else Path.open
        with opener(path, "rt", encoding=encoding or "utf-8-sig", newline="") as handle:
            yield from csv.reader(handle, delimiter=delimiter, skipinitialspace=delimiter == " ")


def _detect_delimiter(text: str, suffix: str) -> str:
    """在 , 制表符 ; | 中挑选让前 20 行列数最一致的分隔符，扩展名对应的默认值加权。"""
    lines = [line for line in text.splitlines() if line.strip()][:20]
    if not lines:
        return "\t" if suffix in {".tsv", ".tab"} else ","
    default = "\t" if suffix in {".tsv", ".tab"} else ","
    best = default
    best_score = -1.0
    for delimiter in (",", "\t", ";", "|"):
        counts: list[int] = []
        for line in lines:
            try:
                counts.append(len(next(csv.reader([line], delimiter=delimiter))))
            except csv.Error:
                counts.append(1)
        mode, frequency = Counter(counts).most_common(1)[0]
        if mode < 2:
            continue
        consistency = frequency / len(counts)
        score = consistency * 12 + min(mode, 24) + (1.5 if delimiter == default else 0)
        if score > best_score:
            best_score = score
            best = delimiter
    return best


def _looks_numeric(value: str) -> bool:
    """判断单元格是否可解析为数值，容忍百分号、千分位逗号以及 <、≤、~ 等前缀。"""
    text = str(value or "").strip().replace("%", "").lstrip("<>≤≥")
    if not text:
        return False
    try:
        float(text.replace(",", ""))
        return True
    except ValueError:
        return False


def _header_hit_count(cells: Sequence[str]) -> int:
    """统计一行中有多少单元格命中事件列或元数据列的同义词表，作为表头行的加分项。"""
    hits = 0
    for cell in cells:
        normalized = _norm(cell)
        if not normalized:
            continue
        for synonyms in (*COLUMN_SYNONYMS.values(), *METADATA_SYNONYMS.values()):
            if normalized in {_norm(alias) for alias in synonyms}:
                hits += 1
                break
    return hits


def _detect_header_row(rows: Sequence[Sequence[str]]) -> int:
    """在前 15 行中按非空列数、唯一性、非数值比例、后续行宽度一致性与同义词命中率评分，返回最可能的表头行下标。"""
    best_index = 0
    best_score = float("-inf")
    for index, row in enumerate(rows[:HEADER_SCAN_ROWS]):
        cells = [str(cell).strip() for cell in row]
        nonempty = sum(1 for cell in cells if cell)
        if nonempty < 2:
            continue
        unique = len({cell.lower() for cell in cells if cell}) / max(nonempty, 1)
        numeric = sum(1 for cell in cells if _looks_numeric(cell)) / max(nonempty, 1)
        textual = sum(
            1
            for cell in cells
            if cell and not _looks_numeric(cell) and len(cell) <= 80
        ) / max(nonempty, 1)
        width_match = 0.0
        following = [
            len([c for c in candidate if str(c).strip()])
            for candidate in rows[index + 1 : index + 4]
        ]
        if following:
            width_match = sum(1 for width in following if width == nonempty) / len(following)
        score = (
            min(nonempty, 12) * 0.6
            + unique * 2.0
            + (1.0 - numeric) * 2.5
            + textual * 1.5
            + width_match * 2.0
            + _header_hit_count(cells) * 1.2
            - index * 0.08
        )
        if score > best_score:
            best_score = score
            best_index = index
    return best_index


# 中文备注：数据接入：辅助处理画像文件（参数：path、count_rows）
def profile_file(path: Path, *, count_rows: bool = True) -> FileProfile:
    """Profile one file; never raises for unreadable/unsupported inputs."""
    profile = FileProfile(path=path, name=path.name)
    if not path.is_file():
        profile.supported = False
        profile.error = "not a file"
        return profile
    lowered_name = path.name.lower()
    suffix = Path(path.stem).suffix.lower() if path.suffix.lower() == ".gz" else path.suffix.lower()
    if suffix in {".voila", ".majiq"}:
        profile.supported = False
        profile.error = "Binary MAJIQ/VOILA input: export a supported VOILA TSV for review."
        return profile
    if path.suffix.lower() not in SUPPORTED_SUFFIXES and not lowered_name.endswith(COMPRESSED_TABLE_SUFFIXES):
        profile.supported = False
        profile.notes.append(
            f"unsupported extension {path.suffix or '(none)'}"
        )
        return profile
    try:
        if path.stat().st_size == 0:
            profile.supported = False
            profile.error = "empty file"
            return profile
        with path.open("rb") as handle:
            signature = handle.read(8)
        if signature.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            profile.file_kind = "xls"
        elif signature.startswith(b"PK\x03\x04") and path.suffix.lower() in {".xls", ".xlsx", ".xlsm"}:
            profile.file_kind = "xlsx"
        elif path.suffix.lower() in {".xlsx", ".xlsm"}:
            profile.supported = False
            profile.error = "Excel extension does not contain a valid XLSX workbook"
            return profile
        if profile.file_kind == "delimited":
            raw, encoding, text = _head_text(path)
            profile.encoding = encoding
            if "\x00" in text:
                raise ValueError("binary content in a delimited text file")
            lines = text.splitlines()
            first_data = next((index for index, line in enumerate(lines) if line.strip() and (
                not line.lstrip().startswith("#") or line.lower().startswith("#gene name\tgene id\tlsv id\t")
            )), len(lines))
            comments = "\n".join(lines[:first_data])
            version = re.search(r'"voila_version"\s*:\s*"([^"\r\n]{1,80})"', comments)
            if version:
                profile.declared_version = version[1]
            body = "\n".join(lines[first_data:])
            profile.delimiter = _detect_delimiter(body, ".tsv" if suffix in {".xls", ".psi", ".ioe", ".dpsi"} else suffix)
            if len(lines) > first_data + 1 and sources.INTRON_ID.fullmatch(
                lines[first_data + 1].split(maxsplit=1)[0] if lines[first_data + 1].strip() else ""
            ) and "\t" not in lines[first_data + 1]:
                profile.delimiter = " "
            table_rows = list(csv.reader(io.StringIO(body), delimiter=profile.delimiter,
                                         skipinitialspace=profile.delimiter == " "))
            rows = [[line] for line in lines[:first_data]] + table_rows
            # Some native layouts omit the header cell above the row IDs.
            if len(table_rows) > 1 and len(table_rows[0]) + 1 == len(table_rows[1]):
                first_id = table_rows[1][0]
                if (sources.SUPPA_ID.fullmatch(first_id) or sources.SUPPA_ISOFORM_ID.fullmatch(first_id)
                        or sources.INTRON_ID.fullmatch(first_id)):
                    table_rows[0].insert(0, "")
            if path.suffix.lower() == ".xls":
                profile.notes.append(".xls filename contains delimited text, not a binary workbook")
        else:
            rows = list(islice(_raw_table_rows(path, profile.file_kind, "", ""), HEADER_SCAN_ROWS + SAMPLE_ROWS + 4))
        if not rows:
            profile.supported = False
            profile.error = "no rows"
            return profile
        header_row = _detect_header_row(rows)
        if profile.file_kind == "delimited":
            if table_rows and sources.is_headerless_suppa(table_rows[:SAMPLE_ROWS], suffix):
                # Point one row before the first record so iter_rows also keeps it.
                header_row = first_data - 1
                pairs = (len(table_rows[0]) - 1) // 2
                profile.headers = ["event_id", *(f"comparison_{i}_{metric}"
                                   for i in range(1, pairs + 1) for metric in ("dPSI", "p-val"))]
            elif first_data:
                header_row = first_data + _detect_header_row(rows[first_data:])
        while not profile.headers and header_row < len(rows) and not any(str(cell).strip() for cell in rows[header_row]):
            header_row += 1
        if header_row >= len(rows):
            profile.supported = False
            profile.error = "no header row detected"
            return profile
        profile.header_row = header_row
        if not profile.headers:
            profile.headers = _unique_headers(rows[header_row])
        data_rows = [row for row in rows[header_row + 1:] if any(str(cell).strip() for cell in row)]
        profile.sample_complete = (profile.file_kind == "delimited"
                                   and len(raw) < HEAD_BYTES and len(data_rows) <= SAMPLE_ROWS)
        for row in data_rows[:SAMPLE_ROWS]:
            padded = list(row) + [""] * max(0, profile.width - len(row))
            profile.sample_rows.append([_truncate(cell) for cell in padded[: profile.width]])
            profile.source_rows.append([str(cell).strip() for cell in row])
        if not profile.sample_rows and profile.width:
            profile.notes.append("no data rows found below the header")
        if count_rows and path.stat().st_size <= MAX_PROFILE_COUNT_BYTES:
            profile.row_count, profile.truncated = _count_rows(path, profile)
        elif count_rows:
            profile.truncated = True
            profile.notes.append("row count skipped for large file; preview uses headers and sample rows")
        return profile
    except Exception as error:  # malformed vendor workbooks must not crash the preview
        profile.supported = False
        profile.error = f"cannot read file: {error}"
        return profile


def _count_rows(path: Path, profile: FileProfile) -> tuple[int, bool]:
    """统计表头之后的数据行数，达到上限即停止并返回 (行数, 是否被截断)。"""
    count = 0
    try:
        for index, row in enumerate(_raw_table_rows(path, profile.file_kind, profile.encoding, profile.delimiter)):
            if index <= profile.header_row or not any(str(cell).strip() for cell in row):
                continue
            count += 1
            if count >= MAX_COUNT_ROWS:
                return count, True
    except (OSError, UnicodeError, csv.Error, ValueError):
        return count, False
    return count, False


def _profile_directory(directory: Path, *, count_rows: bool = True) -> list[FileProfile]:
    """递归扫描目录下受支持的表格文件（跳过隐藏文件，事件/元数据相关命名优先），逐个画像并返回列表。"""
    profiles: list[FileProfile] = []
    candidates = [path for path in directory.rglob("*")
                  if path.is_file() and not path.name.startswith(".")
                  and (path.suffix.lower() in SUPPORTED_SUFFIXES or path.name.lower().endswith(COMPRESSED_TABLE_SUFFIXES))]
    candidates.sort(key=lambda path: (
        0 if any(token in path.name.lower() for token in ("event", "mats", "psi", "splice", "metadata")) else 1,
        len(path.relative_to(directory).parts), str(path).lower(),
    ))
    for path in candidates[:MAX_PROFILE_FILES]:
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() in {".json", ".png", ".pdf", ".log"}:
            continue
        profile = profile_file(path, count_rows=count_rows)
        profile.name = str(path.relative_to(directory)).replace("\\", "/")
        profiles.append(profile)
    return profiles


def _complete_profile_counts(profiles: Sequence[FileProfile]) -> None:
    for profile in profiles:
        if not profile.supported:
            continue
        if profile.path.stat().st_size <= MAX_PROFILE_COUNT_BYTES:
            profile.row_count, profile.truncated = _count_rows(profile.path, profile)
        else:
            profile.truncated = True
            profile.notes.append("row count skipped for large file; preview uses headers and sample rows")


# ---------------------------------------------------------------------------
# heuristic mapping
# ---------------------------------------------------------------------------


def _synonym_score(header: str, synonyms: Sequence[str]) -> float:
    """给表头与某字段同义词的相似度打分：完全一致 1.0、互为前缀 0.88、包含 0.8，其余 0。"""
    normalized = _norm(header)
    if not normalized:
        return 0.0
    normalized_synonyms = {_norm(alias) for alias in synonyms if _norm(alias)}
    if normalized in normalized_synonyms:
        return 1.0
    for alias in normalized_synonyms:
        if len(alias) < 4:
            continue
        if normalized.startswith(alias) or (
            alias.startswith(normalized) and len(normalized) >= 4
        ):
            return 0.88
        if alias in normalized:
            return 0.8
    return 0.0


_FIELD_PRIORITY = {"gene_symbol": 3, "gene_id": 2, "event_type": 2}


# 中文备注：数据接入：映射列（参数：headers、synonyms、threshold、strict_fields）
def _map_columns(
    headers: Sequence[str],
    synonyms: Mapping[str, Sequence[str]],
    *,
    threshold: float = 0.72,
    strict_fields: Iterable[str] = (),
) -> dict[str, str]:
    """Assign at most one header per field, best score first."""
    strict = set(strict_fields)
    candidates: list[tuple[float, str, int, str]] = []
    for field_name, field_synonyms in synonyms.items():
        for index, header in enumerate(headers):
            score = _synonym_score(header, field_synonyms)
            if field_name in strict and score < 1.0:
                continue
            if score >= threshold:
                candidates.append((score, field_name, index, header))
    candidates.sort(key=lambda item: (-item[0], item[2], -_FIELD_PRIORITY.get(item[1], 0), item[1]))
    mapping: dict[str, str] = {}
    used_indices: set[int] = set()
    for _score, field_name, index, header in candidates:
        if field_name in mapping or index in used_indices:
            continue
        mapping[field_name] = header
        used_indices.add(index)
    return mapping


# 中文备注：数据接入：检测样本列（参数：profile、mapped_headers）
def _detect_sample_columns(profile: FileProfile, mapped_headers: set[str]) -> dict[str, str]:
    """Find per-sample PSI columns and derive a sample id from each header."""
    sample_columns: dict[str, str] = {}
    used_ids: set[str] = set()
    for header in profile.headers:
        if header in mapped_headers:
            continue
        raw = header.strip()
        lowered = raw.lower()
        prefix = ""
        for candidate in ("psi_", "psi.", "psi-", "psi ", "psi:"):
            if lowered.startswith(candidate):
                prefix = raw[: len(candidate)]
                break
        if not prefix:
            continue
        sample_id = raw[len(prefix) :].strip(" _-.:")
        if not sample_id or sample_id in used_ids:
            continue
        used_ids.add(sample_id)
        sample_columns[header] = sample_id
    return sample_columns


def _normalize_event_type(value: Any) -> str | None:
    """把英文全称、缩写或中文的剪接类型标签归一化为 SE/MXE/A5SS/A3SS/RI，无法识别返回 None。"""
    normalized = _norm(value)
    if not normalized:
        return None
    if normalized.upper() in AS_EVENT_TYPES:
        return normalized.upper()
    for canonical, aliases in EVENT_TYPE_ALIASES.items():
        for alias in aliases:
            normalized_alias = _norm(alias)
            if not normalized_alias:
                continue
            if normalized == normalized_alias:
                return canonical
            if len(normalized_alias) >= 4 and (
                normalized_alias in normalized or normalized in normalized_alias
            ):
                return canonical
    return None


def _event_type_map(profile: FileProfile, header: str | None) -> dict[str, str]:
    """扫描剪接类型列的实际取值，返回该文件 {原始标签: 标准类型} 的映射。"""
    if not header or header not in profile.headers:
        return {}
    result: dict[str, str] = {}
    for value in profile.column_values(header):
        canonical = _normalize_event_type(value)
        if canonical:
            result[value] = canonical
    return result


def _infer_group(sample_id: str) -> str | None:
    """根据样本名中的关键词推断生物学分组，命中对照组提示词返回 Control、处理组提示词返回 Treatment，否则 None。"""
    normalized = _norm(sample_id)
    if any(_norm(hint) in normalized for hint in CONTROL_HINTS):
        return "Control"
    if any(_norm(hint) in normalized for hint in TREAT_HINTS):
        return "Treatment"
    return None

def _pick_groups(values: Sequence[str]) -> dict[str, str]:
    """从元数据的分组取值中挑出对照与处理标签，返回 {'group1': 对照, 'group2': 处理}；取值不足两个返回空字典。"""
    clean = [str(value).strip() for value in values if str(value).strip()]
    if len(clean) < 2:
        return {}
    control = next(
        (value for value in clean if any(_norm(hint) in _norm(value) for hint in CONTROL_HINTS)),
        clean[0],
    )
    treatment = next(
        (
            value
            for value in clean
            if value != control
            and any(_norm(hint) in _norm(value) for hint in TREAT_HINTS)
        ),
        next((value for value in clean if value != control), clean[-1]),
    )
    return {"group1": control, "group2": treatment}


def _metadata_profile(profiles: Sequence[FileProfile]) -> FileProfile | None:
    """在已画像文件中挑选最像样本元数据的表（含样本 ID 与分组列、文件名带 metadata/sample 等），得分不足时返回 None。"""
    best: FileProfile | None = None
    best_score = 0.0
    for profile in profiles:
        if not profile.supported or not profile.headers:
            continue
        columns = _map_columns(profile.headers, METADATA_SYNONYMS)
        score = 0.0
        if "sample_id" in columns:
            score += 2.0
        if "group" in columns:
            score += 3.0
        lowered = profile.name.lower()
        if any(token in lowered for token in ("metadata", "sample", "design", "group")):
            score += 1.0
        if any(token in lowered for token in ("event", "psi", "mats", "splice")):
            score -= 1.5
        if score > best_score:
            best_score = score
            best = profile
    return best if best_score >= 3.0 else None


@dataclass
class _Candidate:
    profile: FileProfile
    columns: dict[str, str]
    sample_columns: dict[str, str]
    score: float


def _candidate_for(profile: FileProfile) -> _Candidate | None:
    """评估单个文件能否作为事件表：映射标准列、检测每样本 PSI 列并给出可信度打分；缺基因列或缺定量/显著性列时返回 None。"""
    if not profile.supported or not profile.headers:
        return None
    if _is_expression_quantification(profile) or _is_transcript_quantification(profile):
        return None
    # Group means must match an exact synonym: PSI_control_1 is one sample, not
    # the control-group mean, even though it starts with "PSI_control".
    columns = _map_columns(
        profile.headers,
        COLUMN_SYNONYMS,
        strict_fields={"mean_PSI_group1", "mean_PSI_group2"},
    )
    mapped_headers = set(columns.values())
    sample_columns = _detect_sample_columns(profile, mapped_headers)
    if not ("gene_symbol" in columns or "gene_id" in columns):
        return None
    quantitative = (
        "delta_PSI" in columns
        or ("mean_PSI_group1" in columns and "mean_PSI_group2" in columns)
        or bool(sample_columns)
    )
    significance = "FDR" in columns or "p_value" in columns
    if not quantitative and not significance:
        return None
    score = 0.0
    score += 4.0
    score += 3.0 if "delta_PSI" in columns else 0.0
    score += 2.0 if {"mean_PSI_group1", "mean_PSI_group2"} <= set(columns) else 0.0
    score += 0.8 if sample_columns else 0.0
    score += 3.0 if "FDR" in columns else (1.5 if "p_value" in columns else 0.0)
    score += 1.0 if "event_type" in columns else 0.0
    score += 1.0 if (
        "genomic_coordinates" in columns
        or {"chromosome", "start", "end"} <= set(columns)
    ) else 0.0
    if profile.row_count:
        score += 0.5
    lowered = profile.name.lower()
    if any(token in lowered for token in ("metadata", "sample", "design")):
        score -= 2.0
    if any(token in lowered for token in ("event", "psi", "mats", "splice", "as_")):
        score += 0.4
    return _Candidate(profile=profile, columns=columns, sample_columns=sample_columns, score=score)


# 中文备注：数据接入：判断transcriptquantification（参数：profile）
def _is_transcript_quantification(profile: FileProfile) -> bool:
    """Recognize long-read transcript abundance without calling it event PSI."""
    headers = {_norm(header) for header in profile.headers}
    name = profile.name.lower()
    bambu = {"txname", "geneid"} <= headers and profile.width > 4
    named_counts = ("transcript" in name or "isoform" in name) and any(
        token in name for token in ("count", "cpm", "tpm", "abundance")
    )
    return profile.supported and (bambu or named_counts)


# 中文备注：数据接入：判断expressionquantification（参数：profile）
def _is_expression_quantification(profile: FileProfile) -> bool:
    """Expression abundance columns are not event-level inclusion ratios."""
    headers = [header.lower() for header in profile.headers]
    abundance = sum(header.startswith(("fpkm_", "tpm_", "read_count_", "norm_read_count_", "counts_")) for header in headers)
    return profile.supported and abundance >= 2 and not any(header.startswith("psi_") for header in headers)


def _heuristic_mapping(profiles: Sequence[FileProfile]) -> tuple[dict[str, Any], FileProfile | None, _Candidate | None]:
    """仅用列名同义词从画像结果中选出最优事件表与元数据表，生成含列映射、每样本 PSI 列、类型映射和分组的启发式映射。"""
    candidates = [candidate for profile in profiles if (candidate := _candidate_for(profile))]
    candidates.sort(key=lambda item: item.score, reverse=True)
    candidate = candidates[0] if candidates else None
    metadata = _metadata_profile(profiles)
    if candidate is not None and metadata is not None and metadata.name == candidate.profile.name:
        metadata = None
    if candidate is None:
        return {}, metadata, None
    profile = candidate.profile
    mapping: dict[str, Any] = {
        "event_file": profile.name,
        "metadata_file": metadata.name if metadata else None,
        "delimiter": profile.delimiter,
        "encoding": profile.encoding,
        "header_row": profile.header_row,
        "columns": dict(candidate.columns),
        "sample_columns": dict(candidate.sample_columns),
        "event_type_map": _event_type_map(profile, candidate.columns.get("event_type")),
        "delta_direction": "group2-group1",
        "fdr_from_p": "auto",
        "coordinate_system": "unknown",
        "source_tool": profile.path.stem,
    }
    if metadata:
        metadata_columns = _map_columns(metadata.headers, METADATA_SYNONYMS)
        mapping["metadata_columns"] = metadata_columns
        group_header = metadata_columns.get("group")
        if group_header:
            mapping["groups"] = _pick_groups(metadata.column_values(group_header))
    if not mapping.get("groups"):
        inferred = {_infer_group(sample_id) for sample_id in candidate.sample_columns.values()}
        if {"Control", "Treatment"} <= inferred:
            mapping["groups"] = {"group1": "Control", "group2": "Treatment"}
    if candidate.sample_columns:
        mapping["sample_groups"] = {
            sample_id: _infer_group(sample_id) or ""
            for sample_id in candidate.sample_columns.values()
        }
    return mapping, metadata, candidate


# ---------------------------------------------------------------------------
# model-assisted mapping
# ---------------------------------------------------------------------------

_INGEST_SYSTEM = """You are the data-ingestion agent of EpitopeRank, an alternative-splicing analysis platform.
Your job is to map a messy tabular export onto a fixed event schema. You may only use the file names and
column headers that are supplied; never invent them. Return a single JSON object and nothing else.
If a field cannot be mapped, omit it or use null. Prefer the heuristic guess when it is already correct.
Transcript counts/CPM/TPM are not event PSI. Never map abundance columns to per-sample PSI, and never
invent event types, p-values, FDR, biological groups, or genomic coordinates."""


def _is_local_llm(enhancer: Any = None, settings: Any = None) -> bool:
    """判断当前 LLM 端点是否为本机私有部署（127.0.0.1 / localhost / ::1）。"""
    for candidate in (
        getattr(enhancer, "base_url", ""),
        getattr(getattr(getattr(enhancer, "settings", None), "llm", None), "base_url", ""),
        getattr(getattr(settings, "llm", None), "base_url", ""),
        os.getenv("MODEL_API_BASE_URL", ""),
    ):
        text = str(candidate or "").strip()
        if text:
            return is_local_url(text)
    return False


def _redact_cell(value: Any) -> str:
    """将样例行原始单元格替换为不含隐私信息的类型占位符（不外发原始临床值）。"""
    text = str(value or "").strip()
    if not text or text.upper() in {"NA", "NAN", "NONE", "NULL", "-"}:
        return "<EMPTY>"
    if re.fullmatch(r"[+-]?\d+", text):
        return "<INT>"
    if re.fullmatch(r"[+-]?(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?%?", text):
        return "<FLOAT>"
    if re.fullmatch(r"(?:chr)?(?:[1-9]|1\d|2[0-2]|X|Y|M|MT):[\d,]+-[\d,]+(?:[:/][+-])?", text, re.I):
        return "<COORD>"
    if text in {"+", "-"}:
        return "<STRAND>"
    if text.upper() in set(AS_EVENT_TYPES):
        return text.upper()
    return "<TEXT>"


def _anonymize_sample_ids(sample_ids: Sequence[str]) -> tuple[dict[str, str], dict[str, str]]:
    """为样本 ID 生成确定性的本地脱敏占位符（SAMPLE_001, SAMPLE_002, ...）。"""
    real_to_anon: dict[str, str] = {}
    anon_to_real: dict[str, str] = {}
    for idx, sid in enumerate(sample_ids, start=1):
        text = str(sid or "").strip()
        if not text or text in real_to_anon:
            continue
        placeholder = f"SAMPLE_{idx:03d}"
        real_to_anon[text] = placeholder
        anon_to_real[placeholder] = text
    return real_to_anon, anon_to_real


def _build_sanitized_mapping_prompt(
    profiles: Sequence[FileProfile],
    heuristic: Mapping[str, Any],
    *,
    include_raw_samples: bool = False,
) -> tuple[str, dict[str, str], dict[str, str]]:
    """构造发送给模型的脱敏映射提示词，并返回本地可逆映射表。"""
    sample_columns = dict(heuristic.get("sample_columns") or {})
    sample_groups = dict(heuristic.get("sample_groups") or {})
    observed_sample_ids: list[str] = []
    for sid in list(sample_columns.values()) + list(sample_groups.keys()):
        if sid and str(sid) not in observed_sample_ids:
            observed_sample_ids.append(str(sid))
    for profile in profiles:
        for hdr in profile.headers:
            if hdr.lower().startswith("psi_") and hdr not in sample_columns:
                suffix = hdr[4:].strip()
                if suffix and suffix not in observed_sample_ids:
                    observed_sample_ids.append(suffix)
    real_to_anon_sample, anon_to_real_sample = _anonymize_sample_ids(observed_sample_ids)
    header_real_to_anon: dict[str, str] = {}
    header_anon_to_real: dict[str, str] = {}

    if not include_raw_samples:
        for profile in profiles:
            for hdr in profile.headers:
                if hdr in header_real_to_anon:
                    continue
                if hdr in sample_columns:
                    sid = str(sample_columns[hdr])
                    anon_sid = real_to_anon_sample.get(sid, sid)
                    anon_hdr = f"PSI_{anon_sid}"
                elif hdr.lower().startswith("psi_"):
                    suffix = hdr[4:].strip()
                    anon_sid = real_to_anon_sample.get(suffix)
                    anon_hdr = f"PSI_{anon_sid}" if anon_sid else hdr
                else:
                    anon_hdr = hdr
                if anon_hdr != hdr:
                    header_real_to_anon[hdr] = anon_hdr
                    header_anon_to_real[anon_hdr] = hdr

    files: list[dict[str, Any]] = []
    for profile in profiles:
        if not profile.supported or not profile.headers:
            continue
        raw_headers = [profile.headers[index] for index in range(min(len(profile.headers), 120))]
        sent_headers = [header_real_to_anon.get(h, h) for h in raw_headers]
        if include_raw_samples:
            sent_rows = [
                [_truncate(cell) for cell in row[:120]]
                for row in profile.sample_rows[:SAMPLE_ROWS]
            ]
        else:
            sent_rows = [
                [_redact_cell(cell) for cell in row[:120]]
                for row in profile.sample_rows[:SAMPLE_ROWS]
            ]
        files.append(
            {
                "name": profile.name,
                "row_count": profile.row_count,
                "headers": sent_headers,
                "sample_rows": sent_rows,
            }
        )
        if len(files) >= 8:
            break
    schema: dict[str, str] = {}
    descriptions = {
        "event_id": "stable event identifier",
        "gene_id": "gene identifier (Ensembl / NCBI)",
        "gene_symbol": "gene symbol",
        "event_type": "one of SE, MXE, A5SS, A3SS, RI",
        "chromosome": "chromosome name",
        "strand": "+ or -",
        "genomic_coordinates": "coordinates such as chr1:100-200",
        "mean_PSI_group1": "mean PSI of the control/group1 samples",
        "mean_PSI_group2": "mean PSI of the treatment/group2 samples",
        "delta_PSI": "delta PSI, group2 minus group1 unless stated otherwise",
        "p_value": "raw p-value",
        "FDR": "multiple-testing adjusted p-value (FDR/q/BH/padj)",
        "inclusion_reads": "reads supporting inclusion",
        "exclusion_reads": "reads supporting exclusion",
        "total_support_reads": "total supporting reads",
    }
    for key, description in descriptions.items():
        schema[key] = description
    sanitized_sample_columns = (
        sample_columns
        if include_raw_samples
        else {
            header_real_to_anon.get(col, col): real_to_anon_sample.get(str(sid), str(sid))
            for col, sid in sample_columns.items()
        }
    )
    sanitized_sample_groups = (
        sample_groups
        if include_raw_samples
        else {
            real_to_anon_sample.get(str(sid), str(sid)): grp
            for sid, grp in sample_groups.items()
        }
    )
    sanitized_columns = {
        field: header_real_to_anon.get(str(col), str(col))
        for field, col in (heuristic.get("columns") or {}).items()
    }
    payload = {
        "task": "map an alternative-splicing table to the EpitopeRank standard schema",
        "standard_schema": schema,
        "event_types": list(AS_EVENT_TYPES),
        "per_sample_psi_format": "PSI_<sample_id>",
        "files": files,
        "heuristic_guess": {
            "event_file": heuristic.get("event_file"),
            "metadata_file": heuristic.get("metadata_file"),
            "columns": sanitized_columns,
            "sample_columns": sanitized_sample_columns,
            "sample_groups": sanitized_sample_groups,
            "event_type_map": heuristic.get("event_type_map", {}),
        },
        "rules": [
            "Use exact header strings from the file; do not translate or rename headers.",
            "A transcript or gene abundance matrix is not an event table; leave event_file empty in that case.",
            "Choose event_file from the supplied file names; metadata_file is optional.",
            "Per-sample PSI columns are those that hold one PSI value per sample; return them in sample_columns as {header: sample_id}.",
            "Assign each listed sample ID to a biological group in sample_groups as {sample_id: group_label}. Use only the supplied sample IDs. Infer labels from sample names and metadata; leave uncertain samples empty for human review.",
            "Map event-type labels to SE/MXE/A5SS/A3SS/RI in event_type_map.",
            "delta_direction is 'group2-group1' or 'group1-group2'.",
            "Set fdr_from_p to true only when FDR must be approximated from the p-value column.",
            "Add short notes for anything a human should review.",
        ],
        "response_format": {
            "event_file": "string",
            "metadata_file": "string or null",
            "columns": {"gene_symbol": "header", "delta_PSI": "header"},
            "sample_columns": {"PSI_S1": "S1"},
            "sample_groups": {"S1": "Control"},
            "event_type_map": {"label": "SE"},
            "groups": {"group1": "label", "group2": "label"},
            "delta_direction": "group2-group1",
            "coordinate_system": "unknown",
            "fdr_from_p": False,
            "confidence": 0.0,
            "notes": ["..."],
        },
    }
    return json.dumps(payload, ensure_ascii=False, indent=2), header_anon_to_real, anon_to_real_sample


def _deanonymize_proposal(
    proposal: Any,
    header_anon_to_real: Mapping[str, str],
    sample_anon_to_real: Mapping[str, str],
) -> Any:
    """将大模型返回中的脱敏占位符（SAMPLE_001 / PSI_SAMPLE_001）在本地还原为原始标识。"""
    if not isinstance(proposal, Mapping):
        return proposal
    restored = dict(proposal)
    if isinstance(proposal.get("columns"), Mapping):
        restored["columns"] = {
            k: header_anon_to_real.get(str(v), v) for k, v in proposal["columns"].items()
        }
    if isinstance(proposal.get("sample_columns"), Mapping):
        restored["sample_columns"] = {
            header_anon_to_real.get(str(k), k): sample_anon_to_real.get(str(v), v)
            for k, v in proposal["sample_columns"].items()
        }
    if isinstance(proposal.get("sample_groups"), Mapping):
        restored["sample_groups"] = {
            sample_anon_to_real.get(str(k), k): v
            for k, v in proposal["sample_groups"].items()
        }
    return restored


def _mapping_prompt(
    profiles: Sequence[FileProfile],
    heuristic: Mapping[str, Any],
    *,
    include_raw_samples: bool = False,
) -> str:
    """构造发送给模型的脱敏映射提示词（非本机模型默认不发送原始样例值与真实样本 ID）。"""
    prompt, _, _ = _build_sanitized_mapping_prompt(
        profiles, heuristic, include_raw_samples=include_raw_samples
    )
    return prompt


# 中文备注：数据接入：辅助处理sanitize映射（参数：raw、profiles、heuristic、metadata_profile）
def _sanitize_mapping(
    raw: Mapping[str, Any] | Any,
    profiles: Sequence[FileProfile],
    heuristic: Mapping[str, Any],
    metadata_profile: FileProfile | None,
    *,
    allow_clear: bool = False,
) -> tuple[dict[str, Any], list[str], int]:
    """Merge a model proposal into the heuristic mapping, rejecting hallucinations.

    Returns ``(mapping, notes, accepted)`` where ``accepted`` counts proposals
    that survived header/file validation. Zero means the model produced
    nothing usable and the caller should report heuristic provenance.
    """
    notes: list[str] = []
    accepted = 0
    mapping: dict[str, Any] = dict(heuristic)
    by_name = {profile.name: profile for profile in profiles}
    if not isinstance(raw, Mapping):
        if raw is not None:
            notes.append("model returned a non-object mapping; heuristic mapping used")
        return mapping, notes, accepted

    candidate_name = str(raw.get("event_file") or "").strip()
    if candidate_name and candidate_name in by_name and by_name[candidate_name].supported:
        mapping["event_file"] = candidate_name
        accepted += 1
    elif candidate_name:
        notes.append(f"model selected unknown event file {candidate_name!r}; ignored")

    metadata_name = raw.get("metadata_file")
    if metadata_name in (None, ""):
        if "metadata_file" not in mapping:
            mapping["metadata_file"] = None
    elif str(metadata_name) in by_name and by_name[str(metadata_name)].supported:
        mapping["metadata_file"] = str(metadata_name)
        accepted += 1
    else:
        notes.append(f"model selected unknown metadata file {metadata_name!r}; ignored")

    event_profile = by_name.get(str(mapping.get("event_file") or ""))
    if event_profile is None:
        return mapping, notes, accepted

    columns = dict(heuristic.get("columns") or {})
    proposed_columns = raw.get("columns")
    if isinstance(proposed_columns, Mapping):
        lowered = {header.lower(): header for header in event_profile.headers}
        for field_name, header in proposed_columns.items():
            if field_name not in COLUMN_SYNONYMS and field_name not in {"start", "end", "coordinate_system"}:
                continue
            if header in (None, ""):
                if allow_clear:
                    columns.pop(field_name, None)
                continue
            resolved = lowered.get(str(header).strip().lower())
            if resolved is None:
                notes.append(f"model mapped {field_name} to unknown header {header!r}; ignored")
                continue
            columns[field_name] = resolved
            accepted += 1
    mapping["columns"] = columns

    if not ({"gene_symbol", "gene_id"} & set(columns)):
        fallback = by_name.get(str(heuristic.get("event_file") or ""))
        if fallback is not None and fallback is not event_profile:
            event_profile = fallback
            mapping["event_file"] = fallback.name
            mapping["columns"] = dict(heuristic.get("columns") or {})
            notes.append("mapping left no gene column; reverted to the heuristic event file")
            accepted = 0

    sample_columns = dict(heuristic.get("sample_columns") or {})
    proposed_samples = raw.get("sample_columns")
    if isinstance(proposed_samples, Mapping):
        valid_headers = set(event_profile.headers)
        for header, sample_id in proposed_samples.items():
            header = str(header or "").strip()
            sample_id = str(sample_id or "").strip()
            if header in valid_headers and sample_id:
                if sample_id in sample_columns.values() and sample_columns.get(header) != sample_id:
                    continue
                sample_columns[header] = sample_id
                accepted += 1
            elif header:
                notes.append(f"model proposed unknown sample column {header!r}; ignored")
    if sample_columns:
        mapping["sample_columns"] = sample_columns
    else:
        mapping.pop("sample_columns", None)
    sample_ids = set(sample_columns.values())
    sample_groups = {sample_id: str(group or "").strip() for sample_id, group in
                     (heuristic.get("sample_groups") or {}).items() if sample_id in sample_ids}
    if isinstance(raw.get("sample_groups"), Mapping):
        for sample_id, group in raw["sample_groups"].items():
            if sample_id not in sample_ids:
                notes.append(f"unknown sample ID {sample_id!r}; ignored")
                continue
            label = str(group or "").strip()[:80]
            if label:
                sample_groups[sample_id] = label
                accepted += 1
            elif allow_clear:
                sample_groups[sample_id] = ""
    mapping["sample_groups"] = sample_groups
    if raw.get("sample_groups_confirmed") is True:
        mapping["sample_groups_confirmed"] = True

    proposed_types = raw.get("event_type_map")
    if isinstance(proposed_types, Mapping) and "event_type" in columns:
        observed = set(event_profile.column_values(columns["event_type"]))
        type_map = dict(heuristic.get("event_type_map") or {})
        for value, canonical in proposed_types.items():
            value = str(value or "").strip()
            normalized = _normalize_event_type(canonical)
            if value in observed and normalized:
                type_map[value] = normalized
                accepted += 1
        mapping["event_type_map"] = type_map

    if raw.get("delta_direction") in {"group1-group2", "group2-group1"}:
        mapping["delta_direction"] = raw["delta_direction"]
        accepted += 1
    if isinstance(raw.get("fdr_from_p"), bool):
        mapping["fdr_from_p"] = "always" if raw["fdr_from_p"] else "never"
        accepted += 1
    coordinate_system = str(raw.get("coordinate_system") or "").strip()
    if coordinate_system:
        mapping["coordinate_system"] = coordinate_system
        accepted += 1
    groups = raw.get("groups")
    if isinstance(groups, Mapping):
        group1 = str(groups.get("group1") or "").strip()
        group2 = str(groups.get("group2") or "").strip()
        if group1 and group2 and group1 != group2:
            mapping["groups"] = {"group1": group1, "group2": group2}
            accepted += 1
    if metadata_profile is not None and "metadata_columns" not in mapping:
        columns_meta = _map_columns(metadata_profile.headers, METADATA_SYNONYMS)
        if columns_meta:
            mapping["metadata_columns"] = columns_meta
    if raw.get("confidence") is not None:
        try:
            mapping["llm_confidence"] = max(0.0, min(float(raw["confidence"]), 1.0))
        except (TypeError, ValueError):
            pass
    notes.extend(_truncate(note, 160) for note in (raw.get("notes") or [])[:5] if str(note).strip())
    return mapping, notes, accepted


# ---------------------------------------------------------------------------
# conversion
# ---------------------------------------------------------------------------


# 中文备注：数据接入：解析float（参数：value、decimal_comma）
def _parse_float(value: Any, *, decimal_comma: bool | None = None) -> tuple[float | None, bool]:
    """Parse vendor numbers; returns ``(value, was_percent)``.

    ``decimal_comma`` disambiguates a lone comma: PSI/p-values use decimal
    commas in European exports, while read counts use thousands separators.
    """
    text = str(value if value is not None else "").strip()
    if not text:
        return None, False
    text = (
        text.replace("\u2212", "-")
        .replace("−", "-")
        .replace("–", "-")
        .replace("\u00a0", " ")
    )
    percent = text.endswith("%") or text.startswith("%")
    text = text.strip("%").strip()
    text = text.lstrip("<>≤≥~≈").strip()
    normalized = _norm(text)
    if not text or normalized in _NA_VALUES:
        return None, percent
    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            # European style: 1.234,56 -> 1234.56
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        if decimal_comma is True:
            text = text.replace(",", ".")
        elif decimal_comma is False:
            text = text.replace(",", "")
        else:
            pieces = text.split(",")
            if len(pieces) == 2 and 1 <= len(pieces[1]) <= 2:
                text = ".".join(pieces)
            else:
                text = "".join(pieces)
    try:
        number = float(text)
    except ValueError:
        return None, percent
    if percent:
        number /= 100.0
    return number, percent


def _parse_int(value: Any) -> int | None:
    """把单元格解析为整数（按浮点解析后四舍五入），缺失或非法值返回 None。"""
    number, _ = _parse_float(value)
    return None if number is None else int(round(number))


def _normalize_strand(value: Any) -> str:
    """把各种链方向写法（plus/forward/+、minus/reverse/- 等）统一成 + 或 -，无法识别时原样返回。"""
    text = str(value or "").strip()
    lowered = text.lower()
    if lowered in {"+", "plus", "forward", "f", "1", "正", "正向"}:
        return "+"
    if lowered in {"-", "minus", "reverse", "r", "-1", "负", "反向"}:
        return "-"
    return text


def _build_coordinates(
    chromosome: str,
    start: str,
    end: str,
    explicit: str,
) -> str:
    """拼装基因组坐标：有显式坐标串则直接使用，否则由染色体与起止位置组合成 chr:start-end。"""
    if explicit.strip():
        return explicit.strip()
    if start.strip() or end.strip():
        span = f"{start.strip() or '?'}-{end.strip() or '?'}"
        return f"{chromosome.strip()}:{span}" if chromosome.strip() else span
    return ""


def _metadata_rows(
    profile: FileProfile,
    mapping: Mapping[str, Any],
    issues: list[dict[str, str]],
) -> list[SampleMetadata]:
    """解析元数据文件为 SampleMetadata 列表（按样本 ID 去重，条件缺失时回退到分组）；无样本 ID 列或分组不足两组时记录问题并返回空列表。"""
    columns = mapping.get("metadata_columns")
    if not isinstance(columns, Mapping):
        columns = _map_columns(profile.headers, METADATA_SYNONYMS)
    if "sample_id" not in columns:
        issues.append(
            _issue(
                "warning",
                "metadata_without_sample_id",
                "样本元数据文件未识别出样本 ID 列，已跳过该文件。",
                "No sample-id column was found in the metadata file; it was skipped.",
            )
        )
        return []
    sample_header = str(columns["sample_id"])
    indices = {str(header): index for index, header in enumerate(profile.headers)}
    if sample_header not in indices:
        return []
    rows: list[SampleMetadata] = []
    seen: set[str] = set()
    for row in profile.iter_rows():
        def value(field_name: str) -> str:
            """读取当前行中某个元数据字段的文本，该字段未出现在表头中时返回空串。"""
            header = columns.get(field_name)
            if not header or header not in indices:
                return ""
            index = indices[header]
            return row[index].strip() if index < len(row) else ""

        sample_id = value("sample_id")
        if not sample_id or sample_id in seen:
            continue
        seen.add(sample_id)
        rows.append(
            SampleMetadata(
                sample_id=sample_id,
                group=value("group"),
                condition=value("condition") or value("group"),
                tissue=value("tissue"),
                batch=value("batch"),
            )
        )
    groups = {sample.group for sample in rows if sample.group}
    if len(groups) < 2:
        issues.append(
            _issue(
                "warning",
                "single_group_metadata",
                "样本元数据少于两组；已跳过元数据，分析仍可使用文件中的组均值。",
                "Metadata defines fewer than two groups; it was skipped so differential analysis can proceed.",
            )
        )
        return []
    return rows


def _synthesized_metadata(
    sample_columns: Mapping[str, str],
    issues: list[dict[str, str]],
    sample_groups: Mapping[str, str] | None = None,
) -> list[SampleMetadata]:
    """在只提供每样本 PSI 列时，用已确认的分组或样本名关键词合成样本元数据；标签不足两组或存在空标签时记录提示并返回空列表。"""
    if not sample_columns:
        return []
    supplied = sample_groups or {}
    inferred = {sample_id: str(supplied.get(sample_id) or _infer_group(sample_id) or "").strip()
                for sample_id in sample_columns.values()}
    labels = {label for label in inferred.values() if label}
    if len(labels) < 2 or any(not label for label in inferred.values()):
        issues.append(
            _issue(
                "info",
                "no_sample_groups",
                "检测到每样本 PSI 列，但样本名中没有可识别的对照/处理标签；未生成样本元数据。",
                "Per-sample PSI columns were found without recognizable control/treatment labels; no metadata was generated.",
            )
        )
        return []
    return [
        SampleMetadata(
            sample_id=sample_id,
            group=inferred[sample_id],
            condition=inferred[sample_id],
        )
        for sample_id in sample_columns.values()
    ]


@dataclass
class Conversion:
    events: list[StandardEvent]
    samples: list[SampleMetadata]
    issues: list[dict[str, str]]
    total_rows: int = 0
    dropped: int = 0
    drop_reasons: Counter[str] = field(default_factory=Counter)
    sample_columns: dict[str, str] = field(default_factory=dict)
    normalized_types: Counter[str] = field(default_factory=Counter)

    def stats(self, validation: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """汇总转换统计：总行数、有效事件、丢弃原因、FDR 与 ΔPSI 覆盖率、事件类型和分组分布，可并入校验结果。"""
        events = self.events
        fdr = sum(1 for event in events if event.fdr is not None)
        delta = sum(1 for event in events if event.delta_psi is not None)
        types = Counter(event.event_type or "UNKNOWN" for event in events)
        groups = Counter(sample.group for sample in self.samples)
        return {
            "total_rows": self.total_rows,
            "valid_events": len(events),
            "dropped": self.dropped,
            "drop_reasons": dict(self.drop_reasons),
            "fdr_coverage": round(fdr / len(events), 3) if events else 0.0,
            "delta_coverage": round(delta / len(events), 3) if events else 0.0,
            "event_types": dict(types),
            "groups": dict(groups),
            "sample_count": len(self.samples),
            "sample_psi_columns": len(self.sample_columns),
            "validation": dict(validation or {}),
        }

    def preview_rows(self, limit: int = 5) -> list[dict[str, Any]]:
        """取前 limit 条事件生成精简字典（基因、类型、ΔPSI、FDR、p 值、坐标），供前端表格预览。"""
        rows: list[dict[str, Any]] = []
        for event in self.events[:limit]:
            rows.append(
                {
                    "event_id": event.event_id,
                    "gene": event.gene_symbol or event.gene_id,
                    "event_type": event.event_type,
                    "delta_psi": event.delta_psi,
                    "fdr": event.fdr,
                    "p_value": event.p_value,
                    "coordinates": event.genomic_coordinates,
                }
            )
        return rows


def _convert(
    profile: FileProfile,
    mapping: Mapping[str, Any],
    issues: list[dict[str, str]],
) -> Conversion:
    """按映射把事件表逐行转换为 StandardEvent：处理百分比 PSI、ΔPSI 方向与类型归一化、事件 ID 去重、坐标拼装，并生成样本元数据、必要时由 p 值补算 BH FDR。"""
    columns = {str(key): str(value) for key, value in (mapping.get("columns") or {}).items()}
    headers = {header: index for index, header in enumerate(profile.headers)}
    sample_columns = {
        str(header): str(sample_id)
        for header, sample_id in (mapping.get("sample_columns") or {}).items()
        if header in headers and sample_id
    }
    event_type_map = {
        str(value): str(canonical)
        for value, canonical in (mapping.get("event_type_map") or {}).items()
    }
    direction = mapping.get("delta_direction") or "group2-group1"
    sign = 1.0 if direction == "group2-group1" else -1.0

    conversion = Conversion(
        events=[],
        samples=[],
        issues=issues,
        sample_columns=dict(sample_columns),
    )

    def header_for(field_name: str) -> str | None:
        """返回某标准字段对应的真实表头名，未映射或表中不存在时返回 None。"""
        header = columns.get(field_name)
        return header if header in headers else None

    def cell(row: Sequence[str], field_name: str) -> str:
        """取本行中某标准字段的单元格文本（已去空白），未映射或越界时返回空串。"""
        header = header_for(field_name)
        if header is None:
            return ""
        index = headers[header]
        return row[index].strip() if index < len(row) else ""

    def numeric(row: Sequence[str], field_name: str) -> tuple[float | None, bool]:
        """把本行某标准字段解析为浮点数（按欧洲小数逗号处理），返回 (数值, 是否百分号)。"""
        return _parse_float(cell(row, field_name), decimal_comma=True)

    used_ids: set[str] = set()
    tool = str(mapping.get("source_tool") or profile.path.stem)
    coordinate_system = str(mapping.get("coordinate_system") or "unknown")
    dropped_types = Counter()
    scaled_psi = False

    # 中文备注：数据接入：转换为PSI（参数：value、signed）
    def as_psi(value: float | None, *, signed: bool = False) -> float | None:
        """Interpret 0-100 values as percentages; real PSI/ΔPSI is within [-1, 1]."""
        nonlocal scaled_psi
        if value is None:
            return None
        magnitude = abs(value) if signed else value
        if 1.0 < magnitude <= 100.0:
            scaled_psi = True
            return value / 100.0
        return value

    for index, row in enumerate(profile.iter_rows(), start=1):
        conversion.total_rows += 1
        gene_id = cell(row, "gene_id")
        gene_symbol = cell(row, "gene_symbol")
        if not gene_id and not gene_symbol:
            conversion.dropped += 1
            conversion.drop_reasons["missing_gene"] += 1
            continue
        gene_id = gene_id or gene_symbol
        gene_symbol = gene_symbol or gene_id

        raw_type = cell(row, "event_type")
        event_type = event_type_map.get(raw_type)
        if event_type is None:
            event_type = _normalize_event_type(raw_type)
        if event_type is None:
            event_type = (raw_type or "UNKNOWN").upper()
            dropped_types[event_type] += 1
        else:
            conversion.normalized_types[event_type] += 1

        mean1, _ = numeric(row, "mean_PSI_group1")
        mean2, _ = numeric(row, "mean_PSI_group2")
        delta, _ = numeric(row, "delta_PSI")
        mean1 = as_psi(mean1)
        mean2 = as_psi(mean2)
        delta = as_psi(delta, signed=True)

        p_value, _ = numeric(row, "p_value")
        fdr, _ = numeric(row, "FDR")
        if delta is not None:
            delta *= sign

        psi_by_sample: dict[str, float] = {}
        for header, sample_id in sample_columns.items():
            value, _ = _parse_float(
                row[headers[header]] if headers[header] < len(row) else "",
                decimal_comma=True,
            )
            value = as_psi(value)
            if value is not None:
                psi_by_sample[sample_id] = value

        if delta is None and mean1 is not None and mean2 is not None:
            delta = sign * (mean2 - mean1)

        event_id = cell(row, "event_id")
        if not event_id:
            event_id = f"ING_{index:06d}"
        if event_id in used_ids:
            suffix = 2
            while f"{event_id}_{suffix}" in used_ids:
                suffix += 1
            event_id = f"{event_id}_{suffix}"
        used_ids.add(event_id)

        chromosome = cell(row, "chromosome")
        start = cell(row, "start")
        end = cell(row, "end")
        coordinates = _build_coordinates(
            chromosome, start, end, cell(row, "genomic_coordinates")
        )
        conversion.events.append(
            StandardEvent(
                event_id=event_id,
                gene_id=gene_id,
                gene_symbol=gene_symbol,
                event_type=event_type,
                chromosome=chromosome,
                strand=_normalize_strand(cell(row, "strand")),
                genomic_coordinates=coordinates,
                coordinate_system=coordinate_system,
                source_tool=tool,
                mean_psi_group1=mean1,
                mean_psi_group2=mean2,
                delta_psi=delta,
                p_value=p_value,
                fdr=fdr,
                psi_by_sample=psi_by_sample,
                inclusion_reads=_parse_int(cell(row, "inclusion_reads")),
                exclusion_reads=_parse_int(cell(row, "exclusion_reads")),
                total_support_reads=_parse_int(cell(row, "total_support_reads")),
                valid_sample_count=_parse_int(cell(row, "valid_sample_count")),
                single_sample_driven=_parse_bool(cell(row, "single_sample_driven")),
                mapping_ambiguity=_parse_bool(cell(row, "mapping_ambiguity")),
                confidence_level=cell(row, "confidence_level"),
            )
        )

    if scaled_psi:
        issues.append(
            _issue(
                "info",
                "psi_percent_scaled",
                "部分 PSI / ΔPSI 值大于 1，已按百分比（0–100）除以 100。",
                "Some PSI / delta-PSI values exceeded 1 and were interpreted as percentages (divided by 100).",
            )
        )

    # Raw p-values are not FDR. Apply BH only when this table has no FDR
    # column; a mixed table may represent an unknown, larger testing universe.
    fdr_mode = str(mapping.get("fdr_from_p") or "auto")
    if fdr_mode != "never":
        missing_fdr = [event for event in conversion.events if event.fdr is None]
        usable_p = [event for event in conversion.events if event.p_value is not None]
        if missing_fdr and "FDR" not in columns and len(usable_p) == len(conversion.events):
            ordered = sorted(usable_p, key=lambda event: event.p_value, reverse=True)
            minimum = 1.0
            total = len(ordered)
            for rank_from_end, event in enumerate(ordered):
                rank = total - rank_from_end
                minimum = min(minimum, event.p_value * total / rank)
                event.fdr = minimum
            issues.append(_issue(
                "info", "fdr_from_p",
                "输入没有 FDR/q 值，已按当前表中全部事件的 p 值计算 BH 校正；若原分析检验了更多事件，请使用原始 FDR。",
                "No FDR/q column was available. BH correction was computed over all events in this table; use original FDR if the source tested more events.",
            ))
        elif missing_fdr:
            issues.append(
                _issue(
                    "warning",
                    "missing_fdr",
                    f"{len(missing_fdr)} 个事件缺少 FDR；无法确认完整检验范围，显著性筛选会跳过这些事件。",
                    f"{len(missing_fdr)} events lack FDR; the full testing universe is unknown, so significance filtering will skip them.",
                )
            )

    if conversion.dropped:
        reasons = ", ".join(f"{key}={value}" for key, value in conversion.drop_reasons.items())
        issues.append(
            _issue(
                "warning",
                "rows_dropped",
                f"共跳过 {conversion.dropped} 行无法标准化的事件（{reasons}）。",
                f"{conversion.dropped} rows could not be standardized and were dropped ({reasons}).",
            )
        )
    if dropped_types:
        detail = ", ".join(f"{key}={value}" for key, value in dropped_types.most_common(5))
        issues.append(
            _issue(
                "warning",
                "unknown_event_type",
                f"部分剪接类型无法映射到 SE/MXE/A5SS/A3SS/RI：{detail}。已保留原始标签。",
                f"Some event-type labels could not be mapped to SE/MXE/A5SS/A3SS/RI: {detail}. Raw labels were kept.",
            )
        )
    if not header_for("event_type"):
        issues.append(
            _issue(
                "info",
                "no_event_type",
                "输入没有剪接类型列；事件将标记为 UNKNOWN。",
                "No event-type column was found; events are labelled UNKNOWN.",
            )
        )
    if not header_for("genomic_coordinates") and not (
        header_for("chromosome") or header_for("start") or header_for("end")
    ):
        issues.append(
            _issue(
                "info",
                "no_coordinates",
                "输入没有坐标列；事件仍可分析，但无法在基因组上定位。",
                "No coordinate columns were found; events remain analyzable but cannot be placed on the genome.",
            )
        )

    # Metadata: an explicit file is authoritative; only synthesize from sample
    # names when the input supplied no metadata file at all.
    metadata_file = mapping.get("metadata_file")
    metadata_profile = next(
        (profile for profile in (mapping.get("_profiles") or []) if profile.name == metadata_file),
        None,
    )
    if metadata_profile is not None:
        conversion.samples = _metadata_rows(metadata_profile, mapping, issues)
    if sample_columns and (not conversion.samples or mapping.get("sample_groups_confirmed")):
        confirmed = _synthesized_metadata(sample_columns, issues, mapping.get("sample_groups"))
        if confirmed:
            previous = {sample.sample_id: sample for sample in conversion.samples}
            conversion.samples = [
                SampleMetadata(
                    sample_id=sample.sample_id,
                    group=sample.group,
                    condition=sample.group,
                    tissue=previous[sample.sample_id].tissue if sample.sample_id in previous else "",
                    batch=previous[sample.sample_id].batch if sample.sample_id in previous else "",
                )
                for sample in confirmed
            ]

    # Derive per-group means from per-sample PSI when the table only has samples.
    if conversion.samples and sample_columns and any(
        event.mean_psi_group1 is None or event.mean_psi_group2 is None
        for event in conversion.events
    ):
        groups: dict[str, list[str]] = {}
        for sample in conversion.samples:
            groups.setdefault(sample.group, []).append(sample.sample_id)
        labels = sorted(groups)
        if len(labels) >= 2:
            group1, group2 = labels[0], labels[-1]
            for event in conversion.events:
                values1 = [event.psi_by_sample[sid] for sid in groups[group1] if sid in event.psi_by_sample]
                values2 = [event.psi_by_sample[sid] for sid in groups[group2] if sid in event.psi_by_sample]
                if event.mean_psi_group1 is None and values1:
                    event.mean_psi_group1 = sum(values1) / len(values1)
                if event.mean_psi_group2 is None and values2:
                    event.mean_psi_group2 = sum(values2) / len(values2)
                if event.delta_psi is None and event.mean_psi_group1 is not None and event.mean_psi_group2 is not None:
                    event.delta_psi = sign * (event.mean_psi_group2 - event.mean_psi_group1)
            issues.append(
                _issue(
                    "info",
                    "means_from_samples",
                    "组均值由每样本 PSI 计算得到。",
                    "Group means were computed from per-sample PSI values.",
                )
            )

    return conversion


def _parse_bool(value: Any) -> bool | None:
    """把单元格解析为布尔值，识别 true/1/yes/是 与 false/0/no/否，其他取值返回 None。"""
    text = str(value or "").strip().lower()
    if text in {"true", "1", "yes", "y", "是"}:
        return True
    if text in {"false", "0", "no", "n", "否"}:
        return False
    return None


# ---------------------------------------------------------------------------
# confidence, validation, public API
# ---------------------------------------------------------------------------


def _confidence(
    mapping: Mapping[str, Any],
    conversion: Conversion,
    llm_used: bool,
) -> dict[str, Any]:
    """按已识别字段、样本分组与行有效率算出 0.05–0.99 的映射置信度，返回分数、等级（high/medium/low）与中文理由列表。"""
    columns = mapping.get("columns") or {}
    reasons: list[str] = []
    score = 0.15
    if "gene_symbol" in columns or "gene_id" in columns:
        score += 0.15
    else:
        reasons.append("基因列未确定")
    if "delta_PSI" in columns:
        score += 0.18
        reasons.append("ΔPSI 列已识别")
    elif {"mean_PSI_group1", "mean_PSI_group2"} <= set(columns):
        score += 0.13
        reasons.append("由两组均值计算 ΔPSI")
    elif mapping.get("sample_columns"):
        score += 0.1
        reasons.append("由每样本 PSI 计算组均值")
    if "FDR" in columns:
        score += 0.18
        reasons.append("FDR 列已识别")
    elif "p_value" in columns:
        score += 0.08
        reasons.append("仅有 p 值（用作 FDR 近似）")
    if "event_type" in columns:
        score += 0.08
        reasons.append("剪接类型列已识别")
    if "genomic_coordinates" in columns or {"chromosome", "start", "end"} <= set(columns):
        score += 0.05
    if conversion.samples and len({sample.group for sample in conversion.samples}) >= 2:
        score += 0.07
        reasons.append("样本分组已识别")
    if conversion.sample_columns:
        score += 0.03
    if conversion.total_rows:
        valid_ratio = len(conversion.events) / conversion.total_rows
        score *= 0.55 + 0.45 * valid_ratio
        if valid_ratio < 0.9:
            reasons.append(f"有效率 {valid_ratio:.0%}")
    if llm_used:
        llm_confidence = mapping.get("llm_confidence")
        if isinstance(llm_confidence, (int, float)):
            score = score * 0.75 + float(llm_confidence) * 0.25
            reasons.append(f"模型自评 {float(llm_confidence):.0%}")
        else:
            score += 0.04
    else:
        score += 0.03
    score = max(0.05, min(score, 0.99))
    level = "high" if score >= 0.8 else ("medium" if score >= 0.55 else "low")
    return {"score": round(score, 2), "level": level, "reasons": reasons}


def _validation_payload(events: Sequence[StandardEvent], samples: Sequence[SampleMetadata]) -> dict[str, Any]:
    """用流水线同款校验器检查转换结果，返回 ValidationResult 的字典形式。"""
    dataset = Dataset(
        name="ingestion_preview",
        source_dir=Path("."),
        source_format="ingested",
        events=list(events),
        samples=list(samples),
    )
    return validate_dataset(dataset).as_dict()


def _validation_issues(validation: Mapping[str, Any]) -> list[dict[str, str]]:
    """把校验结果转成中英双语问题列表，中文文案优先套用 VALIDATION_ZH 模板并回填数量。"""
    issues: list[dict[str, str]] = []
    for raw in validation.get("issues") or []:
        if not isinstance(raw, Mapping):
            continue
        severity = str(raw.get("severity") or "warning")
        code = str(raw.get("code") or "")
        message = str(raw.get("message") or "")
        template = VALIDATION_ZH.get(code)
        if template:
            match = re.match(r"(\d+)", message)
            translated = template.format(n=match.group(1)) if "{n}" in template and match else template
        else:
            translated = message
        issues.append(_issue(severity, f"validation_{code}", translated, message))
    return issues


def _native_preview(directory: Path) -> dict[str, Any] | None:
    """若目录能被严格加载器直接识别，返回原生格式预览（数据集概要、校验结果、各样本分组建议）；识别失败返回 None。"""
    try:
        dataset = load_dataset(directory)
    except RmatsSampleMismatchError:
        raise
    except Exception:  # noqa: BLE001 - native detection must never break preview
        return None
    validation = validate_dataset(dataset)
    sample_ids = sorted({sample_id for event in dataset.events for sample_id in event.psi_by_sample})
    known = {sample.sample_id: sample.group for sample in dataset.samples}
    if dataset.source_format == "rMATS" and known:
        sample_ids = sorted(known)
    proposed = {sample_id: known.get(sample_id) or _infer_group(sample_id) or "" for sample_id in sample_ids}
    source = "metadata" if known else "sample_names"
    if sample_ids and not all(proposed.values()):
        previous = _groups_from_identical_upload(directory, sample_ids)
        if previous:
            proposed = previous
            source = "previous_metadata"
    return {
        "status": "native",
        "native": True,
        "native_format": dataset.source_format,
        "summary": dataset.summary(),
        "validation": validation.as_dict(),
        "issues": _validation_issues(validation.as_dict()),
        "agent_trace": [
            {
                "step": "profile",
                "status": "ok",
                "detail": f"已识别原生格式 {dataset.source_format}，无需字段映射。",
                "detail_en": f"Native {dataset.source_format} input recognized; no mapping needed.",
            }
        ],
        "event_file": None,
        "mapping": {"sample_groups": proposed} if sample_ids else {},
        "sample_ids": sample_ids,
        "group_suggestion_source": source,
        "preview": {
            "total_rows": len(dataset.events),
            "valid_events": len(dataset.events),
            "dropped": 0,
            "fdr_coverage": round(
                sum(1 for event in dataset.events if event.fdr is not None) / max(len(dataset.events), 1), 3
            ),
            "delta_coverage": round(
                sum(1 for event in dataset.events if event.delta_psi is not None) / max(len(dataset.events), 1), 3
            ),
            "has_differential_statistics": any(
                event.fdr is not None and event.delta_psi is not None for event in dataset.events
            ),
            "has_gene_annotation": bool(dataset.annotation),
            "event_types": dataset.summary().get("event_types", {}),
            "groups": dataset.summary().get("groups", {}),
            "sample_count": len(dataset.samples),
            "sample_psi_columns": len(
                {sample_id for event in dataset.events for sample_id in event.psi_by_sample}
            ),
            "validation": validation.as_dict(),
        },
    }


# 中文备注：数据接入：上传分组identical（参数：directory、sample_ids）
def _groups_from_identical_upload(directory: Path, sample_ids: Sequence[str]) -> dict[str, str]:
    """Reuse metadata only when a previous upload contains byte-identical events."""
    from epitoperank.data.loader import METADATA_FILENAMES, _find_file
    from epitoperank.splicing.schema import load_sample_metadata

    if not directory.name.startswith("epitoperank_upload_"):
        return {}
    event_files = [path for path in directory.iterdir() if path.is_file() and "AS_event_master" in path.name]
    if len(event_files) != 1:
        return {}
    event_file = event_files[0]

    def digest(path: Path) -> str:
        """计算文件的 SHA-256 摘要，用于判断两个上传目录中的事件表是否完全一致。"""
        hasher = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    source_digest = None
    assignments: list[dict[str, str]] = []
    for sibling in directory.parent.glob("epitoperank_upload_*"):
        if sibling == directory or not sibling.is_dir():
            continue
        metadata = _find_file(sibling, METADATA_FILENAMES)
        other_event = sibling / event_file.name
        if metadata is None or not other_event.is_file() or other_event.stat().st_size != event_file.stat().st_size:
            continue
        if source_digest is None:
            source_digest = digest(event_file)
        if digest(other_event) != source_digest:
            continue
        try:
            groups = {sample.sample_id: sample.group for sample in load_sample_metadata(metadata)}
        except (OSError, ValueError, UnicodeError):
            continue
        if set(groups) == set(sample_ids) and len(set(groups.values())) == 2 and all(groups.values()):
            assignments.append(groups)
    if assignments and all(groups == assignments[0] for groups in assignments):
        return assignments[0]
    return {}


# 中文备注：数据接入：辅助处理previewingestion（参数：input_dir、settings、use_llm、enhancer）
def _source_preview(
    profiles: Sequence[FileProfile],
    goal: str,
    source_id: str,
    legacy: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    legacy_source = {"rMATS": "rmats", "standard": "standard"}.get((legacy or {}).get("native_format"), "")
    if legacy and legacy.get("status") == "bgi_single_sample":
        legacy_source = "bgi"
    detection, issues = sources.identify(profiles, legacy_source, (legacy or {}).get("source_files", ()))
    candidates = detection["candidates"]
    selected = source_id or (
        candidates[0]["source_id"] if len(candidates) == 1 and candidates[0]["confidence"] == "high" else ""
    )
    mixed = len(candidates) > 1
    if mixed:
        issues.append(
            sources._file_issue("mixed_sources_selected", "This preview uses the selected source from the mixed inputs.")
            if source_id else
            sources._file_issue("mixed_sources", "Multiple source signatures were found. Choose a source to review.")
        )
    tables = {}
    if goal == "direct_peptide":
        capabilities = {}
    elif selected in sources.EXTERNAL:
        capabilities, findings, tables = sources.external_inspection(
            selected, detection["matches"].get(selected, []), profiles
        )
        issues.extend(findings)
    elif legacy and not mixed and (not selected or selected == legacy_source):
        summary = legacy.get("preview") or {}
        validation = summary.get("validation") or legacy.get("validation") or {}
        valid = bool(summary.get("valid_events")) and validation.get("ok", True)
        stats = valid and summary.get("has_differential_statistics")
        metadata = (legacy.get("group_suggestion_source") == "metadata"
                    and len(summary.get("groups", {})) == 2
                    and all(legacy.get("mapping", {}).get("sample_groups", {}).values()))
        if legacy_source == "rmats" and not metadata:
            stats = False
        tables = {
            profile.name: {"headers": profile.headers, "rows": profile.source_rows}
            for profile, _ in detection["matches"].get(selected, []) if profile.source_rows
        }
        event_file = legacy.get("event_file") or {}
        if not tables and event_file:
            tables = {
                profile.name: {"headers": profile.headers, "rows": profile.source_rows}
                for profile in profiles if profile.name == event_file.get("name") and profile.source_rows
            }
        capabilities = {
            "browse": sources.capability("available" if valid or legacy_source == "bgi" else "needs_input",
                                         "legacy_preview", "Review the validated event or per-sample PSI preview."),
            "differential": sources.capability("available" if stats else "needs_input", "differential_statistics",
                                               "Differential filtering requires ΔPSI and FDR. For rMATS, supply the corresponding sample groups."),
            "sample_psi": sources.capability(
                "available" if valid and metadata and summary.get("sample_psi_columns") else "needs_input",
                "sample_metadata", "Sample graphs require sample PSI and confirmed sample-to-group assignments."
            ),
            "enrichment": sources.capability(
                "needs_confirmation" if stats and summary.get("has_gene_annotation") else "needs_input",
                "enrichment_context",
                "Enrichment requires differential events, matching gene annotation and a confirmed background."
            ),
            "candidate_peptides": sources.capability(
                "needs_confirmation" if valid and legacy_source == "rmats" else "unsupported",
                "reference_confirmation", "Use the existing candidate workflow with matched genome and annotation versions, or a validated event-to-CDS table."
            ),
        }
    else:
        ambiguous = mixed or (not source_id and bool(candidates))
        capabilities = {
            key: sources.capability(
                "needs_confirmation" if ambiguous else "needs_input",
                "confirm_source" if ambiguous else "validated_input_required",
                "Choose a source to review and stage legacy analysis inputs separately."
                if ambiguous else "Provide a readable result with the selected source's expected fields and records."
            ) for key in sources.GOALS if key != "direct_peptide"
        }
        if source_id and source_id in {"rmats", "standard"}:
            tables = {
                profile.name: {"headers": profile.headers, "rows": profile.source_rows}
                for profile, _ in detection["matches"].get(source_id, [])
                if profile.source_rows and all(len(row) == profile.width for row in profile.source_rows)
            }
            if tables:
                capabilities["browse"] = sources.capability(
                    "available", "raw_preview", "Review source headers and sampled records in their original format."
                )
    capabilities["direct_peptide"] = sources.capability("needs_input", "peptide_hla_predictor", sources.DIRECT_PEPTIDE)
    return {
        "goal": goal or "browse",
        "source_id": selected or None,
        "source_candidates": candidates,
        "capabilities": capabilities,
        "missing_inputs": issues,
        "source_tables": tables,
        "provenance": {"rules_version": 1, "requested_source": source_id or None,
                       "confirmed_source": source_id if source_id and (
                           detection["matches"].get(source_id) or source_id == legacy_source
                       ) else None,
                       "validation_scope": "Headers and bounded sample rows for source recognition"},
    }


def preview_ingestion(
    input_dir: str | Path,
    *,
    settings: Any = None,
    use_llm: bool | None = None,
    enhancer: Any = None,
    goal: str = "",
    source_id: str = "",
) -> dict[str, Any]:
    """Inspect a source or continue through the existing import review."""
    if goal and goal not in sources.GOALS:
        raise ValueError(f"Unknown analysis goal: {goal}")
    if source_id and source_id not in {*sources.DETECTORS, "standard", "bgi"}:
        raise ValueError(f"Unknown splicing source: {source_id}")
    if use_llm is None:
        use_llm = not (goal or source_id)
    path = Path(input_dir)
    if goal != "direct_peptide" and not path.exists():
        raise FileNotFoundError(f"Input not found: {path}")
    if goal == "direct_peptide":
        return {"status": "source_review", "native": False, **_source_preview([], goal, source_id)}
    if path.is_file():
        profiles = [profile_file(path, count_rows=False)]
    else:
        profiles = _profile_directory(path, count_rows=False)
    detection, _ = sources.identify(profiles)
    if sources.external_inputs(detection) or source_id in sources.EXTERNAL:
        return {"status": "source_review", "native": False, "files": [profile.to_dict() for profile in profiles],
                **_source_preview(profiles, goal, source_id)}
    if not path.is_dir() and not goal and not source_id:
        raise FileNotFoundError(f"Input directory not found: {path}")
    try:
        if path.is_file():
            result = _native_preview(path) if detection["matches"].keys() & {"rmats", "standard"} else None
            result = result or {"status": "source_review", "native": False}
        else:
            result = _preview_legacy(path, profiles, settings=settings, use_llm=use_llm, enhancer=enhancer)
    except RmatsSampleMismatchError as error:
        issue = sources._file_issue("rmats_sample_mismatch", str(error), severity="error")
        review = _source_preview(profiles, goal, "rmats")
        review["missing_inputs"].append(issue)
        for target in ("differential", "sample_psi", "enrichment", "candidate_peptides"):
            review["capabilities"][target] = sources.capability("needs_input", issue["code"], issue["message"])
        return {"status": "source_review", "native": False, **review}
    if source_id and source_id not in {candidate["source_id"] for candidate in
                                       _source_preview(profiles, goal, "", result)["source_candidates"]}:
        result = {"status": "source_review", "native": False}
    return {**result, **_source_preview(profiles, goal, source_id, result)}


def _preview_legacy(
    directory: Path,
    profiles: Sequence[FileProfile],
    *,
    settings: Any = None,
    use_llm: bool = True,
    enhancer: Any = None,
) -> dict[str, Any]:
    """Run the legacy import paths after source recognition."""
    started = time.perf_counter()
    trace: list[dict[str, Any]] = []

    def step(name: str, status: str, detail_zh: str, detail_en: str) -> None:
        """向 agent_trace 追加一条处理步骤记录（名称、状态与中英双语文案）。"""
        trace.append(
            {
                "step": name,
                "status": status,
                "detail": detail_zh,
                "detail_en": detail_en,
            }
        )

    if not directory.exists() or not directory.is_dir():
        raise FileNotFoundError(f"Input directory not found: {directory}")

    native = _native_preview(directory)
    if native is not None:
        sample_ids = native.get("sample_ids") or []
        if sample_ids and use_llm and not all(native["mapping"]["sample_groups"].values()):
            try:
                if enhancer is None:
                    from epitoperank.llm.enrich import LLMEnhancer
                    if settings is None:
                        from epitoperank.config import load_settings
                        settings = load_settings()
                    enhancer = LLMEnhancer(settings, features=("ingest",))
                local_llm = _is_local_llm(enhancer, settings)
                if is_offline_mode() and not local_llm:
                    native.setdefault("llm", {"attempted": True, "used": False, "errors": []})
                    native["llm"]["errors"] = [{"feature": "ingest", "error": ERR_OFFLINE_BLOCKED}]
                elif getattr(enhancer, "has", lambda _feature: False)("ingest"):
                    real_to_anon, anon_to_real = _anonymize_sample_ids(sample_ids)
                    sent_ids = (
                        list(sample_ids)
                        if local_llm
                        else [real_to_anon[sid] for sid in sample_ids]
                    )
                    sent_known = (
                        dict(native["mapping"]["sample_groups"])
                        if local_llm
                        else {
                            real_to_anon.get(k, k): v
                            for k, v in native["mapping"]["sample_groups"].items()
                        }
                    )
                    proposal = enhancer.json(
                        system=_INGEST_SYSTEM,
                        user=json.dumps(
                            {
                                "task": "Suggest biological group for each sample ID; leave uncertain groups empty. Return sample_groups only.",
                                "sample_ids": sent_ids,
                                "known_groups": sent_known,
                            },
                            ensure_ascii=False,
                        ),
                        feature="ingest", max_tokens=1200, temperature=0.0, timeout=60,
                    )
                    if isinstance(proposal, Mapping) and isinstance(proposal.get("sample_groups"), Mapping):
                        for sample_key, label in proposal["sample_groups"].items():
                            real_id = anon_to_real.get(str(sample_key), str(sample_key))
                            if real_id in sample_ids and str(label or "").strip():
                                native["mapping"]["sample_groups"][real_id] = str(label).strip()[:80]
                        native["mapping_source"] = "llm+heuristic"
                        native["group_suggestion_source"] = "llm"
            except Exception:  # noqa: BLE001 - group review remains available
                pass
        native["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return native

    from epitoperank.data.bgi_report import preview as preview_bgi
    bgi_enhancer = enhancer
    if use_llm and bgi_enhancer is None:
        try:
            from epitoperank.llm.enrich import LLMEnhancer
            if settings is None:
                from epitoperank.config import load_settings
                settings = load_settings()
            bgi_enhancer = LLMEnhancer(settings, features=("ingest",))
        except Exception:  # the deterministic adapter remains available
            pass
    bgi = preview_bgi(directory, enhancer=bgi_enhancer if use_llm else None)
    if bgi is not None:
        bgi["elapsed_ms"] = int((time.perf_counter() - started) * 1000)
        return bgi

    step(
        "profile",
        "running",
        "严格加载器未识别数据，开始逐文件画像。",
        "Strict loader did not recognize the input; profiling files individually.",
    )
    _complete_profile_counts(profiles)
    supported = [profile for profile in profiles if profile.supported and profile.headers]
    step(
        "profile",
        "ok" if supported else "error",
        f"已画像 {len(profiles)} 个文件，其中 {len(supported)} 个可解析为表格。",
        f"Profiled {len(profiles)} files; {len(supported)} are parseable tables.",
    )

    if not supported:
        result = {
            "status": "unmappable",
            "native": False,
            "files": [profile.to_dict() for profile in profiles],
            "issues": [
                _issue(
                    "error",
                    "no_tables",
                    "没有找到可解析的表格。支持 CSV/TSV/TXT/TAB、文本或二进制 XLS、XLSX/XLSM 以及表格文本的 .gz 压缩包。",
                    "No parseable table found. Supported: CSV/TSV/TXT/TAB, text or binary XLS, XLSX/XLSM, and compressed delimited tables (.gz).",
                )
            ],
            "agent_trace": trace,
            "mapping": {},
            "preview": {},
            "confidence": {"score": 0.0, "level": "low", "reasons": []},
            "llm": {"attempted": False, "used": False, "errors": []},
            "privacy": "只向模型发送列名与最多 3 行样例，不发送完整文件。",
            "privacy_en": "Only headers and up to 3 sample rows are sent to the model; the full file stays local.",
            "elapsed_ms": int((time.perf_counter() - started) * 1000),
        }
        return result

    heuristic, metadata_profile, candidate = _heuristic_mapping(supported)
    step(
        "heuristic",
        "ok" if candidate else "warn",
        (
            f"同义词规则命中 {len(heuristic.get('columns') or {})} 个字段。"
            if candidate
            else "同义词规则未能确定事件表。"
        ),
        (
            f"Synonym rules matched {len(heuristic.get('columns') or {})} fields."
            if candidate
            else "Synonym rules could not identify an event table."
        ),
    )

    llm_used = False
    llm_attempted = False
    llm_errors: list[dict[str, str]] = []
    llm_notes: list[str] = []
    mapping = heuristic
    # Synonyms cannot cover every vendor dialect. Give the model a chance to
    # propose a real-column mapping before declaring an unfamiliar event table
    # unmappable. Transcript abundance is handled separately below.
    if candidate is None and use_llm and not any(
        _is_transcript_quantification(profile) or _is_expression_quantification(profile)
        for profile in supported
    ):
        llm_attempted = True
        try:
            if enhancer is None:
                from epitoperank.llm.enrich import LLMEnhancer
                if settings is None:
                    from epitoperank.config import load_settings
                    settings = load_settings()
                enhancer = LLMEnhancer(settings, features=("ingest",))
            local_llm = _is_local_llm(enhancer, settings)
            if is_offline_mode() and not local_llm:
                llm_errors = [{"feature": "ingest", "error": ERR_OFFLINE_BLOCKED}]
                step("llm", "warn", f"离线模式已阻断外部 LLM（{ERR_OFFLINE_BLOCKED}）。", f"Offline mode blocked external LLM ({ERR_OFFLINE_BLOCKED}).")
            elif getattr(enhancer, "has", lambda _feature: False)("ingest"):
                prompt_text, hdr_map, smp_map = _build_sanitized_mapping_prompt(
                    supported, {}, include_raw_samples=local_llm
                )
                proposal = enhancer.json(
                    system=_INGEST_SYSTEM,
                    user=prompt_text,
                    feature="ingest", max_tokens=1600, temperature=0.0, timeout=60,
                )
                proposal = _deanonymize_proposal(proposal, hdr_map, smp_map)
                mapping, llm_notes, accepted = _sanitize_mapping(
                    proposal, supported, {}, metadata_profile
                )
                chosen = next(
                    (profile for profile in supported if profile.name == mapping.get("event_file")),
                    None,
                )
                mapped = mapping.get("columns") or {}
                if chosen and accepted and ({"gene_symbol", "gene_id"} & set(mapped)) and (
                    "delta_PSI" in mapped
                    or {"mean_PSI_group1", "mean_PSI_group2"} <= set(mapped)
                    or bool(mapping.get("sample_columns"))
                    or "FDR" in mapped or "p_value" in mapped
                ):
                    candidate = _Candidate(chosen, dict(mapped), dict(mapping.get("sample_columns") or {}), 0.0)
                    mapping.update({
                        "delimiter": chosen.delimiter,
                        "encoding": chosen.encoding,
                        "header_row": chosen.header_row,
                        "source_tool": chosen.path.stem,
                        "coordinate_system": "unknown",
                        "delta_direction": mapping.get("delta_direction", "group2-group1"),
                        "fdr_from_p": mapping.get("fdr_from_p", "auto"),
                    })
                    llm_used = True
                    step("llm", "ok", "模型映射已通过真实列名校验。", "Model mapping passed actual-header validation.")
                else:
                    mapping = {}
                    step("llm", "warn", "模型未找到可验证的事件映射。", "No verifiable event mapping was found.")
        except Exception as error:  # noqa: BLE001 - ingestion can still explain the format
            llm_errors = [{"feature": "ingest", "error": _scrub(str(error))}]
            mapping = {}
    if candidate is not None and use_llm and not llm_used:
        llm_attempted = True
        try:
            if enhancer is None:
                from epitoperank.llm.enrich import LLMEnhancer

                if settings is None:
                    from epitoperank.config import load_settings

                    settings = load_settings()
                enhancer = LLMEnhancer(settings, features=("ingest",))
                enhancer.max_retries = min(getattr(enhancer, "max_retries", 2), 2)
            local_llm = _is_local_llm(enhancer, settings)
            if is_offline_mode() and not local_llm:
                llm_errors = [{"feature": "ingest", "error": ERR_OFFLINE_BLOCKED}]
                step(
                    "llm",
                    "warn",
                    f"离线模式已阻断外部 LLM（{ERR_OFFLINE_BLOCKED}），保留确定性映射。",
                    f"Offline mode blocked external LLM ({ERR_OFFLINE_BLOCKED}); keeping deterministic mapping.",
                )
            elif getattr(enhancer, "has", lambda _feature: False)("ingest"):
                step(
                    "llm",
                    "running",
                    "模型正在阅读脱敏后的列名与结构摘要，提出字段映射建议…",
                    "The model is reading sanitized headers and schema hints to propose a mapping…",
                )
                prompt_text, hdr_map, smp_map = _build_sanitized_mapping_prompt(
                    supported, heuristic, include_raw_samples=local_llm
                )
                proposal = enhancer.json(
                    system=_INGEST_SYSTEM,
                    user=prompt_text,
                    feature="ingest",
                    max_tokens=1600,
                    temperature=0.0,
                    timeout=60,
                )
                proposal = _deanonymize_proposal(proposal, hdr_map, smp_map)
                if proposal is not None:
                    mapping, llm_notes, accepted = _sanitize_mapping(
                        proposal, supported, heuristic, metadata_profile
                    )
                    llm_used = accepted > 0
                    step(
                        "llm",
                        "ok" if llm_used else "warn",
                        (
                            "模型映射建议已通过列名校验。"
                            if llm_used
                            else "模型建议未通过列名校验，保留确定性映射。"
                        ),
                        (
                            "The model's mapping was validated against the real headers."
                            if llm_used
                            else "The model's proposal failed header validation; the deterministic mapping is kept."
                        ),
                    )
                else:
                    step(
                        "llm",
                        "warn",
                        "模型未返回可用映射，保留确定性同义词映射。",
                        "The model returned no usable mapping; the deterministic mapping is kept.",
                    )
            else:
                step(
                    "llm",
                    "skip",
                    "未配置模型，使用确定性同义词映射。",
                    "No model configured; using the deterministic synonym mapping.",
                )
            if not llm_errors:
                llm_errors = [
                    {"feature": str(item.get("feature") or ""), "error": _scrub(str(item.get("error") or ""))}
                    for item in (getattr(enhancer, "errors", None) or [])[-3:]
                ]
        except Exception as error:  # noqa: BLE001 - mapping must never block
            llm_errors = [{"feature": "ingest", "error": _scrub(str(error))}]
            step(
                "llm",
                "warn",
                "模型映射失败，已回退到确定性映射。",
                "Model mapping failed; fell back to the deterministic mapping.",
            )

    if candidate is None:
        expression_profiles = [profile for profile in supported if _is_expression_quantification(profile)]
        if expression_profiles:
            selected = max(expression_profiles, key=lambda profile: profile.width)
            sample_ids = {header.split("_", 1)[1] for header in selected.headers if header.lower().startswith(("fpkm_", "tpm_"))}
            return {
                "status": "unmappable", "native": False, "detected_format": "expression_quantification",
                "files": [profile.to_dict() for profile in profiles],
                "issues": [_issue("error", "expression_not_splicing_events",
                    f"已读取表达量矩阵 {selected.name}（{len(sample_ids)} 个样本）。FPKM/TPM/read_count 不是剪接事件 PSI；请上传 SE/MXE/A3SS/A5SS/RI 事件表或标准 AS_event_master.tsv。",
                    f"Expression matrix {selected.name} was read ({len(sample_ids)} samples). Abundance is not event PSI; provide event tables or AS_event_master.tsv.")],
                "agent_trace": trace, "mapping": {},
                "preview": {"valid_events": 0, "sample_count": len(sample_ids), "fdr_coverage": 0, "delta_coverage": 0},
                "confidence": {"score": 1.0, "level": "high", "reasons": ["expression columns"]},
                "llm": {"attempted": False, "used": False, "errors": []},
                "privacy": "表达量表由本地规则识别，未发送给大模型。",
                "privacy_en": "The abundance matrix was recognized locally and not sent to the model.",
            }
        transcript_profiles = [profile for profile in supported if _is_transcript_quantification(profile)]
        if transcript_profiles:
            names = ", ".join(profile.name for profile in transcript_profiles[:3])
            issue = _issue(
                "error",
                "transcript_quantification_not_events",
                f"识别到长读长转录本定量表（{names}）。其中的计数/CPM 不是剪接事件 PSI；"
                "需要事件识别与逐样本事件使用比例，不能靠大模型改列名生成事件或 FDR。",
                f"Detected transcript quantification ({names}). Counts/CPM are not event PSI; "
                "event calling and per-sample event usage are required. A model cannot create events or FDR by renaming columns.",
            )
            return {
                "status": "unmappable",
                "native": False,
                "detected_format": "transcript_quantification",
                "files": [profile.to_dict() for profile in profiles],
                "issues": [issue],
                "agent_trace": trace,
                "mapping": {},
                "preview": {},
                "confidence": {"score": 0.0, "level": "low", "reasons": []},
                "llm": {"attempted": llm_attempted, "used": False, "errors": llm_errors},
            }
        result = {
            "status": "unmappable",
            "native": False,
            "files": [profile.to_dict() for profile in profiles],
            "issues": [
                _issue(
                    "error",
                    "no_event_table",
                    "没有找到同时包含基因列与定量/显著性列的表格。请检查文件，或手动指定列映射。",
                    "No table with both a gene column and quantitative/significance columns was found.",
                )
            ],
            "agent_trace": trace,
            "mapping": {},
            "preview": {},
            "confidence": {"score": 0.0, "level": "low", "reasons": []},
            "llm": {"attempted": llm_attempted, "used": llm_used, "errors": llm_errors},
        }
        return result

    event_profile = next(
        (profile for profile in supported if profile.name == mapping.get("event_file")),
        candidate.profile,
    )
    mapping["_profiles"] = supported  # internal only; removed before returning
    issues: list[dict[str, str]] = []
    conversion = _convert(event_profile, mapping, issues)
    mapping.pop("_profiles", None)
    issues.extend(_validation_issues(_validation_payload(conversion.events, conversion.samples)))

    validation = _validation_payload(conversion.events, conversion.samples)
    confidence = _confidence(mapping, conversion, llm_used)
    stats = conversion.stats(validation)
    essential_missing: list[str] = []
    if not conversion.events:
        essential_missing.append("没有可用事件行")
    if not ({"gene_symbol", "gene_id"} & set(mapping.get("columns") or {})):
        essential_missing.append("基因列")
    if "delta_PSI" not in (mapping.get("columns") or {}) and not (
        {"mean_PSI_group1", "mean_PSI_group2"} <= set(mapping.get("columns") or {})
    ) and not conversion.sample_columns:
        essential_missing.append("ΔPSI/组均值")
    if "FDR" not in (mapping.get("columns") or {}) and "p_value" not in (mapping.get("columns") or {}):
        essential_missing.append("FDR/p 值")
    if essential_missing:
        issues.append(
            _issue(
                "error",
                "essential_fields_missing",
                "缺少关键字段：" + "、".join(essential_missing) + "。",
                "Missing essential fields: " + ", ".join(essential_missing) + ".",
            )
        )
    status = "unmappable" if not conversion.events else (
        "needs_review" if essential_missing or confidence["level"] == "low" else "mapped"
    )
    step(
        "validate",
        "ok" if not essential_missing else "warn",
        f"标准化完成：{len(conversion.events)}/{conversion.total_rows} 行可分析，"
        f"FDR 覆盖 {stats['fdr_coverage']:.0%}，ΔPSI 覆盖 {stats['delta_coverage']:.0%}。",
        f"Standardized {len(conversion.events)}/{conversion.total_rows} rows; "
        f"FDR coverage {stats['fdr_coverage']:.0%}, delta-PSI coverage {stats['delta_coverage']:.0%}.",
    )
    step(
        "preview",
        "ok",
        f"置信度 {confidence['level']}（{confidence['score']:.0%}），请确认映射后开始分析。",
        f"Confidence {confidence['level']} ({confidence['score']:.0%}); confirm the mapping to analyze.",
    )

    event_file = event_profile.to_dict()
    metadata_dict = metadata_profile.to_dict() if metadata_profile else None
    mapping_fields = [
        {
            "field": field_name,
            "label_zh": label_zh,
            "label_en": label_en,
            "required": required,
            "value": (mapping.get("columns") or {}).get(field_name, ""),
        }
        for field_name, label_zh, label_en, required in MAPPING_FIELDS
    ]
    result = {
        "status": status,
        "native": False,
        "files": [profile.to_dict() for profile in profiles],
        "event_file": event_file,
        "metadata_file": metadata_dict,
        "mapping": mapping,
        "sample_ids": sorted(set(mapping.get("sample_columns", {}).values())),
        "mapping_fields": mapping_fields,
        "mapping_source": ("llm+heuristic" if llm_used else "heuristic"),
        "confidence": confidence,
        "preview": {**stats, "events": conversion.preview_rows()},
        "issues": issues,
        "agent_trace": trace,
        "llm": {
            "attempted": llm_attempted,
            "used": llm_used,
            "errors": llm_errors,
            "notes": llm_notes[:5],
        },
        "privacy": "只向模型发送列名与最多 3 行样例，不发送完整文件。",
        "privacy_en": "Only headers and up to 3 sample rows are sent to the model; the full file stays local.",
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }
    return result


def _standard_row(event: StandardEvent, sample_ids: Sequence[str]) -> dict[str, Any]:
    """把 StandardEvent 展开成标准表的一行：含质量列、按样本数计算的 PSI 缺失率，以及 PSI_<样本> 列。"""
    row: dict[str, Any] = {
        "event_id": event.event_id,
        "gene_id": event.gene_id,
        "gene_symbol": event.gene_symbol,
        "event_type": event.event_type,
        "chromosome": event.chromosome,
        "strand": event.strand,
        "genomic_coordinates": event.genomic_coordinates,
        "coordinate_system": event.coordinate_system,
        "source_tool": event.source_tool,
        "mean_PSI_group1": event.mean_psi_group1,
        "mean_PSI_group2": event.mean_psi_group2,
        "delta_PSI": event.delta_psi,
        "p_value": event.p_value,
        "FDR": event.fdr,
        "inclusion_reads": event.inclusion_reads,
        "exclusion_reads": event.exclusion_reads,
        "total_support_reads": event.total_support_reads,
        "valid_sample_count": event.valid_sample_count,
        "psi_missing_rate": (
            None
            if not sample_ids
            else round(1 - len(event.psi_by_sample) / len(sample_ids), 4)
        ),
        "single_sample_driven": event.single_sample_driven,
        "mapping_ambiguity": event.mapping_ambiguity,
        "confidence_level": event.confidence_level,
    }
    for sample_id in sample_ids:
        row[f"{PSI_COLUMN_PREFIX}{sample_id}"] = event.psi_by_sample.get(sample_id, "")
    return row


def _write_standardized(
    output_dir: Path,
    conversion: Conversion,
    mapping: Mapping[str, Any],
    preview: Mapping[str, Any],
) -> Path:
    """写出标准化目录：事件主表 AS_event_master.csv、样本元数据 sample_metadata.csv 与映射配置 ingestion_mapping.json，返回输出目录。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    sample_ids = list(conversion.sample_columns.values())
    for sample in conversion.samples:
        if sample.sample_id not in sample_ids:
            sample_ids.append(sample.sample_id)
    fieldnames = (
        list(CORE_EVENT_FIELDS)
        + list(QUALITY_EVENT_FIELDS)
        + [f"{PSI_COLUMN_PREFIX}{sample_id}" for sample_id in sample_ids]
    )
    with (output_dir / "AS_event_master.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for event in conversion.events:
            writer.writerow(_standard_row(event, sample_ids))

    metadata_fields = ["sample_id", "group", "condition", "tissue", "batch"]
    extra_fields: list[str] = []
    for sample in conversion.samples:
        for key in sample.extra:
            if key not in extra_fields:
                extra_fields.append(key)
    with (output_dir / "sample_metadata.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=metadata_fields + extra_fields, extrasaction="ignore")
        writer.writeheader()
        for sample in conversion.samples:
            row = {
                "sample_id": sample.sample_id,
                "group": sample.group,
                "condition": sample.condition,
                "tissue": sample.tissue,
                "batch": sample.batch,
            }
            row.update({key: value for key, value in sample.extra.items() if key not in row})
            writer.writerow(row)

    serializable_mapping = {
        key: value for key, value in mapping.items() if not str(key).startswith("_")
    }
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "generator": "EpitopeRank ingestion agent",
        "mapping": serializable_mapping,
        "preview": {
            key: value
            for key, value in preview.items()
            if key not in {"events", "validation"}
        },
        "source_files": [mapping.get("event_file"), mapping.get("metadata_file")],
    }
    (output_dir / "ingestion_mapping.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return output_dir


# 中文备注：数据接入：应用ingestion（参数：input_dir、mapping、output_dir）
def apply_ingestion(
    input_dir: str | Path,
    mapping: Mapping[str, Any],
    *,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Convert using a confirmed mapping and write a standardized directory."""
    started = time.perf_counter()
    directory = Path(input_dir)
    if not directory.is_dir():
        raise FileNotFoundError(f"Input directory not found: {directory}")
    profiles = _profile_directory(directory, count_rows=False)
    detection, _ = sources.identify(profiles)
    if sources.external_inputs(detection):
        raise ValueError("These inputs include a preview-only splicing source. Stage validated legacy inputs separately.")
    if mapping.get("adapter") == "bgi_single_sample":
        from epitoperank.data.bgi_report import apply as apply_bgi
        return apply_bgi(directory, mapping, Path(output_dir) if output_dir else None)
    if detection["matches"].get("rmats"):
        # A manual field mapping must not override the rMATS sample-position check.
        _native_preview(directory)
    _complete_profile_counts(profiles)
    supported = [profile for profile in profiles if profile.supported and profile.headers]
    if not supported:
        raise ValueError("No parseable table was found; nothing to convert")

    heuristic, metadata_profile, candidate = _heuristic_mapping(supported)
    if candidate is None:
        raise ValueError("No event table could be identified")
    # Merge the user-confirmed mapping on top of the deterministic baseline.
    combined: dict[str, Any] = {
        **_sanitize_mapping(mapping, supported, heuristic, metadata_profile, allow_clear=True)[0]
    }
    combined["event_file"] = str(mapping.get("event_file") or heuristic.get("event_file") or candidate.profile.name)
    event_profile = next(
        (profile for profile in supported if profile.name == combined["event_file"]),
        candidate.profile,
    )
    combined["_profiles"] = supported
    issues: list[dict[str, str]] = []
    conversion = _convert(event_profile, combined, issues)
    combined.pop("_profiles", None)
    if not conversion.events:
        detail = "; ".join(issue["message"] for issue in issues if issue["severity"] == "error")
        raise ValueError(detail or "No usable events remained after standardization")
    validation = _validation_payload(conversion.events, conversion.samples)
    if not validation.get("ok", True):
        errors = "; ".join(
            str(issue.get("message") or "")
            for issue in validation.get("issues") or []
            if issue.get("severity") == "error"
        )
        raise ValueError(f"Ingested dataset failed validation: {errors}")
    if validation.get("issues"):
        issues.extend(_validation_issues(validation))
    preview = {
        "total_rows": conversion.total_rows,
        "valid_events": len(conversion.events),
        "dropped": conversion.dropped,
        "drop_reasons": dict(conversion.drop_reasons),
        "fdr_coverage": round(
            sum(1 for event in conversion.events if event.fdr is not None) / len(conversion.events), 3
        ),
        "delta_coverage": round(
            sum(1 for event in conversion.events if event.delta_psi is not None) / len(conversion.events), 3
        ),
        "event_types": dict(Counter(event.event_type or "UNKNOWN" for event in conversion.events)),
        "groups": dict(Counter(sample.group for sample in conversion.samples)),
        "sample_count": len(conversion.samples),
        "sample_psi_columns": len(conversion.sample_columns),
        "events": conversion.preview_rows(),
        "validation": validation,
    }
    target = Path(output_dir) if output_dir else directory / "standardized"
    _write_standardized(target, conversion, combined, preview)
    return {
        "path": str(target),
        "mapping": {key: value for key, value in combined.items() if not str(key).startswith("_")},
        "preview": preview,
        "issues": issues,
        "elapsed_ms": int((time.perf_counter() - started) * 1000),
    }


# 中文备注：数据接入：应用native分组（参数：input_dir、sample_groups）
def apply_native_groups(input_dir: str | Path, sample_groups: Mapping[str, str]) -> dict[str, Any]:
    """Save a reviewed assignment for a recognized input in its upload directory."""
    directory = Path(input_dir)
    dataset = load_dataset(directory)
    if dataset.source_format == "rMATS":
        original_groups = {sample.sample_id: sample.group for sample in dataset.samples}
        if not original_groups or dict(sample_groups) != original_groups:
            raise ValueError("rMATS groups must match the original comparison. Supply a complete sample metadata "
                             "table in rMATS input order, or regenerate the comparison to change groups.")
        return {"path": str(directory), "sample_count": len(original_groups),
                "groups": dict(Counter(original_groups.values()))}
    sample_ids = {sample_id for event in dataset.events for sample_id in event.psi_by_sample}
    if not sample_ids:
        raise ValueError("No per-sample PSI values are available for group assignment")
    if set(sample_groups) != sample_ids:
        raise ValueError("Group assignment must include exactly the observed sample IDs")
    labels = {sample_id: str(sample_groups[sample_id]).strip() for sample_id in sample_ids}
    if any(not label or len(label) > 80 for label in labels.values()) or len(set(labels.values())) != 2:
        raise ValueError("Assign every sample to exactly one of two non-empty groups")
    from epitoperank.data.loader import METADATA_FILENAMES

    target = next((directory / name for name in METADATA_FILENAMES if (directory / name).is_file()), directory / "sample_metadata.csv")
    original = target.read_bytes() if target.is_file() else None
    previous = {sample.sample_id: sample for sample in dataset.samples}
    try:
        with target.open("w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t" if target.suffix.lower() == ".tsv" else ",")
            writer.writerow(["sample_id", "group", "condition", "tissue", "batch"])
            for sample_id in sorted(sample_ids):
                old = previous.get(sample_id)
                writer.writerow([sample_id, labels[sample_id], labels[sample_id], old.tissue if old else "", old.batch if old else ""])
        validation = validate_dataset(load_dataset(directory))
        if not validation.ok:
            raise ValueError("Group assignment produced an invalid dataset")
    except Exception:
        if original is None:
            target.unlink(missing_ok=True)
        else:
            target.write_bytes(original)
        raise
    return {"path": str(directory), "sample_count": len(sample_ids), "groups": dict(Counter(labels.values()))}
