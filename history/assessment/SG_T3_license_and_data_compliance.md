# SG_T3 候选生信工具许可证合规与人类遗传数据出境审计报告

- **审计对象**：`E:\SpliceGAIP_ESM2`（EpitopeRank，当前仓库声明许可证：`AGPL-3.0-only`，见 `LICENSE:1-2`、`pyproject.toml:11`）及一～十三类全量 74 项候选生信工具与参考数据库
- **审计角色**：安全与合规审计官（只读对抗审计，未修改任何源码、配置或数据文件）
- **审计日期**：2026-12-02
- **总体判定**：**有条件上线**（现有项目存在 3 项高危合规/数据出境缺陷与多项中危风险，详见第 2 节必改项清单；所有限制性学术工具须按第 3 节门禁规则隔离，严禁随仓库或 EXE 打包分发）

---

## 0. 三类工程红线总览（供架构与打包决策直接引用）

> **宿主项目许可证前置约束**：`E:\SpliceGAIP_ESM2` 自身采用 **AGPL-3.0-only**（`LICENSE:1-2`、`pyproject.toml:11`）。若未来对外提供 SaaS/网络推理服务，AGPL-3.0 触发网络交互开源义务；若未来计划闭源商业化，需全部贡献者重签 CLA/双轨授权，且任何 GPL/AGPL 组件均不可静态链接进闭源主程序。

| 工程红线等级 | 适用许可证范围 | 随 EXE / 镜像打包策略 | 工程集成方式 |
| :--- | :--- | :--- | :--- |
| **红线一：宽松开源可集成** | MIT、Apache-2.0、BSD-2/3-Clause、Public Domain、CC BY 4.0、ODC-BY | **允许**（须保留上游版权声明、LICENSE 与 NOTICE 文本） | 允许作为 Python 依赖导入、随容器/EXE 打包（注意第三方子组件传染，如 Skyline 含厂商私有 DLL、TRUST4 含 GPLv3 源码） |
| **红线二：GPL 需子进程/CLI 隔离** | GPLv2 / GPLv3 / LGPL / AGPL-3.0 | **需开源传染隔离**（随包分发二进制须同步提供对应版本源码及 GPL 声明；若项目未来商业闭源，**严禁** Python `import` 进程内链接） | 仅允许通过独立 CLI 子进程（`subprocess`）或独立容器调用，输入输出经文件/标准流交换；注意 **GPLv2-only 与 AGPL-3.0 不兼容**，不得混编入同一进程 |
| **红线三：仅学术免费禁重分发** | Academic-NonCommercial、Proprietary、DTU/Ludwig/JHU/UPenn/Kyoto/Fragmatics/MiLaboratories 定制许可 | **严禁**（严禁将二进制、源码、预训练权重或激活密钥提交进 Git 仓库、Docker 镜像或 Windows EXE 发布包） | 仅允许**用户自行向官方申请下载 → 本地路径/容器卷挂载 → 运行前显式勾选许可证免责声明**；商业/临床转化必须另行采购商业授权 |

---

## 1. 全量工具与数据库许可证核查表（一～十三类，共 74 项）

### 1.1 高风险学术限制与商业禁区重点点名

以下工具/套件在临床转化、商业化 SaaS 及 EXE 打包分发中具有**一票否决级法律风险**，严禁随包分发或未授权商用：

1. **DTU Health Tech 系列**（`NetMHCpan`、`NetMHCIIpan`、`NetChop`、`NetMHCstabpan`、`NetTCR`）：仅限学术/非营利机构单站点免费使用，**严禁再分发二进制或权重**，商业用途须联系 `health-software@dtu.dk` 购买授权。
2. **Ludwig / Gfeller 系列**（`MixMHCpred`、`MixMHC2pred`、`PRIME`、`MixTCRpred`）：学术非商业免费，任何营利性研发/临床检测/商业服务均须联系 Ludwig Institute（`nbulgin@lcr.org`）获取商业许可。
3. **KarchinLab / JHU 系列**（`BigMHC (EL/IM)`、`MHCnuggets (I/II)`）：**典型“元数据陷阱”**——`MHCnuggets` 的 `setup.py` 元数据曾标写 Apache 字样，但仓库根目录实际 `LICENSE` 为 **JHU 学术非商业软件许可**；`BigMHC` 同为 JHU 非商业许可。注：当前 `epitoperank/peptide/esm2_client.py:113-128` 远程服务已接入 `bigmhc_im`，商业部署前必须剥离或向 JHU 取得授权。
4. **MAJIQ（UPenn BioCiphers）**：双轨许可，学术版仅限非营利内部使用且禁向营利机构分发；商业版需经 UPenn PCI（`pciinfo@pci.upenn.edu`）付费授权且禁止再分发。
5. **HLA-HD（京都大学）**：仅学术非商业免费；商业实体仅可申请 6 个月评估许可，正式商用须与京都大学签约。
6. **FragPipe / MSFragger（密歇根大学 / Fragmatics, LLC）**：学术免费，任何企业/临床诊断/商业分析须向 Fragmatics（`info@fragmatics.com`）购买商业许可；MSFragger 权重与 JAR 严禁再分发。
7. **MiXCR（MiLaboratories Inc.）**：需个人学术激活密钥方可免费用于非营利学术研究；商业用途须向 `licensing@milaboratories.com` 购买商业许可。
8. **IEDB 捆绑预测器与本地镜像**：IEDB 公共 Web 服务对学术开放，但其**独立本地包/VM 镜像内嵌 DTU 算法（NetMHCpan/NetMHCIIpan 等）**，受 Non-Profit OSL 3.0 + DTU 学术条款双重约束，商业本地化部署须向 IEDB 及 DTU 分别获取授权。
9. **HLAthena（Broad / DFCI）**：无官方独立开源安装包，仅以公共 Web 服务形式面向学术界开放，严禁抓取模型权重再分发。

### 1.2 全量 74 项工具与数据库逐项核查表

