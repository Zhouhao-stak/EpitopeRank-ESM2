# 非 rMATS 剪接格式全量下游分析与可视化适配设计

## 1. 背景与目标
目前 EpitopeRank 已能识别并初步分析 SUPPA2、MAJIQ/VOILA、LeafCutter 三大外部剪接软件格式，但在项目物化（`materialize_external_project`）与下游可视化阶段存在明显缺口，导致多张图表为空：
- 同目录多文件未自动互补关联（差异表不读 `.psi` / `.counts` / `.ioe`）；
- 未读取 `sample_metadata.tsv/.csv`，导致样本分组缺失、`psi_distribution` 必空；
- MAJIQ/VOILA 表内自带的组级 PSI（`*_mean_psi` / `*_median_psi`）未写入事件；
- 富集分析硬编码传入 `[]`，既未读本地 `gene_annotation.tsv`，也未触发在线富集；
- 单表缺字段时占位图提示过于笼统，未指明需补充的配套文件。

**目标**：让 SUPPA2、MAJIQ/VOILA、LeafCutter 三类数据在下游过滤、候选排序、功能富集、6 张标准图表、按需扩展图表及 HTML/PDF 报告上达到与 rMATS 对等的分析完整度，同时严格保留各软件原生的统计单位与语义。

**非目标**：本轮不包含非 rMATS 格式的新抗原 ORF 序列重构与候选肽段推导（`candidate_peptides`）。

## 2. 方案对比与选型
- **方案 A（已选定）**：在现有源原生分析层（`epitoperank/splicing/source_analysis.py` + `sources.py` + `visualization.py`）构建多文件互补融合、样本分组加载、富集分析接入与精准占位提示。
  - *权衡*：保留源原生统计语义（VOILA 后验概率、LeafCutter cluster `p.adjust`），避免被 rMATS 专属 reads 阈值误杀，改动集中、向后兼容。
- **方案 B（放弃）**：入口统一转 `AS_event_master.tsv` 走 rMATS `run_analysis()`。
  - *权衡*：易混淆统计量含义，且 rMATS 过滤参数易误杀非 rMATS 事件。

## 3. 核心设计

### 3.1 多文件自动互补融合（`source_analysis.py`）
在 `materialize_external_project` 中，除了当前 `goal` 选中的主文件列表 `choices`，同时接收该数据源在输入目录下的**全部已识别文件 `all_entries`** 以及输入目录中的辅助元文件（`sample_metadata`、`gene_annotation`）：

1. **SUPPA2**
   - `differential`（`.dpsi` / `isoform_dpsi`）：
     - 若同目录存在 `.psi`，按 `event_id` 建立逐样本 PSI 索引，为每个事件填充 `psi_by_sample`（并在有分组信息时计算 `mean_psi_group1` / `mean_psi_group2`）。
     - 若同目录存在 `.ioe`，按 `event_id` 建立 `gene_id` / `seqname` 映射，补全基因标识与染色体信息。
   - `sample_psi`（`.psi`）：
     - 若同目录同时存在 `.dpsi`，按 `event_id` 回填 `delta_psi` / `p_value` / `fdr`，使火山图与瀑布图也能出图。

2. **LeafCutter**
   - `differential`（`effect_sizes` / `cluster_significance`）：
     - 保持并完善 `cluster_significance` ↔ `effect_sizes` 双向关联（合并 `deltapsi`、`p.adjust`、`genes`）。
     - 若仅存在 `cluster_significance` 而无 `effect_sizes`，事件正常保留 `p_value`/`fdr` 和 `genes`（不再因为缺 `deltapsi` 丢失基因名）。
     - 若同目录存在 `counts`（`*_perind.counts.txt`），按 `intron` 键解析 `n/d` 比例，回填 `psi_by_sample`；若仅是原始整数计数则记录不伪造 PSI。
   - `sample_psi`（`counts`）：
     - 解析 `n/d` 为 `psi_by_sample`；若同目录存在 `effect_sizes` / `cluster_significance`，按 `intron`/`cluster` 回填 `delta_psi`、`fdr`、`genes`。

3. **MAJIQ / VOILA**
   - `voila_dpsi` / `voila_dpsi_legacy`：
     - 解析表内自带的 `<group>_mean_psi` 向量列，按 junction 位置分别写入 `mean_psi_group1`、`mean_psi_group2` 以及 `psi_by_sample`（以组名为键，并自动构造对应组级 `SampleMetadata`）。
     - 同时解析 `gene_name` 列（若有），优先作为 `gene_symbol`（比 `gene_id` 更利于富集与展示）。
   - `voila_het`：
     - 解析 `<group>_median_psi` 向量列，按 junction 写入 `mean_psi_group1`、`mean_psi_group2` 与 `psi_by_sample`，同样提取 `gene_name`。
   - `voila_psi`：
     - 除汇总 `mean_psi_per_lsv_junction` 外，若有同目录 `voila_dpsi`/`voila_het` 则回填差异统计量，并提取 `gene_name`。
   - `voila_modules`：
     - 支持作为辅助映射补充基因名或独立预览，不报错。

