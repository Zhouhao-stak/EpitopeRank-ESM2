"""Tests for full downstream adaptation of SUPPA2, LeafCutter, and MAJIQ/VOILA."""

from __future__ import annotations

from pathlib import Path

from epitoperank.splicing.source_analysis import (
    _collect_external_events,
    _load_external_samples,
    _source_inputs,
)


def test_suppa2_dpsi_fuses_psi_ioe_and_metadata(tmp_path: Path):
    ev1 = "ENSG00000141510;SE:chr17:7668402-7669609:7670608-7673535:-"
    ev2 = "ENSG00000012048;A3:chr17:43045677-43047643:43045677-43049120:-"
    (tmp_path / "events.dpsi").write_text(
        "ctrl-treat_dPSI\tctrl-treat_p-val\n"
        f"{ev1}\t0.25\t0.002\n"
        f"{ev2}\t-0.18\t0.01\n",
        encoding="utf-8",
    )
    (tmp_path / "events.psi").write_text(
        "S1\tS2\tS3\tS4\n"
        f"{ev1}\t0.20\t0.24\t0.46\t0.48\n"
        f"{ev2}\t0.70\t0.66\t0.50\t0.48\n",
        encoding="utf-8",
    )
    (tmp_path / "events.ioe").write_text(
        "seqname\tgene_id\tevent_id\talternative_transcripts\ttotal_transcripts\n"
        f"chr17\tTP53\t{ev1}\tTX1\tTX1,TX2\n"
        f"chr17\tBRCA1\t{ev2}\tTX3\tTX3,TX4\n",
        encoding="utf-8",
    )
    (tmp_path / "sample_metadata.tsv").write_text(
        "sample_id\tgroup\tbatch\n"
        "S1\tctrl\tB1\n"
        "S2\tctrl\tB1\n"
        "S3\ttreat\tB2\n"
        "S4\ttreat\tB2\n",
        encoding="utf-8",
    )

    source_id, entries = _source_inputs(tmp_path, "suppa2")
    assert source_id == "suppa2"
    choices = [(p, m) for p, m in entries if m.kind == "dpsi"]
    metadata = _load_external_samples(tmp_path)

    events, sig_ids, samples, tested, selected = _collect_external_events(
        source_id,
        "differential",
        choices,
        min_delta=0.1,
        max_p=0.05,
        min_probability=0.95,
        all_entries=entries,
        metadata_by_sample=metadata,
    )
    assert tested == 2
    assert selected == 2
    assert len(sig_ids) == 2
    assert {s.sample_id: (s.group, s.batch) for s in samples} == {
        "S1": ("ctrl", "B1"),
        "S2": ("ctrl", "B1"),
        "S3": ("treat", "B2"),
        "S4": ("treat", "B2"),
    }
    by_gene = {ev.gene_symbol: ev for ev in events}
    assert "TP53" in by_gene
    assert by_gene["TP53"].chromosome == "chr17"
    assert by_gene["TP53"].psi_by_sample == {"S1": 0.2, "S2": 0.24, "S3": 0.46, "S4": 0.48}
    assert by_gene["TP53"].mean_psi_group1 == 0.22
    assert by_gene["TP53"].mean_psi_group2 == 0.47