| 工具/数据库名称 | 许可证类型（MIT/Apache-2.0/BSD/GPLv2-v3/LGPL/Academic-NonCommercial/Proprietary） | 可否随EXE打包再分发（允许/需开源传染隔离/严禁） | 商业与临床转化限制 | 许可待核查项与官方授权渠道 |
| :--- | :--- | :--- | :--- | :--- |
| FastQC | GPLv3 | 需开源传染隔离 | 允许商用，但再分发须履行 GPLv3 源码公开与同许可义务；建议仅 CLI 子进程调用 | 无重大歧义；官方：Babraham Bioinformatics (`s-andrews/FastQC`) |
| fastp | MIT | 允许 | 商业与临床友好，须保留原版权与 MIT 声明 | 无；官方：`OpenGene/fastp` |
| MultiQC | GPLv3 | 需开源传染隔离 | 允许商用，但 GPLv3 传染性要求与宿主隔离（CLI 调用） | 无；官方：`MultiQC/MultiQC` |
| STAR | MIT（v2.7+，早期版本曾为 GPLv3） | 允许 | v2.7+ MIT 商业友好；严禁混用早期 GPLv3 版本 | 【许可待核查项：需核对上游版本 LICENSE】，锁定 v2.7.10+ MIT 发行版；官方：`alexdobin/STAR` |
| HISAT2 | GPLv3 | 需开源传染隔离 | 允许商用，但须遵守 GPLv3 再分发条款，仅 CLI 隔离调用 | 无；官方：`DaehwanKimLab/hisat2` |
| samtools | MIT / BSD-3-Clause（htslib 混合） | 允许 | 商业友好，再分发须保留 MIT/BSD 版权声明 | 【许可待核查项：需核对上游版本 LICENSE】确认编译时未链接 GPL 扩展库（如部分可选加密/压缩库）；官方：`samtools/samtools` |
| RSeQC | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI 隔离并履行 GPLv3 源码义务 | 无；官方：`MonashBioinformaticsPlatform/RSeQC` / SourceForge |
| rMATS (rMATS-turbo) | GPLv3（历史版本含 GPLv2） | 需开源传染隔离 | 允许商用，但 GPLv3 传染性强，仅允许子进程/容器隔离调用 | 【许可待核查项：需核对上游版本 LICENSE】确认具体 release tag 为 GPLv3 而非 GPLv2-only；官方：`Xinglab/rmats-turbo` |
| **MAJIQ** | **Academic-NonCommercial / Proprietary（双轨）** | **严禁** | **严禁未授权商用与临床收费服务**；严禁二次分发安装包 | 商业授权渠道：UPenn PCI (`pciinfo@pci.upenn.edu`, CC `info@biociphers.org`)；学术注册：`majiq.biociphers.org` |
| LeafCutter | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI/R 子进程隔离并履行 GPLv3 义务 | 无；官方：`davidaknowles/leafcutter` |
| SUPPA2 | MIT | 允许 | 商业友好，保留 MIT 版权声明即可 | 无；官方：`comprna/SUPPA` |
| SplAdder | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI 隔离并遵守 GPLv3 | 【许可待核查项：需核对上游版本 LICENSE】确认 PyPI/GitHub 发行版最新 LICENSE 文本；官方：`ratschlab/spladder` |
| DEXSeq | GPLv3（Bioconductor R 包） | 需开源传染隔离 | 允许商用，须通过独立 R 子进程/容器隔离调用 | 无；官方：Bioconductor `DEXSeq` |
| Whippet | MIT | 允许 | 商业友好（基于 Julia 运行时，须一并核查依赖包许可） | 【许可待核查项：需核对上游版本 LICENSE】确认长期未维护分叉的兼容许可；官方：`timbitz/Whippet.jl` |
| RegTools | MIT | 允许 | 商业友好，保留版权声明 | 无；官方：`griffithlab/regtools` |
| IGV | MIT | 允许 | 商业友好，保留版权声明 | 无；官方：`igvteam/igv` |
| rmats2sashimiplot | GPLv2（or later） | 需开源传染隔离 | 允许商用，须 CLI 隔离并遵守 GPLv2+ 源码义务 | 【许可待核查项：需核对上游版本 LICENSE】确认打包版本是否为 GPLv2+（若为 GPLv2-only 则与 AGPL-3.0 不兼容）；官方：`Xinglab/rmats2sashimiplot` |
| SPLICIFY / matsToFasta | Academic-NonCommercial（未见明确 OSI 商业许可） | 严禁（核实前按保守红线处理） | 仓库缺少明确商业授权声明，商业/临床使用存在侵权风险 | 【许可待核查项：需核对上游版本 LICENSE】`NKI-TGO/SPLICIFY` 及 `matsToFasta` 未声明标准 MIT/Apache 商用条款，须联系作者确认 |
| splice2neo | MIT | 允许 | 商业友好（TRON-Bioinformatics 开源发布），保留 MIT 声明 | 【许可待核查项：需核对上游版本 LICENSE】核查其 R/Python 上游依赖（如部分 Bioconductor GPL 包）的传递义务；官方：`TRON-Bioinformatics/splice2neo` |
| ImmunoPepper | MIT / 开源（ETH Zurich） | 需开源传染隔离（核实前保守） | 核心代码开源，但部分配套流程依赖外部非商用预测器 | 【许可待核查项：需核对上游版本 LICENSE】核实 `ratschlab/immunopepper` 根目录具体 LICENSE 文件及版本差异 |
| gffread | MIT | 允许 | 商业友好，保留 MIT 声明 | 无；官方：`gpertea/gffread` |
| StringTie | MIT | 允许 | 商业友好，保留 MIT 声明 | 无；官方：`gpertea/stringtie` |
| TransDecoder | BSD-3-Clause（Broad 开源条款） | 允许 | 商业友好，保留 Broad Institute 版权声明 | 【许可待核查项：需核对上游版本 LICENSE】区分经典 Perl 版（Broad 定制 BSD）与 PyTransDecoder；官方：`TransDecoder/TransDecoder` |
| Biopython | BSD-3-Clause（双轨：Biopython License / BSD-3-Clause） | 允许 | 商业友好，选用 BSD-3-Clause 条款并保留声明 | 无；官方：`biopython/biopython` |
| bedtools | MIT（v2.28+，早期曾为 GPLv2） | 允许 | v2.28+ MIT 商业友好；严禁使用早期 GPLv2 版本 | 【许可待核查项：需核对上游版本 LICENSE】锁定 v2.28+ MIT 发行版；官方：`arq5x/bedtools2` |
| pVACtools (pVACsplice / pVACseq / pVACfuse) | BSD-3-Clause | 允许（仅限框架本体；**严禁捆绑其调用的 DTU/IEDB 非商用后端**） | 框架本身允许商用，但若调用 NetMHCpan/NetMHCIIpan 等受限预测器则受下游学术许可约束 | 【许可待核查项：需核对上游版本 LICENSE】仅启用 MHCflurry 等宽松后端方可纯商用；官方：`griffithlab/pVACtools` |
| Salmon | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI/容器隔离并履行 GPLv3 义务 | 无；官方：`COMBINE-lab/salmon` |
| kallisto | BSD-2-Clause | 允许 | 商业友好，保留 BSD-2-Clause 声明 | 【许可待核查项：需核对上游版本 LICENSE】核查编译依赖库（如 HDF5/zlib）声明；官方：`pachterlab/kallisto` |
| featureCounts (Subread) | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI 隔离并履行 GPLv3 源码义务 | 无；官方：Subread (`ShiLab-Bioinformatics/subread`) |
| arcasHLA | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI 隔离；另须遵守内置/挂载的 IPD-IMGT/HLA 数据库 CC BY-ND 条款 | 无；官方：`RabadanLab/arcasHLA` |
| OptiType | BSD-3-Clause | 允许（**注意求解器依赖**：严禁打包商业 CPLEX/Gurobi，仅可用开源 GLPK/CBC） | 本体允许商用，但若选 GPL 的 GLPK 求解器须做 CLI 隔离 | 【许可待核查项：需核对上游版本 LICENSE】核查所选 ILP 求解器（CBC 为 EPL，GLPK 为 GPLv3）；官方：`FRED-2/OptiType` |
| HLA*LA | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI/容器隔离；参考图数据库须单独下载并核查 IMGT 条款 | 无；官方：`DiltheyLab/HLA-LA` |
| **HLA-HD** | **Academic-NonCommercial / Proprietary** | **严禁** | **严禁未授权商用/临床使用**；商业实体仅可申请 6 个月评估许可 | 官方授权渠道：京都大学基因组医学中心 HLA-HD 官网（`w3.genome.med.kyoto-u.ac.jp/HLA-HD/`） |
| IPD-IMGT/HLA（数据库） | Creative Commons CC BY-ND 4.0（非代码数据许可） | 需合规声明（**允许原样商用与分发，严禁分发修改/衍生版**） | 允许商业使用但必须署名且**不得分发修改后的数据库衍生品**（NoDerivs） | 【许可待核查项：需核对上游版本 LICENSE】确认具体 release 数据文件是否含第三方受限序列；官方：EMBL-EBI IPD-IMGT/HLA |
| mhcgnomes | Apache-2.0 | 允许 | 商业友好，保留 Apache-2.0 LICENSE 与 NOTICE | 无；官方：`openvax/mhcgnomes` |
| MHCflurry | Apache-2.0 | 允许（**注意预训练权重体积与数据来源声明**） | 代码与官方发布模型均采用 Apache-2.0，当前唯一推荐的商用默认本地 MHC-I 预测器 | 【许可待核查项：需核对上游版本 LICENSE】核查所加载模型包（`mhcflurry-downloads`）的元数据与 IEDB 署名要求；官方：`openvax/mhcflurry` |
| **NetMHCpan** | **Academic-NonCommercial / Proprietary（DTU 定制）** | **严禁** | **严禁商业使用、严禁临床收费服务、严禁二次分发二进制/权重**，仅限单站点学术注册使用 | 官方授权渠道：DTU Health Tech（`health-software@dtu.dk`，`services.healthtech.dtu.dk`） |
| **MixMHCpred** | **Academic-NonCommercial / Proprietary（Ludwig 定制）** | **严禁** | **严禁商业与临床转化使用，严禁随包分发** | 官方授权渠道：Ludwig Institute for Cancer Research（`nbulgin@lcr.org`，`GfellerLab/MixMHCpred`） |
| **BigMHC (EL/IM)** | **Academic-NonCommercial（JHU 定制）** | **严禁** | **严禁任何商业用途（含商业咨询、商业研发、临床产品）**；仅允许非营利学术使用 | 官方授权渠道：Johns Hopkins University / KarchinLab（`KarchinLab/bigmhc` 根目录 LICENSE） |
| **MHCnuggets (I/II)** | **Academic-NonCommercial（JHU 定制；注意 setup.py 误标 Apache）** | **严禁** | **严禁未授权商用**；必须以仓库根目录 `LICENSE` 为准，不得轻信 `setup.py` 元数据 | 【许可待核查项：需核对上游版本 LICENSE】向 JHU 申请书面商业许可；官方：`KarchinLab/mhcnuggets` |
| **HLAthena** | **Academic-NonCommercial / Proprietary（Web 服务为主）** | **严禁** | 无官方独立开源安装包，仅限学术 Web 门户使用；商业化与本地化需向作者单独申请 | 【许可待核查项：需核对上游版本 LICENSE】官方：Broad Institute / DFCI（`hlathena.tools`） |
| CapHLA | MIT（源码）/ CC BY-NC 4.0（论文配套数据） | 允许（仅源码；**论文数据集禁商用**） | 代码本身 MIT 允许商用，但若复用论文 CC BY-NC 4.0 数据集/权重存在非商业限制风险 | 【许可待核查项：需核对上游版本 LICENSE】须核对预训练权重是否受论文 CC BY-NC 4.0 约束；官方：`changyunjian/CapHLA` |
| **NetMHCIIpan** | **Academic-NonCommercial / Proprietary（DTU 定制）** | **严禁** | **严禁商业使用与再分发**，仅限学术单站点注册使用 | 官方授权渠道：DTU Health Tech（`health-software@dtu.dk`） |
| **MixMHC2pred** | **Academic-NonCommercial / Proprietary（Ludwig 定制）** | **严禁** | **严禁商业与临床转化使用，严禁随包分发** | 官方授权渠道：Ludwig Institute（`nbulgin@lcr.org`，`GfellerLab/MixMHC2pred`） |
| **NetChop** | **Academic-NonCommercial / Proprietary（DTU 定制）** | **严禁** | **严禁商业使用与再分发** | 官方授权渠道：DTU Health Tech（`health-software@dtu.dk`） |
| **NetMHCstabpan** | **Academic-NonCommercial / Proprietary（DTU 定制）** | **严禁** | **严禁商业使用与再分发** | 官方授权渠道：DTU Health Tech（`health-software@dtu.dk`） |
| **PRIME** | **Academic-NonCommercial / Proprietary（Ludwig 定制）** | **严禁** | **严禁商业与临床转化使用，严禁随包分发** | 官方授权渠道：Ludwig Institute（`nbulgin@lcr.org`，`GfellerLab/PRIME`） |
| DeepImmuno | MIT | 允许（需核查训练数据/权重来源） | 仓库采用 MIT 许可，代码商业友好 | 【许可待核查项：需核对上游版本 LICENSE】区分 `frankligy/DeepImmuno`（MIT）与社区 fork `JEstabrook/DeepImmuno`（见 `software_catalog.py:335`），核查权重分发条款 |
| **IEDB (Web API & local tools)** | **Academic-NonCommercial / Non-Profit OSL 3.0 + DTU 捆绑限制** | **严禁（本地工具包/捆绑预测器严禁随包分发）** | 公共数据库查询免费且须署名；**本地预测包/VM 内含 NetMHCpan 等 DTU 工具，严禁未授权商用与再分发**；Web API 存在速率限制与**数据出境风险** | 【许可待核查项：需核对上游版本 LICENSE】本地商业部署须分别联系 IEDB 与 DTU (`health-software@dtu.dk`)；官方：`iedb.org` |
| TLimmuno2 | Academic-NonCommercial（未见标准 OSI 商用许可） | 严禁（核实前保守） | 上海科技大学开源发布供学术研究，未明示商业授权条款 | 【许可待核查项：需核对上游版本 LICENSE】核查 `XSLiuLab/TLimmuno2` 仓库 LICENSE 文件与权重商用边界 |
| BLAST+ | Public Domain（美国政府作品，NCBI） | 允许 | 商业与临床完全开放，无传染性，建议保留 NCBI 署名 | 无；官方：NCBI BLAST+ |
| UniProt（数据库） | Creative Commons CC BY 4.0 | 允许（须署名） | 允许商业使用、修改与再分发，必须给出 UniProt 署名与版本/下载日期 | 无；官方：`uniprot.org` |
| GTEx（数据库） | 公开摘要（Open Access / 须署名，部分受控级为 dbGaP DUC） | 允许（仅公开汇总统计量；**严禁打包 dbGaP 个体级受控数据**） | 公开组织表达中位数/汇总表可用于商用参考并须署名；**dbGaP 个体级基因型/RNA-seq 严禁商用再分发且受严格 DUC 约束** | 【许可待核查项：需核对上游版本 LICENSE】区分 GTEx Portal 公开摘要与 dbGaP phs000424 受控数据；官方：`gtexportal.org` |
| Mutect2 (GATK) | BSD-3-Clause | 允许 | 商业与临床友好，须保留 Broad Institute BSD-3-Clause 声明 | 无；官方：`broadinstitute/gatk` |
| Strelka2 | GPLv3 | 需开源传染隔离 | 允许商用，须 CLI/容器隔离并遵守 GPLv3 | 无；官方：`Illumina/strelka` |
| VEP (Ensembl VEP) | Apache-2.0 | 允许 | 商业友好，保留 Apache-2.0 声明；注意部分可选插件（如 CADD、dbNSFP、SpliceAI）有独立非商业限制 | 【许可待核查项：需核对上游版本 LICENSE】严禁未经核查启用含非商业限制的第三方 VEP 插件；官方：`Ensembl/ensembl-vep` |
| SnpEff | MIT（部分发行渠道历史标注 LGPLv3） | 允许（以官方 MIT 为准；若用旧版则按 LGPL 隔离） | MIT 商业友好；注意第三方注释库（如 dbNSFP）独立许可 | 【许可待核查项：需核对上游版本 LICENSE】锁定官方 MIT 发行版；官方：`pcingola/SnpEff` |
| STAR-Fusion | BSD-3-Clause | 允许 | 框架本身商业友好，须注意依赖工具（如 STAR、samtools）版本许可 | 无；官方：`STAR-Fusion/STAR-Fusion` |
| Arriba | MIT / GPLv3（双轨可选） | 允许（选用 MIT 轨道） | 选择 MIT 轨道即可商业友好使用，保留版权声明 | 【许可待核查项：需核对上游版本 LICENSE】明确文档声明选用 MIT 许可；官方：`suhrig/arriba` |
| gnomAD（数据库） | ODC-BY（开放数据署名许可，v3/v4 公开汇总） | 允许（须署名，且体积庞大建议外挂不进 EXE） | 允许商业使用与衍生分析，须遵守署名与**禁止尝试重识别个体**条款 | 【许可待核查项：需核对上游版本 LICENSE】核查不同版本（v2/v3/v4）及 ExAC 历史子集条款；官方：`gnomad.broadinstitute.org` |
| dbSNP（数据库） | Public Domain（NCBI） | 允许 | 商业与临床开放，建议保留 NCBI 版本引用 | 无；官方：NCBI dbSNP |
| Ensembl / GENCODE（数据库） | Apache-2.0 / 开放无限制数据使用（须署名） | 允许（参考 GTF/FASTA 建议本地外挂，不内置 EXE） | 允许商业使用与再分发，必须保留署名并声明参考基因组版本 | 无；官方：`ensembl.org` / `gencodegenes.org` |
| **FragPipe / MSFragger** | **Academic-NonCommercial / Proprietary** | **严禁** | **严禁未授权商业与临床诊断使用，严禁随包分发 MSFragger/IonQuant 二进制** | 官方授权渠道：Fragmatics, LLC（`info@fragmatics.com`，`nesvilab.org`） |
| Percolator | Apache-2.0 | 允许 | 商业与临床友好，保留 Apache-2.0 声明 | 无；官方：`percolator/percolator` |
| mokapot | Apache-2.0 | 允许 | 商业与临床友好，保留 Apache-2.0 声明 | 无；官方：`wfondrie/mokapot` |
| MhcVizPipe | MIT | 允许（**仅本体；其调用的 NetMHCpan/MixMHCpred 等外部引擎仍受学术限制**） | 本体 MIT 允许商用，但后端必须限定为宽松开源预测器 | 【许可待核查项：需核对上游版本 LICENSE】核查其捆绑或默认调用的预测工具清单；官方：`CaronLab/MhcVizPipe` |
| Skyline (ProteoWizard) | Apache-2.0（**含厂商私有 Raw 读取 DLL**） | 需合规隔离（**严禁未经厂商授权二次分发 Thermo/Bruker/Agilent 私有 DLL**） | 核心 Apache-2.0 允许商用，但原始质谱文件读取受质谱厂商 EULA 约束（仅限原装安装包） | 【许可待核查项：需核对上游版本 LICENSE】仅调用用户本机安装的 Skyline CLI 或开源 mzML 流程；官方：`skyline.ms` |
| **MiXCR** | **Academic-NonCommercial / Proprietary（需密钥激活）** | **严禁** | **严禁未授权商用与临床服务，严禁共享/内置激活密钥或二进制** | 官方授权渠道：MiLaboratories Inc.（`licensing@milaboratories.com`，`mixcr.com`） |
| TRUST4 | MIT（**含部分 GPLv3 源码组件**） | 需开源传染隔离 | 因部分组件涉及 GPLv3（如特定 htslib/外部源码），商用须按 GPLv3 隔离（CLI 子进程调用） | 【许可待核查项：需核对上游版本 LICENSE】核查 `liulab-dfci/TRUST4` 源码头部的 MIT/GPLv3 混合声明 |
| TCRMatch | AGPL-3.0 / Non-Profit OSL 3.0（IEDB 独立版） | 需开源传染隔离 / 严禁（若用 IEDB 非营利发行版） | IEDB 独立发行版受 Non-Profit OSL 3.0 约束；GitHub AGPL-3.0 版具强网络传染性 | 【许可待核查项：需核对上游版本 LICENSE】核查 `IEDB/TCRMatch` 商业可用性及配套 IEDB 参考表许可 |
| **NetTCR** | **Academic-NonCommercial / Proprietary（DTU 定制）** | **严禁** | **严禁商业使用与再分发模型权重** | 官方授权渠道：DTU Health Tech（`health-software@dtu.dk`，`mnielLab/NetTCR-2.2`） |
| **MixTCRpred** | **Academic-NonCommercial / Proprietary（Ludwig 定制）** | **严禁** | **严禁商业与临床转化使用，严禁随包分发** | 官方授权渠道：Ludwig Institute（`nbulgin@lcr.org`，`GfellerLab/MixTCRpred`） |
| ERGO (ERGO-II) | MIT | 允许（须核查训练数据与权重合规） | 代码采用 MIT，商业友好 | 【许可待核查项：需核对上游版本 LICENSE】核查 `IdoSpringer/ERGO-II` 预训练模型所用的 VDJdb/McPAS-TCR 数据商用边界 |
| mhctools | Apache-2.0 | 允许（**仅封装层；严禁连带打包 DTU 等受限底层工具**） | 封装层 Apache-2.0 允许商用，但实际后端必须限定为 MHCflurry 等宽松许可工具 | 无；官方：`openvax/mhctools` |

