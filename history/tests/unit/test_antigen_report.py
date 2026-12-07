"""Unit tests for the antigen-first research & validation report."""

from __future__ import annotations

import csv
import json
from io import BytesIO
from pathlib import Path

from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph, SimpleDocTemplate
from reportlab.lib.styles import getSampleStyleSheet

from epitoperank.report.antigens import (
    PRIMARY_SLOT_MARKER,
    append_html,
    append_pdf,
    load_sections,
)


def _write_tsv(path: Path, fieldnames: list[str], rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def _make_sample_project(tmp_path: Path) -> Path:
    project_dir = tmp_path / "SPN-TEST01"
    pep_dir = project_dir / "peptide_results"
    pep_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "candidate_count": 4,
        "prediction_summary": {
            "prediction_count": 8,
            "error_count": 0,
            "method_labels": ["IEDB NetMHCpan-4.1", "ESM-2-650M LoRA"],
            "alleles": ["HLA-A*02:01", "HLA-A*11:01", "HLA-DRB1*01:01"],
            "tiers": {"strong": 2, "weak": 1, "non-binding": 1},
        },
        "binding_tiers": {"strong": 2, "weak": 1, "non-binding": 1},
    }
    (pep_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    fieldnames = [
        "rank", "peptide", "length", "gene_symbol", "event_id", "event_type",
        "delta_psi", "crosses_novel_junction", "frame_status", "premature_stop",
        "nmd_risk", "best_allele", "percentile_rank", "binding_tier",
        "mhc_class2_allele", "mhc_class2_percentile",
        "processing_total_score", "immunogenicity_score",
        "esm2_immunogenicity", "bigmhc_im_score", "esm2_fusion_tier",
        "composite_score", "self_hit", "novelty_status",
        "immunopeptidome_status", "immunopeptidome_tissues", "low_complexity",
    ]
    rows = [
        {
            "rank": "1", "peptide": "KLLGPHVEGL", "length": "10", "gene_symbol": "TP53",
            "event_id": "SE_101", "event_type": "SE", "delta_psi": "0.42",
            "crosses_novel_junction": "true", "frame_status": "frameshift", "premature_stop": "false",
            "nmd_risk": "false", "best_allele": "HLA-A*02:01", "percentile_rank": "0.18",
            "binding_tier": "Strong", "mhc_class2_allele": "HLA-DRB1*01:01", "mhc_class2_percentile": "3.2",
            "processing_total_score": "0.86", "immunogenicity_score": "0.31",
            "esm2_immunogenicity": "0.91", "bigmhc_im_score": "0.88", "esm2_fusion_tier": "High",
            "composite_score": "0.93", "self_hit": "false", "novelty_status": "novel",
            "immunopeptidome_status": "clear", "immunopeptidome_tissues": "", "low_complexity": "false",
        },
        {
            "rank": "2", "peptide": "YLQPRTFLL", "length": "9", "gene_symbol": "BRCA1",
            "event_id": "A3SS_22", "event_type": "A3SS", "delta_psi": "-0.35",
            "crosses_novel_junction": "true", "frame_status": "in_frame", "premature_stop": "false",
            "nmd_risk": "true", "best_allele": "HLA-A*02:01", "percentile_rank": "0.35",
            "binding_tier": "Strong", "mhc_class2_allele": "", "mhc_class2_percentile": "",
            "processing_total_score": "0.74", "immunogenicity_score": "0.22",
            "esm2_immunogenicity": "0.82", "bigmhc_im_score": "0.79", "esm2_fusion_tier": "High",
            "composite_score": "0.85", "self_hit": "false", "novelty_status": "novel",
            "immunopeptidome_status": "clear", "immunopeptidome_tissues": "", "low_complexity": "false",
        },
        {
            "rank": "3", "peptide": "AVFDRKSDAK", "length": "10", "gene_symbol": "SF3B1",
            "event_id": "RI_09", "event_type": "RI", "delta_psi": "0.28",
            "crosses_novel_junction": "false", "frame_status": "in_frame", "premature_stop": "false",
            "nmd_risk": "false", "best_allele": "HLA-A*11:01", "percentile_rank": "1.2",
            "binding_tier": "Weak", "mhc_class2_allele": "", "mhc_class2_percentile": "",
            "processing_total_score": "0.52", "immunogenicity_score": "0.10",
            "esm2_immunogenicity": "0.61", "bigmhc_im_score": "0.55", "esm2_fusion_tier": "Medium",
            "composite_score": "0.62", "self_hit": "true", "novelty_status": "self",
            "immunopeptidome_status": "normal_hit", "immunopeptidome_tissues": "liver,lung", "low_complexity": "false",
        },
        {
            "rank": "4", "peptide": "GGGGAAAAK", "length": "9", "gene_symbol": "UPF1",
            "event_id": "MXE_04", "event_type": "MXE", "delta_psi": "0.19",
            "crosses_novel_junction": "false", "frame_status": "in_frame", "premature_stop": "false",
            "nmd_risk": "false", "best_allele": "HLA-A*11:01", "percentile_rank": "8.4",
            "binding_tier": "Not binding", "mhc_class2_allele": "", "mhc_class2_percentile": "",
            "processing_total_score": "0.21", "immunogenicity_score": "-0.12",
            "esm2_immunogenicity": "0.24", "bigmhc_im_score": "0.20", "esm2_fusion_tier": "Low",
            "composite_score": "0.25", "self_hit": "false", "novelty_status": "novel",
            "immunopeptidome_status": "clear", "immunopeptidome_tissues": "", "low_complexity": "true",
        },
    ]
    _write_tsv(pep_dir / "ranked_candidates.tsv", fieldnames, rows)

    _write_tsv(
        pep_dir / "epitope_matches.tsv",
        [
            "candidate_peptide", "mhc_class", "mhc_restriction",
            "qualitative_measure", "assay", "source_organism", "antigen", "pubmed_id",
        ],
        [
            {
                "candidate_peptide": "KLLGPHVEGL",
                "mhc_class": "I",
                "mhc_restriction": "HLA-A*02:01",
                "qualitative_measure": "Positive",
                "assay": "ELISpot IFNg",
                "source_organism": "Homo sapiens",
                "antigen": "TP53 neoantigen",
                "pubmed_id": "34567890",
            }
        ],
    )
    return project_dir


def _make_base_pdf(path: Path) -> None:
    styles = getSampleStyleSheet()
    story = [Paragraph("Upstream Alternative Splicing Overview (Condensed)", styles["Heading1"])]
    SimpleDocTemplate(str(path), pagesize=A4).build(story)


def test_load_sections_builds_kpis_charts_safety_and_epitopes(tmp_path: Path) -> None:
    project_dir = _make_sample_project(tmp_path)
    sections = load_sections(project_dir, None)
    assert len(sections) == 1
    sec = sections[0]

    assert not sec.is_placeholder
    assert sec.total_candidates == 4
    assert sec.strong_count == 2
    assert sec.high_priority_count == 2
    assert len(sec.rows) == 4
    assert len(sec.safety_rows) == 4
    assert len(sec.epitope_rows) == 1

    # Verify experimental readiness verdicts
    verdicts = {row[0]: row[-1] for row in sec.safety_rows}
    assert verdicts["KLLGPHVEGL"] == "Pass"
    assert verdicts["YLQPRTFLL"] == "Caution: NMD-risk"
    assert "Self-proteome hit" in verdicts["AVFDRKSDAK"]
    assert "Normal-tissue MS hit" in verdicts["AVFDRKSDAK"]
    assert verdicts["GGGGAAAAK"] == "Caution: Low-complexity"

    # Verify all 4 visualizations produced valid PNGs
    chart_names = [chart.name for chart in sec.charts]
    assert chart_names == [
        "tier_overview",
        "top_candidates_profile",
        "affinity_immunogenicity_scatter",
        "hla_and_safety_overview",
    ]
    for chart in sec.charts:
        assert chart.png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
        assert len(chart.png_bytes) > 2000


def test_append_html_places_antigens_in_primary_slot(tmp_path: Path) -> None:
    project_dir = _make_sample_project(tmp_path)
    sections = load_sections(project_dir, None)

    base_html = (
        "<html><body><h1>Report</h1><h2>1. Executive Summary</h2><p>Summary</p>"
        f"{PRIMARY_SLOT_MARKER}"
        "<h2>3. Upstream Alternative Splicing Overview (Condensed)</h2></body></html>"
    )
    rendered = append_html(base_html, sections)
    assert PRIMARY_SLOT_MARKER not in rendered
    antigen_pos = rendered.index('id="candidate-neoantigens"')
    splicing_pos = rendered.index("3. Upstream Alternative Splicing Overview")
    assert antigen_pos < splicing_pos
    assert "data:image/png;base64," in rendered
    assert "Safety, Proteome Novelty" in rendered
    assert "Known Epitope Matches (IEDB Reference)" in rendered
    assert "34567890" in rendered


def test_append_pdf_leads_with_antigens_and_falls_back_when_empty(tmp_path: Path) -> None:
    project_dir = _make_sample_project(tmp_path)
    base_pdf = project_dir / "report.pdf"
    _make_base_pdf(base_pdf)

    sections = load_sections(project_dir, None)
    merged_bytes = append_pdf(base_pdf, sections)
    reader = PdfReader(BytesIO(merged_bytes))
    assert len(reader.pages) >= 2
    first_page_text = reader.pages[0].extract_text() or ""
    assert "Predicted Neoantigens" in first_page_text

    # Empty sections fallback puts original splicing page first
    empty_bytes = append_pdf(base_pdf, [])
    empty_reader = PdfReader(BytesIO(empty_bytes))
    assert len(empty_reader.pages) >= 2
    assert "Upstream Alternative Splicing Overview" in (empty_reader.pages[0].extract_text() or "")


def test_append_html_legacy_cached_report_avoids_duplicate_section_2(tmp_path: Path) -> None:
    legacy_html = (
        "<html><body><h1>EpitopeRank Analysis Report</h1>"
        "<h2>1. Summary</h2><p>Summary</p>"
        "<h2>2. Methods</h2><p>Methods</p></body></html>"
    )
    # Empty state renders compact banner without any <h2>2.
    empty_rendered = append_html(legacy_html, [])
    assert 'class="antigen-status-banner"' in empty_rendered
    assert empty_rendered.count("<h2>2.") == 1

    # Real candidates on legacy report use unnumbered <h2> so 2. Methods is not duplicated
    project_dir = _make_sample_project(tmp_path)
    sections = load_sections(project_dir, None)
    rich_rendered = append_html(legacy_html, sections)
    assert "<h2>Predicted Neoantigens &amp; Candidate Peptides</h2>" in rich_rendered
    assert rich_rendered.count("<h2>2.") == 1