def test_leafcutter_three_table_fusion_and_raw_counts_guard(tmp_path: Path):
    # Case A: full 3-table fusion with ratio counts
    dir_a = tmp_path / "full"
    dir_a.mkdir()
    (dir_a / "demo_cluster_significance.txt").write_text(
        "cluster\tstatus\tloglr\tdf\tp\tp.adjust\tgenes\n"
        "chr1:clu_1_+\tSuccess\t12.5\t1\t0.0004\t0.004\tTP53\n",
        encoding="utf-8",
    )
    (dir_a / "demo_effect_sizes.txt").write_text(
        "intron\tbaseline\tperturbed\tdeltapsi\n"
        "chr1:100:200:clu_1_+\t0.20\t0.55\t0.35\n",
        encoding="utf-8",
    )
    (dir_a / "demo_perind.counts.txt").write_text(
        "chrom\tS1\tS2\tS3\tS4\n"
        "chr1:100:200:clu_1_+\t2/10\t3/10\t6/10\t5/10\n",
        encoding="utf-8",
    )
    (dir_a / "sample_metadata.tsv").write_text(
        "sample_id\tgroup\nS1\tctrl\nS2\tctrl\nS3\ttreat\nS4\ttreat\n",
        encoding="utf-8",
    )

    source_id, entries = _source_inputs(dir_a, "leafcutter")
    choices = [(p, m) for p, m in entries if m.kind in {"effect_sizes", "cluster_significance"}]
    metadata = _load_external_samples(dir_a)
    events, sig_ids, samples, _, _ = _collect_external_events(
        source_id,
        "differential",
        choices,
        min_delta=0.1,
        max_p=0.05,
        min_probability=0.95,
        all_entries=entries,
        metadata_by_sample=metadata,
    )
    intron_events = [ev for ev in events if ev.event_type == "INTRON"]
    assert len(intron_events) == 1
    ev = intron_events[0]
    assert ev.gene_symbol == "TP53"
    assert ev.delta_psi == 0.35
    assert ev.fdr == 0.004
    assert ev.psi_by_sample == {"S1": 0.2, "S2": 0.3, "S3": 0.6, "S4": 0.5}
    assert {s.group for s in samples} == {"ctrl", "treat"}

    # Case B: raw integer counts (no '/denominator') must NOT fabricate PSI
    dir_b = tmp_path / "raw_counts"
    dir_b.mkdir()
    (dir_b / "demo_effect_sizes.txt").write_text(
        "intron\tbaseline\tperturbed\tdeltapsi\n"
        "chr1:100:200:clu_1_+\t0.20\t0.55\t0.35\n",
        encoding="utf-8",
    )
    (dir_b / "demo_perind.counts.txt").write_text(
        "chrom\tS1\tS2\n"
        "chr1:100:200:clu_1_+\t12\t30\n",
        encoding="utf-8",
    )
    _, entries_b = _source_inputs(dir_b, "leafcutter")
    choices_b = [(p, m) for p, m in entries_b if m.kind == "effect_sizes"]
    events_b, _, _, _, _ = _collect_external_events(
        "leafcutter",
        "differential",
        choices_b,
        min_delta=0.1,
        max_p=0.05,
        min_probability=0.95,
        all_entries=entries_b,
        metadata_by_sample={},
    )
    assert events_b[0].psi_by_sample == {}

    # Case C: cluster_significance only still keeps genes column as gene_symbol
    dir_c = tmp_path / "cluster_only"
    dir_c.mkdir()
    (dir_c / "demo_cluster_significance.txt").write_text(
        "cluster\tstatus\tloglr\tdf\tp\tp.adjust\tgenes\n"
        "chr1:clu_2_-\tSuccess\t10.0\t1\t0.001\t0.01\tBRCA1\n",
        encoding="utf-8",
    )
    _, entries_c = _source_inputs(dir_c, "leafcutter")
    events_c, _, _, _, _ = _collect_external_events(
        "leafcutter",
        "differential",
        entries_c,
        min_delta=0.1,
        max_p=0.05,
        min_probability=0.95,
        all_entries=entries_c,
        metadata_by_sample={},
    )
    assert events_c[0].gene_symbol == "BRCA1"


