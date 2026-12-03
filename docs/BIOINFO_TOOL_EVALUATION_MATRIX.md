# SpliceGAIP_ESM2（EpitopeRank）可变剪接新抗原生信工具评估矩阵与四级准入路线图

> **编制依据**：严格依据已验收的四份只读审计报告汇编，未增删或篡改任何事实：
> - `SG_T1_code_data_and_exe_audit.md`（代码、数据存量、外部接口与 EXE 卡顿实证）
> - `SG_T2_bioinfo_tools_methodology.md`（13 类 90 行方法学评估与 7 条可执行硬红线）
> - `SG_T3_license_and_data_compliance.md`（74 项许可证核查、三类工程红线与数据出境合规）
> - `SG_T4_deployment_and_exe_packaging.md`（本机硬件环境、跨平台接入方式与异步运维方案）
>
> **宿主项目许可证**：`AGPL-3.0-only`（`LICENSE:1-2`、`pyproject.toml:11`）。  
> **基准提交**：`ce11248`（注：`E:\SpliceGAIP_ESM2` 存在 13 个已修改受控文件与 18 项未跟踪文件/目录尚未提交至 `main`）。

---

## 1. 基于现有代码与数据的检查结论

### 1.1 现有生信数据存量与溯源缺口（摘自 SG_T1）

1. **rMATS 与上下游 11 类生信数据存量**：
   - **rMATS 输出**：项目内仅存 5 个合成示例（`examples\demo_rmats\{SE,RI,A5SS,A3SS,MXE}.MATS.JC.txt`）与 1 个单元测试夹具（`tests\fixtures\rmats_se_sample.txt`）；真实队列原始 rMATS 表不在本机仓库中。且合成示例存在 3 处与自家代码不兼容缺陷：坐标伪造（`BRCA1` 标为 `chr2`、`MXE` 起点大于终点）、缺少 `IncLevelDifference`/`IncFormLen`/`SkipFormLen` 列、`A5SS`/`A3SS` 使用 `shortExonStart_0base` 而代码要求 `shortES`。
   - **绝对缺失的数据类型（本机 0 个文件）**：原始 `FASTQ`、RNA `BAM/CRAM`、人类参考基因组 `FASTA/FAI`、`GTF/GFF`、`VCF`、样本级表达矩阵（`TPM/FPKM/counts`）、正常样本/对照剪接原始连接表、质谱原始数据或正常免疫肽组参考库、TCR 序列/克隆型数据。
   - **局部参考缓存与未跟踪衍生文件**：`brca_30pairs_results\ref_cache\hla_nuc.fasta` 为 IMGT/HLA 核苷酸序列库，`uniprot_human_reviewed.fasta.gz` 为 Swiss-Prot 蛋白组 FASTA，均**非参考基因组**；受控分支无患者 HLA 分型文件，仅未跟踪实验目录 `brca_30pairs_results\brca_30patients_hla_4digit.tsv` 含 30 例 BRCA 4 位 HLA-I 分型；`epitoperank\peptide\reference\hla_class{1,2}_alleles.tsv` 与 `known_epitopes.tsv` 为 IEDB 静态参考词表。
2. **ORF 重建与候选肽枚举盲区**：
   - `epitoperank/splicing/orf_builder.py` 仅保留前 4 个跨度 ≤ 200 kb 的转录本并在首个产出 ≥ 1 条 8–11mer 新肽的转录本处立即返回，静默丢弃其余异构体；`splice_orfs.tsv` 仅落盘 4 列（`event_id, reference_cds, altered_cds, junction_nt`），丢失 `transcript_id` 与 `frame_status`。
   - `epitoperank/neoantigen.py:junction_peptides` 仅枚举跨越 `junction_nt` 的窗口，**完全丢弃移码（frameshift）事件在连接点下游产生、不直接跨越 `junction_nt` 的整段新阅读框新肽**。
3. **候选肽 6 项溯源元数据现状**：
   - ① 原始 rMATS 事件及样本来源（部分保留：丢失文件名、JC/JCEC 模式、`IJC`/`SJC`、逐样本 `IncLevel` 与样本 ID）；
   - ② 基因/染色体/链/参考版本（部分保留：`pipeline.py` 丢弃 `chromosome`/`strand`/`genomic_coordinates`/`coordinate_system`，`LocalReference` 缺失 GTF/GENCODE 版本号）；
   - ③ 转录本/CDS/阅读框/改变区域（部分保留：`splice_orfs.tsv` 丢失 `transcript_id`/`frame_status` 与外显子/内含子基因组坐标）；
   - ④ 候选肽/长度/序列位置（已保留至 `splice_peptides.tsv`，`ranked_candidates.tsv` 省略 `start_aa` 与 `junction_aa`）；
   - ⑤ 是否跨越新连接或来自新序列区域（部分保留：无显式布尔/区域类型字段，且不支持移码下游）；
   - ⑥ 无法解析/多可能/参考不足具体原因（部分保留：多转录本歧义未披露，无法区分 hg19/GRCh38 版本不匹配与无编码转录本）。
4. **表达导入与正常背景比对现状**：
   - 主导入通道 `epitoperank/data/ingestion.py:2144-2161` 显式拒绝含 FPKM/TPM/read_count 的表达矩阵；差异表达表仅做计数未入打分；CDS 模式下综合打分的 `expression`（权重 0.12）恒为空；7 阶段工作流 Stage 5 未接入 Web UI。
   - 正常背景仅支持用户手动上传 FASTA 精确子串匹配（不做错配/同源比对）及未提交的配体组精确匹配；GTEx 连接点与正常组织表达过滤未接入 Web UI 主链路，项目内无内置正常剪接对照库。

### 1.2 IEDB、ESM2 与外部接口现状（摘自 SG_T1 & SG_T3）

1. **IEDB 公网 REST API（默认开启）**：
   - `PeptideOptions.predictor = "iedb"` 默认启用，调用 `https://tools-cluster-interface.iedb.org/tools_api/`（`/mhci/`、`/mhcii/`、`/processing/`、可选 `/mhcnp/`）及可选 `https://query-api.iedb.org/tcell_search`。
   - 当前实际参数：MHC-I 默认 `netmhcpan_el-4.1`（可选 `netmhcpan_ba-4.1`、`netmhcstabpan-1.0`）；MHC-II 默认 `netmhciipan_el-4.1`（可选 `netmhciipan_ba-4.1`）；加工默认 `method="recommended"`、`proteasome="immuno"`；**未调用** IEDB `Consensus` 或 IEDB `Immunogenicity`（本地 `immunogenicity_score` 为 `properties.py` Calis 2013 纯本地公式）。
   - 风险：底层 DTU 工具受学术非商业许可限制；公网曾发生 HTTP 403 封禁导致结合层全空；患者源短肽与 4 位 HLA 分型默认无提示外发至美国服务器。
2. **ESM-2 免疫原性微服务（远端 HTTP，项目内 0 权重文件）**：
   - 本机 `.env` 与 `dist\.env` 实配 `https://esm2.immich.pw`（`POST /api/v1/score_clinical`）；`esm2_client.py:22-28` 硬编码 `SUPPORTED_HLAS` **仅支持 18 个 HLA-I 等位基因**（7 个 HLA-A + 11 个 HLA-B，**不含 HLA-C 与 HLA-II**），其余等位基因直接跳过。
   - 远端协同分支已集成 `bigmhc_im`（实际为 JHU 学术非商业许可，商业部署前须剥离或取得 JHU 授权）。
3. **其他外网接口与合规高危缺陷**：
   - `orf_builder.py` 默认在线源为 `https://rest.ensembl.org`（仅 GRCh38，且 `ProxyHandler({})` 绕过系统代理）；
   - `pipeline.py:849` 的 `apply_remote_predictors()` 在检查 `options.predictor != "none"` 之前无条件执行，导致离线模式被绕过；
   - `ingestion.py` 默认将原始 `sample_ids`、全部列名及前 3 行原始数据发送至外部大模型 API；
   - `epitoperank/peptide/hla.py` 正则实际拒绝 HLA-E/F/G 与 3/4-field 等位基因，旧版 `neoantigen.py` 仅支持 HLA-I。

### 1.3 本机硬件、跨平台环境与 EXE 卡顿实证（摘自 SG_T4 & SG_T1）

1. **本机实测配置（SG_T4 §1）**：
   - **系统**：Microsoft Windows 11 Home China（`10.0.26200`）
   - **CPU**：AMD Ryzen 7 7840H w/ Radeon 780M Graphics（8 核 16 逻辑处理器）
   - **物理内存**：29,757,677,568 B（约 **27.7 GiB**）
   - **显卡**：AMD Radeon 780M 核显（无独显 CUDA，驱动报告 AdapterRAM 4,293,918,720 B 不证明独立显存或 CUDA 可用）
   - **磁盘可用**：C 约 105 GiB、D 约 204 GiB、E 约 1,462 GiB（采样时刻）
   - **环境状态**：Python 3.13.3（打包环境为 `E:\SpliceGAIP\venv` Python 3.11 + PyInstaller 6.22.3）、conda 4.3.21；**WSL2 `Ubuntu`（Running, Version 2）可用**；Docker CLI 28.3.2 已安装，但 **Docker daemon / `docker-desktop`（Stopped）未启动**，容器当前不可运行。