---

## 2. 现有项目（`E:\SpliceGAIP_ESM2`）合规审计实查

### 2.1 对外 HTTP/HTTPS 网络调用全量代码级清单

经全仓库静态扫描与调用链追踪，`E:\SpliceGAIP_ESM2` 当前不存在直接上传原始测序数据（FASTQ/BAM）的接口，但存在 **10 类对外网络传输路径**，其中多条路径**默认开启**且直连境外服务器：

| 序号 | 模块与精确位置（`文件:行号`） | 目标端点与归属地 | 实际外发字段 | 默认状态与开关 | 人类遗传资源/隐私风险判定 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | `epitoperank/peptide/iedb.py:36-37,370-376,419-425,488-495,558-564,599-602`；调用入口 `epitoperank/peptide/pipeline.py:86,887` | `https://tools-cluster-interface.iedb.org/tools_api/` 与 `https://query-api.iedb.org/`（**美国**，LJI） | 候选新抗原短肽序列（FASTA 匿名头 `>p1`，无样本 ID/基因名）+ **患者 4 位精度 HLA-I/II 分型** | **默认开启**（`PeptideOptions.predictor = "iedb"`，即使本机已装 MHCflurry 也不优先走本地） | **高危**：患者 HLA 分型 + 肿瘤特异剪接衍生新肽序列属于人类遗传资源衍生信息，默认无提示直传境外 |
| 2 | `epitoperank/data/ingestion.py:62,1926-1930,1991,2034-2038,2090-2097`；配置文件 `config/config.yaml:15,26`、`epitoperank/llm/envfile.py:26-54` | 用户配置的 `MODEL_API_BASE_URL`（支持 **OpenAI 美国**、DeepSeek、Moonshot、DashScope 等第三方云模型） | **原始 `sample_ids` 列表**（`ingestion.py:1928`）+ 上传表格的**全部列名与前 3 行原始数据**（`SAMPLE_ROWS = 3`）；以及 `llm/tasks.py:76-127` 中的 `query`、数据集名、分组名、候选基因与 ΔPSI/FDR | 配置 `MODEL_API_KEY` 后**默认全功能开启**（`features: all` 包含 `ingest`） | **高危**：若临床表格含患者姓名/住院号/样本编号，样本身份信息（PII/PHI）直接外泄至第三方/境外大模型 |
| 3 | `epitoperank/splicing/orf_builder.py:12,52,80,144-146,170-173` | `https://rest.ensembl.org`（**英国/欧盟**，EMBL-EBI）；且第 80 行显式 `ProxyHandler({})` 绕过系统代理 | 患者剪接事件的**精确基因组坐标区间**（`chrom:start-end`） | **默认在线**（`ensembl` 为默认参考源，本地 GTF+FASTA 非默认） | **高危**：批量患者异常剪接基因组坐标默认出境；且绕过企业合规代理不利于外发审计 |
| 4 | `epitoperank/peptide/esm2_client.py:110,177-217`；调用入口 `epitoperank/peptide/pipeline.py:560,900` | `EPITOPERANK_ESM2_URL`（示例见 `web_ui.py:1249`、`.env.example:80`：`*.trycloudflare.com` 或自建服务） | 候选短肽 `peptide`、野生型 `wt_peptide`、`allele`（HLA-I）、`affinity_nm`、`stability_hours`、`rna_tpm`（表达量）、`ccf`（肿瘤细胞分数） | 配置 URL 后自动调用；未强制 HTTPS；经 Cloudflare 隧道时 TLS 在境外/第三方 CDN 终结 | **中高危**：携带 HLA + 候选肽 + 肿瘤 CCF/表达量，若经 Cloudflare 公共隧道或境外节点中转，构成事实出境与第三方过境风险 |
| 5 | `epitoperank/peptide/remote_predictor.py:197-212,252`；调用入口 `epitoperank/peptide/pipeline.py:628,849` | `EPITOPERANK_REMOTE_PREDICTORS` / `EPITOPERANK_REMOTE_<TOOL>_URL`（自建远程预测器网关） | `tool`、`peptides`（最多 2000 条）、`alleles`（HLA 列表）、`mhc_class` | **逻辑缺陷**：`pipeline.py:849` 在检查 `options.predictor != "none"` **之前**无条件执行，即使选 `none`（离线模式）仍外发 | **高危（开关绕过）**：离线模式未能阻断远程预测器外发；且未强制 HTTPS，明文 HTTP 泄露 `X-API-Key` 与数据 |
| 6 | `epitoperank/results_export.py:208-256`；API 入口 `epitoperank/api/app.py:613-635` | `EPITOPERANK_CLOUD_URL`（`POST` 上传完整成果 ZIP） | 完整成果包 ZIP（`report.html`、`report.pdf`、`figures/`、`neoantigen_results/`、项目名与编号） | 配置 URL 后用户触发上传；无强制 HTTPS、无脱敏检查 | **中危**：成果包若含未脱敏项目名/样本统计/新抗原表，可能经明文 HTTP 上传至未审计目标 |
| 7 | `epitoperank/integrations/enrichr.py:87-96`、`mygene_client.py:57-63`、`bioservices_client.py:70,142` | MaayanLab Enrichr（美国）、MyGene.info（美国）、Ensembl（英国）、UniProt（欧盟）、KEGG（日本）、Reactome | 候选差异剪接基因符号列表（`gene_list` / `background`） | `config/config.yaml:109,119` 默认 `skills.enabled: true`、`allow_network: true` | **中危**：纯基因符号列表不直接识别个体，但批量患者特征基因集默认外发境外需受总开关控制 |
| 8 | `epitoperank/skills/gene_annotation.py:170,292`、`literature_search.py:220,242,278,322,371`、`pathway_enrichment.py:177,278,368,399,498`、`splice_interpretation.py:276,381,455`、`knowledge/literature_rag.py:30`、`knowledge/pubmed.py:50` | NCBI E-utilities/PubMed（美国）、EuropePMC（英国）、Semantic Scholar（美国）、ClinicalTrials.gov（美国）、UniProt、KEGG、MyGene | 基因名、剪接类型、用户检索关键词 | 默认开启（仅 `EPITOPERANK_ENABLE_PUBMED=false` 可单关 PubMed，未统一收敛） | **低～中危**：若用户在检索词中输入疾病/患者备注，可能随查询词外发 |
| 9 | `epitoperank/web_fetch.py:14-29,43-46,84-93` | 14 个默认白名单境外生信域名；若设 `EPITOPERANK_WEB_FETCH_ALLOW_ALL=true` 则放开任意域名 | Agent 构造的任意 HTTP/HTTPS GET 请求 URL | `agent.allow_network: true` 默认开启 | **中危（Agent 提示注入放大）**：若外部文献/表格内容触发 LLM 提示注入，且开启 `ALLOW_ALL` 或借助白名单 URL 参数，存在 SSRF / 数据外带风险 |
| 10 | `epitoperank/api/app.py:233,308`；部署脚本 `deploy/scripts/deploy-to-123.255.66.81.sh:130` | 本机/服务器 HTTP 8800 端口 | 全部项目数据、上传文件、配置与报告 | `EPITOPERANK_API_KEY` 未设置时**完全免鉴权**；部署脚本以明文 HTTP 暴露公网 IP:8800 | **中危（权限与暴露面）**：公网无鉴权 HTTP 服务可被未授权读取/上传临床分析项目 |

