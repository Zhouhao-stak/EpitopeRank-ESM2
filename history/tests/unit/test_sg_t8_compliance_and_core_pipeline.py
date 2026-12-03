"""SG_T8 验收测试：打包与密钥防泄漏、冷启动优化、4 项 P0 合规门禁、一期生信主链路与溯源。"""

from __future__ import annotations

import ast
import csv
import json
from pathlib import Path
from typing import Any

import pytest

from epitoperank.data.ingestion import preview_ingestion
from epitoperank.neoantigen import junction_peptides, predict_iedb
from epitoperank.peptide import esm2_client, remote_predictor, software_catalog
from epitoperank.peptide.compliance import (
    ERR_INSECURE_HTTP_BLOCKED,
    ERR_MISSING_LOCAL_REF_OFFLINE,
    ERR_OFFLINE_BLOCKED,
    InsecureTransportError,
    OfflineModeError,
)
from epitoperank.peptide.filters import scan_proteomes
from epitoperank.peptide.hla import HlaError, describe as describe_hla, normalize_allele, parse_panel
from epitoperank.peptide.iedb import IedbClient, IedbUnavailable
from epitoperank.peptide.pipeline import (
    PeptideOptions,
    _attach_esm2_scores,
    dedupe_predictions,
    run as run_peptide_pipeline,
)
from epitoperank.peptide.scoring import (
    composite,
    dedupe_by_overlap_group,
    overlap_group_for,
    rank_by_mhc_class,
)
from epitoperank.splicing.orf_builder import (
    ReferenceProvider,
    _http as orf_http,
    _revcomp,
    _select_events,
    build_orf_table,
    choose_reference_provider,
)
from epitoperank.splicing.parsers.rmats import discover_rmats_tables, parse_rmats_file

ROOT = Path(__file__).resolve().parents[3]
DEMO_RMATS = ROOT / "examples" / "demo_rmats"


# ---------------------------------------------------------------------------
# 1. EXE 打包 Spec Bug 修复、瘦身与密钥防泄漏
# ---------------------------------------------------------------------------
def test_pyinstaller_specs_drop_highspy_and_exclude_bloat() -> None:
    required_excludes = {
        "botocore", "boto3", "s3transfer", "gevent", "greenlet",
        "lxml", "gseapy", "sounddevice", "_sounddevice_data",
    }
    for rel in (
        "packaging/EpitopeRank-Desktop-Onedir.spec",
        "packaging/EpitopeRank-Desktop-OneFile.spec",
    ):
        src = (ROOT / rel).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel)
        code_lines = "\n".join(line for line in src.splitlines() if not line.lstrip().startswith("#"))
        assert 'collect_submodules("openai")' not in code_lines
        assert '"openai",' not in code_lines.split("for package in (")[1].split("):")[0]
        for pkg in required_excludes:
            assert f'"{pkg}"' in src, f"{rel} missing exclude {pkg}"

        ns: dict[str, Any] = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "_DROP_BINARY_HINTS" for t in node.targets
            ):
                exec(compile(ast.Module([node], []), rel, "exec"), ns)
            if isinstance(node, ast.FunctionDef) and node.name == "_drop_binaries":
                exec(compile(ast.Module([node], []), rel, "exec"), ns)
        kept = ns["_drop_binaries"]([
            ("scipy/optimize/_highspy/_core.cp311-win_amd64.pyd", "p1", "BINARY"),
            (r"scipy\optimize\_highspy\_core.cp311-win_amd64.pyd", "p2", "BINARY"),
            ("PIL/_avif.cp311-win_amd64.pyd", "p3", "BINARY"),
            ("scipy/stats/_stats.cp311-win_amd64.pyd", "p4", "BINARY"),
        ])
        assert [row[0] for row in kept] == ["scipy/stats/_stats.cp311-win_amd64.pyd"]


def test_build_bat_dockerignore_and_third_party_notices() -> None:
    bat = (ROOT / "scripts/windows/build.bat").read_text(encoding="utf-8")
    assert "EpitopeRank-Desktop-Onedir.spec" in bat
    assert "--onefile" in bat
    assert 'copy /Y ".env" "dist\\.env"' not in bat
    assert ".env.example" in bat
    assert not (ROOT / "dist/.env").exists(), "dist/.env 真实密钥副本必须已移除"

    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for pattern in ("brca_30pairs_results/", "releases/", "benchmarks/", "out/", "dist/", "*.zip"):
        assert pattern in dockerignore, f".dockerignore missing {pattern}"

    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "IEDB" in notices and "OpenCC" in notices