2. **EXE 启动与交互卡顿实证（SG_T1 §2）**：
   - `E:\SpliceGAIP_ESM2\dist\EpitopeRank-Desktop-ESM2.exe` 采用 `--onefile`（114.28 MB），每次冷启动需解压 228.56 MB / 3,335 个文件至 `%TEMP%\_MEI*` 并触发 Defender 同步扫描（10–25 s 卡顿）；另有 `--onedir` 便携目录但 `build.bat` 仍固定构建 `--onefile`。
   - **死代码回归 Bug**：`desktop_ui.py:335-368` 定义了 `_unhook_pywebview_network_filter(window)` 但全仓 0 处调用，导致 WebView2 每次 HTTP/API/图片请求切回 WinForms UI 线程序列化透传。
   - **冗余重依赖与 Spec Bug**：`botocore`+`boto3`（17.55 MB / 3,776 条 PKG 记录，全仓 0 引用）、`gevent`/`lxml` 等未排除；`_drop_binaries` 仅匹配 `base` 导致 `scipy/optimize/_highspy/_core...pyd`（6.14 MB）过滤失效；`scipy.stats` 仅 5 处调用却占 67.47 MB 且冷导入耗时 5,800.8 ms；启动健康探测未禁用系统代理；`build.bat:45-48` 将含真实密钥的 `.env` 直接复制进 `dist\.env`。

---

## 2. 全量候选生信工具 10 列评估矩阵（一～十三类，全量 90 项）

> **缩写约定（必需输入）**：`Q`=FASTQ；`B`=坐标排序且索引的 BAM/CRAM（CRAM 需对应 `R`）；`R`=同一 assembly 的基因组 FASTA（含索引）；`G`=对应版本 GTF/GFF；`T`=制表符分隔 TSV；`V`=VCF（需索引时含索引）；`P`=氨基酸肽 FASTA/每行肽序列；`H`=标准化 HLA 等位基因及预测器支持清单。  
> **接入方式代码（SG_T4）**：`A`=独立 Python 包；`B`=Windows CLI/GUI；`C`=WSL2 Linux 环境或可取得、许可允许的容器（当前本机 Docker daemon 未启动，优先 WSL2）；`D`=合规远程 API/远程 Linux 服务；`E`=离线结果文件。  
> **许可说明**：所有【红线二】GPL/LGPL/AGPL 工具仅限子进程 CLI / 独立容器隔离；所有【红线三】Academic-NonCommercial/Proprietary 工具**严禁**内置分发，仅支持用户 BYOB 自行获取并挂载 + 显式免责声明。

