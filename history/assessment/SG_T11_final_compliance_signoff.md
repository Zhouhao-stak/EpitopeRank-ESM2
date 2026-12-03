# SG_T11 独立安全与合规终验复查报告

- **复查对象**：`E:\SpliceGAIP_ESM2`（针对 SG_T3 检出的 4 项 P0 高危漏洞、许可证门禁及 `dist/` 发布产物无密钥泄露）
- **复查角色**：安全与合规审计官（独立只读对抗复查；未修改任何源码、脚本或配置文件，未读取任何真实 `.env` 内容）
- **复查日期**：2026-12-02
- **终验结论**：**Conditional Go（有条件放行）**
  - 5 项核心复查项中：**3 项 PASS**（高危 3、高危 4、发布与许可证核查），**2 项局部 FAIL**（高危 1 的 BGI 预览分支残余未脱敏；高危 2 的 `llm/enrich.py:287` 存在 `self.base_url` 运行时 `AttributeError` 缺陷，导致开启 `EPITOPERANK_OFFLINE_MODE=true` 时外部/本地 LLM 调用链崩溃）。
  - 修复下述 **2 项小范围必改缺陷**（预计 10 分钟内可完成回归）后，即可签发无条件 **Go**。

---

## 1. 逐项复查结果总览

| 编号 | 复查项 | 判定 | 核心证据（`文件:行号` / 动态命令验证） |
| :--- | :--- | :---: | :--- |
| 1 | 高危 1：`ingestion.py` 向外部 LLM 发送前强制脱敏 `sample_ids` 与样例行 | **FAIL（主路径 PASS，BGI 分支残余漏点）** | 主路径 `ingestion.py:950-1049,2080-2117,2214-2227,2272-2299` 已实装脱敏并动态验证通过；**但 `ingestion.py:2134` 调用的 `epitoperank/data/bgi_report.py:55-62` 仍将未脱敏 `path.name`、表头 `rows[0]`（含样本名）与原始样例行 `rows[1:]` 直接外发至 `enhancer.json`** |
| 2 | 高危 2：`EPITOPERANK_OFFLINE_MODE=true` 一票阻断 + 本地优先默认 + 前端合规确认勾选 | **FAIL（核心阻断与 UI PASS，LLM 离线分支存在 AttributeError）** | IEDB（`iedb.py:232,296`）、Ensembl（`orf_builder.py:124,468-485`）、远程预测器（`remote_predictor.py:195-198`）、ESM-2（`esm2_client.py:104,198-202`）动态验证均拦截；前端合规框（`web_ui.py:1468-1472,1604-1611,2450,3415-3421`）已生效；**但 `llm/enrich.py:287,291` 访问不存在的 `self.base_url`（应为 `self.settings.llm.base_url`），离线模式下触发 `AttributeError` 崩溃**；另 `pipeline.py:1317` 与 `web_ui.py:1591,1889` 默认值仍为 `iedb` |
| 3 | 高危 3：`predictor="none"` 不再绕过 `remote_predictor` + 非本机端点强制 HTTPS | **PASS** | `pipeline.py:992-1003` 增加 `options.predictor != "none" and not is_offline_mode()` 门禁；`compliance.py:75-89`、`remote_predictor.py:200,268`、`esm2_client.py:116,203` 强制非本机 HTTPS（动态验证 `http://remote.example.com/predict` → `ERR_INSECURE_HTTP_BLOCKED`，`http://127.0.0.1:9100/predict` 允许） |
| 4 | 高危 4：`orf_builder.py` 移除 `ProxyHandler({})` + 离线缺本地参考返回明确错误码 | **PASS** | 全文件 `ProxyHandler` 0 命中（`orf_builder.py:125` 改为 `urllib.request.build_opener()`）；`orf_builder.py:452-488` 本地 GTF+FASTA 优先，动态验证 `choose_reference_provider(None, None)` 抛出 `OfflineModeError` 且错误码为 `ERR_MISSING_LOCAL_REF_OFFLINE` |
| 5 | 发布与许可证核查：`build.bat` / `dist\` / `.dockerignore` / `THIRD_PARTY_NOTICES.md` / BigMHC & MHCnuggets | **PASS** | `build.bat:55-68` 仅复制 `.env.example` 与 `THIRD_PARTY_NOTICES.md`；`dist\` 递归扫描 `.env` 为 0 命中；`.dockerignore:17,35,59-63` 排除 `dist/`、`brca_30pairs_results/`、`releases/`、`benchmarks/`、`*.zip`、`.env`；`THIRD_PARTY_NOTICES.md:1-63` 到位；`software_catalog.py:60-62,83-85` 与 `predictor_hub.py:29-120` 已将 BigMHC/MHCnuggets 标为 JHU 学术非商业且 `byob_only=True` |

---

## 2. 详细复查证据与动态验证记录

### 2.1 高危 1：`ingestion.py` 脱敏复查（FAIL — 残余 BGI 分支漏点）

- **已修复部分（PASS）**：
  - `epitoperank/data/ingestion.py:950-965` 实现 `_redact_cell()`，将自由文本替换为 `<TEXT>`，仅保留数据类型标签（`<INT>`/`<FLOAT>`/`<COORD>`/`<STRAND>`/`<EMPTY>` 或剪接类型枚举）。
  - `epitoperank/data/ingestion.py:968-979` 实现 `_anonymize_sample_ids()`，映射为 `SAMPLE_001, SAMPLE_002, ...`。
  - `epitoperank/data/ingestion.py:982-1049` 实现 `_build_sanitized_mapping_prompt(..., include_raw_samples=local_llm)`，对外部 LLM 强制替换 `PSI_<sample>` 表头与样例行。
  - `epitoperank/data/ingestion.py:2080-2117`、`2214-2227`、`2272-2299` 三处 `enhancer.json()` 调用均已接入脱敏及 `is_offline_mode() and not local_llm` 阻断。
  - **动态验证输出**：
    - `_redact_cell('ZHANGSAN_MRN_99812')` → `'<TEXT>'`
    - `_anonymize_sample_ids(['PATIENT_ZHANG_001', 'CTRL_LI_002'])[0]` → `{'PATIENT_ZHANG_001': 'SAMPLE_001', 'CTRL_LI_002': 'SAMPLE_002'}`
- **残余缺陷（FAIL）**：
  - `epitoperank/data/ingestion.py:2134` 在 BGI 逐样本目录场景下调用 `epitoperank/data/bgi_report.py:43-62`。
  - `epitoperank/data/bgi_report.py:55-62` 直接将未脱敏的 `{"filename": path.name, "kind": kind, "headers": rows[0], "example_rows": rows[1:]}` 发送至外部 LLM（其中 `path.name` 与 `rows[0]` 中的 `as_inclevel1_<sample>` 均含真实样本标识，`rows[1:]` 为未脱敏原始行）。

### 2.2 高危 2：全局离线总闸、本地优先与前端合规确认（FAIL — LLM 离线分支 AttributeError）

- **动态执行验证结果（`EPITOPERANK_OFFLINE_MODE=true`）**：
  - `PeptideOptions().predictor` → `'auto_local'`（`epitoperank/peptide/pipeline.py:113`，API 默认同样为 `auto_local`，见 `epitoperank/api/app.py:1382,1695`）
  - `IedbClient(cache_read=False)._post(...)` → 抛出 `IedbUnavailable: ERR_OFFLINE_BLOCKED: EPITOPERANK_OFFLINE_MODE is enabled; blocked IEDB REST request...`（`epitoperank/peptide/iedb.py:232,296`）
  - `esm2_client.score_candidates(...)` → 抛出 `OfflineModeError`（`code='ERR_OFFLINE_BLOCKED'`，`epitoperank/peptide/esm2_client.py:198-202`）
  - `remote_predictor.predict('netchop', ...)` → 抛出 `RemotePredictorError: ERR_OFFLINE_BLOCKED: EPITOPERANK_OFFLINE_MODE is enabled; blocked remote predictor 'netchop'`（`epitoperank/peptide/remote_predictor.py:195-198`）
  - `orf_builder.choose_reference_provider(None, None)` → 抛出 `OfflineModeError`（`code='ERR_MISSING_LOCAL_REF_OFFLINE'`，`epitoperank/splicing/orf_builder.py:481-485`）
- **前端显式合规确认勾选（PASS）**：
  - `epitoperank/interface/web_ui.py:1468-1472` 与 `1604-1611` 均渲染了「外部预测数据外发合规提示」及显式勾选框；`web_ui.py:2450` 与 `3415-3421` 在未勾选时阻断提交并提示切换 `local / none`。
- **残余缺陷（FAIL）**：
  - `epitoperank/llm/enrich.py:287,291` 编写为 `if is_offline_mode() and not is_local_url(self.base_url):`，但经全文件检索 `LLMEnhancer` **并未定义 `self.base_url` 属性**（正确访问路径为 `self.settings.llm.base_url`，参见同文件第 452 行 `"base_url": _redact(llm.base_url)`）。一旦开启 `EPITOPERANK_OFFLINE_MODE=true` 且 `self.enabled` 为真，第 287 行将直接抛出 `AttributeError: 'LLMEnhancer' object has no attribute 'base_url'`，破坏 `LLMEnhancer`“永不抛异常”的降级契约，并导致本机 `127.0.0.1` 私有大模型在离线模式下同样崩溃。
  - 次要默认口径不一致：`epitoperank/peptide/pipeline.py:1317`（`predict_peptides` 函数签名默认 `predictor: str = "iedb"`）与 `epitoperank/interface/web_ui.py:1591,1889`（下拉框首项及 JS 回退默认 `'iedb'`）未与 `PeptideOptions` 的 `'auto_local'` 对齐。

### 2.3 高危 3：`predictor="none"` 门禁与 HTTPS 强制（PASS）

- `epitoperank/peptide/pipeline.py:992-1003`：`apply_remote_predictors()` 已包裹在 `if options.predictor != "none" and not is_offline_mode():` 之内，关闭了离线模式绕过漏洞。
- `epitoperank/peptide/compliance.py:75-89`、`remote_predictor.py:200,268`、`esm2_client.py:116,203` 统一调用 `validate_remote_url()`。
- **动态验证输出**：
  - `validate_remote_url('http://remote.example.com/predict', service='test')` → 抛出 `InsecureTransportError`（`code='ERR_INSECURE_HTTP_BLOCKED'`）
  - `validate_remote_url('http://127.0.0.1:9100/predict', service='test')` → 返回 `'http://127.0.0.1:9100/predict'`

### 2.4 高危 4：`orf_builder.py` 代理与离线错误码（PASS）

- 全文件搜索 `ProxyHandler` 零命中；`epitoperank/splicing/orf_builder.py:125` 改为 `urllib.request.build_opener()`，不再绕过企业/医院出口代理。
- `epitoperank/splicing/orf_builder.py:124` 接入 `require_online("Ensembl REST", ...)`，`452-488` 实现 `choose_reference_provider()` 本地 GTF+FASTA 优先；动态验证离线缺本地参考时抛出 `OfflineModeError`（`ERR_MISSING_LOCAL_REF_OFFLINE`）。

### 2.5 发布产物、Docker 忽略规则与许可证门禁（PASS）

- **`scripts/windows/build.bat:55-68`**：已移除复制 `.env` 逻辑，仅复制 `.env.example` 与 `THIRD_PARTY_NOTICES.md`。
- **`dist\` 无密钥泄露**：递归过滤精确文件名 `.env` 输出为空（0 命中）；顶层仅见 `.env.example`、`配置大模型.env.example`、`THIRD_PARTY_NOTICES.md`、`EpitopeRank-Desktop-ESM2.exe` 及 portable 目录。
- **`.dockerignore:17,35,59-63`**：已完整排除 `dist/`、`.env`、`results/`、`brca_30pairs_results/`、`releases/`、`benchmarks/`、`*.zip`。
- **`THIRD_PARTY_NOTICES.md:1-63`**：已落地仓库根目录并复制至 `dist\`，涵盖 IEDB、OpenCC、Python 运行时组件、外部数据库条款及 BYOB 禁分发学术工具清单。
- **`BigMHC` 与 `MHCnuggets` 许可证标注与契约**：
  - 动态验证 `epitoperank/peptide/software_catalog.py`：
    - `bigmhc_el`: `kind=jhu-academic, byob=True, spdx=Academic-NonCommercial (JHU), commercial=False`
    - `bigmhc_im`: `kind=jhu-academic, byob=True, spdx=Academic-NonCommercial (JHU), commercial=False`
    - `mhcnuggets`: `kind=jhu-academic, byob=True, spdx=Academic-NonCommercial (JHU), commercial=False`
  - `epitoperank/peptide/predictor_hub.py:29-120` 已落盘 `ComplianceContract` 与 `validate_prediction_request` 校验门禁（含 `ERR_BUNDLE_VIOLATION`、`ERR_OUTBOUND_FORBIDDEN`、`ERR_OFFLINE_BLOCKED`、`commercial_mode` 校验）。

---

## 3. 终验问题清单（SOUL.md 格式）与剩余备忘

严重度(高)｜epitoperank/llm/enrich.py:287, 291｜`LLMEnhancer.complete()` 离线总闸检查引用了不存在的属性 `self.base_url`，在 `EPITOPERANK_OFFLINE_MODE=true` 且 LLM 配置有效时直接抛出 `AttributeError` 导致崩溃（连带阻断本机 `127.0.0.1` 私有大模型）｜开启 `EPITOPERANK_OFFLINE_MODE=true` 并调用任意启用 LLM 的分析流程即可复现｜改为 `base_url = getattr(self.settings.llm, "base_url", "") or ""`，并在单元测试中补齐离线模式下的 `LLMEnhancer.complete()` 回归用例。

严重度(高)｜epitoperank/data/bgi_report.py:55-62｜`ingestion.py:2134` 调用的 BGI 逐样本预览分支仍将原始 `path.name`（含样本名）、原始表头 `rows[0]` 与前 3 行原始数据 `rows[1:]` 直接发送给外部 LLM，绕过了 `ingestion.py` 新建的脱敏逻辑｜上传 BGI 逐样本剪接目录且配置外部 `MODEL_API_KEY` 时触发 `/api/ingest/preview`｜复用 `ingestion.py` 的 `_redact_cell()` 与匿名文件名/表头替换，并受 `is_offline_mode() and not local_llm` 约束。

严重度(中)｜epitoperank/peptide/pipeline.py:1317 与 epitoperank/interface/web_ui.py:1591, 1889｜`predict_peptides()` 裸肽 API 函数默认参数及前端 `<select id="pep-predictor">` 首选项仍为 `"iedb"`，与主流程 `auto_local` 本地优先策略不一致（虽有前端弹窗拦截）｜代码直接调用 `predict_peptides(peptides, alleles)` 未显式传 `predictor` 时默认直连境外 IEDB｜统一将默认值改为 `"auto_local"`，并将前端首选项设为 `auto` 或 `local`。

严重度(中)｜epitoperank/results_export.py:214-256｜`upload_bundle()` 向 `EPITOPERANK_CLOUD_URL` 上传完整成果 ZIP 时未接入 `require_online()` 离线总闸与 `validate_remote_url()` HTTPS 强制校验｜配置明文 `http://` 云端地址或在离线模式下触发 `/api/projects/{id}/upload`｜在 `upload_bundle()` 入口调用 `require_online("cloud upload", url=url)` 与 `validate_remote_url(url, service="cloud upload")`。