---

### 2.2 安全与合规问题清单（按 SOUL.md 审计规范输出）

严重度(高)｜epitoperank/data/ingestion.py:1926-1930, 2034-2038, 2090-2097｜数据接入阶段默认将原始 `sample_ids`、全部列名及前 3 行原始表格内容发送至外部/境外大模型 API（如 OpenAI/DeepSeek），若输入表含患者姓名、住院号或样本身份信息，直接造成样本身份与结果未分离及人类遗传/医疗隐私数据违规外泄｜已配置任意第三方 `MODEL_API_KEY` 且 `config/config.yaml:26` 保持默认 `features: all` 时，调用 `/api/ingest/preview` 即可触发｜强制在 `ingest` 外发前对所有 `sample_ids` 及样例行执行本地不可逆匿名化/占位符替换（如 `SAMPLE_001`、`<VALUE>`），默认将 `ingest` 从远程 LLM 功能列表移除，仅允许在显式开启“本地私有大模型（127.0.0.1/内网）”时发送样例数据。

严重度(高)｜epitoperank/peptide/pipeline.py:86, 887 与 epitoperank/peptide/iedb.py:36-37, 370-376｜肽预测默认后端为境外 IEDB REST API（`predictor="iedb"`），在无任何出境告知、无二次确认门禁的情况下，直接将患者 4 位精度 HLA 分型与肿瘤特异新抗原短肽外发至美国服务器，违反中国《人类遗传资源管理条例》关于人类遗传资源信息对外提供须先备案/安全审查的合规要求｜使用默认 `PeptideOptions()` 运行肽预测流水线即可触发｜将默认 `predictor` 改为 `"local"`（优先本地 MHCflurry，Apache-2.0）或 `"none"`；新增全局强制离线开关 `EPITOPERANK_OFFLINE_MODE=true`（临床/医院部署默认开启）；调用 IEDB 前必须要求用户在 UI/CLI 显式勾选《非敏感/已获人遗备案数据出境确认》并记录审计日志。