| 工具名称 | 分析目的 | 必需输入 | 主要输出 | HLA 类别 | 接入方式 | 是否与现有功能重复 | 许可待核查项 | 项目当前能否使用 | 建议优先级 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **[一] FastQC** | reads QC | Q | HTML/ZIP、碱基质量与接头概况 | 不涉及 | B / C（WSL2；GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `fastp`/`MultiQC`【互补】 | 【红线二 GPLv3】无重大歧义；官方：`s-andrews/FastQC` | 否（当前缺 FASTQ 数据） | Phase 3 |
| **[一] fastp** | 过滤接头与低质量碱基 | 单端或配对 Q | 过滤后 Q、JSON/HTML | 不涉及 | C（WSL2；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `FastQC`【互补】 | 【红线一 MIT】无；官方：`OpenGene/fastp` | 否（当前缺 FASTQ 数据） | Phase 3 |
| **[一] MultiQC** | 汇总质控 | 各工具日志/JSON/TXT | HTML 与汇总表 | 不涉及 | A / C（GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；汇总 `FastQC`/`fastp` 等【互补】（非替代） | 【红线二 GPLv3】无重大歧义；官方：`MultiQC/MultiQC` | 否（当前缺上游质控日志/FASTQ） | Phase 3 |
| **[一] STAR** | 剪接感知比对 | Q、由 R/G 构建索引 | B、SJ.out.tab、日志 | 不涉及 | D（远端 Linux）或 C（WSL2 裁剪；需 32+ GiB RAM） | 与现有 rMATS/IEDB/ESM2 不重复（为 rMATS 上游）；与 `HISAT2`【可替代】 | 【红线一 MIT (v2.7+)】【许可待核查项：需核对上游版本 LICENSE】，锁定 v2.7.10+ 避免早期 GPLv3；官方：`alexdobin/STAR` | 否（缺 FASTQ/R/G，且 32+ GiB RAM 超出本机 27.7 GiB） | 暂不本机直跑（Phase 3 远端/结果导入） |
| **[一] HISAT2** | 剪接感知比对 | Q、R 构建索引及可选 G 剪接位点 | SAM/B、日志 | 不涉及 | C（WSL2；GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复（rMATS 上游）；与 `STAR`【可替代】 | 【红线二 GPLv3】无重大歧义；官方：`DaehwanKimLab/hisat2` | 否（当前缺 FASTQ/R/G） | Phase 3 |
| **[一] samtools** | 比对处理与支持计数 | B、索引，CRAM 另需 R | 排序索引 B、统计和区域 reads | 不涉及 | C（WSL2；MIT/BSD-3-Clause） | 与现有 rMATS/IEDB/ESM2 不重复；与 `IGV`/`RegTools`【互补】 | 【红线一 MIT/BSD-3-Clause】【许可待核查项：需核对上游版本 LICENSE】确认未链接 GPL 扩展库；官方：`samtools/samtools` | 否（当前缺 RNA BAM/CRAM） | Phase 2/3 |
| **[一] RSeQC** | RNA 文库质控 | B、参考 BED 注释 | 链特异性、覆盖偏倚等 | 不涉及 | C（WSL2；GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `FastQC`【互补】 | 【红线二 GPLv3】无重大歧义；官方：`MonashBioinformaticsPlatform/RSeQC` | 否（当前缺 RNA BAM 与注释） | Phase 3 |
| **[二] rMATS** | 组间五类差异剪接 | 各组 B、G、样本分组及读长/链性 | JC/JCEC T、IJC/SJC、PSI、ΔPSI、P/FDR | 不涉及 | C（WSL2）/ D（远端，建议 32 GiB RAM）；GPLv3 需 CLI 隔离 | **现有项目已接入其输出表解析**（本地不直接运行 rMATS 主程序）；剪接检测基线，与 `MAJIQ`/`LeafCutter` 等【交叉验证】 | 【红线二 GPLv3（历史含 GPLv2）】【许可待核查项：需核对上游版本 LICENSE】确认具体 tag 为 GPLv3；官方：`Xinglab/rmats-turbo` | 仅可解析已有 rMATS 表；不能在本机重跑（缺 BAM/G 且 32 GiB 需求高） | 现有基线（上游运行放远端/Phase 2-3） |
| **[二] MAJIQ** | 局部剪接变异 | B、G/R 及实验设计 | 局部剪接变异、PSI/ΔPSI、概率 | 不涉及 | C / D（BYOB 外部挂载，32 GiB RAM；严禁内置） | 与现有 rMATS 不重复（局部图 vs 五类）；与 `rMATS`【交叉验证】 | 【红线三 Academic-NonCommercial / Proprietary】严禁未授权商用与分发；授权：UPenn PCI (`pciinfo@pci.upenn.edu`) | 否（缺 BAM/G/R、需 UPenn 授权且 32 GiB 超内存） | 第四类：暂不内置（仅 BYOB/远端） |
| **[二] LeafCutter** | intron cluster 差异 | B 提取 junction、样本分组与协变量 | cluster/连接使用率、检验统计 | 不涉及 | C（WSL2；GPLv3 需 CLI/R 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【交叉验证】 | 【红线二 GPLv3】无重大歧义；官方：`davidaknowles/leafcutter` | 否（当前缺 RNA BAM） | Phase 2 |
| **[二] SUPPA2** | 转录本驱动事件 | G、转录本表达 T | IOE、PSI、ΔPSI/P 值 | 不涉及 | C / A（MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【交叉验证】 | 【红线一 MIT】无；官方：`comprna/SUPPA` | 否（当前缺 GTF 与转录本表达 T） | Phase 2 |
| **[二] SplAdder** | 剪接图与事件检测 | B、G | 图、事件及统计 | 不涉及 | C（WSL2；GPLv3 需 CLI 隔离；建议 32 GiB） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【交叉验证】，为 `ImmunoPepper` 上游 | 【红线二 GPLv3】【许可待核查项：需核对上游版本 LICENSE】确认最新 LICENSE；官方：`ratschlab/spladder` | 否（当前缺 RNA BAM/GTF，且 32 GiB 高内存） | Phase 2（或远端） |
| **[二] DEXSeq** | 差异外显子使用 | B/计数表、展平 G、设计矩阵 | 外显子使用量、P/FDR | 不涉及 | C（WSL2/R 子进程；GPLv3 需隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【交叉验证】 | 【红线二 GPLv3】无重大歧义；官方：Bioconductor `DEXSeq` | 否（当前缺 BAM/计数表与 GTF） | Phase 2 |
| **[二] Whippet** | 剪接事件定量 | Q、由 R/G 建图索引 | PSI、差异概率 | 不涉及 | C（WSL2/Julia；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【交叉验证】 | 【红线一 MIT】【许可待核查项：需核对上游版本 LICENSE】确认分叉及 Julia 依赖许可；官方：`timbitz/Whippet.jl` | 否（当前缺 FASTQ/R/G） | Phase 3 |
| **[二] RegTools** | junction/变异剪接关联 | B、R/G；cis 分析另需 V | BED12 junction 或 cis TSV | 不涉及 | C（WSL2；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【互补】，为 `pVACsplice` 上游 | 【红线一 MIT】无；官方：`griffithlab/regtools` | 否（当前缺 BAM/R/G） | Phase 2 |
| **[二] IGV** | 可视核查 | B/索引、R、G | 可视 reads/junction | 不涉及 | B / E（Windows 桌面或离线；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【互补】 | 【红线一 MIT】无；官方：`igvteam/igv` | 否（当前缺 BAM/R/G） | Phase 2 |
| **[二] rmats2sashimiplot** | rMATS 事件可视化 | rMATS 事件 T、B/索引及 G | sashimi 图 | 不涉及 | C（WSL2；GPLv2+ 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【互补】 | 【红线二 GPLv2 (or later)】【许可待核查项：需核对上游版本 LICENSE】确认是否为 GPLv2+（GPLv2-only 与 AGPL-3.0 不兼容）；官方：`Xinglab/rmats2sashimiplot` | 否（当前缺 BAM/GTF 及真实 rMATS 表） | Phase 2 |
| **[二] ggsashimi** | 连接可视化 | B/索引、区域、G | sashimi 图 | 不涉及 | C（WSL2，未在 SG_T4 单列） | 与现有 rMATS/IEDB/ESM2 不重复；与 `IGV`/`rmats2sashimiplot`【可替代】 | 【许可待核查项：SG_T3 未单列，接入前需核查上游 LICENSE】 | 否（当前缺 BAM/GTF） | Phase 2 |
| **[三] SPLICIFY / matsToFasta** | rMATS 事件翻译候选 | 历史版 rMATS 事件表、R；相关流程 G/配置 | BED、核酸及三框翻译蛋白 FASTA | 不涉及 | C / E（若核实受限则仅 BYOB） | **与现有 `orf_builder`+`neoantigen.py` 功能重叠**（rMATS→序列）；与 `splice2neo`【互补】 | 【红线三保守判定 Academic-NonCommercial】【许可待核查项：需核对上游版本 LICENSE】`NKI-TGO/SPLICIFY` 未声明标准商用条款 | 否（缺 R/G，且仓库陈旧、仅三框翻译、许可不明） | 第四类：暂不推荐接入 |
| **[三] splice2neo** | 剪接连接、CDS 与候选肽 | 支持工具的 junction 数据、R/G 及可选变异预测 | 标准化连接、转录本/CDS/肽注释 | 不涉及 | C / E（MIT；非原生 rMATS 需坐标适配） | 与现有 `orf_builder`（仅 Ensembl/本地简单重组）功能部分重叠；与 `rMATS`【互补】 | 【红线一 MIT】【许可待核查项：需核对上游版本 LICENSE】核查 R/Bioconductor 上游依赖传递义务；官方：`TRON-Bioinformatics/splice2neo` | 否（当前缺 R/G 与适配输入） | Phase 2 |
| **[三] SplAdder + ImmunoPepper** | 图路径翻译 | SplAdder 图、B/BAI、G/R；可选 V | 路径蛋白/肽及表达信息 | 按预测器 | C / D（32 GiB 高内存；GPLv3+MIT 隔离） | 与现有 rMATS+`orf_builder` 功能相近；与 `rMATS`【交叉验证】 | 【红线二保守隔离】【许可待核查项：需核对上游版本 LICENSE】`ratschlab/immunopepper` 根目录 LICENSE 及外部非商用预测器依赖 | 否（缺 BAM/G/R，且 32 GiB 超本机 27.7 GiB 内存） | Phase 2（远端/结果导入） |
| **[三] gffread** | 转录本序列提取 | G、R | 转录本/CDS FASTA | 不涉及 | C（WSL2；MIT） | 与现有 Ensembl 在线拉取序列功能【可替代】（本地化替代）；辅助 `splice2neo` 等【互补】 | 【红线一 MIT】无；官方：`gpertea/gffread` | 否（当前缺 GTF 与参考基因组 FASTA） | Phase 2 |
| **[三] StringTie** | 组装转录本 | B、G | GTF、表达表 | 不涉及 | C（WSL2；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；辅助 rMATS/肽生成【互补】 | 【红线一 MIT】无；官方：`gpertea/stringtie` | 否（当前缺 RNA BAM/GTF） | Phase 2 |
| **[三] TransDecoder** | 预测 ORF | 转录本 FASTA | 候选 CDS/蛋白 FASTA | 不涉及 | C（WSL2；BSD-3-Clause） | 与现有 `orf_builder` 功能部分重叠（无参考注释时补全）；辅助序列翻译【互补】 | 【红线一 BSD-3-Clause】【许可待核查项：需核对上游版本 LICENSE】区分经典 Perl 版与 PyTransDecoder；官方：`TransDecoder/TransDecoder` | 否（当前缺转录本 FASTA） | Phase 2 |
| **[三] Biopython** | 序列操作 | FASTA/序列、注释数据 | 序列对象或 FASTA | 不涉及 | A（独立 Python 包；BSD-3-Clause） | 与现有自写 `translate`/FASTA 解析【互补】/【可替代】；非预测模型 | 【红线一 BSD-3-Clause（双轨）】无；官方：`biopython/biopython` | **是**（可立即接入，本地纯序列工具） | **第一类（Phase 1）** |
| **[三] bedtools** | 区间/序列操作 | BED/GFF、R | 区间或 FASTA | 不涉及 | C（WSL2；MIT v2.28+） | 与现有 rMATS/IEDB/ESM2 不重复；辅助区间操作【互补】 | 【红线一 MIT (v2.28+)】【许可待核查项：需核对上游版本 LICENSE】锁定 v2.28+ 避免早期 GPLv2；官方：`arq5x/bedtools2` | 否（当前缺 BED/GFF 与参考基因组 R） | Phase 2 |
| **[三] RegTools + pVACsplice** | 变异关联剪接候选肽 | cis-splice-effects TSV、VEP 注释 VCF、R、G、H | 转录本/蛋白 FASTA、候选和预测表 | I+II | C / D（32 GiB+可选 GPU；BSD-3-Clause 框架） | 与现有 rMATS 不重复（依赖 cis 变异）；与 `rMATS`【互补】，所选预测器与 IEDB 可能【底层模型重叠（禁重复计分）】 | 【红线一 BSD-3-Clause 本体】【许可待核查项：需核对上游版本 LICENSE】仅启用 MHCflurry 等宽松后端方可纯商用，严禁捆绑 DTU/IEDB；官方：`griffithlab/pVACtools` | 否（缺 BAM/R/G/VCF） | Phase 3 |
| **[四] Salmon** | 转录本定量 | Q、转录本 FASTA 索引及对应 G | quant.sf：TPM、估计 counts | 不涉及 | C（WSL2；GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复（补齐表达定量）；与 `kallisto`【可替代】、与 `rMATS`【互补】 | 【红线二 GPLv3】无；官方：`COMBINE-lab/salmon` | 否（当前缺 FASTQ/转录本索引/G） | Phase 2/3 |
| **[四] kallisto** | 转录本定量 | Q、转录本 FASTA 索引 | abundance.tsv 等 | 不涉及 | C / B（WSL2/Win；BSD-2-Clause） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Salmon`【可替代】 | 【红线一 BSD-2-Clause】【许可待核查项：需核对上游版本 LICENSE】核查 HDF5/zlib 等编译依赖声明；官方：`pachterlab/kallisto` | 否（当前缺 FASTQ/转录本索引） | Phase 2/3 |
| **[四] featureCounts** | 基因/外显子计数 | B、G | 计数矩阵及统计 | 不涉及 | C（WSL2；GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Salmon`【互补】、为 rMATS 上游支持 | 【红线二 GPLv3】无；官方：Subread (`ShiLab-Bioinformatics/subread`) | 否（当前缺 RNA BAM 与 GTF） | Phase 2 |
| **[四] StringTie（定量）** | 组装与丰度 | B、G | GTF、丰度表 | 不涉及 | C（WSL2；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Salmon`【交叉验证】 | 【红线一 MIT】无；官方：`gpertea/stringtie` | 否（当前缺 RNA BAM 与 GTF） | Phase 2 |
| **[四] IGV / samtools / RegTools（复核）** | 局部连接支持复核 | B/索引、R、G | 图、区域 reads 或 BED12 | 不涉及 | B / C / E | 与现有 rMATS/IEDB/ESM2 不重复；与 `rMATS`【互补】（同 BAM 非独立验证） | 同各自主条目（IGV/RegTools MIT；samtools MIT/BSD-3-Clause） | 否（当前缺 RNA BAM/R/G） | Phase 2 |
| **[五] arcasHLA** | RNA HLA 分型 | RNA B、配套 HLA 序列参考 | 等位基因与支持量 | I+II | C（WSL2；GPLv3 需 CLI 隔离） | 与现有 rMATS/IEDB/ESM2 不重复（产出 HLA 输入）；与 DNA 分型【交叉验证】 | 【红线二 GPLv3】无；另须遵守 IPD-IMGT/HLA CC BY-ND 条款；官方：`RabadanLab/arcasHLA` | 否（当前缺 RNA BAM） | Phase 2 |
| **[五] OptiType** | HLA 分型 | DNA/RNA Q 或 B、工具参考 | 等位基因结果 | HLA-I | C（WSL2；BSD-3-Clause） | 与现有 rMATS/IEDB/ESM2 不重复；与 `arcasHLA`【交叉验证】 | 【红线一 BSD-3-Clause】【许可待核查项：需核对上游版本 LICENSE】严禁打包商业 CPLEX/Gurobi，核查 ILP 求解器（CBC 为 EPL，GLPK 为 GPLv3）；官方：`FRED-2/OptiType` | 否（当前缺 FASTQ/BAM） | Phase 2 |
| **[五] HLA*LA** | 图参考 HLA 分型 | DNA B、HLA 图参考 | 等位基因结果 | I+II | C / D（需 32 GiB RAM；GPLv3 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `arcasHLA`【交叉验证】 | 【红线二 GPLv3】无；图参考须单独下载并核查 IMGT 条款；官方：`DiltheyLab/HLA-LA` | 否（缺 DNA BAM 且 32 GiB 超出本机 27.7 GiB 内存） | 第四类：暂不本机直跑（Phase 3 远端） |
| **[五] HLA-HD** | HLA 分型 | 配对 Q、HLA 参考数据库 | 等位基因结果 | I+II | C / D（BYOB 外部挂载；严禁内置） | 与现有 rMATS/IEDB/ESM2 不重复；与其他分型【交叉验证】 | 【红线三 Academic-NonCommercial / Proprietary】商用须与京都大学签约；官方：`w3.genome.med.kyoto-u.ac.jp/HLA-HD/` | 否（缺配对 FASTQ 且受京都大学学术许可限制） | 第四类：暂不内置（仅 BYOB） |
| **[五] IPD-IMGT/HLA** | HLA 参考 | 版本化下载 FASTA/注释 | 等位基因序列与命名 | I+II | E（离线库，项目 `ref_cache` 已有核苷酸 FASTA） | 与现有 IEDB/ESM2 不重复；与分型及 `mhcgnomes` 标准化【互补】 | 【CC BY-ND 4.0】【许可待核查项：需核对上游版本 LICENSE】确认 release 是否含受限序列，允许原样商用但**严禁分发衍生修改版**；官方：EMBL-EBI | 仅作只读参考核对（不能替代患者分型） | Phase 1/2 辅助参考 |
| **[五] mhcgnomes** | HLA 名称解析 | 名称字符串、版本化规则/参考 | 标准化名称 | I+II | A（独立 Python 包；Apache-2.0） | 与现有 `hla.py` 正则（仅接受 2-field A/B/C）【可替代】/增强；与 IPD 及预测器清单【互补】 | 【红线一 Apache-2.0】无；官方：`openvax/mhcgnomes` | **是**（可立即接入，解决 3/4-field 与多写法标准化） | **第一类（Phase 1）** |
| **[六] MHCflurry** | 结合/呈递 | P、H、模型权重；加工可选双侧翼 | BA、加工、呈递分 | HLA-I | A / C（隔离 Python 进程；Apache-2.0） | 与 IEDB 同模型版本【底层模型重叠（禁重复计分）】；与 `NetMHCpan`【可替代】；现有代码已有接口但未默认安装 | 【红线一 Apache-2.0】【许可待核查项：需核对上游版本 LICENSE】核查 `mhcflurry-downloads` 元数据与 IEDB 署名要求；官方：`openvax/mhcflurry` | **是**（可立即接入隔离进程，作为本地商用默认 MHC-I 引擎） | **第一类（Phase 1）** |
| **[六] NetMHCpan** | 结合/呈递 | P、H、版本化模型 | BA IC50/rank、EL score/rank | HLA-I | C / D（BYOB 挂载；严禁内置） | **与现有 IEDB 默认 `netmhcpan_el-4.1` 同版本【底层模型重叠（禁重复计分）】**；与 `MHCflurry`【可替代】 | 【红线三 Academic-NonCommercial / Proprietary】DTU 定制，严禁商用与再分发；官方：`health-software@dtu.dk` | 否（受 DTU 学术许可限制，仅支持用户 BYOB 挂载 + 免责声明） | 第二类（BYOB）/ 第四类（禁内置） |
| **[六] MixMHCpred** | 呈递 | P、H、模型 | score/rank | HLA-I | C / D（BYOB 挂载；严禁内置） | 与现有 IEDB/ESM2 不重复；与 `NetMHCpan` EL【可替代】/【交叉验证】 | 【红线三 Academic-NonCommercial / Proprietary】Ludwig 定制，严禁商用与分发；官方：`nbulgin@lcr.org` | 否（受 Ludwig 学术许可限制，仅支持用户 BYOB 挂载） | 第二类（BYOB）/ 第四类（禁内置） |
| **[六] BigMHC-EL** | 呈递 | P、H、权重 | EL score | HLA-I | C（BYOB 挂载；严禁内置） | 与 `BigMHC-IM` 模型关联；与现有 IEDB【互补】 | 【红线三 Academic-NonCommercial】JHU 定制，严禁任何商业用途；官方：`KarchinLab/bigmhc` | 否（受 JHU 学术许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[六] MHCnuggets-I** | 结合 | P、H、权重 | 预测亲和力 | HLA-I | C（BYOB 挂载；严禁内置） | 与现有 IEDB/ESM2 不重复；与 BA 类【可替代】 | 【红线三 Academic-NonCommercial】【许可待核查项：需核对上游版本 LICENSE】注意 `setup.py` 误标 Apache，实际根目录为 JHU 非商业许可；官方：`KarchinLab/mhcnuggets` | 否（受 JHU 非商业许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[六] HLAthena** | 呈递 | P、H、模型 | 呈递 score/rank | HLA-I | D / E（仅学术 Web 门户或离线导入；严禁内置） | 与现有 IEDB/ESM2 不重复；与 EL 类【可替代】 | 【红线三 Academic-NonCommercial / Proprietary】【许可待核查项：需核对上游版本 LICENSE】无独立开源安装包；官方：`hlathena.tools` | 否（无独立开源包，仅支持合法结果导入） | 第四类：暂不内置（仅结果导入） |
| **[六] CapHLA** | 结合/呈递 | P、H、模型 | 预测 score | HLA-I | C（WSL2；源码 MIT，数据受限） | 与现有 IEDB/ESM2 不重复；与 BA/EL 类【互补】或【交叉验证】 | 【红线一源码 MIT / 论文数据 CC BY-NC 4.0】【许可待核查项：需核对上游版本 LICENSE】须核对预训练权重是否受 CC BY-NC 4.0 约束；官方：`changyunjian/CapHLA` | 否（权重商用条款待核查，且需对齐 H/P 输入） | 第二类（待权重核查后） |
| **[七] NetMHCIIpan** | II 类结合/呈递 | P、H、模型 | BA/EL score、rank、结合核心 | HLA-II | C / D（BYOB 挂载；严禁内置） | **与现有 IEDB 默认 `netmhciipan_el-4.1` 同版本【底层模型重叠（禁重复计分）】** | 【红线三 Academic-NonCommercial / Proprietary】DTU 定制，严禁商用与再分发；官方：`health-software@dtu.dk` | 否（受 DTU 学术许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[七] MixMHC2pred** | II 类呈递 | P、H、模型 | score/rank、结合核心 | HLA-II | C / D（BYOB 挂载；严禁内置） | 与现有 IEDB/ESM2 不重复（ESM2 无 HLA-II）；与 `NetMHCIIpan` EL【交叉验证】 | 【红线三 Academic-NonCommercial / Proprietary】Ludwig 定制，严禁商用与分发；官方：`nbulgin@lcr.org` | 否（受 Ludwig 学术许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[七] MHCnuggets-II** | II 类结合 | P、H、权重 | 亲和力预测 | HLA-II | C（BYOB 挂载；严禁内置） | 与现有 IEDB/ESM2 不重复；与 II 类 BA【可替代】 | 【红线三 Academic-NonCommercial】【许可待核查项：需核对上游版本 LICENSE】JHU 非商业许可（同 I 类）；官方：`KarchinLab/mhcnuggets` | 否（受 JHU 非商业许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[八] MHCflurry 加工/呈递** | 加工与综合呈递 | P、权重；加工可选双侧翼；呈递另需 H | processing/presentation score | HLA-I | A / C（隔离进程；Apache-2.0） | 与同工具 BA/EL【底层模型重叠（禁重复计分）】（呈递已含 BA 与加工） | 【红线一 Apache-2.0】【许可待核查项：需核对上游版本 LICENSE】同 MHCflurry | **是**（与 MHCflurry 同步接入，须标明 `flank_mode` 且禁三次计权） | **第一类（Phase 1）** |
| **[八] NetChop** | 蛋白酶体切割 | 完整上下文蛋白 FASTA/序列 | 逐位点切割分 | 不涉及 | C / D（BYOB 挂载；严禁内置） | **与 IEDB 加工流程中同版 NetChop【底层模型重叠（禁重复计分）】** | 【红线三 Academic-NonCommercial / Proprietary】DTU 定制，严禁商用与再分发；官方：`health-software@dtu.dk` | 否（受 DTU 学术许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[八] NetMHCstabpan** | pMHC 稳定性 | P、H、模型 | 稳定性/半衰期预测及 rank | HLA-I | C / D（BYOB 挂载；严禁内置） | **与 IEDB 可选 `netmhcstabpan-1.0` 同版【底层模型重叠（禁重复计分）】**；与 BA【互补】 | 【红线三 Academic-NonCommercial / Proprietary】DTU 定制，严禁商用与再分发；官方：`health-software@dtu.dk` | 否（受 DTU 学术许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[八] BigMHC-IM** | 免疫原性排序 | P、H、模型 | IM score | HLA-I | C（BYOB 挂载；严禁内置） | 现有远端 ESM2 服务已集成 `bigmhc_im`（**商业版须剥离**）；与 `BigMHC-EL` 模型关联 | 【红线三 Academic-NonCommercial】JHU 定制，严禁商业使用；官方：`KarchinLab/bigmhc` | 否（受 JHU 非商业许可限制，商业模式禁用，仅学术 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[八] PRIME** | 免疫原性排序 | P、H、模型 | score/rank | HLA-I | C / D（BYOB 挂载；严禁内置） | 与现有 ESM2 不重复；与 `MixMHCpred` 家族可能关联【需查证】 | 【红线三 Academic-NonCommercial / Proprietary】Ludwig 定制，严禁商用与分发；官方：`nbulgin@lcr.org` | 否（受 Ludwig 学术许可限制，仅 BYOB） | 第二类（BYOB）/ 第四类（禁内置） |
| **[八] DeepImmuno** | 免疫原性排序 | P、H 及模型 | score | HLA-I | C（WSL2；MIT，需核查权重） | 与现有 ESM2/IEDB 免疫原性方法【互补】（训练集可能重叠） | 【红线一 MIT】【许可待核查项：需核对上游版本 LICENSE】区分 `frankligy/DeepImmuno` 与社区 fork，核查权重分发条款 | 否（权重/实现清单及域外性能待实测，且需 H/P） | 第二类（待核查后 BYOB/挂载） |
| **[八] IEDB Class I Immunogenicity** | 肽免疫原性排序 | 肽序列、屏蔽位点设置 | score | HLA-I（仅 9-mer 经过验证） | D / C（在线 API 或本地独立包） | **与现有本地 `properties.py` Calis 2013 公式【底层模型重叠（禁重复计分）】** | 【红线三本地包受限】IEDB 独立包受 Non-Profit OSL 3.0 约束；Web API 受出境门禁约束 | 现有本地 `properties.py` 已实现同原理 Calis 公式，无需重复调用公网 | 仅保留本地标明（禁重复计分） |
| **[八] TLimmuno2** | II 类免疫原性排序 | 肽/HLA 字符串或 CSV、模型 | score | HLA-II（DRB 等位基因） | C / D（核实前按保守隔离；未在现有项目接入） | 与现有 ESM2（无 HLA-II）不重复；与 II 类呈递【互补】 | 【红线三保守判定 Academic-NonCommercial】【许可待核查项：需核对上游版本 LICENSE】核查 `XSLiuLab/TLimmuno2` 仓库 LICENSE 与权重商用边界 | 否（商用许可与权重边界待核实） | 第四类（核实前暂不内置） |
| **[九] 参考蛋白组精确匹配** | 正常序列排查 | 候选肽 FASTA、版本化参考蛋白 FASTA | 完全匹配及来源 | 不涉及 | A / E（本地精确检索；现有 `filters.py` 已有框架） | **现有 `filters.py` 已实现（但未内置参考蛋白）**；与 `BLASTP`【互补】 | 取决于所挂参考库（UniProt CC BY 4.0 / GENCODE 开放） | **是**（可立即接入，配合外挂 UniProt/GENCODE 蛋白组 FASTA） | **第一类（Phase 1）** |
| **[九] BLASTP (BLAST+)** | 近似自身相似性 | 肽/蛋白 FASTA、版本化蛋白数据库 | 命中、比对分、E 值 | 不涉及 | B / C（Windows/WSL2；Public Domain） | 与现有精确匹配不重复（补齐错配/同源排查）；与精确匹配【互补】 | 【红线一 Public Domain】无；官方：NCBI BLAST+ | **是**（可立即接入本地，短肽参数需实测） | **第一类（Phase 1）** |
| **[九] UniProt** | 蛋白参考 | 版本化 FASTA/注释 | 蛋白序列与注释 | 不涉及 | E / A（外挂参考库；CC BY 4.0） | 与现有默认流程不重复（`brca_30pairs_results` 仅有未跟踪缓存）；与 GENCODE/匹配【互补】 | 【红线一 CC BY 4.0】无（必须保留署名与版本号）；官方：`uniprot.org` | **是**（外挂本地版本化 FASTA 即可立即使用） | **第一类（Phase 1）** |
| **[九] GTEx** | 正常组织背景 | 版本化汇总表达/连接矩阵及组织元数据 | 组织表达/检出频率 | 不涉及 | E / A（仅公开摘要；严禁 dbGaP 个体级） | 与现有默认 UI 流程不重复（`neoantigen_evidence.py` 未接入）；与项目正常样本【互补】 | 【公开摘要 Open Access / dbGaP 受控】【许可待核查项：需核对上游版本 LICENSE】严禁打包 dbGaP phs000424 个体级数据；官方：`gtexportal.org` | 仅可外挂公开摘要表（项目当前无完整汇总库） | Phase 2（外挂公开汇总库） |
| **[九] Snaptron / recount3** | 正常连接背景 | 版本化 junction 查询结果/计数矩阵、assembly | 连接检出与覆盖摘要 | 不涉及 | E / D（未在 SG_T4 单列，建议离线汇总结果导入） | 与现有 rMATS/IEDB/ESM2 不重复；与 `GTEx`【交叉验证】（数据可能重叠） | 【许可待核查项：SG_T3 未单列，接入前需核查 Snaptron/recount3 公开数据条款】 | 否（当前无对应 assembly 本地索引/查询结果） | Phase 2 |
| **[九] 正常对照样本剪接数据** | 本队列正常背景 | 脱敏聚合 junction 计数、设计、G/R 版本 | 正常检出率与检测限 | 不涉及 | E（脱敏离线表导入） | 与现有流程不重复（现有仅衍生 JSON）；与 `GTEx`【互补】 | 【项目自有数据合规】须脱敏去标识，严禁含 PII/PHI 出境 | **结构化导入规范可 Phase 1 建表，真实运行待队列对照数据** | 第一类（导入模板）/ Phase 2（真实数据） |
| **[十] Mutect2** | 体细胞变异 | 肿瘤 B、R；可选正常 B/资源 VCF | VCF、统计 | 不涉及 | C / D（需 32 GiB RAM；BSD-3-Clause） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Strelka2`【交叉验证】 | 【红线一 BSD-3-Clause】无；官方：`broadinstitute/gatk` | 否（缺肿瘤/正常 BAM 与 R，且 32 GiB 超本机内存） | Phase 3（远端/结果导入） |
| **[十] Strelka2** | 体细胞变异 | 肿瘤/正常 B、R | VCF | 不涉及 | C（WSL2/远端，建议 32 GiB RAM；GPLv3 隔离） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Mutect2`【交叉验证】 | 【红线二 GPLv3】无；官方：`Illumina/strelka` | 否（缺肿瘤/正常 BAM 与 R，且 32 GiB 超本机内存） | Phase 3 |
| **[十] VEP** | 变异后果注释 | V、对应版本 cache/R | 注释 VCF/TSV | 不涉及 | C（WSL2；Apache-2.0） | 与现有 rMATS/IEDB/ESM2 不重复；与 `SnpEff`【可替代】、为 `pVACseq` 上游 | 【红线一 Apache-2.0】【许可待核查项：需核对上游版本 LICENSE】严禁未经核查启用含非商业限制的第三方插件（CADD/dbNSFP/SpliceAI）；官方：`Ensembl/ensembl-vep` | 否（当前缺 VCF 与 VEP cache） | Phase 3 |
| **[十] SnpEff** | 变异注释 | V、版本化数据库 | 注释 VCF | 不涉及 | B / C（Windows/WSL2；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `VEP`【可替代】 | 【红线一 MIT（旧版含 LGPLv3）】【许可待核查项：需核对上游版本 LICENSE】锁定官方 MIT 发行版，注意第三方库许可；官方：`pcingola/SnpEff` | 否（当前缺 VCF 与数据库） | Phase 3 |
| **[十] pVACseq** | 变异肽排序 | VEP 注释 VCF、H、预测器 | 候选表与预测分 | I+II | C（WSL2，32 GiB；BSD-3-Clause 本体） | 与现有 rMATS 不重复（非剪接直接输入器）；与 `pVACsplice`【互补】，预测器与 IEDB 可能【底层模型重叠（禁重复计分）】 | 【红线一 BSD-3-Clause 本体】严禁捆绑 DTU/IEDB 非商用后端（见 pVACtools）；官方：`griffithlab/pVACtools` | 否（缺 VEP 注释 VCF） | Phase 3 |
| **[十] STAR-Fusion** | 融合检测 | RNA Q 或规定格式 STAR 输出、参考库 | 融合 TSV | 不涉及 | C / D（32+ GiB RAM；BSD-3-Clause） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Arriba`【交叉验证】 | 【红线一 BSD-3-Clause】无（注意依赖 STAR/samtools 许可）；官方：`STAR-Fusion/STAR-Fusion` | 否（缺 RNA FASTQ/STAR 输出且 32+ GiB 超本机内存） | Phase 3（远端） |
| **[十] Arriba** | 融合检测 | STAR B、R/G 等参考 | 融合 TSV | 不涉及 | C（WSL2，32 GiB；MIT/GPLv3 双轨） | 与现有 rMATS/IEDB/ESM2 不重复；与 `STAR-Fusion`【交叉验证】 | 【红线一选用 MIT 轨道】【许可待核查项：需核对上游版本 LICENSE】明确文档声明选用 MIT；官方：`suhrig/arriba` | 否（缺 STAR BAM/R/G 且 32 GiB 超内存） | Phase 3 |
| **[十] pVACfuse** | 融合肽排序 | 支持的融合 TSV/蛋白序列、H、预测器 | 候选表 | I+II | C（WSL2，32 GiB；BSD-3-Clause 本体） | 与现有 rMATS/IEDB/ESM2 不重复；与 `pVACseq`/`pVACsplice`【互补】 | 【红线一 BSD-3-Clause 本体】同 pVACtools（仅限宽松后端） | 否（缺融合 TSV） | Phase 3 |
| **[十] RegTools + pVACsplice（变异类）** | 变异相关剪接肽 | cis TSV、VEP 注释 V、R/G、H | 候选肽和预测 | I+II | C（WSL2，32 GiB；MIT+BSD-3-Clause） | 与现有 rMATS【互补】（不能泛化非变异剪接）；预测器与 IEDB 可能【底层模型重叠（禁重复计分）】 | 同 RegTools + pVACtools（仅限宽松后端） | 否（缺 BAM/VCF/R/G） | Phase 3 |
| **[十] gnomAD** | 人群变异背景 | 版本化 VCF/频率表、匹配 assembly | 人群等位基因频率 | 不涉及 | E / C（外挂大数据；ODC-BY） | 与现有 rMATS/IEDB/ESM2 不重复；与 `dbSNP`【互补】 | 【红线一 ODC-BY】【许可待核查项：需核对上游版本 LICENSE】核查 v2/v3/v4 及 ExAC 子集条款，严禁尝试重识别个体；官方：`gnomad.broadinstitute.org` | 否（当前无 VCF 需过滤） | Phase 3 |
| **[十] dbSNP** | 已知变异标识 | 版本化 VCF、匹配 assembly | rsID/注释 | 不涉及 | E / C（外挂大数据；Public Domain） | 与现有 rMATS/IEDB/ESM2 不重复；与 `gnomAD`【互补】 | 【红线一 Public Domain】无；官方：NCBI dbSNP | 否（当前无 VCF 需过滤） | Phase 3 |
| **[十] Ensembl** | 基因组/转录本参考 | 版本化 R/G/注释 | 序列与注释 | 不涉及 | E（本地外挂）/ D（当前 `rest.ensembl.org` 默认在线） | **现有 `orf_builder` 已默认调用在线 REST API**；与 `GENCODE`【互补】 | 【红线一 Apache-2.0 / 开放使用】无（须署名并标注版本）；官方：`ensembl.org` | 本地参考未挂载；在线 REST 须改本地优先以符合出境红线 | Phase 1（改本地优先）/ Phase 2（挂载） |
| **[十] GENCODE** | 人类注释参考 | 版本化 GTF、转录本/蛋白 FASTA | 基因、转录本、CDS | 不涉及 | E（本地外挂，不内置 EXE） | 与现有 Ensembl 在线源【可替代】/【互补】（本地权威注释） | 【红线一开放无限制数据使用】无（须署名并声明版本）；官方：`gencodegenes.org` | 否（项目当前无本地 GTF/FASTA，须用户外挂） | Phase 2 |
| **[十一] FragPipe / MSFragger** | 质谱数据库检索 | 原始仪器谱图或 mzML、目标/诱饵蛋白 FASTA | PSM/肽/蛋白和 FDR | 不涉及 | B / C（BYOB 外部挂载，32 GiB；严禁内置） | 与现有 rMATS/IEDB/ESM2 不重复（实验质谱）；与 `Percolator`【互补】 | 【红线三 Academic-NonCommercial / Proprietary】严禁未授权商用与分发 MSFragger/IonQuant 二进制；授权：Fragmatics (`info@fragmatics.com`) | 否（缺质谱谱图且受商业授权限制） | 第三类（Phase 3 BYOB）/ 第四类（禁内置） |
| **[十一] Percolator** | PSM 重评分 | PSM 特征表 PIN、目标/诱饵标签 | 重评分及 q 值 | 不涉及 | C（WSL2；Apache-2.0） | 与现有 rMATS/IEDB/ESM2 不重复；与 `mokapot`【可替代】 | 【红线一 Apache-2.0】无；官方：`percolator/percolator` | 否（当前缺质谱 PIN 文件） | Phase 3 |
| **[十一] mokapot** | PSM 重评分 | PIN、目标/诱饵标签 | PSM/肽 q 值 | 不涉及 | A / C（Python/WSL2；Apache-2.0） | 与现有 rMATS/IEDB/ESM2 不重复；与 `Percolator`【可替代】 | 【红线一 Apache-2.0】无；官方：`wfondrie/mokapot` | 否（当前缺质谱 PIN 文件） | Phase 3 |
| **[十一] MhcVizPipe** | 免疫肽组 motif 分析 | 肽列表、H、相关预测器 | 基序、预测和可视化 | I+II | C（WSL2；MIT 本体） | 与现有 rMATS/IEDB/ESM2 不重复；与所调用预测器【底层模型重叠（禁重复计分）】 | 【红线一 MIT 本体】【许可待核查项：需核对上游版本 LICENSE】核查捆绑/调用的 NetMHCpan 等外部学术受限工具；官方：`CaronLab/MhcVizPipe` | 否（当前缺质谱免疫肽组列表） | Phase 3 |
| **[十一] Skyline** | 靶向质谱 | 谱库/标准、mzML 等谱图及目标肽 | 色谱峰和定量 | 不涉及 | B（Windows 本机 BYOB；含厂商私有 DLL） | 与现有 rMATS/IEDB/ESM2 不重复；与发现质谱【交叉验证】 | 【红线三合规隔离（Apache-2.0 本体 + 厂商私有 DLL）】【许可待核查项：需核对上游版本 LICENSE】严禁二次分发厂商 DLL，仅调用本机原装安装；官方：`skyline.ms` | 否（当前缺靶向质谱数据，且禁随包分发） | Phase 3（BYOB） |
| **[十一] IEDB 实验表位检索** | 检索已有证据 | 肽序列、HLA、物种、实验条件 | 实验记录 | I+II | D / E（公网 query-api 或本地静态词表） | **现有 `iedb.py:lookup_epitopes` 已部分接入**（及 `known_epitopes.tsv`）；与预测【互补】（训练数据可能重叠） | 【IEDB 开放查询条款】须署名 IEDB 并注明抓取日期与版本（区分实验表与 DTU 预测器）；外发受出境门禁管控 | **是**（可立即做本地词表检索+缓存去重；公网检索受合规门禁管控） | **第一类（Phase 1 缓存去重）** |
| **[十一] 实验结果导入** | 实验分层 | 脱敏实验 TSV：肽、HLA、方法、对照、结果和批次 | 实验记录与证据级别 | I+II | E（离线结构化导入） | 与现有配体组上传不重复（扩展为分维实验证据）；与预测【互补】 | 自定义规范（项目自有脱敏数据） | **是**（可立即建立标准导入接口与证据分层字段） | **第一类（Phase 1）** |
| **[十二] MiXCR** | TCR 序列重建 | 适用文库 Q/B、版本化 V(D)J 参考 | 克隆型 TSV | 不涉及 | B / C（BYOB 外部挂载；需激活密钥） | 与现有 rMATS/IEDB/ESM2 不重复；与 `TRUST4`【交叉验证】 | 【红线三 Academic-NonCommercial / Proprietary】需个人学术激活密钥，严禁内置密钥或商用；授权：MiLaboratories (`licensing@milaboratories.com`) | 否（缺 TCR 测序数据且受密钥/商业限制） | 第三类（Phase 3 BYOB）/ 第四类（禁内置） |
| **[十二] TRUST4** | RNA TCR 重建 | RNA Q/B、V(D)J 参考 | 克隆型/序列 | 不涉及 | C（WSL2；MIT 含 GPLv3 组件） | 与现有 rMATS/IEDB/ESM2 不重复；与 `MiXCR`【交叉验证】 | 【红线二 GPLv3 隔离】【许可待核查项：需核对上游版本 LICENSE】核查 `liulab-dfci/TRUST4` MIT/GPLv3 混合声明；官方：`liulab-dfci/TRUST4` | 否（当前缺 RNA FASTQ/BAM） | Phase 3 |
| **[十二] TCRMatch** | 已知 TCR 相似性 | TCR 序列与版本化已知 TCR 数据库 | 相似匹配及记录 | 不涉及 | C / D（AGPL-3.0 / Non-Profit OSL） | 与现有 rMATS/IEDB/ESM2 不重复；与 TCR 预测【互补】 | 【红线二/三】【许可待核查项：需核对上游版本 LICENSE】IEDB 独立版受 Non-Profit OSL 3.0 约束，GitHub 版为 AGPL-3.0；官方：`IEDB/TCRMatch` | 否（当前无患者 TCR 数据） | Phase 3 |
| **[十二] NetTCR** | TCR-pMHC 识别 | TCR 链、肽、模型；HLA 要求依版本 | 识别 score | I+II【按模型核验】 | C（BYOB 挂载；严禁内置） | 与现有 rMATS/IEDB/ESM2 不重复；与 `MixTCRpred`/`ERGO`【交叉验证】 | 【红线三 Academic-NonCommercial / Proprietary】DTU 定制，严禁商用与再分发权重；官方：`health-software@dtu.dk` | 否（无患者 TCR 数据时严禁运行输出患者特异识别，且受 DTU 限制） | Phase 3（BYOB）/ 第四类（无 TCR 禁跑） |
| **[十二] MixTCRpred** | TCR 识别 | TCR 序列、目标 pMHC/模型 | 识别 score | 按模型【需查证】 | C / D（BYOB 挂载；严禁内置） | 与现有 rMATS/IEDB/ESM2 不重复；与 `NetTCR`/`ERGO`【互补】 | 【红线三 Academic-NonCommercial / Proprietary】Ludwig 定制，严禁商用与分发；官方：`nbulgin@lcr.org` | 否（无患者 TCR 数据时严禁运行，且受 Ludwig 限制） | Phase 3（BYOB）/ 第四类（无 TCR 禁跑） |
| **[十二] ERGO (ERGO-II)** | TCR-肽识别 | TCR 序列、肽及选定模型 | 识别 score | 按模型 | C（WSL2；MIT） | 与现有 rMATS/IEDB/ESM2 不重复；与 `NetTCR`【交叉验证】 | 【红线一 MIT】【许可待核查项：需核对上游版本 LICENSE】核查 `IdoSpringer/ERGO-II` 预训练模型所用 VDJdb/McPAS-TCR 数据商用边界 | 否（无患者 TCR 数据时严禁运行输出患者特异识别） | Phase 3 / 第四类（无 TCR 禁跑） |
| **[十三] mhctools** | 统一预测器接口 | P/H、对应外部工具及模型 | 统一预测结果 | I+II | A / C（Apache-2.0 封装层） | 封装同一后端时与现有 IEDB/MHCflurry【底层模型重叠（禁重复计分）】 | 【红线一 Apache-2.0（仅封装层）】无；严禁连带打包 DTU 等受限底层工具；官方：`openvax/mhctools` | **是**（可立即接入作为开源预测器统一适配层） | **第一类（Phase 1）** |
| **[十三] 统一预测器适配协议（统一异步适配器框架）** | 模型调用、元数据与去重注册 | P/H、能力清单、版本/权重、上下文 | 标准化结构化结果 | I+II | A/B/C/D/E（自建待实现） | 与 `mhctools`【可替代】/【互补】（非独立模型，禁作独立投票） | 【自建模块】随宿主 `AGPL-3.0-only`；须内嵌 `ComplianceContract` 元数据门禁（SG_T3 §3.1） | **是**（可立即开发并接入 Phase 1） | **第一类（Phase 1 核心）** |