def test_majiq_voila_dpsi_and_het_extract_group_psi_and_gene_name(tmp_path: Path):
    # Case A: voila_dpsi with gene_name and group mean_psi
    dir_dpsi = tmp_path / "dpsi"
    dir_dpsi.mkdir()
    (dir_dpsi / "voila_dpsi.tsv").write_text(
        "gene_name\tgene_id\tlsv_id\tmean_dpsi_per_lsv_junction\tprobability_changing\t"
        "ctrl_mean_psi\ttreat_mean_psi\tlsv_type\tjunctions_coords\n"
        "TP53\tENSG00000141510\tENSG00000141510:s:10-20\t-0.30;0.30\t0.98;0.98\t"
        "0.70;0.30\t0.40;0.60\ts|1e1.1o1\t20-30;20-40\n",
        encoding="utf-8",
    )
    _, entries = _source_inputs(dir_dpsi, "majiq")
    events, sig_ids, samples, _, _ = _collect_external_events(
        "majiq",
        "differential",
        entries,
        min_delta=0.1,
        max_p=0.05,
        min_probability=0.95,
        all_entries=entries,
        metadata_by_sample={},
    )
    assert len(sig_ids) == 2
    assert all(ev.gene_symbol == "TP53" for ev in events)
    assert events[0].psi_by_sample == {"ctrl": 0.7, "treat": 0.4}
    assert events[0].mean_psi_group1 == 0.7
    assert events[0].mean_psi_group2 == 0.4
    assert {s.group for s in samples} == {"ctrl", "treat"}

    # Case B: voila_het without gene_name falls back to gene_id and extracts median_psi
    dir_het = tmp_path / "het"
    dir_het.mkdir()
    (dir_het / "voila_het.tsv").write_text(
        "gene_id\tlsv_id\tlsv_type\tjunctions_coords\tA_median_psi\tB_median_psi\tA-B WILCOXON\n"
        "ENSG1\tENSG1:s:10-20\ts\t20-30;20-40\t0.8;0.2\t0.2;0.8\t0.01;0.01\n",
        encoding="utf-8",
    )
    _, entries_h = _source_inputs(dir_het, "majiq")
    events_h, _, samples_h, _, _ = _collect_external_events(
        "majiq",
        "differential",
        entries_h,
        min_delta=0.1,
        max_p=0.05,
        min_probability=0.95,
        all_entries=entries_h,
        metadata_by_sample={},
    )
    assert events_h[0].gene_symbol == "ENSG1"
    assert events_h[0].psi_by_sample == {"A": 0.8, "B": 0.2}
    assert {s.group for s in samples_h} == {"A", "B"}


def test_single_file_input_does_not_crash_metadata_lookup(tmp_path: Path):
    f = tmp_path / "single.dpsi"
    f.write_text(
        "ctrl-treat_dPSI\tctrl-treat_p-val\n"
        "G1;SE:chr1:10-20:30-40:+\t0.25\t0.01\n",
        encoding="utf-8",
    )
    assert _load_external_samples(f) == {}


def test_extract_enrichment_genes_filters_cluster_ids():
    from types import SimpleNamespace
    from epitoperank.splicing.source_analysis import _extract_enrichment_genes

    fake_events = [
        SimpleNamespace(gene_symbol="clu_123_+", gene_id="clu_123_+"),
        SimpleNamespace(gene_symbol="chr1:clu_5_-", gene_id="chr1:clu_5_-"),
        SimpleNamespace(gene_symbol="TP53,BRCA1", gene_id="clu_1_+"),
        SimpleNamespace(gene_symbol="TP53", gene_id="ENSG00000141510"),
        SimpleNamespace(gene_symbol="", gene_id="ENSG00000012048"),
        SimpleNamespace(gene_symbol="NA", gene_id=""),
    ]
    genes = _extract_enrichment_genes(fake_events)
    assert genes == ["TP53", "BRCA1", "ENSG00000012048"]