def test_app_cold_import_defers_heavy_pipeline_llm_and_legacy_migration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess
    import sys

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys, epitoperank.api.app; "
                "assert 'epitoperank.pipeline' not in sys.modules, 'pipeline loaded eagerly'; "
                "assert 'epitoperank.llm' not in sys.modules, 'llm loaded eagerly'; "
                "print('COLD_IMPORT_OK')"
            ),
        ],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(ROOT),
    )
    assert "COLD_IMPORT_OK" in proc.stdout

    # Verify migrate_legacy_storage does NOT synchronously block create_app()
    import threading
    import epitoperank.storage as storage_mod
    from epitoperank.api.app import create_app

    gate = threading.Event()
    main_thread_id = threading.get_ident()
    ran_on_main: list[bool] = []

    def _blocking_migrate(*_a: Any, **_k: Any) -> dict[str, Any]:
        ran_on_main.append(threading.get_ident() == main_thread_id)
        gate.wait(timeout=2.0)
        return {"migrated_from": []}

    monkeypatch.delenv("EPITOPERANK_RUNTIME_ROOT", raising=False)
    monkeypatch.setattr(storage_mod, "migrate_legacy_storage", _blocking_migrate)
    try:
        create_app()
    finally:
        gate.set()
    assert not any(ran_on_main), "migrate_legacy_storage 不应在主线程同步阻塞 create_app()"


# ---------------------------------------------------------------------------
# 2. 4 项 P0 合规与许可证漏洞封堵验证（SG_T3）
# ---------------------------------------------------------------------------
def test_p0_offline_mode_blocks_iedb_ensembl_remote_esm2_and_external_llm(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "true")

    # (a) IEDB REST + neoantigen.predict_iedb
    client = IedbClient(cache_read=False, cache_write=False)
    with pytest.raises(IedbUnavailable, match=ERR_OFFLINE_BLOCKED):
        client._post("https://tools-cluster-interface.iedb.org/tools_api/mhci/", {"method": "netmhcpan_el-4.1"})
    with pytest.raises(IedbUnavailable, match=ERR_OFFLINE_BLOCKED):
        client._get("https://query-api.iedb.org/tcell_search?linear_sequence=eq.SIINFEKL")
    with pytest.raises(OfflineModeError, match=ERR_OFFLINE_BLOCKED):
        predict_iedb("SIINFEKL", "HLA-A*02:01")

    # (b) Ensembl REST + choose_reference_provider without local GTF/FASTA
    with pytest.raises(OfflineModeError, match=ERR_OFFLINE_BLOCKED):
        orf_http("https://rest.ensembl.org/info/ping?content-type=application/json")
    monkeypatch.delenv("EPITOPERANK_LOCAL_GTF", raising=False)
    monkeypatch.delenv("EPITOPERANK_LOCAL_FASTA", raising=False)
    with pytest.raises(OfflineModeError, match=ERR_MISSING_LOCAL_REF_OFFLINE):
        choose_reference_provider()

    # (c) Remote predictor
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "https://remote.example.org/predict")
    with pytest.raises(remote_predictor.RemotePredictorError, match=ERR_OFFLINE_BLOCKED):
        remote_predictor.predict("netchop", ["SIINFEKL"], ["HLA-A*02:01"])

    # (d) Remote ESM-2
    monkeypatch.setenv("EPITOPERANK_ESM2_URL", "https://esm2.example.org")
    esm2_client.clear_status_cache()
    st = esm2_client.status(force=True)
    assert st["available"] is False
    assert st.get("error_code") == ERR_OFFLINE_BLOCKED
    with pytest.raises(OfflineModeError, match=ERR_OFFLINE_BLOCKED):
        esm2_client.score_candidates([{"peptide": "VVVGADGVGK", "allele": "HLA-A*11:01"}])

    # (e) External LLM in ingestion
    table = tmp_path / "vendor.tsv"
    table.write_text("Gene\tType\tDelta PSI\tp\tPSI_PAT01\tPSI_PAT02\nTP53\tSE\t0.4\t0.001\t0.2\t0.8\n", encoding="utf-8")

    class _ExplodingEnhancer:
        base_url = "https://api.openai.com/v1"

        def has(self, _feature: str) -> bool:
            return True

        def json(self, **_kwargs: Any) -> Any:
            pytest.fail("external LLM must not be called in EPITOPERANK_OFFLINE_MODE")

    preview = preview_ingestion(tmp_path, enhancer=_ExplodingEnhancer())
    assert any(ERR_OFFLINE_BLOCKED in str(err.get("error", "")) for err in preview["llm"]["errors"])