---

## 3. 项目四级准入划分清单

### 3.1 第一类：当前数据条件下可立即接入

| 工具 / 模块 | 接入前提 | 准入理由（依据 SG_T1～SG_T4） |
| :--- | :--- | :--- |
| **`mhcgnomes`** | `pip` 引入（Apache-2.0），保留 LICENSE/NOTICE；替换或增强 `hla.py` 正则 | 当前无需 BAM/FASTQ，可立即解决 HLA-I/II 2-field/3-field/4-field 与非标准命名解析；不判定预测器可用位点，需与预测器支持清单联动。 |
| **`Biopython`** | `pip` 引入（BSD-3-Clause），按需延迟导入 | 纯本地轻量序列工具，辅助 FASTA 读写与序列操作，不涉及样本外发。 |
| **本地 `MHCflurry`（含加工/呈递）** | **隔离 Python 进程/独立环境**部署（不打入主 EXE），声明 Apache-2.0 与 `flank_mode`，去重同源 IEDB/BA/EL 分数 | 当前唯一推荐的商用默认本地 MHC-I 预测器（Apache-2.0）；无网络外发，符合本地优先（Local-First）与人遗合规策略。 |
| **`mhctools` + 统一预测器适配协议** | 实现 `ComplianceContract` 合规契约与去重键（模型家族/版本/权重/端点/肽/HLA/侧翼）；仅封装宽松开源后端 | 统一调度本地与合规远程预测器，防止把包装器或同源模型（如 IEDB `netmhcpan_el-4.1` 与本地 NetMHCpan）重复计分。 |
| **参考蛋白组精确匹配 + 本地 `BLAST+` + `UniProt`** | 外挂版本化 `UniProt`（CC BY 4.0）等蛋白组 FASTA（不内置 EXE）；实测短肽 `BLASTP` 参数与阈值 | `BLAST+` 为 Public Domain 跨平台工具，`filters.py` 已有精确匹配框架；可立即补齐同源/错配自身肽排查。 |
| **IEDB 表位证据检索 + 结果缓存去重** | 优先查询本地静态词表与本地缓存；公网调用受 `EPITOPERANK_OFFLINE_MODE` 与人遗出境确认门禁管控 | 减少公网重复请求与 HTTP 403 封禁风险，明确标注检索日期/版本且不将文献命中混同于患者验证。 |
| **结构化表达 / 正常剪接 / 实验结果导入** | 定义脱敏 TSV 标准表头与证据分层字段（`PREDICTED` / `RNA_SUPPORTED` / `MS_IDENTIFIED` / `BINDING_MEASURED` / `T_CELL_RESPONSE_MEASURED` / `TCR_SPECIFICITY_MEASURED`） | 解决 `ingestion.py` 拒绝表达矩阵与 7 阶段工作流未接入 UI 的缺口，为 Phase 2/3 真实数据接入铺平接口。 |

