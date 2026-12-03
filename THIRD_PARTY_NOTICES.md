# Third-Party Notices & Reference Data Attributions

EpitopeRank (`EpitopeRank-ESM2`) is licensed under **GNU Affero General Public License v3.0 (AGPL-3.0-only)** — see `LICENSE` in the repository root.

This document records third-party software components, static reference vocabularies, and external database attributions bundled with or referenced by EpitopeRank.

---

## 1. Bundled Static Reference Tables (`epitoperank/peptide/reference/`)

### IEDB (Immune Epitope Database and Analysis Resource)
- **Bundled files**:
  - `epitoperank/peptide/reference/hla_class1_alleles.tsv` (10,386 allele entries)
  - `epitoperank/peptide/reference/hla_class2_alleles.tsv` (4,960 allele entries)
  - `epitoperank/peptide/reference/known_epitopes.tsv` (1,078 assay extract entries for regression/demo)
  - `epitoperank/peptide/reference/manifest.json` (retrieval timestamp `2026-11-03T15:04:45+00:00` and SHA-256 digests)
- **Attribution**: Immune Epitope Database and Analysis Resource (IEDB, https://www.iedb.org/), supported by the National Institute of Allergy and Infectious Diseases (NIAID), National Institutes of Health (NIH).
- **Citation**: Vita R, Mahajan S, Overton JA, et al. *The Immune Epitope Database (IEDB): 2018 update*. Nucleic Acids Research. 2019;47(D1):D339-D343.
- **Compliance boundary**: The bundled TSV files contain only public allele vocabularies and assay extract metadata. EpitopeRank **does NOT bundle** DTU Health Tech binaries (NetMHCpan, NetMHCIIpan, NetChop, NetMHCstabpan) or IEDB standalone tool packages. Optional remote/BYOB predictors remain governed by their upstream licenses (e.g., DTU Health Tech Academic Non-Commercial License; commercial deployment requires separate licensing from DTU Health Tech).

---

## 2. Bundled Frontend Assets (`epitoperank/interface/`)

### OpenCC (`opencc-cn2t.js`)
- **Files**: `epitoperank/interface/opencc-cn2t.js`, `OPENCC-JS-LICENSE.txt`, `OPENCC-DATA-LICENSE.txt`, `OPENCC-NOTICE.txt`
- **Licenses**:
  - JavaScript wrapper (`opencc-js`): MIT License
  - OpenCC lexicon/data: Apache License 2.0
- **Source**: https://github.com/BYVoid/OpenCC / https://github.com/nk2028/opencc-js

---

## 3. Core Permissive Python Runtime Components (Bundled in Desktop Distribution)

| Component | License | Purpose |
| :--- | :--- | :--- |
| FastAPI / Starlette / Uvicorn | MIT / BSD-3-Clause | Local API server |
| pywebview | BSD-3-Clause | Native Windows WebView2 desktop shell |
| NumPy / SciPy | BSD-3-Clause | Numerical statistics (`scipy.stats`) |
| Matplotlib / Pillow | PSF / Matplotlib License / HPND | Publication-ready figure rendering (PNG/SVG/PDF) |
| ReportLab | BSD-3-Clause | PDF report generation |
| Requests / HTTPX | Apache-2.0 / BSD-3-Clause | Optional HTTP clients (gated by `EPITOPERANK_OFFLINE_MODE`) |
| PyYAML / openpyxl | MIT | Configuration & spreadsheet parsing |
| MHCflurry (optional, local pip install) | Apache-2.0 | Recommended local commercial-friendly MHC-I predictor |
| mhcgnomes (optional, local pip install) | Apache-2.0 | HLA nomenclature normalization |

---

## 4. External Reference Databases & Restricted Academic Tools (Not Bundled)

The following external resources are **not bundled** in the repository, Docker image, or Windows EXE. Users who mount local copies or invoke external services must comply with each upstream license:

- **IPD-IMGT/HLA**: Creative Commons Attribution-NoDerivatives 4.0 International (**CC BY-ND 4.0**). Must be used verbatim with attribution; modified derivative databases may not be redistributed.
- **UniProtKB / Swiss-Prot**: Creative Commons Attribution 4.0 International (**CC BY 4.0**). Cite UniProt Consortium and release version.
- **Ensembl / GENCODE**: Apache-2.0 / Open Data with attribution and explicit genome build declaration (e.g., GRCh38 / GENCODE release).
- **GTEx Portal**: Open Access public tissue expression summaries only (cite GTEx Consortium). Individual-level dbGaP controlled data (`phs000424`) must never be bundled or redistributed.
- **gnomAD**: ODC-BY (Open Data Commons Attribution License). No re-identification attempts permitted.
- **Academic-NonCommercial / BYOB-Only Tools (NEVER bundled)**:
  - **DTU Health Tech** (`NetMHCpan`, `NetMHCIIpan`, `NetChop`, `NetCTLpan`, `NetMHCstabpan`, `NetTCR`): Academic Non-Commercial, single-site, no redistribution.
  - **Johns Hopkins University / KarchinLab** (`BigMHC`, `MHCnuggets`): Academic Non-Commercial (JHU License); strictly prohibited for unlicensed commercial use or redistribution.
  - **Ludwig Institute / GfellerLab** (`MixMHCpred`, `MixMHC2pred`, `PRIME`, `MixTCRpred`): Academic Non-Commercial.
  - **UPenn BioCiphers** (`MAJIQ`), **Kyoto University** (`HLA-HD`), **Fragmatics** (`MSFragger`/`FragPipe`), **MiLaboratories** (`MiXCR`): Academic Non-Commercial / Proprietary.