严重度(高)｜epitoperank/peptide/pipeline.py:849, 900 与 epitoperank/peptide/remote_predictor.py:207｜`apply_remote_predictors()` 在 `pipeline.py:849` 处无条件执行，未受 `options.predictor == "none"`（离线模式）约束，导致用户在离线模式下仍将候选肽与 HLA 分型外发至已配置的远程预测器端点；且 `remote_predictor.py` 与 `esm2_client.py` 均允许对非本机地址使用明文 `http://`，存在传输窃听与 `X-API-Key` 泄露风险｜环境变量配置任意 `EPITOPERANK_REMOTE_*_URL` 后，以 `predictor="none"` 运行肽预测即可复现绕过｜在 `pipeline.py:849` 增加 `if options.predictor != "none" and not offline_mode:` 门禁；强制所有非 `127.0.0.1`/`localhost` 的远程预测器、ESM-2 与云端上传端点必须使用 `https://` 且校验 TLS 证书。

严重度(高)｜epitoperank/splicing/orf_builder.py:12, 52, 80, 144-173｜ORF 重建模块默认使用境外 `https://rest.ensembl.org` 在线参考源，将患者剪接事件基因组坐标批量外发至英国 EMBL-EBI，且第 80 行 `ProxyHandler({})` 强制绕过系统代理，规避医院/企业出口审计｜未显式指定本地 GTF/FASTA 时运行 ORF 重建即可触发｜将 ORF 重建默认策略调整为“本地 GTF+FASTA 优先”，无本地参考时提示下载本地参考基因组而非静默联网；移除强制绕过代理的 `ProxyHandler({})` 并受全局 `EPITOPERANK_OFFLINE_MODE` 管控。