严重度(低)｜dist/results/ 与 dist/runtime/｜当前 `dist/` 下残留历史测试运行产物（如 `dist/results/UPF1_KD_vs_scr2_SPN-8526EB9E/`），虽不含 `.env` 密钥，但正式对外打包发版前应清空｜直接压缩整个 `dist/` 目录发版时误带入测试结果｜在 `build.bat` 清理阶段或发版打包前清空 `dist\results\` 与 `dist\runtime\`，仅打包 `EpitopeRank-Desktop-ESM2-portable\`。

---

## 4. 终验签发结论（初版 SG_T11）

- **初版判定**：**Conditional Go（有条件放行）**
- **升级为无条件 Go 的唯二必改项**：
  1. 修复 `epitoperank/llm/enrich.py:287,291` 的 `self.base_url` → `self.settings.llm.base_url`；
  2. 对 `epitoperank/data/bgi_report.py:55-62` 补齐与 `ingestion.py` 一致的样本名/样例行脱敏与离线阻断。

---

## 5. SG_T11b 定向修补复核与最终 Go 签字块（2026-12-02）

- **复核范围**：仅复核 SG_T11 检出的 2 项 P0 漏点及 `predict_peptides` 默认参数与 `dist\` 产物（其余 3/5 项引用上文 SG_T11 在案 PASS）。
- **逐项复核证据**：
  1. **`epitoperank/llm/enrich.py:287-295`（PASS）**：已改为 `base_url = str(getattr(getattr(self.settings, "llm", None), "base_url", "") or "").strip()`，离线模式 `EPITOPERANK_OFFLINE_MODE=true` 下对非本机端点记录 `ERR_OFFLINE_BLOCKED` 并返回 `None`，不再抛出 `AttributeError`，对本机 `127.0.0.1` 放行。
  2. **`epitoperank/data/bgi_report.py:54-94`（PASS）**：已接入 `_is_local_llm(enhancer)` 与 `is_offline_mode()` 阻断（`ERR_OFFLINE_BLOCKED`）；非本机 LLM 场景强制将文件名替换为 `SAMPLE_001.{kind}.xls`、替换表头中的样本名，并对前 3 行样例值逐格调用 `_redact_cell()` 脱敏。
  3. **`epitoperank/peptide/pipeline.py:1316-1318`（PASS）**：`predict_peptides()` 默认参数已对齐为 `predictor: str = "auto_local"`。
  4. **自动化回归与产物校验（PASS）**：
     - 执行 `E:\SpliceGAIP\venv\Scripts\python.exe -m pytest tests/unit/test_sg_t8_compliance_and_core_pipeline.py -q` → **`14 passed in 49.14s`**（退出码 0）。
     - 递归校验 `E:\SpliceGAIP_ESM2\dist\` 精确文件名 `.env` → **`DIST_ENV_COUNT=0`**。
- **最终终验签字**：**GO（无条件放行）**
  - 签字角色：安全与合规审计官（独立对抗复核）
  - 签字日期：2026-12-02
  - 备注：剩余中/低危建议项（`results_export.py:214-256` 云端上传补齐离线/HTTPS 校验、`web_ui.py:1591` 首选项排序对齐、发版压缩前清空 `dist/results`）不构成上线阻塞，建议纳入后续常规迭代。
