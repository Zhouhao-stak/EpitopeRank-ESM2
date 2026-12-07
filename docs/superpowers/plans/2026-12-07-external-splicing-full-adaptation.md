# External Splicing Formats Full Downstream Adaptation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enable SUPPA2, MAJIQ/VOILA, and LeafCutter inputs to produce complete downstream analysis outputs (multi-file fusion, sample group metadata, GO/KEGG/Reactome enrichment, all 6 standard figures + extra figures, and actionable empty-chart hints) while preserving each tool's native statistical units.

**Architecture:** Extend `epitoperank/splicing/source_analysis.py` so `materialize_external_project` fuses all companion files from the same splicing source (`.psi`, `.ioe`, `counts`, `cluster_significance`, VOILA group PSI columns, `sample_metadata.tsv`, `gene_annotation.tsv`) into unified `StandardEvent` / `SampleMetadata` / `EnrichmentResult` objects. Update capability reporting in `epitoperank/splicing/parsers/sources.py` and source-aware placeholder guidance in `epitoperank/analysis/visualization.py`.

**Tech Stack:** Python 3.11+, pytest, matplotlib (Agg), SQLite (`ProjectMemory`), `epitoperank.analysis.enrichment`, `epitoperank.skills.pathway_enrichment.PathwayEnrichmentSkill`.

**Spec:** `docs/superpowers/specs/2026-12-07-external-splicing-full-adaptation-design.md`

## Global Constraints

- Preserve native statistical semantics for SUPPA2, MAJIQ/VOILA, and LeafCutter; do NOT convert them into fake rMATS rows or apply rMATS read-count filters.
- Keep `visualization.generate_all_figures` and `source_analysis.analyze_if_external` signatures backward-compatible.
- Local `gene_annotation.tsv/.csv` always takes precedence over online enrichment; online enrichment MUST be skipped when `is_offline_mode()` is True and MUST never crash `materialize_external_project` on network failure.
- Non-goal: Do not implement non-rMATS neoantigen ORF sequence reconstruction (`candidate_peptides`).
- All new unit/integration tests live under `history/tests/` (per `pytest.ini`).

## Review Focus

- LeafCutter `counts` files containing raw integer counts (no `/denominator`) must NOT fabricate PSI values into `psi_by_sample` (only `n/d` ratios with `d > 0` are converted to PSI).
- LeafCutter `cluster_significance`-only uploads must preserve the `genes` column as `gene_symbol` even without `effect_sizes`.
- Single-file uploads (not a directory) passed to `materialize_external_project` must safely resolve `input_path.parent` or skip directory-only metadata lookup without raising `NotADirectoryError`.
- MAJIQ/VOILA tables with missing `gene_name` column or `NA` values must cleanly fall back to `gene_id` without crashing.
- Online enrichment fallback must filter out non-gene cluster IDs (e.g., `clu_123_+`) so meaningless identifiers are never queried.

---

### Task 1: Sample Metadata Loading & Multi-File Complementary Fusion

**Files:**
- Modify: `epitoperank/splicing/source_analysis.py`
- Create: `history/tests/test_external_splicing_adaptation.py`

**Interfaces:**
- Consumes: `epitoperank.data.loader._find_file`, `METADATA_FILENAMES`, `epitoperank.splicing.schema.load_sample_metadata`, `SampleMetadata`, `StandardEvent`
- Produces:
  - `_load_external_samples(input_path: Path) -> dict[str, SampleMetadata]`
  - `_collect_external_events(source_id: str, goal: str, choices: list[tuple[Any, Any]], *, min_delta: float, max_p: float, min_probability: float, all_entries: list[tuple[Any, Any]] | None = None, metadata_by_sample: dict[str, SampleMetadata] | None = None) -> tuple[list[Any], set[str], list[Any], int, int]`

- [ ] **Step 1: Write failing tests for SUPPA2, LeafCutter, and MAJIQ multi-file fusion + sample metadata**