严重度(中)｜.dockerignore:1-64 与 Dockerfile:51｜`Dockerfile:51` 使用 `COPY . .` 构建镜像，但 `.dockerignore` 未排除仓库根目录已存在的 `brca_30pairs_results/`、`releases/`、`benchmarks/`，若在含临床分析结果的工作目录执行 `docker build`，会将样本分析结果与历史 IEDB 缓存打入 Docker 镜像层｜在当前工作区直接运行 `docker build .` 即可将上述目录打入镜像｜在 `.dockerignore` 中显式追加 `brca_30pairs_results/`、`releases/`、`benchmarks/`、`*.zip`、`results/`，并在 CI 构建前执行工作区敏感文件扫描门禁。

严重度(中)｜epitoperank/peptide/esm2_client.py:113-128 与 epitoperank/peptide/software_catalog.py:258-280｜远程 ESM-2 推理服务已集成 `BigMHC-IM` 协同打分，但 `BigMHC` 实际许可证为 **JHU 学术非商业许可**（非 MIT/Apache），商业/临床版本若继续调用该模型将构成许可证违约｜商业实体调用开启 `bigmhc_im` 的 ESM-2 推理端点｜在 `software_catalog.py` 中明确标注 `BigMHC` 与 `MHCnuggets` 为 `Academic-NonCommercial`（严禁商业使用），并在商业部署模式下提供开关完全禁用 `bigmhc_im` 融合分支。

严重度(中)｜epitoperank/peptide/reference/manifest.json:1-40 与 packaging/EpitopeRank-Desktop-Onedir.spec:23｜仓库与 Windows EXE 打包内置了从 IEDB 抓取的 `hla_class1_alleles.tsv`、`hla_class2_alleles.tsv`、`known_epitopes.tsv`，但 `manifest.json` 与安装包缺少 IEDB 官方署名/条款声明（`THIRD_PARTY_NOTICES.md`）｜直接分发当前 EXE 发布包｜在 `epitoperank/peptide/reference/` 及发布包根目录补充 `THIRD_PARTY_NOTICES.md`，完整列出 IEDB、OpenCC、Matplotlib、ReportLab 等第三方数据与组件署名及许可证文本。

严重度(中)｜epitoperank/api/app.py:233, 308 与 deploy/scripts/deploy-to-123.255.66.81.sh:130｜服务端 API 鉴权为可选项（未设 `EPITOPERANK_API_KEY` 时所有项目/上传/配置接口完全敞口），且部署脚本示范通过明文 HTTP 暴露 `8800` 端口｜在公网服务器部署且未配置 `EPITOPERANK_API_KEY` 与反向代理 HTTPS 时，任意外部访问者可读写临床分析任务与配置｜非 `127.0.0.1` 监听时强制要求配置 `EPITOPERANK_API_KEY` 否则拒绝启动；生产部署必须经 Nginx/TLS 终止并限制内网访问。

严重度(低)｜epitoperank/web_fetch.py:43-46｜环境变量 `EPITOPERANK_WEB_FETCH_ALLOW_ALL=true` 可完全关闭域名白名单，且未校验目标 IP 是否为内网保留段（`169.254.169.254`、`10.0.0.0/8` 等），在 Agent 遭受外部文献/表格提示注入时存在 SSRF 风险｜开启 `EPITOPERANK_WEB_FETCH_ALLOW_ALL=true` 且 Agent 读取含恶意指令的外部内容｜移除生产环境的 `ALLOW_ALL` 开关，对解析后的目标 IP 强制拦截 RFC1918/回环/云元数据地址。