def test_p0_ingestion_anonymizes_sample_ids_and_redacts_raw_rows_for_external_llm(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPITOPERANK_OFFLINE_MODE", raising=False)
    (tmp_path / "clinical.tsv").write_text(
        "Gene\tType\tDelta PSI\tFDR\tPSI_PATIENT_ZHANGSAN_001\tPSI_PATIENT_LISI_002\n"
        "SECRET_NOTE_PHI_999\tSE\t0.4512\t0.001\t0.1234\t0.8765\n",
        encoding="utf-8",
    )
    captured_prompts: list[str] = []

    class _CapturingExternalEnhancer:
        base_url = "https://api.deepseek.com/v1"

        def has(self, _feature: str) -> bool:
            return True

        def json(self, **kwargs: Any) -> dict[str, Any]:
            captured_prompts.append(str(kwargs.get("user", "")))
            return {
                "event_file": "clinical.tsv",
                "sample_groups": {"SAMPLE_001": "Normal", "SAMPLE_002": "Tumor"},
            }

    preview = preview_ingestion(tmp_path, enhancer=_CapturingExternalEnhancer())
    assert captured_prompts, "capturing enhancer should have been invoked"
    sent = captured_prompts[0]
    assert "PATIENT_ZHANGSAN_001" not in sent
    assert "PATIENT_LISI_002" not in sent
    assert "SECRET_NOTE_PHI_999" not in sent
    assert "0.1234" not in sent
    assert "SAMPLE_001" in sent and "SAMPLE_002" in sent
    # Local de-anonymization restores real sample IDs in the returned mapping
    assert preview["mapping"]["sample_groups"]["PATIENT_ZHANGSAN_001"] == "Normal"
    assert preview["mapping"]["sample_groups"]["PATIENT_LISI_002"] == "Tumor"


def test_p0_predictor_none_blocks_remote_predictors_and_https_enforced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPITOPERANK_OFFLINE_MODE", raising=False)
    monkeypatch.delenv("EPITOPERANK_ALLOW_INSECURE_HTTP", raising=False)
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "https://remote.example.org/predict")

    called: list[str] = []
    monkeypatch.setattr(remote_predictor, "predict", lambda *a, **k: called.append("called") or [])

    result = run_peptide_pipeline(
        output_dir=tmp_path / "out",
        peptides=["SIINFEKL"],
        options=PeptideOptions(alleles=[], mhc_class="class1", predictor="none"),
    )
    assert called == [], "predictor='none' 不得再触发 apply_remote_predictors"
    assert result["manifest"]["remote_predictors"]["blocked_reason"] == "predictor_none"

    # Non-local HTTP is rejected by default
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "http://remote.example.org/predict")
    monkeypatch.undo()
    monkeypatch.delenv("EPITOPERANK_OFFLINE_MODE", raising=False)
    monkeypatch.delenv("EPITOPERANK_ALLOW_INSECURE_HTTP", raising=False)
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "http://remote.example.org/predict")
    with pytest.raises(InsecureTransportError, match=ERR_INSECURE_HTTP_BLOCKED):
        remote_predictor.predict("netchop", ["SIINFEKL"])

    monkeypatch.setenv("EPITOPERANK_ESM2_URL", "http://esm2.example.org")
    with pytest.raises(InsecureTransportError, match=ERR_INSECURE_HTTP_BLOCKED):
        esm2_client.score_candidates([{"peptide": "VVVGADGVGK", "allele": "HLA-A*11:01"}])

    # Default PeptideOptions.predictor supports auto_local
    assert PeptideOptions().predictor == "auto_local"


def test_p0_orf_builder_respects_system_proxy_and_software_catalog_jhu_licenses() -> None:
    orf_src = (ROOT / "epitoperank/splicing/orf_builder.py").read_text(encoding="utf-8")
    assert "ProxyHandler({})" not in orf_src

    for key in ("bigmhc_el", "bigmhc_im", "mhcnuggets"):
        item = software_catalog.entry(key)
        assert "Academic-NonCommercial (JHU)" in item.license
        assert item.license_status == "verified"
        assert item.byob_only is True
        contract = item.compliance
        assert contract.redline_tier == "academic_byob_only"
        assert contract.allow_bundle_in_repo_or_exe is False
        assert contract.allow_commercial_use is False
        assert contract.requires_license_ack is True