def test_external_enrichment_local_annotation_priority(tmp_path: Path):
    from types import SimpleNamespace
    from epitoperank.config import load_settings
    from epitoperank.splicing.source_analysis import _run_external_enrichment

    (tmp_path / "gene_annotation.tsv").write_text(
        "gene_id\tgene_symbol\tgo_biological_process\tkegg_pathway\n"
        "G1\tTP53\tDNA repair;Apoptosis\tp53 signaling\n"
        "G2\tBRCA1\tDNA repair\tHomologous recombination\n"
        "G3\tATM\tDNA repair\tp53 signaling\n"
        "G4\tACTB\tCytoskeleton\tFocal adhesion\n"
        "G5\tGAPDH\tGlycolysis\tGlycolysis\n"
        "G6\tTUBB\tCytoskeleton\tGap junction\n"
        "G7\tALB\tTransport\tMetabolic\n"
        "G8\tMYH9\tCytoskeleton\tTight junction\n"
        "G9\tLDHA\tGlycolysis\tGlycolysis\n"
        "G10\tPKM\tGlycolysis\tGlycolysis\n",
        encoding="utf-8",
    )
    events = [
        SimpleNamespace(gene_symbol="TP53", gene_id="G1"),
        SimpleNamespace(gene_symbol="BRCA1", gene_id="G2"),
        SimpleNamespace(gene_symbol="ATM", gene_id="G3"),
    ]
    settings = load_settings()
    results = _run_external_enrichment(tmp_path, events, settings)
    assert len(results) >= 1
    assert any(r.term == "DNA repair" for r in results)


def test_external_enrichment_online_fallback_respects_offline_and_errors(tmp_path: Path, monkeypatch):
    from types import SimpleNamespace
    from epitoperank.config import load_settings
    from epitoperank.skills.base import SkillResult
    from epitoperank.skills.pathway_enrichment import PathwayEnrichmentSkill
    from epitoperank.splicing import source_analysis

    events = [
        SimpleNamespace(gene_symbol="TP53", gene_id="G1"),
        SimpleNamespace(gene_symbol="BRCA1", gene_id="G2"),
    ]
    settings = load_settings()

    # 1. Offline mode must skip online call
    called = False

    async def _fail_if_called(self, **kwargs):
        nonlocal called
        called = True
        return SkillResult(skill_name="pathway_enrichment", success=True, data={})

    monkeypatch.setattr(PathwayEnrichmentSkill, "execute", _fail_if_called)
    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "1")
    assert source_analysis._run_external_enrichment(tmp_path, events, settings) == []
    assert not called

    # 2. Online mode converts mocked skill output into EnrichmentResult
    monkeypatch.delenv("EPITOPERANK_OFFLINE_MODE", raising=False)

    async def _mock_ok(self, **kwargs):
        return SkillResult(
            skill_name="pathway_enrichment",
            success=True,
            data={
                "results": [
                    {
                        "ontology": "KEGG",
                        "term": "p53 signaling pathway",
                        "gene_count": 2,
                        "background_count": 50,
                        "fold_enrichment": 8.5,
                        "p_value": 0.001,
                        "fdr": 0.005,
                        "genes": ["TP53", "BRCA1"],
                    }
                ]
            },
        )

    monkeypatch.setattr(PathwayEnrichmentSkill, "execute", _mock_ok)
    online_results = source_analysis._run_external_enrichment(tmp_path, events, settings)
    assert len(online_results) == 1
    assert online_results[0].term == "p53 signaling pathway"
    assert online_results[0].genes == ("TP53", "BRCA1")

    # 3. Online failure degrades gracefully to []
    async def _mock_err(self, **kwargs):
        raise RuntimeError("network timeout")

    monkeypatch.setattr(PathwayEnrichmentSkill, "execute", _mock_err)
    assert source_analysis._run_external_enrichment(tmp_path, events, settings) == []


