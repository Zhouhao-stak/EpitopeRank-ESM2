import gzip
from pathlib import Path

import pytest

from epitoperank.splicing.source_analysis import analyze_if_external


def test_suppa_comparisons_asset_and_thresholds(tmp_path: Path):
    source = tmp_path / "events.dpsi.gz"
    event = "G1;SE:chr1:10-20:30-40:+"
    source.write_bytes(gzip.compress(f"first_dPSI\tfirst_p-val\tsecond_dPSI\tsecond_p-val\n"
                                     f"{event}\t0.2\t0.01\t-0.4\t0.06\n".encode()))
    result = analyze_if_external(source, tmp_path / "out")
    assert result["rows"][0]["comparison"] == "first"
    assert result["rows"][0]["metric"] == "suppa_p_val"
    first, second = result["files"][0]["summaries"]
    assert (first["selected"], second["selected"]) == (1, 0)
    assert (Path(result["output_dir"]) / "report.html").is_file()


def test_leafcutter_cluster_fdr_and_intron_effect_are_separate(tmp_path: Path):
    (tmp_path / "cluster_significance.txt").write_text(
        "cluster\tstatus\tloglr\tdf\tp\tp.adjust\nchr1:clu_1\tSuccess\t5\t1\t0.01\t0.12\n")
    (tmp_path / "effect_sizes.txt").write_text(
        "intron\tbaseline\tperturbed\tdeltapsi\nchr1:10:20:clu_1\t0.2\t0.5\t0.3\n")
    result = analyze_if_external(tmp_path, tmp_path / "out")
    assert len(result["rows"]) == 1
    assert result["rows"][0]["metric"] == "leafcutter_intron_effect"
    assert result["rows"][0]["value"] is None
    assert result["files"][0]["summaries"][0]["selected"] == 0


def test_voila_het_requires_every_reported_test_to_pass(tmp_path: Path):
    file = tmp_path / "het.tsv"
    file.write_text("gene_id\tlsv_id\tlsv_type\tjunctions_coords\tA_median_psi\tB_median_psi"
                    "\tA-B INFOSCORE\tA-B WILCOXON\n"
                    "G1\tG1:s:10-20\ts\t20-30;20-40\t0.8;0.2\t0.2;0.8\t0.001;0.001\t0.09;0.02\n")
    result = analyze_if_external(file, tmp_path / "out")
    row, = result["rows"]
    assert row["feature"] == "20-40"
    assert row["delta_psi"] == -0.6
    assert row["value"] == 0.02
    assert row["metric"] == "voila_het_max_test_p"


def test_late_invalid_record_does_not_publish_partial_results(tmp_path: Path):
    file = tmp_path / "condition.psi"
    ids = [f"G{i};SE:chr1:10-20:30-40:+" for i in range(4)]
    file.write_text("sample\n" + "".join(f"{identifier}\t0.2\n" for identifier in ids[:3]) + f"{ids[3]}\t1.4\n")
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        analyze_if_external(file, out, goal="sample_psi")
    assert not out.exists() or not list(out.iterdir())