# ---------------------------------------------------------------------------
# 3. HLA 标准化增强（3/4-field 折叠 + HLA-E/F/G + I/II 隔离）
# ---------------------------------------------------------------------------
def test_hla_3field_4field_folding_nonclassical_and_class_isolation() -> None:
    a4 = describe_hla("HLA-A*02:01:01:01")
    assert a4.name == "HLA-A*02:01"
    assert a4.raw_input == "HLA-A*02:01:01:01"
    assert a4.resolution == "4-digit"
    assert a4.mhc_class == 1
    assert a4.as_dict()["raw_input"] == "HLA-A*02:01:01:01"
    assert a4.as_dict()["resolution"] == "4-digit"

    assert normalize_allele("HLA-B*07:02:01") == "HLA-B*07:02"
    assert normalize_allele("HLA-DRB1*15:01:01:01") == "HLA-DRB1*15:01"
    assert normalize_allele("DPA1*01:03:01/DPB1*04:01:01") == "HLA-DPA1*01:03/DPB1*04:01"

    for non_classical in ("HLA-E*01:01", "HLA-F*01:01", "HLA-G*01:01"):
        parsed = describe_hla(non_classical)
        assert parsed.mhc_class == 1
        assert parsed.locus in {"E", "F", "G"}

    with pytest.raises(HlaError, match="separately"):
        parse_panel(["HLA-A*02:01:01:01", "HLA-DRB1*15:01:01"])


# ---------------------------------------------------------------------------
# 4. 同源预测器 overlap_group 去重、I/II 分轨排序、正常背景与 ESM-2 状态
# ---------------------------------------------------------------------------
def test_homologous_overlap_group_dedup_separate_class_ranking_and_esm2_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("EPITOPERANK_OFFLINE_MODE", raising=False)
    assert overlap_group_for("netmhcpan_el-4.1") == "netmhcpan_family"
    assert overlap_group_for("netmhcpan", "remote:netmhcpan") == "netmhcpan_family"
    assert overlap_group_for("mhcflurry_affinity") == "mhcflurry_family"
    assert overlap_group_for("mhcflurry_presentation") == "mhcflurry_family"

    preds = [
        {"peptide": "SIINFEKL", "allele": "HLA-A*02:01", "mhc_class": 1,
         "method": "netmhcpan_el-4.1", "source": "iedb", "percentile_rank": 0.8},
        {"peptide": "SIINFEKL", "allele": "HLA-A*02:01", "mhc_class": 1,
         "method": "netmhcpan", "source": "remote:netmhcpan", "percentile_rank": 0.4},
        {"peptide": "SIINFEKL", "allele": "HLA-A*02:01", "mhc_class": 1,
         "method": "mhcflurry_affinity", "source": "local:mhcflurry", "percentile_rank": 0.6},
        {"peptide": "SIINFEKL", "allele": "HLA-A*02:01", "mhc_class": 1,
         "method": "mhcflurry_presentation", "source": "local:mhcflurry", "percentile_rank": 0.9},
    ]
    deduped = dedupe_by_overlap_group(preds)
    assert len(deduped) == 2
    by_group = {r["overlap_group"]: r for r in deduped}
    assert by_group["netmhcpan_family"]["percentile_rank"] == 0.4
    assert by_group["mhcflurry_family"]["percentile_rank"] == 0.6

    # MHCflurry internal BA + Processing must not double count in composite
    comp = composite({
        "peptide": "SIINFEKL",
        "percentile_rank": 0.5,
        "binding_overlap_group": "mhcflurry_family",
        "processing_total_score": 1.2,
        "processing_overlap_group": "mhcflurry_family",
    })
    assert "binding" in comp["components_used"]
    assert "processing" not in comp["components_used"]
    assert "mhcflurry_family" in comp["deduplicated_overlap_groups"]

    # Separate Class I & Class II ranking tracks
    by_cls = rank_by_mhc_class([
        {"peptide": "SIINFEKL", "mhc_class": 1, "percentile_rank": 0.5},
        {"peptide": "GILGFVFTL", "mhc_class": 1, "percentile_rank": 0.1},
        {"peptide": "GSDTLLGDGSLYNTV", "mhc_class": 2, "percentile_rank": 0.2},
    ])
    assert [r["peptide"] for r in by_cls[1]] == ["GILGFVFTL", "SIINFEKL"]
    assert [r["class_rank"] for r in by_cls[1]] == [1, 2]
    assert [r["peptide"] for r in by_cls[2]] == ["GSDTLLGDGSLYNTV"]
    assert by_cls[2][0]["class_rank"] == 1

    # Normal background status standardization: NOT_DETECTED_IN_REF vs SELF_HIT
    fasta = tmp_path / "ref.fa"
    fasta.write_text(">p1\nMMMSLYNTVATLMMM\n", encoding="utf-8")
    scan = scan_proteomes(["SLYNTVATL", "WWWWWWWWW"], [fasta])
    assert scan.annotate("SLYNTVATL")["novelty_status"] == "SELF_HIT"
    assert scan.annotate("WWWWWWWWW")["novelty_status"] == "NOT_DETECTED_IN_REF"

    # ESM-2 unsupported allele explicitly labeled UNSUPPORTED_ALLELE (never 0.0)
    monkeypatch.delenv("EPITOPERANK_ESM2_URL", raising=False)
    rows: list[dict[str, object]] = [
        {"peptide": "SIINFEKL", "best_allele": "HLA-C*07:02"},
    ]
    _attach_esm2_scores(rows)
    assert rows[0]["esm2_status"] == "UNSUPPORTED_ALLELE"
    assert rows[0].get("esm2_immunogenicity") is None


