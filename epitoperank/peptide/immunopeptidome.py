"""正常组织 HLA 配体组（immunopeptidome）过滤。

两层生物学过滤各回答一个不同的问题：

1. **表达层（GTEx）**：这条剪接连接点 / 转录本在正常组织里是否表达？
   表达 ≠ 呈递——转录本可能不被翻译，肽段可能不被加工。
2. **呈递层（本模块）**：这条肽是否真的出现在正常组织的 HLA 配体组里？
   质谱实测到的 HLA 配体，是"自身抗原"最硬的证据。

因此本模块与 GTEx 过滤是互补而非替代关系：表达层命中说明"可能有"，呈递层
命中说明"确实被摆到了细胞表面"。两层同时命中，候选应优先剔除。

和 ``filters.py`` 一样，这里严守一条：**未观测 ≠ 未呈递**。参考库缺失时状态
必须是 ``no_reference``，绝不能默认放行或默认剔除。
"""

from __future__ import annotations

import csv
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Sequence

from .sequences import normalize_peptide, unique

logger = logging.getLogger(__name__)

#: 匹配严格度。
MODE_ANY_ALLELE = "any_allele"      # 只要该肽在任何 HLA 的正常配体组中出现即命中（更保守）
MODE_SAME_ALLELE = "same_allele"    # 要求候选 HLA 与配体 HLA 相同（更精确，但依赖分型质量）
MODES = (MODE_ANY_ALLELE, MODE_SAME_ALLELE)

#: 状态取值。``no_reference`` 与 ``not_observed`` 必须分开，否则会把"没查"当成"没问题"。
STATUS_PRESENTED = "self_presented"
STATUS_NOT_OBSERVED = "not_observed"
STATUS_NO_REFERENCE = "no_reference"
STATUS_INDETERMINATE = "indeterminate"   # same_allele 模式下候选缺 HLA 分型

#: 双重过滤结论。
CLASS_EXCLUDED_DUAL = "excluded_dual"           # 既表达又被呈递：优先剔除
CLASS_EXCLUDED_PRESENTED = "excluded_presented"  # 仅被正常组织呈递
CLASS_EXCLUDED_EXPRESSED = "excluded_expressed"  # 仅正常组织表达
CLASS_RETAINED = "retained"                      # 两层都未命中
CLASS_UNASSESSED = "unassessed"                  # 缺参考库，无法判定

LIMITATION_NOTE = (
    "正常配体组只覆盖被质谱实际检出过的肽段：未命中不等于不被呈递，"
    "低丰度、疏水或离子化效率差的肽段系统性缺失。"
    "参考库的组织覆盖度与 HLA 分型深度决定过滤强度，报告中必须随附来源与版本。"
)

#: 推荐数据源（含许可提示）。清单里只描述"能用什么"，不内置任何数据文件。
RECOMMENDED_SOURCES: tuple[dict[str, object], ...] = (
    {
        "key": "hla_ligand_atlas",
        "name": "HLA Ligand Atlas",
        "url": "https://hla-ligand-atlas.org/downloads",
        "coverage": "29 种非恶性组织 / 208 份样本 / 48,381 条 HLA-I 与 16,146 条 HLA-II 配体",
        "coverage_en": "29 non-malignant tissues, 208 samples, 48,381 HLA-I and 16,146 HLA-II ligands",
        "columns": ["peptide", "hla", "tissue", "source"],
        "license_note": "下载页使用条款；随服务包再分发前需法务确认",
        "license_note_en": "Terms on the download page; confirm with legal before redistributing with the service",
        "status": "recommended",
    },
    {
        "key": "iedb_ligand",
        "name": "IEDB eluted ligand (MS)",
        "url": "https://www.iedb.org/database_export_v3.php",
        "coverage": "IEDB 洗脱配体导出表，覆盖多组织来源的正负样本，可按 HLA 与组织筛选",
        "coverage_en": "IEDB eluted-ligand export, filterable by HLA and tissue",
        "columns": ["peptide", "hla", "tissue", "source"],
        "license_note": "IEDB 公共资源条款（免费，需引用）",
        "license_note_en": "IEDB public resource terms (free, citation required)",
        "status": "recommended",
    },
    {
        "key": "maneo_atlas",
        "name": "MaNeo tumour-normal epitope atlas",
        "url": "https://pubmed.ncbi.nlm.nih.gov/40397742/",
        "coverage": "14 种癌型 + 29 种正常组织，389,165 条经典表位与 70,270 条非经典表位",
        "coverage_en": "14 cancer types and 29 normal tissues; 389,165 canonical and 70,270 non-canonical epitopes",
        "columns": ["peptide", "hla", "tissue", "source"],
        "license_note": "论文配套数据，使用前确认补充材料条款",
        "license_note_en": "Paper companion data; check the supplementary terms before use",
        "status": "optional",
    },
)