In `history/tests/test_external_splicing_adaptation.py`, write tests:
- `test_suppa2_dpsi_fuses_psi_ioe_and_metadata(tmp_path)`: writes `.dpsi`, `.psi`, `.ioe`, and `sample_metadata.tsv` (2 groups: `ctrl`, `treat`, 2 samples each); asserts events have `psi_by_sample` populated, `mean_psi_group1` / `mean_psi_group2` computed, `gene_id` / `chromosome` populated from `.ioe`, and `samples` carry exact `group` and `batch` from `sample_metadata.tsv`.
- `test_leafcutter_three_table_fusion_and_raw_counts_guard(tmp_path)`:
  - Case A: `effect_sizes` + `cluster_significance` (with `genes`) + `counts` (`n/d` ratios) + `sample_metadata.tsv` → asserts events have `delta_psi`, `fdr`, `gene_symbol` from `genes`, `psi_by_sample` from `n/d`, and grouped `samples`.
  - Case B: `counts` with raw integers (`12`, `0`, no `/`) → asserts `psi_by_sample` stays empty (no fabricated PSI).
  - Case C: `cluster_significance` only → asserts `gene_symbol` is still populated from `genes` column.
- `test_majiq_voila_dpsi_and_het_extract_group_psi_and_gene_name(tmp_path)`:
  - `voila_dpsi` with `gene_name`, `ctrl_mean_psi`, `treat_mean_psi` → asserts `gene_symbol == gene_name`, `mean_psi_group1` / `mean_psi_group2` populated, `psi_by_sample` keyed by group names, and `samples` has 2 distinct groups (`ctrl`, `treat`).
  - `voila_het` with `ctrl_median_psi`, `treat_median_psi` → asserts `psi_by_sample` and 2 groups populated; also tests missing `gene_name` fallback to `gene_id`.
- `test_single_file_input_does_not_crash_metadata_lookup(tmp_path)`: passes a single `.dpsi` file path (not directory) and asserts no `NotADirectoryError`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests/test_external_splicing_adaptation.py -v --no-cov`
Expected: FAIL (missing `all_entries` / `metadata_by_sample` args and missing fusion fields).

- [ ] **Step 3: Implement `_load_external_samples` and multi-file fusion in `epitoperank/splicing/source_analysis.py`**

Implement:
- `_load_external_samples(input_path: Path) -> dict[str, SampleMetadata]`: if `input_path.is_dir()`, locate metadata via `loader._find_file(input_path, loader.METADATA_FILENAMES)` and load via `load_sample_metadata`.
- Extend `_collect_external_events` with optional `all_entries` and `metadata_by_sample`:
  - **SUPPA2**: build `suppa_psi_map: dict[str, dict[str, float]]` from any `kind == "psi"` in `all_entries`; build `suppa_ioe_map: dict[str, tuple[str, str]]` (`event_id -> (gene_id, seqname)`) from `kind == "ioe"`; in `sample_psi` mode, also index `dpsi` / `isoform_dpsi` to backfill `delta_psi`, `p_value`, `fdr`.
  - **LeafCutter**: keep `lc_cluster_fdr` / `lc_cluster_gene` indexed from `cluster_significance` across `all_entries` (also apply `lc_cluster_gene` when `match.kind == "cluster_significance"` itself); index `counts` (`n/d` with `d > 0` only) into `lc_counts_psi_map` for `differential` mode; in `sample_psi` mode, index `effect_sizes` / `cluster_significance` to backfill `delta_psi`, `fdr`, `gene_symbol`.
  - **MAJIQ/VOILA**: capture per-row `gene_name` (fallback `gene_id`) and group PSI vectors (`*_mean_psi` for `voila_dpsi`/`voila_dpsi_legacy`, `*_median_psi` for `voila_het`) per junction; populate `mean_psi_group1`, `mean_psi_group2`, `psi_by_sample`, and group-level `SampleMetadata` when no per-sample metadata exists.
  - **Sample metadata application**: whenever a sample column is added to `samples_map`, prefer `metadata_by_sample[col]` (preserving `group`, `condition`, `tissue`, `batch`); when two groups exist in `samples_map` and an event has `psi_by_sample` without `mean_psi_group1`/`2`, compute group means.
- Update `materialize_external_project` to load `metadata_by_sample = _load_external_samples(Path(input_path))` and pass `all_entries=entries, metadata_by_sample=metadata_by_sample`.

- [ ] **Step 4: Run tests to verify Task 1 passes**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests/test_external_splicing_adaptation.py -v --no-cov`
Expected: PASS for all Task 1 tests.