### 3.2 第二类：需要 RNA BAM、参考基因组/GTF 或 HLA 数据后接入

1. **开源剪接、序列与定量工具（需本地参考基因组 FASTA `R`、GTF `G` 或 RNA `BAM`）**：
   - `gffread`（MIT）、`StringTie`（MIT）、`TransDecoder`（BSD-3-Clause）、`bedtools`（MIT v2.28+）、`splice2neo`（MIT，需 rMATS 坐标适配）、`GENCODE`/`Ensembl` 本地外挂（替代默认联网 `rest.ensembl.org`）：**前提**：具备对应 assembly 一致且校验和固定的本地 `R` 与 `G`。
   - `rmats2sashimiplot`（GPLv2+ 隔离）、`ggsashimi`（需核查 LICENSE）、`IGV`（MIT）、`RegTools`（MIT）：**前提**：具备坐标排序索引的 RNA `BAM` + `R` + `G`，用于连接支持度与 sashimi 可视化复核。
   - `Salmon`（GPLv3 隔离）、`kallisto`（BSD-2-Clause）、`featureCounts`（GPLv3 隔离）：**前提**：具备 `FASTQ`（Salmon/kallisto）或 `BAM`（featureCounts）与 `G`，补齐三级证据中的基因/转录本表达量。
   - `arcasHLA`（GPLv3 隔离，需 RNA `BAM` + IPD-IMGT/HLA）、`OptiType`（BSD-3-Clause，仅用开源 CBC/GLPK 求解器，需 RNA/DNA `FASTQ`/`BAM`）：**前提**：具备 RNA/DNA 测序数据，用于补全患者 HLA-I/II 分型。
   - `SUPPA2`（MIT）、`LeafCutter`（GPLv3 隔离）、`DEXSeq`（GPLv3 隔离）、`SplAdder`+`ImmunoPepper`（GPLv3/MIT 隔离，注意 32 GiB 高内存建议放远端或裁剪）：**前提**：具备 `BAM`/`G`/表达矩阵，用于与 `rMATS` 交叉验证。
   - `GTEx` 公开组织摘要与 `Snaptron/recount3`：**前提**：外挂公开汇总表（严禁 dbGaP 个体级受控数据），对齐 assembly 后接入正常背景检查。