#: 表头别名：不同数据源列名不一致，读取时统一映射。
_COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "peptide": ("peptide", "sequence", "pep", "epitope", "ligand"),
    "hla": ("hla", "allele", "mhc", "hla_allele", "restriction"),
    "tissue": ("tissue", "organ", "sample_tissue", "tissue_type"),
    "source": ("source", "dataset", "study", "reference"),
    "psms": ("psms", "spectral_count", "hits"),
}


def normalize_hla(value: object) -> str:
    """把不同写法的 HLA 归一到 ``A*02:01`` 形态，便于跨数据源比对。

    只做形态归一，不做等位基因推断：``HLA-A*02:01:01`` 与 ``A*02:01`` 视为同一
    抗原结合槽，而 ``A*02:01`` 与 ``A*02:02`` 永远不相等。
    """
    text = str(value or "").strip().upper().replace(" ", "")
    if not text:
        return ""
    if text.startswith("HLA"):
        text = text[3:].lstrip("-_*")
    text = text.replace("_", "*").replace("-", "*")
    if "*" not in text:
        # A0201 / B0702 形态
        gene, rest = text[:1], text[1:]
        if len(rest) == 4 and rest.isdigit():
            return f"{gene}*{rest[:2]}:{rest[2:]}"
        return text
    gene, _, rest = text.partition("*")
    digits = "".join(char for char in rest if char.isdigit())
    if len(digits) >= 4:
        return f"{gene}*{digits[:2]}:{digits[2:4]}"
    return text


def _safe_normalize(value: object) -> str:
    """规范化候选肽段；非法序列返回空串而不是抛错。"""
    try:
        return normalize_peptide(value)
    except Exception:  # noqa: BLE001 - 非法序列由调用方统一过滤
        return ""


@dataclass(frozen=True)
class LigandRecord:
    """参考库里的一条 HLA 配体观测。"""

    peptide: str
    hla: str
    tissue: str
    source: str = ""
    psms: int = 0

    def as_dict(self) -> dict[str, object]:
        """序列化为候选行/报告可用的字典。"""
        return {
            "peptide": self.peptide,
            "hla": self.hla,
            "tissue": self.tissue,
            "source": self.source,
            "psms": self.psms,
        }


@dataclass
class ImmunopeptidomeResult:
    """一次正常配体组过滤的结果与溯源。"""

    peptides: list[str] = field(default_factory=list)
    hits: dict[str, list[LigandRecord]] = field(default_factory=dict)
    mode: str = MODE_ANY_ALLELE
    reference_paths: list[str] = field(default_factory=list)
    reference_records: int = 0
    loaded: bool = False
    alleles_provided: bool = False

    @property
    def presented(self) -> list[str]:
        """在正常组织配体组中被观测到的肽段。"""
        return [peptide for peptide in self.peptides if self.hits.get(peptide)]

    def _matched_for(self, peptide: str, allele: str = "") -> list[LigandRecord]:
        if not self.loaded:
            return []
        raw = self.hits.get(peptide, [])
        if self.mode == MODE_SAME_ALLELE:
            norm = normalize_hla(allele)
            if not norm:
                return []
            return [item for item in raw if not item.hla or item.hla == norm]
        return raw
    # 中文维护说明：处理 _status；输入参数：peptide、allele；具体约束见函数体及原有文档。
    def _status(self, peptide: str, allele: str) -> str:
        if not self.loaded:
            return STATUS_NO_REFERENCE
        # same_allele 模式没有候选 HLA 就无法判定"这位患者的这条 HLA 是否呈递"，
        # 即便库里有同序列，也只能给 indeterminate，不能记成命中。
        if self.mode == MODE_SAME_ALLELE and not normalize_hla(allele):
            return STATUS_INDETERMINATE
        if self._matched_for(peptide, allele):
            return STATUS_PRESENTED
        return STATUS_NOT_OBSERVED

    def annotate(self, peptide: str, allele: str = "") -> dict[str, object]:
        """生成单个肽段的配体组注释字段，直接并入候选行。"""
        status = self._status(peptide, allele)
        matched = self._matched_for(peptide, allele) if status == STATUS_PRESENTED else []
        return {
            "immunopeptidome_status": status,
            "immunopeptidome_hit": bool(matched),
            "immunopeptidome_hla": ";".join(sorted({item.hla for item in matched})),
            "immunopeptidome_tissues": ";".join(sorted({item.tissue for item in matched if item.tissue})),
            "immunopeptidome_sources": ";".join(sorted({item.source for item in matched if item.source})),
            "immunopeptidome_evidence": len(matched),
        }

    def as_dict(self) -> dict[str, object]:
        """汇总命中情况与参考库溯源，供清单与报告引用。"""
        return {
            "mode": self.mode,
            "reference_loaded": self.loaded,
            "reference_paths": self.reference_paths,
            "reference_records": self.reference_records,
            "input_count": len(self.peptides),
            "presented_count": len(self.presented),
            "status_counts": self.status_counts(),
            "limitations": [LIMITATION_NOTE],
        }

    def status_counts(self) -> dict[str, int]:
        """按状态统计，报告里直接展示"命中/未观测/无参考"。"""
        counts: dict[str, int] = {
            STATUS_PRESENTED: 0,
            STATUS_NOT_OBSERVED: 0,
            STATUS_NO_REFERENCE: 0,
            STATUS_INDETERMINATE: 0,
        }
        for peptide in self.peptides:
            matched = self.hits.get(peptide, [])
            if not self.loaded:
                counts[STATUS_NO_REFERENCE] += 1
            elif self.mode == MODE_SAME_ALLELE and not self.alleles_provided:
                counts[STATUS_INDETERMINATE] += 1
            elif matched:
                counts[STATUS_PRESENTED] += 1
            else:
                counts[STATUS_NOT_OBSERVED] += 1
        return counts