#### 高危项最小复现验证步骤（供实现方复现与回归验收）

1. **复现高危 1（`ingestion.py` 样本 ID 与样例行外发 LLM）**：
   - 在本地启动一个记录请求体的 mock OpenAI HTTP 服务（监听 `http://127.0.0.1:18080/v1/chat/completions`），设置 `MODEL_API_BASE_URL=http://127.0.0.1:18080/v1`、`MODEL_API_KEY=test-dummy`、`MODEL_NAME=test`。
   - 构造包含含敏感标识列名（如 `PSI_PATIENT_ZHANGSAN_001`）的测试 TSV 文件，调用 `POST /api/ingest/preview`。
   - **预期复现证据**：mock 服务日志将收到包含原始 `sample_ids` 或前 3 行原文的 JSON 请求体。
2. **复现高危 2（默认直连境外 IEDB）**：
   - 执行 `python -c "from epitoperank.peptide.pipeline import PeptideOptions; print(PeptideOptions().predictor)"`。
   - **预期复现证据**：输出 `iedb`（即使本机已安装 `mhcflurry` 亦不走本地）。
3. **复现高危 3（`predictor="none"` 离线模式绕过远程预测器）**：
   - 设置 `EPITOPERANK_REMOTE_NETCHOP_URL=http://127.0.0.1:18081/predict` 并启动本地监听，使用 `PeptideOptions(predictor="none", alleles=["HLA-A*02:01"])` 运行 `run_peptide_pipeline`。
   - **预期复现证据**：本地监听端口收到包含候选 `peptides` 与 `alleles` 的 `POST` 请求（来自 `pipeline.py:849`）。
4. **复现高危 4（ORF 重建默认直连 Ensembl）**：
   - 在断网或抓包环境下调用 `epitoperank.splicing.orf_builder` 默认配置（不传本地 GTF/FASTA）。
   - **预期复现证据**：产生向 `https://rest.ensembl.org/overlap/region/human/<chr>:<start>-<end>` 的外发请求且忽略 `HTTPS_PROXY`。

#### 已核查且未发现高危问题的范围（说明检查了什么、为何认为没问题）

- **原始测序数据（FASTQ/BAM）本地性**：已核查 `epitoperank/data/`、`epitoperank/splicing/`、`epitoperank/peptide/` 全量源码，平台当前仅摄入上游已生成的剪接定量表（rMATS/SUPPA2/BGI 表格）与 CDS/肽段表，**未发现任何上传原始测序读段（FASTQ/BAM/CRAM）的代码路径**。
- **源码与配置密钥硬编码**：已扫描 `epitoperank/**/*.py`、`config/*.yaml`、`deploy/**/*` 与 `.env.example`（审计全程未读取真实 `.env`），**未在受控源码中发现真实 API Key、数据库口令或云端密钥硬编码**；`.env` 已被 `.gitignore` 与 `.dockerignore:35` 排除。
- **EXE 打包违禁二进制检查**：已逐行核查 `packaging/EpitopeRank-Desktop-Onedir.spec:15-145`，当前 PyInstaller 打包仅包含纯 Python 业务代码、`config/`、`.env.example`、`opencc-cn2t.js`（附 Apache/MIT 声明）及 IEDB 静态参考表，并显式排除了 `torch`、`tensorflow`、`transformers` 等重型框架，**未违规打包任何 DTU、Ludwig、MAJIQ、HLA-HD、MSFragger 或 MiXCR 二进制与模型权重**。

---

### 2.3 中国《人类遗传资源管理条例》及医疗隐私合规要求与强制策略

根据《中华人民共和国人类遗传资源管理条例》（2024 年修订）及《数据安全法》《个人信息保护法》《生物安全法》要求，针对本平台提出以下**强制合规策略**：

1. **分级数据出境红线**：
   - **严禁出境（绝对红线）**：原始测序数据（FASTQ/BAM/VCF）、患者姓名/身份证号/病历号/住院号、可回溯个体身份的样本编号、完整队列临床元数据表。
   - **受控出境（须备案/审批 + 脱敏）**：患者个体 HLA 4 位精度分型、患者肿瘤特异新抗原短肽集合、个体异常剪接基因组坐标集合。未经人类遗传资源信息对外提供备案及安全审查，**严禁默认发送至境外 IEDB、Ensembl、OpenAI 或经境外节点中转的 Cloudflare 隧道**。
   - **可正常联网（公开知识检索）**：去除了患者上下文的通用基因符号、PubMed/EuropePMC 文献检索、公开通路富集查询（仍须受离线总开关管控）。
2. **强制脱敏与标识分离**：
   - 样本身份映射表（`真实样本ID ↔ 匿名代号`）必须仅存于本地隔离文件，**严禁写入 `report.html/pdf`、`neoantigen_results/`、SQLite 共享库或任何外部 API/LLM 请求体**。
3. **全局外发开关与本地优先（Local-First）架构**：
   - 引入最高优先级全局开关 `EPITOPERANK_OFFLINE_MODE=true`（临床/医院版默认 `true`），一票阻断 IEDB、Ensembl REST、远程预测器、远程 ESM-2、第三方 LLM、Enrichr/MyGene/PubMed 及 `web_fetch` 全部外网请求。
   - 预测引擎顺序强制改为：**本地开源模型（MHCflurry / 本地部署 ESM-2）→ 院内/境内自建合规 HTTPS 推理节点 →（仅限科研且经用户弹窗签署出境确认后）境外公共 API**。

---

### 2.4 第三方参考数据库使用、署名与商用条件核查

| 数据库 | 许可/条款类型 | 商用允许性 | 署名与合规约束 |
| :--- | :--- | :--- | :--- |
| **GTEx**（公开摘要 vs dbGaP 受控级） | 公开摘要：Open Access；个体级：NIH dbGaP DUC | **公开摘要允许商用**；**dbGaP 个体级严禁商业再分发** | 必须严格区分：平台仅可外挂 GTEx Portal 公开组织表达汇总表并署名 GTEx Consortium；严禁将 dbGaP 受控个体数据纳入平台或公共缓存 |
| **IPD-IMGT/HLA** | **CC BY-ND 4.0**（署名-禁止演绎） | 允许原样商用 | **禁止分发修改后的衍生数据库**；必须原样引用官方 release 版本并署名 IPD-IMGT/HLA（EMBL-EBI / Anthony Nolan） |
| **UniProt** | **CC BY 4.0** | 允许商用与衍生 | 必须保留 UniProt Consortium 署名与数据版本号 |
| **gnomAD** | **ODC-BY**（开放数据署名许可） | 允许商用与衍生 | 必须保留 gnomAD 署名与版本；**严禁尝试利用数据重识别个体身份** |
| **IEDB（数据库与参考表）** | 公共资源开放条款（NIH/NIAID 资助） | 公开查询表可用于研究与参考，但须核查具体商业再分发边界 | 须署名 IEDB 并注明抓取日期与版本；**注意区分 IEDB 数据库与 IEDB 捆绑的 DTU 预测器（后者严禁商用）** |
| **Ensembl / GENCODE** | Apache-2.0 / 开放无限制数据使用 | 允许商用与再分发 | 必须署名并明确标注参考基因组版本（如 GRCh38.p14 / GENCODE v46） |
| **dbSNP** | Public Domain（NCBI） | 完全允许商用 | 建议保留 NCBI dbSNP Build 版本署名 |