2. **红线三 BYOB（Bring-Your-Own-Binary）学术非商业预测器**：
   - `NetMHCpan`、`NetMHCIIpan`、`NetChop`、`NetMHCstabpan`（DTU 定制）；`MixMHCpred`、`MixMHC2pred`、`PRIME`（Ludwig 定制）；`BigMHC (EL/IM)`、`MHCnuggets (I/II)`（JHU 定制）；以及待核查权重商用条款的 `DeepImmuno`（MIT）、`CapHLA`（MIT/CC BY-NC 4.0）。
   - **接入前提**：具备目标肽与标准化 `HLA`；用户自行向官方申请授权与下载并挂载本地路径/容器卷；**运行前强制勾选许可证免责声明**；商业/临床部署默认禁用。

### 3.3 第三类：需要 DNA 变异、质谱或 TCR 等额外数据后接入

1. **上游 RNA-seq 质控与比对（需原始 `FASTQ`）**：`FastQC`（GPLv3 隔离）、`fastp`（MIT）、`MultiQC`（GPLv3 隔离）、`HISAT2`（GPLv3 隔离）、`samtools`（MIT/BSD-3-Clause）、`RSeQC`（GPLv3 隔离）、`Whippet`（MIT）。
2. **体细胞变异与基因融合新抗原（需肿瘤/正常 DNA `BAM`、`VCF` 或融合输出）**：`Mutect2`（BSD-3-Clause）、`Strelka2`（GPLv3 隔离）、`VEP`（Apache-2.0，禁用非商业插件）、`SnpEff`（MIT）、`pVACseq`（BSD-3-Clause 本体，仅限宽松后端）、`STAR-Fusion`（BSD-3-Clause）、`Arriba`（MIT 轨道）、`pVACfuse`（BSD-3-Clause 本体）、`RegTools + pVACsplice`（需 cis 变异 `VCF`），辅以 `gnomAD`（ODC-BY）与 `dbSNP`（Public Domain）。
3. **免疫肽组与靶向质谱验证（需质谱原始谱图 / `mzML` / `PIN` 表）**：`FragPipe/MSFragger`（**红线三 BYOB**，严禁内置）、`Percolator`（Apache-2.0）、`mokapot`（Apache-2.0）、`MhcVizPipe`（MIT 本体，仅配宽松后端）、`Skyline`（**红线三合规隔离**，仅调用户本机原装 CLI，禁分发厂商私有 DLL）。
4. **TCR 重建与 TCR-pMHC 识别（需患者 TCR 测序 / 配对实验数据）**：`MiXCR`（**红线三 BYOB**，需个人激活密钥）、`TRUST4`（GPLv3 隔离）、`TCRMatch`（AGPL-3.0/Non-Profit OSL 隔离）、`NetTCR`（**红线三 DTU BYOB**）、`MixTCRpred`（**红线三 Ludwig BYOB**）、`ERGO`（MIT，需核查训练数据商用边界）。

