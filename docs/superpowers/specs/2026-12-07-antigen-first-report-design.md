# Antigen-First Research & Validation Report Design

## Intent & Audience
Transform EpitopeRank's HTML and PDF reports from a splicing-heavy summary with a minimal 5-column antigen appendix into an **antigen-first scientific report** serving two goals for researchers:
1. **Experimental validation basis**: Provide all peptide-level scores, HLA-I/II binding metrics, processing & immunogenicity scores, splicing origin/frame/NMD risk, proteome novelty, normal immunopeptidome filtering, and IEDB known-epitope matches needed to select peptides for synthesis / ELISpot / MS validation.
2. **Paper & presentation summary**: Provide publication-style KPI cards, embedded antigen summary charts, concise upstream splicing context, methods, and explicit scientific limitations in a single self-contained HTML and PDF deliverable.

## Approaches Considered
- **Approach A (Selected — Antigen-First Integrated Refactor)**: Condense splicing sections in `ReportGenerator`, promote predicted neoantigens/peptides to the lead section (right after Executive Summary) in both HTML and PDF, and expand `antigens.py` with rich KPI summaries, matplotlib charts, multi-dimensional candidate ranking tables, safety/novelty checks, and IEDB known-epitope tables.
- **Approach B (Appendix-Only Expansion)**: Keep splicing sections unchanged and only expand the appended section at the end. Rejected because splicing still dominates the report.
- **Approach C (Split into Two Reports)**: Generate separate splicing and neoantigen reports. Rejected because researchers prefer one self-contained deliverable for archiving and presentations.

## Scope & Architecture
This is a focused module redesign touching `epitoperank/report/antigens.py`, `epitoperank/report/generator.py`, and unit tests (`history/tests/unit/test_antigen_report.py`), while preserving the existing `app.py` export and `/api/report/{project_id}` interface.

### 1. New Report Structure (HTML & PDF)
1. **Executive Summary** (concise project metadata + key splicing counts; removes the previous duplicate interpretation paragraph between Summary and Biological Interpretation).
2. **Predicted Neoantigens & Candidate Peptides (Primary Section)** — rendered from `neoantigen_results/` and `peptide_results/` (`ranked_candidates.tsv`, `epitope_matches.tsv`, `manifest.json`):
   - **KPI & Run Overview**: Total candidates, MHC-I / MHC-II counts, Strong / Weak / Non-binding distribution, ESM-2 fusion tier breakdown (`High` / `Medium` / `Low`), novel-junction & safety-pass counts, prediction engines & HLA alleles used.
   - **Embedded Antigen Charts (matplotlib, base64 PNG in HTML / Image in PDF)**:
     - Chart 1: Binding Tier & ESM-2 Fusion Tier distribution (two-panel bar chart with counts and percentages).
     - Chart 2: Top 15 Candidates multi-dimensional score profile (Composite Score, ESM-2 Immunogenicity, Processing Score, annotated with best HLA & %Rank).
     - Chart 3: Binding Affinity (%Rank) vs. Immunogenicity (ESM-2 / Composite) priority landscape scatter plot with Strong/Weak thresholds, priority quadrant shading, and top candidate labels.
     - Chart 4: HLA Allele Coverage (Strong vs. Weak binders per allele) & Experimental Safety/Origin Filter Funnel (Novel Junction, Proteome Novelty, Immunopeptidome Clear, No NMD/Low-Complexity).
   - **Top Candidate Peptides — Experimental Selection Table** (up to 30 rows in HTML, 25 in PDF):
     - Rank, Peptide (len), Gene / Event / Origin (junction-crossing, frame/NMD flags), MHC-I (HLA / %Rank / Tier), MHC-II (HLA / %Rank), Processing & Immunogenicity (IEDB + ESM-2 / BigMHC), Composite Score & Fusion Tier.
   - **Safety, Novelty & Immunopeptidome Risk Table**:
     - Summarizes proteome novelty (`novelty_status`, `self_hit`), normal-tissue immunopeptidome MS hits (`immunopeptidome_status`, `immunopeptidome_tissues`), low-complexity & NMD risk flags for top candidates so researchers can filter out self-reactive or unstable targets before synthesis.
   - **Known Epitope Matches (IEDB Reference)** (from `epitope_matches.tsv`, when present):
     - Matched peptide, MHC class & restriction, assay / qualitative measure, source organism / antigen, PubMed ID.
   - **Antigen Methods & Scientific Limitations**: Concise method description (HLA binding, processing, ESM-2/BigMHC immunogenicity fusion, novelty & immunopeptidome filtering) and explicit computational-evidence caveats.
   - *Fallback*: If no neoantigen/peptide run exists yet for a project, shows a compact status callout instructing how to run Splice Neoantigens or Peptide Workbench.
3. **Upstream Alternative Splicing Overview (Condensed)**:
   - Compact Methods paragraph (merged splicing + provenance).
   - Condensed Top Splicing Events table (Top 10 instead of 20) & Functional Enrichment (Top 8 instead of 20), plus Hypothesis Tests when present.
   - Splicing Figures (kept concise).
   - Biological Interpretation (Literature + AI insights + External/Recurrence when present, without repeating the Summary text verbatim).
4. **Limitations, References & Provenance**.

### 2. Backward Compatibility & Injection Mechanism
- `ReportGenerator.render_html()` embeds a marker `<!-- ANTIGEN_PRIMARY_SLOT -->` right after Section 1 (`Summary`).
- `antigens.append_html()` replaces `<!-- ANTIGEN_PRIMARY_SLOT -->` when present (so new reports place antigens prominently as Section 2); for legacy cached HTML reports without the marker, it inserts before `<h2>2.` or before `</body>`.
- `antigens.append_pdf()` builds a clean multi-page antigen report (KPI summary, embedded charts, candidate table, safety table, epitope matches, limitations) and places it **ahead of** the condensed splicing PDF pages when candidate results exist (or appends a compact status page when no candidate run exists).
- Existing function signatures (`load_sections`, `append_html`, `append_pdf`, `ReportGenerator.render_html`, `ReportGenerator.render_pdf`) remain backward-compatible.

## Verification Plan
- Unit tests in `history/tests/unit/test_antigen_report.py` covering:
  - Full `ranked_candidates.tsv` + `epitope_matches.tsv` + `manifest.json` loading (all new fields, charts, safety table, epitope matches).
  - HTML primary-slot placement & legacy fallback.
  - PDF generation and valid multi-page merge with `pypdf`.
  - Empty / missing candidate run fallback.
  - Condensed splicing report output (no duplicated interpretation block, Top 10 splicing events).
- Re-run existing unit & integration tests to ensure zero regressions.