def test_sources_inspection_marks_enrichment_available_with_genes_or_annotation(tmp_path: Path):
    from epitoperank.data.ingestion import preview_ingestion

    # SUPPA2 dpsi carries gene IDs -> enrichment available
    suppa_dir = tmp_path / "suppa"
    suppa_dir.mkdir()
    (suppa_dir / "events.dpsi").write_text(
        "ctrl-treat_dPSI\tctrl-treat_p-val\n"
        "TP53;SE:chr17:10-20:30-40:-\t0.25\t0.01\n",
        encoding="utf-8",
    )
    prev_suppa = preview_ingestion(suppa_dir, goal="differential", use_llm=False)
    assert prev_suppa["capabilities"]["enrichment"]["status"] == "available"

    # LeafCutter cluster_significance with genes column -> enrichment available
    lc_dir = tmp_path / "lc"
    lc_dir.mkdir()
    (lc_dir / "demo_cluster_significance.txt").write_text(
        "cluster\tstatus\tloglr\tdf\tp\tp.adjust\tgenes\n"
        "chr1:clu_1_+\tSuccess\t12.5\t1\t0.0004\t0.004\tTP53\n",
        encoding="utf-8",
    )
    prev_lc = preview_ingestion(lc_dir, goal="differential", use_llm=False)
    assert prev_lc["capabilities"]["enrichment"]["status"] == "available"


def test_placeholder_captions_guide_missing_companion_files(tmp_path: Path):
    from epitoperank.analysis import visualization as viz
    from epitoperank.splicing.schema import StandardEvent

    lc_effect_only = [
        StandardEvent(
            event_id="lc1",
            gene_id="clu_1_+",
            gene_symbol="clu_1_+",
            event_type="INTRON",
            chromosome="chr1",
            strand="+",
            genomic_coordinates="100:200",
            coordinate_system="source_native",
            source_tool="leafcutter",
            mean_psi_group1=None,
            mean_psi_group2=None,
            delta_psi=0.35,
            p_value=None,
            fdr=None,
            source_table_type="effect_sizes",
        )
    ]
    vol = viz.plot_volcano(lc_effect_only, tmp_path / "lc")
    assert "cluster_significance" in vol.caption
    heat = viz.plot_psi_heatmap(lc_effect_only, [], tmp_path / "lc")
    assert "counts" in heat.caption

    suppa_dpsi_only = [
        StandardEvent(
            event_id="s1",
            gene_id="TP53",
            gene_symbol="TP53",
            event_type="SE",
            chromosome="chr17",
            strand="-",
            genomic_coordinates="10-20:30-40",
            coordinate_system="source_native",
            source_tool="suppa2",
            mean_psi_group1=None,
            mean_psi_group2=None,
            delta_psi=0.25,
            p_value=0.01,
            fdr=0.01,
            source_table_type="dpsi",
        )
    ]
    heat_s = viz.plot_psi_heatmap(suppa_dpsi_only, [], tmp_path / "suppa")
    assert ".psi" in heat_s.caption
    assert "sample_metadata.tsv" in heat_s.caption
    dist_s = viz.plot_psi_distribution(suppa_dpsi_only, [], tmp_path / "suppa")
    assert ".psi" in dist_s.caption
    assert "sample_metadata.tsv" in dist_s.caption

    rmats_ev = [
        StandardEvent(
            event_id="r1",
            gene_id="TP53",
            gene_symbol="TP53",
            event_type="SE",
            chromosome="chr17",
            strand="-",
            genomic_coordinates="10-20",
            coordinate_system="0-based",
            source_tool="rmats",
            mean_psi_group1=0.2,
            mean_psi_group2=0.5,
            delta_psi=0.3,
            p_value=0.01,
            fdr=0.02,
        )
    ]
    heat_r = viz.plot_psi_heatmap(rmats_ev, [], tmp_path / "rmats")
    assert ".psi" not in heat_r.caption and "cluster_significance" not in heat_r.caption


def _write_shared_annotation(directory: Path) -> None:
    (directory / "gene_annotation.tsv").write_text(
        "gene_id\tgene_symbol\tgo_biological_process\tkegg_pathway\n"
        "ENSG1\tTP53\tDNA repair;Apoptosis\tp53 signaling\n"
        "ENSG2\tBRCA1\tDNA repair\tHomologous recombination\n"
        "ENSG3\tATM\tDNA repair\tp53 signaling\n"
        "ENSG4\tACTB\tCytoskeleton\tFocal adhesion\n"
        "ENSG5\tGAPDH\tGlycolysis\tGlycolysis\n"
        "ENSG6\tTUBB\tCytoskeleton\tGap junction\n"
        "ENSG7\tALB\tTransport\tMetabolic\n"
        "ENSG8\tMYH9\tCytoskeleton\tTight junction\n"
        "ENSG9\tLDHA\tGlycolysis\tGlycolysis\n"
        "ENSG10\tPKM\tGlycolysis\tGlycolysis\n",
        encoding="utf-8",
    )