### 3.2 样本分组表自动识别（`sample_metadata`）
- 复用 `epitoperank.data.loader._find_file` 与 `METADATA_FILENAMES`、`load_sample_metadata`：
  - 当输入是目录时，自动查找并加载 `sample_metadata.tsv/.csv`（或 `samples.tsv`、`metadata.tsv` 等）。
  - 在 `sample_psi` 和 `differential`（关联了 `.psi` / `.counts`）模式下，优先使用元信息表中的 `group`、`condition`、`tissue`、`batch` 填充 `SampleMetadata`。
  - 未提供元信息表时：
    - 对 MAJIQ/VOILA 的 `<group>_mean_psi` / `<group>_median_psi` 列，按列名自动拆分出各组 `SampleMetadata(sample_id=group, group=group)`（天然具备 ≥2 个组）；
    - 对多样本矩阵，按样本 ID 保留记录，避免把所有样本强行归入同名的假分组导致误导。

### 3.3 功能富集分析全接通（本地优先 + 在线可选回退）
- 在 `materialize_external_project` 中新增 `_run_external_enrichment(...)`：
  1. 提取候选/显著事件的去重基因列表（过滤掉纯 cluster ID 如 `clu_123_+` 这类非基因标识符，优先 `gene_symbol`，其次 `gene_id`）。
  2. **本地优先**：复用 `loader._find_file` + `ANNOTATION_FILENAMES` 查找输入目录下的 `gene_annotation.tsv/.csv`，若存在则调用 `epitoperank.analysis.enrichment.run_enrichment`（完全离线、可复现）。
  3. **在线可选回退**：若无本地注释表、且未开启离线模式（`not is_offline_mode()`）、且有效基因数 ≥ 2，调用 `PathwayEnrichmentSkill`（默认 `["GO", "KEGG", "Reactome"]`，带超时与异常兜底，绝不因网络问题中断主流程），将结果转换为标准 `EnrichmentResult` 列表。
  4. **持久化与出图**：若得到富集结果，调用 `memory.save_enrichment(project_id, enrichment)`，并将 `enrichment` 传入 `visualization.generate_all_figures(...)` 与 `RunContext`，同步写入 HTML/PDF 报告与日志。
- 同步更新 `sources.py` 中 `external_inspection` 的 `capabilities["enrichment"]`：当检测到有效基因列或配套注释表时标记为 `available`（而非固定 `unsupported`）。

### 3.4 图表占位提示优化与兼容性（`visualization.py`）
- 保持 `generate_all_figures` 函数签名向后兼容。
- 当 `volcano`、`psi_heatmap`、`psi_distribution`、`enrichment` 因单表缺字段而无数据时，根据 `events` 中的 `source_tool` 和 `source_table_type` 给出**精准的补齐指引**（例如：LeafCutter 缺 `cluster_significance` 时提示“同时上传 `*_cluster_significance.txt` 可生成火山图”；SUPPA2 缺 `.psi` 时提示“同目录放入 `.psi` 和 `sample_metadata.tsv` 可生成热图与分布图”）。

## 4. 验证计划
- 编写覆盖三大格式（SUPPA2、MAJIQ/VOILA、LeafCutter）的单元测试：
  1. SUPPA2 `.dpsi` + `.psi` + `.ioe` + `sample_metadata.tsv` + `gene_annotation.tsv` 联合运行 → 6 张标准图全部有真实数据，`memory.load_enrichment` 非空，`samples` 分组正确；
  2. LeafCutter `effect_sizes` + `cluster_significance` + `counts` + `sample_metadata.tsv` + `gene_annotation.tsv` 联合运行 → 火山图、热图、分布图、富集图全部正常；
  3. MAJIQ `voila_dpsi` / `voila_het` 含 `*_mean_psi` / `*_median_psi` 与 `gene_name` → 自动生成组级 `samples` 与完整图表；
  4. 单表缺失场景（如仅传 LeafCutter `effect_sizes`）→ 不崩溃，占位提示准确指出缺失的配套文件；
  5. 运行现有全部 pytest 测试确保 rMATS 主流程零回归。