### 3.4 第四类：暂不推荐直接内置或默认接入（附明确原因）

1. **所有红线三学术非商业软件（严禁内置分发，仅保留 BYOB 外部适配器）**：
   - 包括 DTU 全系列（`NetMHCpan`/`NetMHCIIpan`/`NetChop`/`NetMHCstabpan`/`NetTCR`）、Ludwig 全系列（`MixMHCpred`/`MixMHC2pred`/`PRIME`/`MixTCRpred`）、JHU 系列（`BigMHC-EL/IM`/`MHCnuggets-I/II`）、`MAJIQ`、`HLA-HD`、`FragPipe/MSFragger`、`MiXCR`、`Skyline`（厂商 DLL）、`IEDB local standalone tools`、`HLAthena`（无独立开源包）、`TLimmuno2`（商用边界未明）。**原因**：一票否决级法律与再分发违约风险（SG_T3 §1.1, §3.2）。
2. **>32 GiB 内存重型上游流程（不推荐桌面本机直跑）**：
   - 包括 `STAR`、`HLA*LA`、`STAR-Fusion`、`rMATS`、`MAJIQ`、`SplAdder`、`SplAdder+ImmunoPepper`、`RegTools+pVACsplice`、`Mutect2`、`Strelka2`、`pVACseq`/`pVACfuse`、`FragPipe`。**原因**：算力门槛 32 GiB+ 起步，超出本机 **27.7 GiB** 物理内存，且本机无独显 CUDA、Docker daemon 未启动；仅支持远端 Linux 服务器运行、WSL2 小规模裁剪实测或离线结果导入（SG_T4 §1–2）。