def load_ligand_table(
    path: str | Path,
    *,
    source: str = "",
) -> list[LigandRecord]:
    """读取一张正常配体组表（TSV/CSV），列名按别名自动识别。

    表里没有 peptide 列就直接报错——静默返回空表会让下游把整批候选当成
    "未在正常组织呈递"，这是最危险的失败方式。
    """
    table_path = Path(path).expanduser().resolve()
    if not table_path.is_file():
        raise ValueError(f"配体组参考表不存在: {table_path}")
    delimiter = "\t" if table_path.suffix.lower() in {".tsv", ".txt"} else ","
    with table_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        headers = {str(name).strip().lower(): name for name in (reader.fieldnames or [])}
        resolved: dict[str, str] = {}
        for field_name, aliases in _COLUMN_ALIASES.items():
            for alias in aliases:
                if alias in headers:
                    resolved[field_name] = headers[alias]
                    break
        if "peptide" not in resolved:
            raise ValueError(
                f"配体组表缺少肽段列（可用列名: peptide/sequence/pep/epitope/ligand），实际表头: {sorted(headers.values())}"
            )
        records: list[LigandRecord] = []
        skipped = 0
        for row in reader:
            try:
                # 配体组常见 X/B/Z 等模糊残基，这里放行以避免整表被拒；
                # 真正非法的行（空串、数字）才计入跳过数。
                peptide = normalize_peptide(str(row.get(resolved["peptide"]) or ""), allow_ambiguous=True)
            except Exception:  # noqa: BLE001 - 单行坏数据不应中断整表加载
                skipped += 1
                continue
            if not peptide:
                skipped += 1
                continue
            psms_raw = str(row.get(resolved.get("psms", ""), "") or "").strip()
            try:
                psms = int(float(psms_raw)) if psms_raw else 0
            except ValueError:
                psms = 0
            records.append(
                LigandRecord(
                    peptide=peptide,
                    hla=normalize_hla(row.get(resolved.get("hla", ""), "")),
                    tissue=str(row.get(resolved.get("tissue", ""), "") or "").strip(),
                    source=str(row.get(resolved.get("source", ""), "") or source or table_path.stem).strip(),
                    psms=psms,
                )
            )
    if not records:
        raise ValueError(f"配体组参考表没有可解析的记录: {table_path}")
    if skipped:
        logger.warning("配体组表 %s 跳过 %d 行无法解析的记录", table_path, skipped)
    return records


def index_records(records: Iterable[LigandRecord]) -> dict[str, list[LigandRecord]]:
    """按肽段建索引，同一条肽可对应多个 HLA / 多个组织。"""
    index: dict[str, list[LigandRecord]] = {}
    for record in records:
        index.setdefault(record.peptide, []).append(record)
    return index


