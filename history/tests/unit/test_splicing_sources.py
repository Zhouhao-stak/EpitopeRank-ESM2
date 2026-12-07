"""Synthetic fixtures derived from the upstream layouts listed in USER_GUIDE."""

import gzip
from pathlib import Path

import pytest

from epitoperank.data.ingestion import apply_ingestion, preview_ingestion
from epitoperank.splicing.parsers.sources import ANALYSIS_KINDS


EVENT = "GENE1;SE:chr1:10-20:30-40:+"
SUPPA = f"control-treated_dPSI\tcontrol-treated_p-val\n{EVENT}\t-0.18\t0.01\n"
IOE = ("seqname\tgene_id\tevent_id\talternative_transcripts\ttotal_transcripts\n"
       f"chr1\tGENE1\t{EVENT}\tTX1\tTX1,TX2\n")
VOILA = ('# {\n#   "voila_version": "2.5.0"\n# }\n'
          "gene_id\tlsv_id\tmean_dpsi_per_lsv_junction\tprobability_changing\tlsv_type\tjunctions_coords\n"
          "GENE1\tGENE1:s:10-20\t-0.22;0.22\t0.95;0.95\ts|1e1.1o1\t20-30;20-40\n")
LEAF = "status\tloglr\tdf\tp\tcluster\tp.adjust\nSuccess\t4\t1\t0.05\tchr1:clu_1_+\t0.1\n"
LEAF_COUNTS = "sample1 sample2\nchr1:10:20:clu_1_+ 1 4\nchr1:30:40:clu_1_+ 2 5\n"


@pytest.mark.parametrize(("name", "content", "source", "kind"), [
    ("renamed.tsv", SUPPA, "suppa2", "dpsi"),
    ("events.ioe", IOE, "suppa2", "ioe"),
    ("renamed.tsv", VOILA, "majiq", "voila_dpsi"),
    ("renamed.tsv", LEAF, "leafcutter", "cluster_significance"),
    ("counts.txt.gz", LEAF_COUNTS, "leafcutter", "counts"),
    ("cohort_perind_numers.counts_sample.gz", LEAF_COUNTS, "leafcutter", "counts"),
    ("effect_sizes.txt", "intron\tlogef_female\tpsi_male\tpsi_female\tdeltapsi_female\n"
     "chr1:10:20:clu_1_+\t0.8\t0.2\t0.5\t0.3\n", "leafcutter", "effect_sizes"),
    ("busskamp.dpsi.gz", f"{EVENT}\t0.2\t0.01\t-0.3\t0.02\n", "suppa2", "dpsi"),
    ("isoforms.dpsi", "test_dPSI\ttest_p-val\nENSG1;ENST1\t0.2\t0.01\n", "suppa2", "isoform_dpsi"),
    ("het.tsv", "gene_id\tlsv_id\tlsv_type\tjunctions_coords\tGroupA_median_psi\tGroupA-GroupB INFOSCORE\n"
     "GENE1\tGENE1:s:10-20\ts\t20-30;20-40\t0.2;0.8\t0.03;0.04\n", "majiq", "voila_het"),
    ("modules.tsv", "module_id\tgene_id\tlsv_id\tmodule_event_combination\n"
     "GENE1_1\tGENE1\tGENE1:s:10-20\tcassette\n", "majiq", "voila_modules"),
    ("legacy.tsv", "#Gene Name\tGene ID\tLSV ID\tLSV Type\tJunctions coords\tE(dPSI) per LSV junction\tP(|dPSI|>=0.20) per LSV junction\tIR coords\tVoila link\n"
     "Example\tGENE1\tGENE1:10-20:source\ts\t20-30;20-40\t-0.2;0.2\t0.99;0.99\n", "majiq", "voila_dpsi_legacy"),
])
def test_recognizes_layout_and_advertises_native_analysis(tmp_path, name, content, source, kind):
    file = tmp_path / name
    if file.suffix == ".gz":
        file.write_bytes(gzip.compress(content.encode()))
    else:
        file.write_text(content, encoding="utf-8")
    preview = preview_ingestion(file, goal="differential", use_llm=False)
    assert preview["source_id"] == source
    assert preview["source_candidates"][0]["files"][0]["kind"] == kind
    assert preview["capabilities"]["browse"]["status"] == "available"
    assert preview["capabilities"]["differential"]["status"] == (
        "available" if kind in ANALYSIS_KINDS["differential"] else "unsupported"
    )
    assert preview["capabilities"]["candidate_peptides"]["status"] == "unsupported"
    assert preview["source_tables"][file.name]["rows"]
    if name == "busskamp.dpsi.gz":
        assert preview["source_tables"][name]["rows"][0][0] == EVENT
        assert preview["source_tables"][name]["headers"][1] == "comparison_1_dPSI"
    with pytest.raises(ValueError, match="preview-only"):
        apply_ingestion(tmp_path, {"event_file": file.name})
    assert not (tmp_path / "standardized").exists()