---

## 3. 平台集成合规门禁规则（供写入统一适配器契约）

为防止后续接入一～十三类生信工具时引入许可证传染或违禁二进制分发，所有新增适配器必须实现以下**强制合规契约字段与运行时门禁**。

### 3.1 统一适配器合规契约（Adapter Compliance Metadata）

每个工具适配器必须在注册元数据中强制声明以下字段，缺失或校验不通过时**拒绝加载并阻断 CI 构建**：

```python
@dataclass(frozen=True)
class ComplianceContract:
    tool_id: str
    license_spdx: str                          # 如 "MIT" / "Apache-2.0" / "GPL-3.0-only" / "Academic-NonCommercial"
    redline_tier: Literal[
        "permissive_bundle_ok",                # 红线一：宽松开源可集成
        "gpl_process_isolated",                # 红线二：GPL 需子进程/CLI 隔离
        "academic_byob_only",                  # 红线三：仅学术免费禁重分发（Bring-Your-Own-Binary）
    ]
    execution_isolation: Literal["in_process", "subprocess_cli", "container_mount", "remote_https"]
    allow_bundle_in_repo_or_exe: bool          # 红线三必须恒为 False；CI 门禁强制校验
    allow_commercial_use: bool                 # 红线三必须恒为 False（除非用户提供自有商业授权声明）
    requires_license_ack: bool                 # 红线三必须为 True：首次调用前须用户显式确认许可证免责声明
    outbound_data_class: Literal[
        "none_local_only",                     # 纯本地，无外发
        "public_gene_or_query",                # 仅基因名/文献关键词
        "hgr_derivative_peptide_hla_coord",    # 涉及短肽/HLA/基因组坐标（受人遗出境门禁管控）
        "forbidden_raw_or_pii",                # 绝对禁止外发
    ]
```

### 3.2 严禁内置、仅允许“用户自行申请下载 + 本地路径/容器挂载 + 许可证免责声明确认”的工具清单

以下工具的二进制文件、源码、模型权重、激活密钥**严禁提交至 Git 仓库、严禁打入 Docker 镜像、严禁打包进 Windows EXE 发布包**，仅支持 BYOB（Bring-Your-Own-Binary）挂载模式：

1. **DTU Health Tech 全系列**：`NetMHCpan`、`NetMHCIIpan`、`NetChop`、`NetMHCstabpan`、`NetTCR`（以及 `NetCTLpan`）
2. **Ludwig / Gfeller 全系列**：`MixMHCpred`、`MixMHC2pred`、`PRIME`、`MixTCRpred`
3. **KarchinLab / JHU 系列**：`BigMHC (EL/IM)`、`MHCnuggets (I/II)`
4. **剪接与 HLA 分型受限工具**：`MAJIQ`、`HLA-HD`
5. **免疫肽组质谱与免疫组库受限工具**：`FragPipe / MSFragger`（含 IonQuant 等）、`MiXCR`、`Skyline`（含质谱厂商私有 DLL）
6. **IEDB 捆绑预测器与未明示商用许可工具**：`IEDB local standalone tools / VM`、`HLAthena`、`SPLICIFY / matsToFasta`（待核实）、`TLimmuno2`（待核实）、`TCRMatch`（IEDB Non-Profit OSL 发行版）

### 3.3 平台运行时与 CI/CD 强制门禁清单

1. **CI 仓库与打包红线门禁**：在 `.github/workflows/release.yml` 与 `docker_release.yml` 中增加自动检查：
   - 扫描仓库与 `dist/`、`packaging/` 目录，若发现上述 3.2 清单中的可执行文件、`.jar`、模型权重或激活密钥，**直接令构建失败**。
   - 校验 `.dockerignore` 覆盖所有本地数据与结果目录，严禁样本表/缓存进入镜像层。
2. **GPL 隔离门禁**：所有红线二（GPLv2/GPLv3/LGPL/AGPL）工具（如 `FastQC`、`MultiQC`、`HISAT2`、`RSeQC`、`rMATS`、`LeafCutter`、`SplAdder`、`DEXSeq`、`rmats2sashimiplot`、`Salmon`、`featureCounts`、`arcasHLA`、`HLA*LA`、`Strelka2`、`TRUST4`）仅允许通过 `subprocess` CLI 或独立容器调用，禁止在主 Python 进程中直接 `import` 其源码。
3. **BYOB 运行前免责声明门禁**：当用户挂载红线三工具路径或容器时，前端/CLI 必须强制弹窗并持久化记录勾选状态：“本人确认已从官方渠道合法获得该软件之学术/商业授权，理解 EpitopeRank 仅提供本地调用接口，不提供、不分发亦不担保该第三方软件之商业授权”。
4. **数据出境与离线总闸门禁**：
   - 新增 `EPITOPERANK_OFFLINE_MODE` 全局开关，开启后在底层 HTTP 客户端统一拦截一切非 `127.0.0.1` 流量。
   - 所有非本地网络端点强制校验证书并禁止明文 `http://`；涉及 `hgr_derivative_peptide_hla_coord` 级别的外部调用，必须要求用户在本次会话中显式确认数据已脱敏且符合人类遗传资源合规要求。

---

## 4. 最终审计判定与上线必改项

**最终判定：有条件上线（Conditional Go）**

在完成以下 **4 项 P0 必改项** 并通过第 2.2 节复现用例回归验证前，**不得用于含真实患者样本的临床环境或对外商业发布**：

1. **【P0 必改】切断 `ingestion.py` 样本身份外泄**：禁止 `ingest` 向第三方/境外大模型发送原始 `sample_ids` 与未脱敏表格前 3 行，改为本地规则优先 + 强制匿名占位符替换。
2. **【P0 必改】切换本地优先并加装全局离线总闸**：将 `PeptideOptions.predictor` 默认值改为 `local`/`none`（不再默认直连境外 IEDB），将 `orf_builder.py` 默认改为本地参考优先并移除 `ProxyHandler({})`；实装 `EPITOPERANK_OFFLINE_MODE` 统一拦截所有外网模块。
3. **【P0 必改】修复 `pipeline.py:849` 离线模式绕过并强制 HTTPS**：确保 `predictor="none"` 时同步阻断 `apply_remote_predictors()`，并对所有非本机远程端点（ESM-2、远程预测器、云端上传）强制 HTTPS。
4. **【P0 必改】清理商业版学术许可冲突与镜像/打包合规**：商业部署禁用 `BigMHC-IM` 融合分支；在 `.dockerignore` 排除 `brca_30pairs_results/`、`releases/`、`benchmarks/`；发布包补充 `THIRD_PARTY_NOTICES.md`；公网服务端强制开启 `EPITOPERANK_API_KEY` 鉴权。