def filter_peptides(
    peptides: Iterable[str],
    alleles: Sequence[str] | str | None = None,
    *,
    records: Sequence[LigandRecord] | None = None,
    paths: Sequence[str | Path] | None = None,
    mode: str = MODE_ANY_ALLELE,
) -> ImmunopeptidomeResult:
    """用正常组织配体组过滤候选肽段。

    :param records: 已加载的配体记录（测试与内存场景）
    :param paths: 参考表路径；与 ``records`` 二选一，同时给出时合并
    :param mode: ``any_allele``（默认，更保守）或 ``same_allele``（需候选 HLA）
    """
    if mode not in MODES:
        raise ValueError(f"未定义的匹配模式: {mode}")
    # 非法候选（含非标准残基）直接跳过：它们无法与配体组比对，也不该进入下游排序。
    peptide_list = unique(
        peptide
        for peptide in (
            _safe_normalize(item) for item in peptides
        )
        if peptide
    )
    result = ImmunopeptidomeResult(peptides=peptide_list, mode=mode)

    pool: list[LigandRecord] = list(records or [])
    for path in paths or ():
        pool.extend(load_ligand_table(path))
        result.reference_paths.append(str(Path(path).expanduser().resolve()))
    result.reference_records = len(pool)
    result.loaded = bool(pool)
    if not pool:
        # 没有参考库时保持 no_reference，调用方据此在报告里写明"未执行"。
        return result

    allele_list = [
        norm
        for item in ([alleles] if isinstance(alleles, str) else list(alleles or []))
        if (norm := normalize_hla(item))
    ]
    result.alleles_provided = bool(allele_list)
    allowed = set(allele_list) if mode == MODE_SAME_ALLELE else None
    index = index_records(pool)
    for peptide in peptide_list:
        matched = index.get(peptide, [])
        if allowed is not None:
            matched = [item for item in matched if not item.hla or item.hla in allowed] if allowed else []
        result.hits[peptide] = list(matched)
    return result


def dual_layer_filter(
    candidates: Sequence[dict],
    *,
    expression_hits: dict[str, bool] | None = None,
    ligand_result: ImmunopeptidomeResult | None = None,
    exclude_dual: bool = True,
    exclude_presented: bool = True,
) -> dict[str, object]:
    """把表达层（GTEx）与呈递层（正常配体组）合成一张双重过滤判定表。

    ``expression_hits`` 的键为肽段、值为该肽是否落在正常组织表达的转录本/连接点上。
    返回 ``annotated``（逐条候选带判定）与 ``summary``（四类计数），供报告直接引用。
    """
    expression_hits = expression_hits or {}
    annotated: list[dict] = []
    counts = {
        CLASS_EXCLUDED_DUAL: 0,
        CLASS_EXCLUDED_PRESENTED: 0,
        CLASS_EXCLUDED_EXPRESSED: 0,
        CLASS_RETAINED: 0,
        CLASS_UNASSESSED: 0,
    }
    for row in candidates:
        peptide = _safe_normalize(str(row.get("peptide") or ""))
        allele = str(row.get("allele") or "")
        expressed = bool(expression_hits.get(peptide, False))
        ligand_fields = (
            ligand_result.annotate(peptide, allele)
            if ligand_result is not None
            else {
                "immunopeptidome_status": STATUS_NO_REFERENCE,
                "immunopeptidome_hit": False,
                "immunopeptidome_hla": "",
                "immunopeptidome_tissues": "",
                "immunopeptidome_sources": "",
                "immunopeptidome_evidence": 0,
            }
        )
        # 只有状态确认为 self_presented 才算"被正常组织呈递"；
        # indeterminate（缺 HLA 分型）不能当成命中，否则会误剔除候选。
        presented = ligand_fields["immunopeptidome_status"] == STATUS_PRESENTED
        assessed = ligand_result is not None and ligand_result.loaded

        if expressed and presented:
            classification = CLASS_EXCLUDED_DUAL if exclude_dual else CLASS_RETAINED
        elif presented:
            classification = CLASS_EXCLUDED_PRESENTED if exclude_presented else CLASS_RETAINED
        elif expressed:
            classification = CLASS_EXCLUDED_EXPRESSED
        elif not assessed:
            classification = CLASS_UNASSESSED
        else:
            classification = CLASS_RETAINED
        counts[classification] += 1
        annotated.append(
            {
                **row,
                **ligand_fields,
                "gtex_normal_expression": expressed,
                "double_filter_class": classification,
                "double_filter_pass": classification in {CLASS_RETAINED, CLASS_UNASSESSED},
            }
        )

    summary = {
        "input_count": len(annotated),
        "counts": counts,
        "pass_count": sum(
            1 for item in annotated if item["double_filter_pass"]
        ),
        "layers": {
            "expression": "GTEx 正常组织表达（转录本/连接点层）",
            "presentation": "正常组织 HLA 配体组（质谱实测层）",
        },
        "limitations": [LIMITATION_NOTE],
    }
    return {"annotated": annotated, "summary": summary}