def test_mixed_sources_and_manual_selection(tmp_path):
    (tmp_path / "delta.dpsi").write_text(SUPPA, encoding="utf-8")
    (tmp_path / "voila.tsv").write_text(VOILA, encoding="utf-8")
    automatic = preview_ingestion(tmp_path, use_llm=False)
    assert automatic["source_id"] is None
    assert automatic["capabilities"]["browse"]["status"] == "needs_confirmation"
    selected = preview_ingestion(tmp_path, goal="browse", source_id="majiq", use_llm=False)
    assert selected["provenance"]["confirmed_source"] == "majiq"
    assert list(selected["source_tables"]) == ["voila.tsv"]
    assert selected["source_candidates"][1]["files"][0]["declared_version"] == "2.5.0"
    wrong = preview_ingestion(tmp_path, goal="browse", source_id="leafcutter", use_llm=False)
    assert wrong["capabilities"]["browse"]["status"] == "needs_input"
    assert wrong["provenance"]["confirmed_source"] is None


def test_required_files_and_relationships(tmp_path):
    (tmp_path / "test.psi").write_text(f"sample1\tsample2\n{EVENT}\t0.3\tNA\n", encoding="utf-8")
    (tmp_path / "other.ioe").write_text(IOE.replace("10-20", "11-20"), encoding="utf-8")
    (tmp_path / "sample_metadata.tsv").write_text("sample_id\tgroup\nsample1\tcontrol\n", encoding="utf-8")
    result = preview_ingestion(tmp_path, goal="sample_psi", use_llm=False)
    assert result["source_tables"]["test.psi"]["rows"] == [[EVENT, "0.3", "NA"]]
    assert {"event_ids_unmatched", "sample_ids_unmatched", "suppa_dpsi"} <= {
        issue["code"] for issue in result["missing_inputs"]
    }


@pytest.mark.parametrize(("filename", "content", "code"), [
    ("duplicate.dpsi", (SUPPA + SUPPA.splitlines()[1] + "\n").encode(), "duplicate_ids"),
    ("empty.dpsi", b"", "unreadable_file"),
    ("broken.dpsi.gz", b"not gzip", "unreadable_file"),
    ("result.voila", b"\x89HDF\r\n\x1a\n", "unreadable_file"),
    ("bad_probability.tsv", VOILA.replace("0.95;0.95", "1.4").encode(), "invalid_voila_vector"),
])
def test_invalid_input_cannot_be_browsed(tmp_path, filename, content, code):
    file = tmp_path / filename
    file.write_bytes(content)
    result = preview_ingestion(file, goal="browse",
                               source_id="majiq" if filename.endswith((".voila", ".tsv")) else "suppa2")
    assert result["capabilities"]["browse"]["status"] == "needs_input"
    assert code in {issue["code"] for issue in result["missing_inputs"]}


def test_name_and_common_header_alone_are_not_a_match(tmp_path):
    misleading = tmp_path / "looks.dpsi"
    misleading.write_text("gene_id\tevent_id\tdelta_PSI\nG1\tE1\t0.2\n", encoding="utf-8")
    result = preview_ingestion(misleading, goal="browse", use_llm=False)
    assert result["source_id"] is None
    assert result["source_candidates"][0]["confidence"] == "medium"
    assert not result["source_tables"]


def test_rmats_demo_and_direct_peptide():
    demo = Path(__file__).resolve().parents[3] / "examples" / "demo_rmats"
    result = preview_ingestion(demo, goal="differential", use_llm=False)
    assert result["native_format"] == "rMATS"
    assert result["source_id"] == "rmats"
    assert len(result["source_candidates"][0]["files"]) == 5
    assert result["capabilities"]["differential"]["status"] == "available"
    assert result["capabilities"]["candidate_peptides"]["status"] == "needs_confirmation"
    direct = preview_ingestion("nonexistent-input", goal="direct_peptide")
    assert direct["source_candidates"] == []
    assert direct["capabilities"]["direct_peptide"]["code"] == "peptide_hla_predictor"