3. **`SPLICIFY / matsToFasta`**：
   - **原因**：仓库依赖陈旧、仅做三框候选序列枚举（非真实相位与 CDS，且与当前 `rMATS-turbo` JC/JCEC 兼容性待实测），且未声明明确 OSI 商业开源许可（SG_T2 §2, SG_T3 §1.2）。
4. **无患者 TCR 数据时的 TCR-pMHC 预测工具（`NetTCR`、`MixTCRpred`、`ERGO`、`TCRMatch`）**：
   - **原因**：SG_T2 红线七明确规定：无经核实的患者 TCR 序列与匹配实验时，严禁运行 TCR-pMHC 预测并输出 `patient_specific_TCR_recognition=true` 或患者特异识别结论。

---

## 4. 分阶段实施计划与七条硬红线摘要

### 4.1 分阶段实施计划

#### Phase 1（当前数据下立即可干：核心链路补全 + 合规门禁 + EXE 去卡顿）
1. **rMATS → 候选肽溯源与移码补全**：
   - 规范化 `examples/demo_rmats/*.MATS.JC.txt`（补齐 `IncLevelDifference`/`shortES` 与真实坐标）；
   - 将 **6 项溯源元数据**（原始文件名/JC-JCEC/读数、染色体/链/坐标/`genome_build`/`gtf_version`、`transcript_id`/`frame_status`、`start_aa`/`junction_aa`、`origin_region`、多异构体歧义计数 `isoform_ambiguity_count` 与细分失败原因）贯通至 `splice_peptides.tsv` 与 `ranked_candidates.tsv`；
   - 在 `neoantigen.py:junction_peptides` 补齐**移码（frameshift）下游新序列区域**候选肽枚举，并与跨连接点肽显式区分标注。
2. **HLA 标准化、统一预测器注册去重与本地优先合规门禁**：
   - 接入 `mhcgnomes` 统一解析 HLA-I/II（兼容 3/4-field 与多写法），严格分离 HLA-I/II 排序与阈值；
   - 实现 `mhctools` / 统一预测器适配协议与 `ComplianceContract` 元数据门禁，建立去重键（模型家族/版本/权重/端点/肽/HLA/侧翼）严禁 IEDB/NetMHCpan/Calis/MHCflurry 同源重复计分；
   - **落实 SG_T3 4 项 P0 必改**：① 切断 `ingestion.py` 原始 `sample_ids` 与前 3 行外泄；② 默认 `predictor` 改为本地 `MHCflurry`（隔离进程）/`none`，新增全局离线总闸 `EPITOPERANK_OFFLINE_MODE=true`，`orf_builder.py` 改为本地参考优先并移除 `ProxyHandler({})`；③ 修复 `pipeline.py:849` 绕过 `predictor="none"` 漏洞并强制非本机端点使用 HTTPS；④ 商业模式禁用 `BigMHC-IM`，补充 `THIRD_PARTY_NOTICES.md`，公网部署强制 `EPITOPERANK_API_KEY`。
3. **分维证据展示与可解释排序**：
   - 建立本地结构化表达/正常背景/实验证据导入接口与 `PREDICTED` / `RNA_SUPPORTED` 等并列证据标签；各维打分（BA/EL/Processing/Stability/IM）分维展示，不把包装器或预测分直接等价于临床呈递/识别。
4. **EXE 去卡顿与打包安全修复（SG_T1 §5.1）**：
   - 默认改用 `--onedir` 便携目录分发（冷启动从 10–25 s 降至 ~2–3 s）；
   - 在 `desktop_ui.py` 实际调用 `_unhook_pywebview_network_filter(window)` 消除 WebView2 交互卡顿；
   - 剔除 `botocore`/`boto3`/`gevent`/`lxml` 等未用依赖并修复 `_highspy` 过滤 Bug；
   - 健康探测绕过系统代理（`ProxyHandler({})`），延迟 `migrate_legacy_storage()` 与 `pipeline` 导入，评估去除 67.47 MB / 5.8 s 冷导入的 `scipy` 依赖；
   - 前端大表（`pepRenderPredictionTable`、`renderNeoRankedTable`）分页与长耗时接口异步作业化；
   - **立即删除 `build.bat:45-48` 拷贝真实 `.env` 至 `dist\.env` 的行为**，仅复制 `.env.example`。

#### Phase 2（具备本地 FASTA/GTF + RNA BAM/表达/正常剪接基线后）
- 挂载版本锁定的本地 `GENCODE`/`Ensembl` FASTA 与 GTF，接入 `gffread`/`splice2neo`（经 rMATS 坐标适配）与 `StringTie`/`TransDecoder` 离线 ORF 重建；
- 在 WSL2（或远端）接入 `rmats2sashimiplot`/`ggsashimi`/`IGV` 与 `RegTools` 做局部连接复核；
- 接入 `Salmon`/`kallisto`/`featureCounts` 补齐基因与转录本三级表达证据，接入 `arcasHLA`/`OptiType` 补齐患者 HLA 分型；
- 引入 `SUPPA2`/`LeafCutter`/`DEXSeq`/`SplAdder+ImmunoPepper`（远端）与 `rMATS` 做跨工具坐标与事件交叉验证，并挂载 `GTEx` 公开汇总库/`Snaptron` 做正常背景过滤；
- 按需开放用户自备授权的红线三 BYOB 预测器挂载（强制免责声明）。

#### Phase 3（具备 DNA 变异、质谱或 TCR 等多组学数据后）
- 接入 `FastQC`/`fastp`/`MultiQC`/`HISAT2`/`samtools`/`RSeQC`（及远端 `STAR`）支持原始 FASTQ 上游分析；
- 接入 `Mutect2`/`Strelka2`/`VEP`/`SnpEff`/`pVACseq`、`STAR-Fusion`/`Arriba`/`pVACfuse`、`RegTools+pVACsplice` 与 `gnomAD`/`dbSNP`，统一多来源新抗原；
- 接入 `Percolator`/`mokapot`/`MhcVizPipe` 与 BYOB `FragPipe/MSFragger`/`Skyline` 支持质谱实验验证；
- 仅在具备经核实的患者 TCR 测序/实验数据时，按需接入 `TRUST4`/`TCRMatch`/`ERGO` 与 BYOB `MiXCR`/`NetTCR`/`MixTCRpred`。

---

### 4.2 七条方法学与合规硬红线摘要（摘自 SG_T2 §3 & SG_T3 §0/§2.3/§3）

1. **跨工具复核红线**：须记录 `assembly, reference_checksum, contig, strand, coordinate_system, donor, acceptor, event_type, junction_set, sample_design`；先统一坐标并校验参考与链方向，严禁按 `event_id` 一一匹配；不同 assembly 或边界冲突拒绝标为“已复核”；同一 BAM 重分析仅标相关证据，不作独立重复。
2. **六组溯源红线**：每条候选肽必须完整记录脱敏样本/队列、参考版本与校验和、事件与来源工具版本、转录本/CDS 锚点/相位/ORF、事件变更/肽坐标/侧翼/终止/NMD 状态、支持读数/表达/HLA/模型版本；未知值必须显式标注错误码（如 `UNMAPPED_EVENT`, `MULTIPLE_TRANSCRIPTS`, `FRAME_AMBIGUOUS`, `CDS_MISSING`, `HLA_UNRESOLVED` 等），禁止空白伪装或静默丢弃。
3. **三级证据红线**：严格分离保存 `gene_expression`、`transcript_expression` 与 `junction_support`；禁止把 gene TPM 填入 transcript TPM 或 junction reads；必须区分事件 PSI 与基因表达。
4. **HLA 双轨红线**：分型须记录分辨率、歧义与 `LOH_status`；HLA-I 与 HLA-II 分别保存、排序、设阈值与校准，禁止原始分混算；分辨率不足或后端不支持时不输出确定等位基因分。
5. **五维输入校验与去重红线**：BA、Processing、EL、Stability、Immunogenicity 须按能力表校验肽长、位点与 `flank_mode`（无侧翼不得标为有侧翼），缺失或不支持统一记 `NOT_RUN/UNSUPPORTED`；集成模型与组件（如 IEDB `netmhcpan_el-4.1` 与本地 NetMHCpan、MHCflurry presentation 与 BA/processing）同组去重，禁止重复计分；EL 不等于实验呈递，IM 不等于患者 TCR 识别。
6. **正常背景红线**：记录 `resource, release, assembly, processing, covered_tissues, detection_limit, status`；区分 `NOT_DETECTED_WITH_COVERAGE` 与 `INSUFFICIENT_COVERAGE`，无覆盖或低覆盖不得标阴性（未检出 ≠ 不存在），胸腺等关键组织覆盖须按版本核查。
7. **证据分层与数据/许可合规红线**：
   - `PREDICTED`、`RNA_SUPPORTED`、`MS_IDENTIFIED`、`BINDING_MEASURED`、`T_CELL_RESPONSE_MEASURED`、`TCR_SPECIFICITY_MEASURED` 并列记录，不可自动相互升级；无经核实患者 TCR 序列与匹配实验时，禁止 `patient_specific_TCR_recognition=true`。
   - **三类工程与人遗红线**：① 红线一宽松开源可集成（保留声明）；② 红线二 GPL/LGPL/AGPL 必须子进程 CLI 或容器隔离；③ 红线三学术非商业软件**严禁**提交进仓库或打入 EXE/镜像，仅限 BYOB 挂载 + 运行前免责声明。原始 FASTQ/BAM/VCF 与患者 PII/PHI 严禁出境；HLA 4 位分型、新抗原短肽与异常剪接坐标受《人类遗传资源管理条例》受控出境与 `EPITOPERANK_OFFLINE_MODE` 本地优先总闸门禁管控。