def test_materialize_external_project_all_three_sources_end_to_end(tmp_path: Path, monkeypatch):
    from dataclasses import replace
    from epitoperank.config import load_settings
    from epitoperank.memory.project_memory import ProjectMemory
    from epitoperank.splicing.source_analysis import (
        analyze_if_external,
        materialize_external_project,
    )

    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "1")
    base = load_settings()
    runtime_root = tmp_path / "runtime"
    settings = replace(
        base,
        paths=replace(
            base.paths,
            runtime_root=runtime_root,
            memory_db=runtime_root / "memory.sqlite3",
            literature_db=runtime_root / "lit.sqlite3",
        ),
    )

    # 1. SUPPA2 full bundle
    suppa_dir = tmp_path / "suppa_e2e"
    suppa_dir.mkdir()
    e1 = "ENSG1;SE:chr17:10-20:30-40:-"
    e2 = "ENSG2;A3:chr17:50-60:70-80:-"
    e3 = "ENSG3;RI:chr11:90-100:110-120:+"
    (suppa_dir / "events.dpsi").write_text(
        "ctrl-treat_dPSI\tctrl-treat_p-val\n"
        f"{e1}\t0.30\t0.001\n"
        f"{e2}\t-0.25\t0.002\n"
        f"{e3}\t0.22\t0.005\n",
        encoding="utf-8",
    )
    (suppa_dir / "events.psi").write_text(
        "S1\tS2\tS3\tS4\n"
        f"{e1}\t0.20\t0.22\t0.50\t0.52\n"
        f"{e2}\t0.70\t0.68\t0.44\t0.42\n"
        f"{e3}\t0.15\t0.18\t0.38\t0.40\n",
        encoding="utf-8",
    )
    (suppa_dir / "events.ioe").write_text(
        "seqname\tgene_id\tevent_id\talternative_transcripts\ttotal_transcripts\n"
        f"chr17\tTP53\t{e1}\tTX1\tTX1,TX2\n"
        f"chr17\tBRCA1\t{e2}\tTX3\tTX3,TX4\n"
        f"chr11\tATM\t{e3}\tTX5\tTX5,TX6\n",
        encoding="utf-8",
    )
    (suppa_dir / "sample_metadata.tsv").write_text(
        "sample_id\tgroup\nS1\tctrl\nS2\tctrl\nS3\ttreat\nS4\ttreat\n",
        encoding="utf-8",
    )
    _write_shared_annotation(suppa_dir)

    # 2. LeafCutter full bundle
    lc_dir = tmp_path / "lc_e2e"
    lc_dir.mkdir()
    (lc_dir / "demo_cluster_significance.txt").write_text(
        "cluster\tstatus\tloglr\tdf\tp\tp.adjust\tgenes\n"
        "chr17:clu_1_+\tSuccess\t15.0\t1\t0.0001\t0.001\tTP53\n"
        "chr17:clu_2_-\tSuccess\t12.0\t1\t0.0005\t0.004\tBRCA1\n"
        "chr11:clu_3_+\tSuccess\t10.0\t1\t0.001\t0.008\tATM\n",
        encoding="utf-8",
    )
    (lc_dir / "demo_effect_sizes.txt").write_text(
        "intron\tbaseline\tperturbed\tdeltapsi\n"
        "chr17:100:200:clu_1_+\t0.20\t0.55\t0.35\n"
        "chr17:300:400:clu_2_-\t0.65\t0.35\t-0.30\n"
        "chr11:500:600:clu_3_+\t0.15\t0.40\t0.25\n",
        encoding="utf-8",
    )
    (lc_dir / "demo_perind.counts.txt").write_text(
        "chrom\tS1\tS2\tS3\tS4\n"
        "chr17:100:200:clu_1_+\t2/10\t2/10\t6/10\t5/10\n"
        "chr17:300:400:clu_2_-\t7/10\t6/10\t3/10\t4/10\n"
        "chr11:500:600:clu_3_+\t1/10\t2/10\t4/10\t4/10\n",
        encoding="utf-8",
    )
    (lc_dir / "sample_metadata.tsv").write_text(
        "sample_id\tgroup\nS1\tctrl\nS2\tctrl\nS3\ttreat\nS4\ttreat\n",
        encoding="utf-8",
    )
    _write_shared_annotation(lc_dir)

    # 3. MAJIQ / VOILA full bundle
    majiq_dir = tmp_path / "majiq_e2e"
    majiq_dir.mkdir()
    (majiq_dir / "voila_dpsi.tsv").write_text(
        "gene_name\tgene_id\tlsv_id\tmean_dpsi_per_lsv_junction\tprobability_changing\t"
        "ctrl_mean_psi\ttreat_mean_psi\tlsv_type\tjunctions_coords\n"
        "TP53\tENSG1\tENSG1:s:10-20\t-0.30;0.30\t0.98;0.98\t0.70;0.30\t0.40;0.60\ts|1e1.1o1\t20-30;20-40\n"
        "BRCA1\tENSG2\tENSG2:s:50-60\t0.25;-0.25\t0.97;0.97\t0.25;0.75\t0.50;0.50\ts|1e1.1o1\t60-70;60-80\n"
        "ATM\tENSG3\tENSG3:s:90-100\t-0.22;0.22\t0.96;0.96\t0.65;0.35\t0.43;0.57\ts|1e1.1o1\t100-110;100-120\n",
        encoding="utf-8",
    )
    _write_shared_annotation(majiq_dir)

    memory = ProjectMemory(settings.paths.memory_db)
    expected_figs = (
        "volcano",
        "event_type_counts",
        "psi_heatmap",
        "psi_distribution",
        "candidate_ranking",
        "enrichment",
    )

    for source_name, folder in (("suppa2", suppa_dir), ("leafcutter", lc_dir), ("majiq", majiq_dir)):
        summary = analyze_if_external(
            folder,
            runtime_root / "source_analysis",
            source_id=source_name,
            goal="differential",
        )
        assert summary is not None
        mat = materialize_external_project(folder, summary, settings, query=f"{source_name} e2e")
        pid = mat["project_id"]
        assert mat["significant_count"] >= 3
        assert len(memory.load_samples(pid)) >= 2
        assert len(memory.load_candidates(pid)) >= 3
        assert len(memory.load_enrichment(pid)) >= 1

        proj_dir = runtime_root / "projects" / pid
        assert (proj_dir / "report.html").is_file()
        assert (proj_dir / "report.html").stat().st_size > 200
        for fig_name in expected_figs:
            png = proj_dir / "figures" / f"{fig_name}.png"
            svg = proj_dir / "figures" / f"{fig_name}.svg"
            assert png.is_file() and png.stat().st_size > 0, f"{source_name} missing {fig_name}.png"
            assert svg.is_file() and svg.stat().st_size > 0, f"{source_name} missing {fig_name}.svg"
            svg_text = svg.read_text(encoding="utf-8")
            assert "Insufficient data" not in svg_text, f"{source_name} {fig_name} rendered empty"
            assert "No per-sample PSI" not in svg_text, f"{source_name} {fig_name} rendered empty"
            assert "No enriched terms" not in svg_text, f"{source_name} {fig_name} rendered empty"
            assert "No events with both delta PSI and FDR" not in svg_text, f"{source_name} {fig_name} rendered empty"