# ---------------------------------------------------------------------------
# 5. 移码下游新肽 + demo_rmats 五类事件全链路与 6 项完整溯源
# ---------------------------------------------------------------------------
def test_frameshift_downstream_neopeptides_enumerated_to_first_stop() -> None:
    # Reference: M + 10*A + 15*K + *
    ref_cds = "ATG" + "GCT" * 10 + "AAG" * 15 + "TAA"
    # Frameshift at junction_nt=30: insert 1 nt ('C') -> completely novel downstream codons until stop
    # After ATG + 9*GCT (30 nt = 10 aa), downstream: C + 15*AAG + TAA = CAA GAA GAA ... (15 aa) + ...
    # Construct explicit downstream sequence with distinct amino acids and an internal stop after 18 aa
    novel_tail_codons = (
        "TGG", "TTC", "TAC", "CAT", "CAG", "AAC", "GAT", "GAA", "TGT",
        "CCG", "CGT", "AGC", "ACC", "GTT", "CTG", "ATC", "ATG", "TGG",
        "TAA", "TTT", "TTT", "TTT",  # stop codon terminates translation before trailing TTT
    )
    alt_cds = "ATG" + "GCT" * 9 + "".join(novel_tail_codons)
    peps = junction_peptides(ref_cds, alt_cds, 30, lengths=(9,), frame_status="frameshift")
    spanning = [p for p in peps if p["origin_region"] == "junction_spanning"]
    downstream = [p for p in peps if p["origin_region"] == "frameshift_downstream"]
    assert spanning, "应枚举跨连接点肽段"
    assert downstream, "移码事件应枚举下游至首个终止密码子的新序列肽段"
    assert all(p["crosses_novel_junction"] is True for p in spanning)
    assert all(p["crosses_novel_junction"] is False for p in downstream)
    assert all("FFF" not in p["peptide"] for p in peps), "不得越过首个终止密码子"


