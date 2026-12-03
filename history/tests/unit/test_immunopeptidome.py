"""正常组织 HLA 配体组（immunopeptidome）过滤的契约测试。

关键不变量：未观测不等于未呈递、参考库缺失必须显式标为 no_reference、
缺 HLA 分型时不能把"库里有同序列"算成命中。
"""

from pathlib import Path

import pytest

from epitoperank.peptide import immunopeptidome as ip


@pytest.fixture()
def ligand_table(tmp_path: Path) -> Path:
    """造一张带列名别名、模糊残基与坏行的配体组表。"""
    table = tmp_path / "ligandome.tsv"
    table.write_text(
        "Sequence\tAllele\tOrgan\tStudy\n"
        "SIINFEKL\tHLA-A*02:01\tlung\tAtlas\n"
        "GILGFVFTL\tA0201\tblood\tAtlas\n"
        "KLXVALGLL\tB*07:02\tliver\tAtlas\n"
        "\t\t\t\n"
        "12345\tA*02:01\tcolon\tAtlas\n",
        encoding="utf-8",
    )
    return table


def test_normalize_hla_handles_common_spellings():
    """HLA 写法必须归一到 A*02:01 形态，否则跨库比对全部落空。"""
    cases = {
        "HLA-A*02:01": "A*02:01",
        "A0201": "A*02:01",
        "HLAA0201": "A*02:01",
        "hla_a_02_01": "A*02:01",
        "HLA-A*02:01:01": "A*02:01",
        "B*07:02": "B*07:02",
        "": "",
    }
    for raw, expected in cases.items():
        assert ip.normalize_hla(raw) == expected, raw


def test_load_ligand_table_maps_alias_columns(ligand_table: Path):
    """列名别名要能识别，坏行跳过，模糊残基保留。"""
    records = ip.load_ligand_table(ligand_table, source="unit-test")
    assert len(records) == 3
    assert records[0].hla == "A*02:01"
    assert records[0].tissue == "lung"
    assert any(item.peptide.startswith("KLX") for item in records)


def test_load_ligand_table_rejects_table_without_peptide_column(tmp_path: Path):
    """缺肽段列必须报错：静默返回空表会把整批候选误判为"未被呈递"。"""
    table = tmp_path / "bad.tsv"
    table.write_text("foo\tbar\n1\t2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        ip.load_ligand_table(table)


def test_filter_peptides_any_allele_mode(ligand_table: Path):
    """默认模式下任意 HLA 命中即判为自身呈递。"""
    result = ip.filter_peptides(
        ["SIINFEKL", "AAAAAAAAA", "GILGFVFTL"], paths=[ligand_table]
    )
    assert result.loaded is True
    assert set(result.presented) == {"SIINFEKL", "GILGFVFTL"}
    annotation = result.annotate("SIINFEKL")
    assert annotation["immunopeptidome_status"] == ip.STATUS_PRESENTED
    assert annotation["immunopeptidome_tissues"] == "lung"
    assert result.annotate("AAAAAAAAA")["immunopeptidome_status"] == ip.STATUS_NOT_OBSERVED


def test_filter_peptides_same_allele_mode(ligand_table: Path):
    """同 HLA 模式下，等位基因不一致时不得算命中；缺分型给 indeterminate。"""
    mismatched = ip.filter_peptides(
        ["SIINFEKL"], alleles=["B*44:02"], paths=[ligand_table], mode=ip.MODE_SAME_ALLELE
    )
    assert mismatched.presented == []

    matched = ip.filter_peptides(
        ["SIINFEKL"], alleles=["HLA-A*02:01"], paths=[ligand_table], mode=ip.MODE_SAME_ALLELE
    )
    assert matched.presented == ["SIINFEKL"]

    unknown = ip.filter_peptides(["SIINFEKL"], paths=[ligand_table], mode=ip.MODE_SAME_ALLELE)
    unknown_ann = unknown.annotate("SIINFEKL", "")
    assert unknown_ann["immunopeptidome_status"] == ip.STATUS_INDETERMINATE
    assert unknown_ann["immunopeptidome_hit"] is False
    assert unknown_ann["immunopeptidome_evidence"] == 0
    assert unknown.status_counts()[ip.STATUS_INDETERMINATE] == 1

    # 多等位基因面板下，annotate(peptide, allele) 必须只命中对应等位基因
    multi = ip.filter_peptides(
        ["SIINFEKL"],
        alleles=["HLA-A*02:01", "HLA-B*07:02"],
        paths=[ligand_table],
        mode=ip.MODE_SAME_ALLELE,
    )
    assert multi.annotate("SIINFEKL", "HLA-A*02:01")["immunopeptidome_status"] == ip.STATUS_PRESENTED
    other_ann = multi.annotate("SIINFEKL", "HLA-B*07:02")
    assert other_ann["immunopeptidome_status"] == ip.STATUS_NOT_OBSERVED
    assert other_ann["immunopeptidome_hit"] is False


def test_missing_reference_is_reported_not_assumed():
    """没有参考库时状态必须是 no_reference，不能默认放行也不能默认剔除。"""
    result = ip.filter_peptides(["SIINFEKL"])
    assert result.loaded is False
    assert result.annotate("SIINFEKL")["immunopeptidome_status"] == ip.STATUS_NO_REFERENCE
    assert result.status_counts()[ip.STATUS_NO_REFERENCE] == 1


def test_invalid_mode_is_rejected(ligand_table: Path):
    """未知匹配模式立刻失败，避免语义悄悄漂移。"""
    with pytest.raises(ValueError):
        ip.filter_peptides(["SIINFEKL"], paths=[ligand_table], mode="whatever")


def test_dual_layer_filter_classifies_four_cases(ligand_table: Path):
    """表达层 × 呈递层的四种组合各自落到正确类别，只有都未命中才保留。"""
    candidates = [
        {"peptide": "SIINFEKL", "allele": "A*02:01"},
        {"peptide": "GILGFVFTL", "allele": "A*02:01"},
        {"peptide": "AAAAAAAAA", "allele": "A*02:01"},
        {"peptide": "CCCCCCCCC", "allele": "A*02:01"},
    ]
    ligand_result = ip.filter_peptides(
        [row["peptide"] for row in candidates], paths=[ligand_table]
    )
    out = ip.dual_layer_filter(
        candidates,
        expression_hits={"SIINFEKL": True, "AAAAAAAAA": True},
        ligand_result=ligand_result,
    )
    counts = out["summary"]["counts"]
    assert counts[ip.CLASS_EXCLUDED_DUAL] == 1
    assert counts[ip.CLASS_EXCLUDED_PRESENTED] == 1
    assert counts[ip.CLASS_EXCLUDED_EXPRESSED] == 1
    assert counts[ip.CLASS_RETAINED] == 1
    passed = [row["peptide"] for row in out["annotated"] if row["double_filter_pass"]]
    assert passed == ["CCCCCCCCC"]


def test_dual_layer_filter_without_reference_marks_unassessed():
    """没有配体组参考时，双重过滤必须给 unassessed，而不是悄悄放行成 retained。"""
    out = ip.dual_layer_filter([{"peptide": "SIINFEKL", "allele": "A*02:01"}])
    assert out["summary"]["counts"][ip.CLASS_UNASSESSED] == 1


def test_recommended_sources_describe_licensing():
    """数据源清单必须写清覆盖度与许可提示，供法务与对外材料引用。"""
    assert ip.RECOMMENDED_SOURCES
    for source in ip.RECOMMENDED_SOURCES:
        assert source["name"] and source["url"]
        assert source["coverage"] and source["license_note"]