---

### Task 2: Functional Enrichment Integration & Capability Status Update

**Files:**
- Modify: `epitoperank/splicing/source_analysis.py`
- Modify: `epitoperank/splicing/parsers/sources.py`
- Modify: `history/tests/test_external_splicing_adaptation.py`

**Interfaces:**
- Consumes: `epitoperank.analysis.enrichment.load_gene_annotation`, `run_enrichment`, `EnrichmentResult`; `epitoperank.data.loader._find_file`, `ANNOTATION_FILENAMES`; `epitoperank.peptide.compliance.is_offline_mode`; `epitoperank.skills.pathway_enrichment.PathwayEnrichmentSkill`
- Produces:
  - `_extract_enrichment_genes(events: Sequence[Any]) -> list[str]`
  - `_run_external_enrichment(input_path: Path, events: Sequence[Any], settings: Any) -> list[EnrichmentResult]`

- [ ] **Step 1: Write failing tests for local enrichment, online fallback, cluster-ID filtering, and `sources.py` capability**

In `history/tests/test_external_splicing_adaptation.py`, add:
- `test_extract_enrichment_genes_filters_cluster_ids()`: verifies `clu_123_+`, `chr1:clu_5_-`, empty strings are excluded while real gene symbols (`TP53`, `BRCA1`) and Ensembl IDs (`ENSG00000141510`) are kept and deduplicated.
- `test_external_enrichment_local_annotation_priority(tmp_path)`: places `gene_annotation.tsv` in `tmp_path` and runs `_run_external_enrichment`; asserts `EnrichmentResult` list is non-empty and offline.
- `test_external_enrichment_online_fallback_respects_offline_and_errors(tmp_path, monkeypatch)`:
  - When no `gene_annotation.tsv` and `is_offline_mode()` is True → returns `[]` without network call.
  - When online and mocked `PathwayEnrichmentSkill.execute` returns terms → converts to `EnrichmentResult` list.
  - When mocked `PathwayEnrichmentSkill.execute` raises `RuntimeError` → returns `[]` gracefully without raising.
- `test_sources_inspection_marks_enrichment_available_with_genes_or_annotation(tmp_path)`: checks `external_inspection` marks `capabilities["enrichment"]["status"] == "available"` when SUPPA2 has `.dpsi`/`.ioe`, MAJIQ has `voila_dpsi`, or LeafCutter has `cluster_significance` with `genes` column or `gene_annotation.tsv`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests/test_external_splicing_adaptation.py -k "enrichment" -v --no-cov`
Expected: FAIL.

- [ ] **Step 3: Implement enrichment integration in `source_analysis.py` and capability update in `sources.py`**

- In `epitoperank/splicing/source_analysis.py`:
  - Add `_extract_enrichment_genes(events)`: pick `gene_symbol` or `gene_id`, split multi-gene comma-separated values (LeafCutter `genes` column can contain `GENE1,GENE2`), filter out `CLUSTER_ID` / `^clu_\d+` / missing tokens.
  - Add `_run_external_enrichment(input_path: Path, events: Sequence[Any], settings: Any) -> list[EnrichmentResult]`:
    1. Extract query genes from significant events (fallback to top ranked events if significant is empty).
    2. If `input_path.is_dir()`, check `loader._find_file(input_path, loader.ANNOTATION_FILENAMES)`. If found, load annotations via `load_gene_annotation` and call `run_enrichment(genes, annotations, alpha=settings.analysis.enrichment_alpha)`.
    3. Else if `not is_offline_mode()` and `len(genes) >= 2`, run `PathwayEnrichmentSkill().execute(genes=genes[:100], ontologies=["GO", "KEGG", "Reactome"], fdr_threshold=settings.analysis.enrichment_alpha)` inside `try/except` (handling active event loop safely with a helper or `asyncio.run`), mapping returned dicts to `EnrichmentResult`.
  - In `materialize_external_project`: call `enrichment_results = _run_external_enrichment(...)`, persist with `memory.save_enrichment(project_id, enrichment_results)` when non-empty, pass `enrichment_results` into `visualization.generate_all_figures(...)` and `RunContext(..., enrichment=enrichment_results)`, and log `EnrichmentAgent`.
- In `epitoperank/splicing/parsers/sources.py`:
  - In `external_inspection`, mark `capabilities["enrichment"]` as `"available"` when the source has valid tables with gene identifiers (SUPPA2 `dpsi`/`ioe`/`isoform_dpsi`, MAJIQ `voila_*`, or LeafCutter with `genes` column / `gene_annotation` profile present).

- [ ] **Step 4: Run tests to verify Task 2 passes**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests/test_external_splicing_adaptation.py -k "enrichment" -v --no-cov`
Expected: PASS.