def test_demo_rmats_five_event_types_end_to_end_rmats_orf_peptide_provenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "true")
    tables = discover_rmats_tables(DEMO_RMATS)
    assert set(tables.keys()) == {"SE", "RI", "A5SS", "A3SS", "MXE"}

    # Pick one significant event per event type from examples/demo_rmats
    picked_events: dict[str, dict[str, Any]] = {}
    all_selected = _select_events(DEMO_RMATS, event_ids=None, fdr_max=0.05, min_abs_dpsi=0.1, max_events=500)
    for ev in all_selected:
        if ev["event_type"] not in picked_events:
            picked_events[ev["event_type"]] = ev
    assert set(picked_events.keys()) == {"SE", "RI", "A5SS", "A3SS", "MXE"}

    # Build a synthetic ReferenceProvider whose coordinates match the 5 real demo_rmats events
    # and returns 2 coding transcripts per event to verify isoform_ambiguity_count == 2.
    class _DemoLocalProvider(ReferenceProvider):
        def __init__(self, events_by_type: dict[str, dict[str, Any]]) -> None:
            self._tx_by_key: dict[tuple[str, int], list[dict[str, Any]]] = {}
            self._segs: dict[str, list[dict[str, Any]]] = {}
            self._seqs: dict[tuple[str, int, int], str] = {}
            # 不含 A 的密码子池：无论移码 +1/+2 均不可能拼出 TAA/TAG/TGA 终止密码子
            codon_pool = ["GCT", "GGC", "CCG", "CTG", "GCC", "CGG", "GTG", "CCC", "TCG", "GGT", "CGC", "TGC", "TTC", "CCT", "GGG", "CTC"]
            for etype, ev in events_by_type.items():
                row = ev["row"]
                chrom = ev["chrom"].replace("chr", "")
                strand = 1 if ev["strand"] == "+" else -1
                if etype == "SE":
                    segs = [
                        (int(row["upstreames"]) + 1, int(row["upstreamee"])),
                        (int(row["exonstart_0base"]) + 1, int(row["exonend"])),
                        (int(row["downstreames"]) + 1, int(row["downstreamee"])),
                    ]
                elif etype == "RI":
                    segs = [
                        (int(row["upstreames"]) + 1, int(row["upstreamee"])),
                        (int(row["downstreames"]) + 1, int(row["downstreamee"])),
                    ]
                elif etype in {"A5SS", "A3SS"}:
                    segs = sorted([
                        (int(row["longexonstart_0base"]) + 1, int(row["longexonend"])),
                        (int(row["flankinges"]) + 1, int(row["flankingee"])),
                    ])
                else:  # MXE
                    segs = [
                        (int(row["upstreames"]) + 1, int(row["upstreamee"])),
                        (int(row["1stexonstart_0base"]) + 1, int(row["1stexonend"])),
                        (int(row["downstreames"]) + 1, int(row["downstreamee"])),
                    ]
                ordered = sorted(segs, key=lambda x: x[0], reverse=(strand < 0))
                lo = min(s for s, _ in segs) - 20
                hi = max(e for _, e in segs) + 20
                # Build deterministic non-stop coding DNA covering [lo, hi]
                length = hi - lo + 1
                dna_list = list("C" * length)

                def _place_tx_seq(g_start: int, g_end: int, tx_dna: str) -> None:
                    piece = tx_dna if strand > 0 else _revcomp(tx_dna)
                    off = g_start - lo
                    dna_list[off : off + len(piece)] = list(piece)

                # Fill exons in transcript order so CDS starts with ATG and has distinct codons
                codon_idx = 0
                for seg_i, (s, e) in enumerate(ordered):
                    seg_len = e - s + 1
                    buf = []
                    if seg_i == 0:
                        buf.append("ATG")
                    while len("".join(buf)) < seg_len:
                        buf.append(codon_pool[(codon_idx + seg_i * 3) % len(codon_pool)])
                        codon_idx += 1
                    _place_tx_seq(s, e, "".join(buf)[:seg_len])
                # Also fill MXE 2nd exon / RI intron with distinct non-stop sequence
                if etype == "MXE":
                    s2, e2 = int(row["2ndexonstart_0base"]) + 1, int(row["2ndexonend"])
                    alt_pool = ["AAG", "GAG", "ATG", "TGG", "CAC", "TTC", "ATC", "CTG"]
                    seq2 = "".join(alt_pool[i % len(alt_pool)] for i in range((e2 - s2 + 4) // 3))[: e2 - s2 + 1]
                    _place_tx_seq(s2, e2, seq2)
                elif etype == "RI":
                    is_, ie = int(row["upstreamee"]) + 1, int(row["downstreames"])
                    intron_pool = ["GCT", "GGC", "CCG", "CTG", "GCC", "CGG"]
                    seqi = "".join(intron_pool[i % len(intron_pool)] for i in range((ie - is_ + 4) // 3))[: ie - is_ + 1]
                    _place_tx_seq(is_, ie, seqi)

                self._seqs[(chrom, lo, hi)] = "".join(dna_list)
                tid1 = f"ENST_DEMO_{etype}_1"
                tid2 = f"ENST_DEMO_{etype}_2"
                tx_list = [
                    {"id": tid1, "start": lo + 20, "end": hi - 20, "strand": strand,
                     "gene_id": ev["gene_id"], "chrom": chrom, "coding": True},
                    {"id": tid2, "start": lo + 10, "end": hi - 10, "strand": strand,
                     "gene_id": ev["gene_id"], "chrom": chrom, "coding": True},
                ]
                self._tx_by_key.setdefault((chrom, strand), []).extend(tx_list)
                seg_objs = [{"start": s, "end": e, "phase": 0, "strand": strand} for s, e in ordered]
                self._segs[tid1] = seg_objs
                self._segs[tid2] = seg_objs

        def transcripts(self, chrom: str, start: int, end: int, strand: int, gene_id: str):
            return [
                t for t in self._tx_by_key.get((chrom, strand), [])
                if t["end"] >= start and t["start"] <= end
            ]

        def cds_segments(self, transcript: dict[str, Any]):
            return list(self._segs.get(transcript["id"], []))

        def sequence(self, chrom: str, start: int, end: int) -> str:
            for (c, lo, hi), seq in self._seqs.items():
                if c == chrom and lo <= start and end <= hi:
                    return seq[start - lo : end - lo + 1]
            raise ValueError(f"missing span {chrom}:{start}-{end}")

        def assembly(self) -> str:
            return "GRCh38.p14"

        def gtf_version(self) -> str:
            return "GENCODE v46 (demo)"

    provider = _DemoLocalProvider(picked_events)
    orf_tsv = tmp_path / "splice_orfs.tsv"
    manifest = build_orf_table(
        DEMO_RMATS,
        orf_tsv,
        provider=provider,
        event_ids=[ev["event_id"] for ev in picked_events.values()],
        fdr_max=0.05,
        min_abs_dpsi=0.1,
        max_events=10,
    )
    assert manifest["written"] == 5, f"5 类事件均须产出 ORF: {manifest['skipped']}"
    assert manifest["genome_build"] == "GRCh38.p14"
    assert manifest["gtf_version"] == "GENCODE v46 (demo)"

    with orf_tsv.open(encoding="utf-8", newline="") as fh:
        orf_rows = list(csv.DictReader(fh, delimiter="\t"))
    assert {r["event_id"].split(":")[0] for r in orf_rows} == {"SE", "RI", "A5SS", "A3SS", "MXE"}
    assert all(r["transcript_id"].startswith("ENST_DEMO_") for r in orf_rows)
    assert all(r["isoform_ambiguity_count"] == "2" for r in orf_rows)

    # Run peptide pipeline offline on examples/demo_rmats + reconstructed splice_orfs.tsv
    pep_out = tmp_path / "peptide_results"
    result = run_peptide_pipeline(
        output_dir=pep_out,
        input_dir=DEMO_RMATS,
        cds_table=orf_tsv,
        options=PeptideOptions(alleles=[], mhc_class="class1", predictor="none"),
    )
    assert result["candidate_count"] > 0

    required_6cat_cols = {
        # ① 事件/来源表/读数/样本组
        "event_id", "source_table_type", "ijc_sjc_summary", "sample_groups",
        # ② 染色体/链/坐标/参考版本
        "chromosome", "strand", "genomic_coordinates", "coordinate_system", "genome_build", "gtf_version",
        # ③ 转录本/阅读框/连接点/NMD
        "transcript_id", "frame_status", "junction_nt", "junction_aa", "premature_stop", "nmd_risk",
        # ④ 肽段/长度/位置/MHC类
        "peptide", "length", "start_aa", "mhc_class",
        # ⑤ 跨新连接点与来源区域
        "crosses_novel_junction", "origin_region",
        # ⑥ 多转录本歧义计数
        "isoform_ambiguity_count",
    }

    for fname in ("splice_peptides.tsv", "ranked_candidates.tsv"):
        with (pep_out / fname).open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter="\t")
            cols = set(reader.fieldnames or [])
            rows = list(reader)
        missing = required_6cat_cols - cols
        assert not missing, f"{fname} 缺少 6 类溯源列: {sorted(missing)}"
        assert rows
        assert {r["event_type"] for r in rows} == {"SE", "RI", "A5SS", "A3SS", "MXE"}
        assert all(r["genome_build"] == "GRCh38.p14" for r in rows)
        assert all(r["gtf_version"] == "GENCODE v46 (demo)" for r in rows)
        assert all(r["isoform_ambiguity_count"] == "2" for r in rows)
        assert all(r["novelty_status"] == "NOT_EVALUATED" for r in rows)
        # Frameshift events in demo_rmats must yield frameshift_downstream peptides
        if any(r["frame_status"] == "frameshift" for r in rows):
            assert any(r["origin_region"] == "frameshift_downstream" for r in rows)
            assert any(r["origin_region"] == "junction_spanning" for r in rows)


def test_rmats_legacy_short_exon_alias_and_missing_inc_level_diff_fallback(tmp_path: Path) -> None:
    """兼容旧别名 shortExonStart_0base/shortExonEnd 与缺失 IncLevelDifference 自动回算。"""
    a5ss = tmp_path / "A5SS.MATS.JC.txt"
    a5ss.write_text(
        "ID\tGeneID\tgeneSymbol\tchr\tstrand\tlongExonStart_0base\tlongExonEnd\t"
        "shortExonStart_0base\tshortExonEnd\tflankingES\tflankingEE\t"
        "IJC_SAMPLE_1\tSJC_SAMPLE_1\tIJC_SAMPLE_2\tSJC_SAMPLE_2\t"
        "IncLevel1\tIncLevel2\tPValue\tFDR\n"
        "1\tENSG00000141510\tTP53\tchr17\t+\t100\t220\t100\t200\t300\t400\t"
        "50,50\t10,10\t10,10\t50,50\t0.80,0.80\t0.20,0.20\t0.001\t0.005\n",
        encoding="utf-8",
    )
    tables = discover_rmats_tables(tmp_path)
    assert "A5SS" in tables
    parsed = parse_rmats_file(a5ss)
    assert len(parsed) == 1
    assert parsed[0].source_table_type == "JC"
    assert "IJC1=100" in parsed[0].ijc_sjc_summary

    selected = _select_events(tmp_path, event_ids=None, fdr_max=0.05, min_abs_dpsi=0.1, max_events=10)
    assert len(selected) == 1
    assert selected[0]["delta_psi"] == pytest.approx(0.6)


def test_p0_llm_enhancer_offline_mode_no_attribute_error_and_allows_local_llm(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SG_T11 回归：LLMEnhancer.complete 读 settings.llm.base_url，不抛 AttributeError；
    离线模式下阻断远端 LLM 返回 ERR_OFFLINE_BLOCKED，同时放行 127.0.0.1 私有 LLM。"""
    import dataclasses
    import inspect

    from epitoperank.config import LLMSettings, load_settings
    from epitoperank.llm.enrich import LLMEnhancer
    from epitoperank.peptide.pipeline import predict_peptides

    assert inspect.signature(predict_peptides).parameters["predictor"].default == "auto_local"

    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "true")
    base_settings = load_settings()

    # 1) 远端 LLM：不抛 AttributeError，不调用 _call_once，返回 None 并写入 ERR_OFFLINE_BLOCKED
    remote_settings = dataclasses.replace(
        base_settings,
        llm=LLMSettings(
            base_url="https://api.openai.com/v1",
            api_key="dummy-key",
            model="gpt-4o-mini",
            enabled=True,
            features=("all",),
        ),
    )
    remote_enhancer = LLMEnhancer(remote_settings, features=("ingest",))
    monkeypatch.setattr(
        remote_enhancer,
        "_call_once",
        lambda *a, **k: pytest.fail("external LLM _call_once must not run in offline mode"),
    )
    assert remote_enhancer.complete(system="sys", user="hello", feature="ingest") is None
    assert any(ERR_OFFLINE_BLOCKED in str(e.get("error", "")) for e in remote_enhancer.errors)

    # 2) 本机 127.0.0.1 私有 LLM：离线模式下正常放行
    local_settings = dataclasses.replace(
        base_settings,
        llm=LLMSettings(
            base_url="http://127.0.0.1:11434/v1",
            api_key="local-key",
            model="qwen2.5",
            enabled=True,
            features=("all",),
        ),
    )
    local_enhancer = LLMEnhancer(local_settings, features=("ingest",))
    called: list[str] = []
    monkeypatch.setattr(
        local_enhancer,
        "_call_once",
        lambda *a, **k: called.append("local_ok") or '{"ok": true}',
    )
    res = local_enhancer.complete(system="sys", user="hello", feature="ingest")
    assert res == '{"ok": true}'
    assert called == ["local_ok"]


def test_p0_bgi_report_sanitizes_external_llm_and_blocks_in_offline_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SG_T11 回归：bgi_report.preview 对非本机 LLM 脱敏文件名/样本列名/样例值，离线模式阻断。"""
    from epitoperank.data.bgi_report import preview as preview_bgi

    sample = "PATIENT_ZHANGSAN_001"
    (tmp_path / f"{sample}.SE.xls").write_text(
        f"gene_id\tgene_symbol\tas_chr\tas_strand\tas_exonstart_0base\tas_exonend\tas_inclevel1_{sample}\n"
        "ENSG00000141510\tSECRET_PHI_GENE_888\tchr17\t-\t1000\t1200\t0.7654\n",
        encoding="utf-8",
    )

    # 1) 在线非本机 LLM：文件名、表头样本名与样例值必须全部脱敏
    monkeypatch.delenv("EPITOPERANK_OFFLINE_MODE", raising=False)
    captured: list[str] = []

    class _ExternalEnhancer:
        base_url = "https://api.deepseek.com/v1"

        def has(self, _feature: str) -> bool:
            return True

        def json(self, **kwargs: Any) -> dict[str, Any]:
            captured.append(str(kwargs.get("user", "")))
            return {"note": "识别为逐样本 PSI 表。"}

    res = preview_bgi(tmp_path, enhancer=_ExternalEnhancer())
    assert res is not None and res["llm"]["used"] is True
    assert captured
    sent = captured[0]
    assert sample not in sent
    assert "SECRET_PHI_GENE_888" not in sent
    assert "0.7654" not in sent
    assert "SAMPLE_001.SE.xls" in sent
    assert "as_inclevel1_SAMPLE_001" in sent
    assert "<FLOAT>" in sent

    # 2) 离线模式下：阻断非本机 LLM 并返回 ERR_OFFLINE_BLOCKED
    monkeypatch.setenv("EPITOPERANK_OFFLINE_MODE", "true")

    class _ExplodingExternalEnhancer:
        base_url = "https://api.deepseek.com/v1"

        def has(self, _feature: str) -> bool:
            return True

        def json(self, **_kwargs: Any) -> Any:
            pytest.fail("bgi_report must not call external LLM in EPITOPERANK_OFFLINE_MODE")

    offline_res = preview_bgi(tmp_path, enhancer=_ExplodingExternalEnhancer())
    assert offline_res is not None
    assert offline_res["llm"]["used"] is False
    assert any(ERR_OFFLINE_BLOCKED in str(e.get("error", "")) for e in offline_res["llm"]["errors"])