---

### Task 3: Source-Aware Actionable Placeholder Hints in Visualization

**Files:**
- Modify: `epitoperank/analysis/visualization.py`
- Modify: `history/tests/test_external_splicing_adaptation.py`

**Interfaces:**
- Consumes: `StandardEvent.source_tool`, `StandardEvent.source_table_type`
- Produces: `_missing_data_hint(events: Sequence[StandardEvent], figure_name: str) -> str`

- [ ] **Step 1: Write failing tests for source-aware placeholder captions**

In `history/tests/test_external_splicing_adaptation.py`, add:
- `test_placeholder_captions_guide_missing_companion_files(tmp_path)`:
  - LeafCutter `effect_sizes`-only event → `plot_volcano` caption mentions `cluster_significance`; `plot_psi_heatmap` caption mentions `counts`.
  - SUPPA2 `dpsi`-only event → `plot_psi_heatmap` and `plot_psi_distribution` captions mention `.psi` and `sample_metadata.tsv`.
  - rMATS event with missing PSI → keeps generic rMATS caption without mentioning SUPPA2/LeafCutter.

- [ ] **Step 2: Run test to verify it fails**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests/test_external_splicing_adaptation.py::test_placeholder_captions_guide_missing_companion_files -v --no-cov`
Expected: FAIL.

- [ ] **Step 3: Implement `_missing_data_hint` and wire into empty-state branches of `plot_volcano`, `plot_psi_heatmap`, `plot_psi_distribution` in `epitoperank/analysis/visualization.py`**

Add `_missing_data_hint(events, figure_name)` inspecting `getattr(e, "source_tool", "")` and `getattr(e, "source_table_type", "")`, appending specific companion-file guidance to both the centered axis text and `FigureResult.caption` when empty.

- [ ] **Step 4: Run test to verify Task 3 passes**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests/test_external_splicing_adaptation.py::test_placeholder_captions_guide_missing_companion_files -v --no-cov`
Expected: PASS.

---

### Task 4: End-to-End Materialization Verification & Full Regression Suite

**Files:**
- Modify: `history/tests/test_external_splicing_adaptation.py`

- [ ] **Step 1: Write end-to-end tests for SUPPA2, LeafCutter, and MAJIQ full project materialization**

In `history/tests/test_external_splicing_adaptation.py`, add `test_materialize_external_project_all_three_sources_end_to_end(tmp_path, monkeypatch)`:
- Runs `analyze_if_external` + `materialize_external_project` with isolated `Settings` (pointing `runtime_root`, `memory_db`, `literature_db` to `tmp_path`) for:
  1. SUPPA2 (`.dpsi` + `.psi` + `.ioe` + `sample_metadata.tsv` + `gene_annotation.tsv`)
  2. LeafCutter (`effect_sizes` + `cluster_significance` + `counts` + `sample_metadata.tsv` + `gene_annotation.tsv`)
  3. MAJIQ (`voila_dpsi` with `gene_name` + `*_mean_psi` + `gene_annotation.tsv`)
- Asserts for all three:
  - All 6 standard figures (`volcano`, `event_type_counts`, `psi_heatmap`, `psi_distribution`, `candidate_ranking`, `enrichment`) exist as non-empty PNG & SVG and none of their captions indicate missing data (`"No events"`, `"Insufficient data"`, `"No enriched terms"`, `"No per-sample PSI"`).
  - `ProjectMemory.load_samples`, `load_candidates`, `load_enrichment` are all non-empty.
  - `report.html` exists and is non-empty.

- [ ] **Step 2: Run the full test suite**

Run: `C:\Users\m1726\AppData\Local\hermes\hermes-agent\venv\Scripts\pytest.exe history/tests -v --no-cov`
Expected: All tests PASS with 0 failures.
