# 新抗原分析软件清单（可对外服务版）

本清单覆盖新抗原分析的完整链路：蛋白酶体切割 → TAP 转运 → HLA 呈递 → 结合亲和力 → 复合物稳定性 → 免疫原性/TCR 识别 → 端到端流程 → 实验验证。核心 20 个软件用于对外服务的完整性承诺；备选池不计入数量，仅在选型替换时启用。

> 清单的唯一事实源是 `epitoperank/peptide/software_catalog.py`，本文件由 `scripts/render_software_catalog.py` 生成。修改软件条目请改代码后重新生成，不要直接编辑 Markdown。

## 一、环节覆盖总览

| 环节 | 核心条数 | 软件 |
|---|---:|---|
| 蛋白酶体切割 | 1 | NetChop |
| TAP 转运 | 1 | NetCTLpan |
| HLA 呈递 | 3 | BigMHC-EL、HLAthena、MixMHCpred |
| 结合亲和力 | 3 | MHCflurry、MHCnuggets、NetMHCpan |
| 复合物稳定性 | 1 | NetMHCstabpan |
| 免疫原性 / TCR 识别 | 5 | BigMHC-IM、DeepImmuno-CNN、IEDB Class I Immunogenicity、NetTCR、PRIME |
| 端到端流程与优选 | 5 | antigen.garnish、IRIS、NeoFox、NeoPredPipe、pVACtools (pVACseq) |
| 实验与质谱验证 | 1 | MHCquant2 |

核心 **20** 条（对外服务承诺），备选 **4** 条（不计入核心数量）；许可待核对 **11** 条。

## 二、逐环节清单

### 蛋白酶体切割

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [NetChop](https://services.healthtech.dtu.dk/services/NetChop-3.1/) | 3.1 | 1 类 | 命令行二进制 | DTU Health Tech 学术许可（非商业、单站点、禁止再分发）（许可已核对） | 待接入 | C 端切割概率决定表位末端是否真实产生；只吃单条肽段序列，需按 8–11 aa 窗口逐段喂入。 |

- **NetChop** 安装/调用：`DTU 学术申请后解压；netchop-3.1/netchop -f <peptide_file> 逐条 peptide 打分`
  - 文献：Nielsen et al., PLoS Comput Biol 2005 (NetChop); Kesmir et al., Immunogenetics 2002

### TAP 转运

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [NetCTLpan](https://services.healthtech.dtu.dk/services/NetCTLpan-1.1/) | 1.1 | 1 类 | 命令行二进制 | DTU Health Tech 学术许可（非商业、单站点、禁止再分发）（许可已核对） | 待接入 | 一次把蛋白酶体切割、TAP 转运效率与 NetMHCpan 结合统一加权，是本平台缺失的“上游加工”证据来源。 |

- **NetCTLpan** 安装/调用：`DTU 学术申请；netctlpan-1.1/Linux_x86_64/bin/netctlpan -f <fasta> -a <alleles> -l 9`
  - 文献：Stranzl et al., Immunogenetics 2010

### HLA 呈递

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [BigMHC-EL](https://github.com/karchinlab/bigmhc) | 1.0 (2023-01 更新版) | 1 类 | Python 包 | 见仓库 LICENSE（学术用途，商用需向上游确认）（许可**待核对**） | 已内置 | 已在双引擎里作为 EL 对照；仓库约 5 GB，入镜像前需裁剪 models/ 与 data/。 |
| [HLAthena](https://hlathena.tools/) | 1.0 | 1 类 | 网页/API | 学术使用（需向作者申请）（许可**待核对**） | 待接入 | 覆盖数百个 HLA-I 等位基因的呈递模型；无离线包是主要落地障碍，建议只作外部对照。 |
| [MixMHCpred](https://github.com/GfellerLab/MixMHCpred) | 3.0 | 1 类 | 命令行二进制 | 学术免费；商业用途需向 Ludwig / 上游申请（许可已核对） | 待接入 | 基于 MS 洗脱配体训练的位置权重矩阵，速度快、可解释；同时是 PRIME 2.1 的必备依赖。 |

- **BigMHC-EL** 安装/调用：`pip install git+https://github.com/karchinlab/bigmhc.git；bigmhc_predict -i in.csv -m el -d cpu`
  - 文献：Albert et al., Nature Machine Intelligence 2023
- **HLAthena** 安装/调用：`hlathena.tools 网页提交或联系作者获取权重；无公开 pip 包`
  - 文献：Sarkizova et al., Nat Biotechnol 2020
- **MixMHCpred** 安装/调用：`从 GfellerLab 下载 MixMHCpred 包，解压后调用 MixMHCpred -i <peptides> -a <alleles> -o <out>`
  - 文献：Gfeller et al., Cell Systems 2023 (MixMHCpred2.2); Bassani-Sternberg et al., PNAS 2017

### 结合亲和力

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [MHCflurry](https://github.com/openvax/mhcflurry) | 2.0 | 1 类 | Python 包 | Apache-2.0（见仓库 LICENSE）（许可已核对） | 已内置 | 已内置：Class1AffinityPredictor / Class1PresentationPredictor，可在无网络、无 DTU 许可的环境离线跑通。 |
| [MHCnuggets](https://github.com/KarchinLab/mhcnuggets) | 2.4 | 1 类/2 类 | Python 包 | 见仓库 LICENSE（学术免费）（许可**待核对**） | 待接入 | 覆盖 NetMHCpan 未收录的冷门等位基因，是“患者 HLA 不在 18 个高频位点”时的兜底。 |
| [NetMHCpan](https://services.healthtech.dtu.dk/services/NetMHCpan-4.2/) | 4.2 | 1 类 | 命令行二进制 | DTU Health Tech 学术许可（非商业、单站点、禁止再分发；商业需单独授权）（许可已核对） | 已内置 | 行业基准，一次运行同时给出 %Rank_BA 与 %Rank_EL；许可禁止随镜像再分发，容器内须由使用方挂载自有二进制。 |

- **MHCflurry** 安装/调用：`pip install mhcflurry && mhcflurry-downloads fetch`
  - 文献：O'Donnell et al., Cell Systems 2018; O'Donnell et al., 2020 (presentation)
- **MHCnuggets** 安装/调用：`pip install mhcnuggets；下载对应 class 模型后按 pandas 批量预测`
  - 文献：Shao et al., Bioinformatics 2020
- **NetMHCpan** 安装/调用：`DTU 学术申请后解压；netMHCpan -p <peptide_file> -a <alleles> -BA -EL -l 8,9,10,11`
  - 文献：Reynisson et al., Nucleic Acids Res 2020 (NetMHCpan-4.1); DTU 4.2 更新说明

### 复合物稳定性

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [NetMHCstabpan](https://services.healthtech.dtu.dk/services/NetMHCstabpan-1.0/) | 1.0 | 1 类 | 命令行二进制 | DTU Health Tech 学术许可（非商业、单站点、禁止再分发）（许可已核对） | 待接入 | 半衰期（小时）与亲和力是不同量纲，报告里必须分列，不能合成一个“结合分”。 |

- **NetMHCstabpan** 安装/调用：`DTU 学术申请；netMHCstabpan -p <peptides> -a <alleles>`
  - 文献：Rasmussen et al., J Immunol 2016

### 免疫原性 / TCR 识别

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [BigMHC-IM](https://github.com/karchinlab/bigmhc) | 1.0 (2023-01 更新版) | 1 类 | Python 包 | 见仓库 LICENSE（学术用途，商用需向上游确认）（许可**待核对**） | 已内置 | 本平台双引擎的另一半，零泄露 Spearman ρ=0.2489 证明与 ESM-2 互补，是本项目核心论据。 |
| [DeepImmuno-CNN](https://github.com/JEstabrook/DeepImmuno) | 1.0 | 1 类 | Python 包 | 见仓库 LICENSE（许可**待核对**） | 待接入 | 只接受 9/10 mer，其他长度会静默返回 0 分——接入层必须按长度分流，否则会污染排序。 |
| [IEDB Class I Immunogenicity](http://tools.iedb.org/immunogenicity/) | 2.0 (web) | 1 类 | 网页/API | IEDB 公共资源使用条款（免费）（许可已核对） | 待接入 | 最轻量的基线，适合做“新模型 vs 经典回归”的对外对照；调用需限速并缓存。 |
| [NetTCR](https://github.com/mnielLab/NetTCR-2.2) | 2.2 | 1 类 | Python 包 | DTU 学术许可（许可**待核对**） | 待接入 | 需要患者 TCR  repertoire 才能跑；没有 TCR 数据的项目里不能作为默认环节，只能作为可选增项。 |
| [PRIME](https://github.com/GfellerLab/PRIME) | 2.1 | 1 类 | 命令行二进制 | 学术免费；商业用途需 Ludwig Institute 单独授权（许可已核对） | 待接入 | 把结合倾向与 TCR 识别倾向相乘，是“能结合≠能激活”这条主线最直接的外部对照；必须与 MixMHCpred 同装。 |

- **BigMHC-IM** 安装/调用：`bigmhc_predict -i in.csv -m im -d cpu`
  - 文献：Albert et al., Nature Machine Intelligence 2023
- **DeepImmuno-CNN** 安装/调用：`克隆仓库后用 TensorFlow 2.3 环境运行 deepimmuno-cnn.py（仅支持 9–10 mer）`
  - 文献：Li et al., Briefings in Bioinformatics 2021
- **IEDB Class I Immunogenicity** 安装/调用：`POST http://tools.iedb.org/immunogenicity/ 或走 IEDB API；无需本地安装`
  - 文献：Calis et al., PLoS Comput Biol 2012
- **NetTCR** 安装/调用：`克隆 NetTCR-2.2 仓库并按 README 安装；输入为 CDR3α/β + 肽 + HLA`
  - 文献：Montemurro et al., Bioinformatics 2021; Jensen et al., 2023
- **PRIME** 安装/调用：`解压 PRIME2.1.zip 并编译 lib/PRIME.cc；PRIME -i peptides.txt -o out.txt -a A0101,A0201,B0702`
  - 文献：Gfeller et al., Cell Systems 2023; Schmidt et al., Cell Rep Med 2021

### 端到端流程与优选

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [antigen.garnish](https://github.com/andrewrech/antigen.garnish) | 2.x (R) | 1 类/2 类 | 源码脚本 | 见仓库 LICENSE（许可**待核对**） | 待接入 | “与自身蛋白组差异度”可量化，和本平台的正常 HLA 多肽组过滤互补：一个看序列相似度，一个看是否真被呈递。 |
| [IRIS](https://github.com/irisproject/IRIS) | 1.0 | 1 类 | 源码脚本 | 见仓库 LICENSE（许可**待核对**） | 待接入 | 直接竞品，且是本平台基准队列之一；接入主要目的是同队列可比，而非替代自身流程。 |
| [NeoFox](https://github.com/TRON-Bioinformatics/neofox) | 2.x | 1 类/2 类 | Python 包 | MIT（见仓库 LICENSE）（许可**待核对**） | 待接入 | 自带近百项注释与可配置打分，是本平台“6 维透明加权”最直接的对标实现。 |
| [NeoPredPipe](https://github.com/MathOnco/NeoPredPipe) | 1.x | 1 类/2 类 | 源码脚本 | LGPL-3.0（见仓库 LICENSE）（许可已核对） | 待接入 | 含 recognition potential（Luksza 2017）打分，可作为“免疫编辑感知”排序的外部验证；流程重、依赖 ANNOVAR。 |
| [pVACtools (pVACseq)](https://github.com/griffithlab/pVACtools) | 5.x | 1 类/2 类 | Python 包 | BSD-3-Clause（见仓库 LICENSE）（许可**待核对**） | 待接入 | 工业界最常用的 SNV/InDel 新抗原流程，可作本平台“剪接来源”之外的对照臂；内部依赖 NetMHCpan 需另行授权。 |

- **antigen.garnish** 安装/调用：`R: remotes::install_github('andrewrech/antigen.garnish')`
  - 文献：Richman et al., Cell Systems 2019
- **IRIS** 安装/调用：`R 脚本 + NetMHCpan；输入 RNA-seq BAM/VCF 与 HLA 分型`
  - 文献：Pan et al., PNAS 2023 (IRIS)
- **NeoFox** 安装/调用：`pip install neofox && neofox-conf 下载参考数据；neofox -c candidates.tsv -o out/`
  - 文献：Lang et al., Cancer Immunol Immunother 2021
- **NeoPredPipe** 安装/调用：`克隆仓库并配置 usr_paths.ini（ANNOVAR + NetMHCpan 路径）`
  - 文献：Schenck et al., BMC Bioinformatics 2019
- **pVACtools (pVACseq)** 安装/调用：`pip install pvactools && pvacseq install 相关 IEDB/NetMHCpan 组件`
  - 文献：Hundal et al., Cancer Immunol Res 2020

### 实验与质谱验证

| 软件 | 版本 | MHC | 运行形态 | 许可 | 接入状态 | 在本平台中的角色 |
|---|---|---|---|---|---|---|
| [MHCquant2](https://github.com/nf-core/mhcquant) | 2.x | 1 类/2 类 | 容器流程 | BSD-3-Clause（OpenMS 生态）（许可**待核对**） | 待接入 | 把预测拉回实测：MS 鉴定的 HLA 配体既可用于验证候选，也可反哺正常多肽组过滤库。 |

- **MHCquant2** 安装/调用：`docker pull ghcr.io/nf-core/mhcquant 或 OpenMS 工作流；输入 mzML + FASTA`
  - 文献：Bichmann et al., Proteomics 2019; MHCquant2 2025 更新

## 三、部署与许可风险

- **DTU 系（NetMHCpan / NetChop / NetCTLpan / NetMHCstabpan）不可再分发**：镜像里不能打包二进制，部署时由使用方挂载自有安装目录，环境变量指向可执行文件；商用需单独向 `health-software@dtu.dk` 申请。
- **pip 类（MHCflurry / BigMHC / DeepImmuno / MHCnuggets）可入镜像**，但 BigMHC 仓库约 5 GB，需只保留 `models/` 与 `src/`，避免镜像膨胀。
- **网页/API 类（IEDB、HLAthena）**依赖外部网络与限速，必须在编排层加重试与缓存，否则批量任务会被限流中断。
- **R 与 Nextflow 类（antigen.garnish、NeoPredPipe、MHCquant2）**建议独立容器按需启动，不进入主进程依赖树。

## 四、备选扩展池

| 软件 | 版本 | 运行形态 | 许可 | 在本平台中的角色 |
|---|---|---|---|---|
| [NetMHCIIpan](https://services.healthtech.dtu.dk/services/NetMHCIIpan-4.3/) | 4.3 | 命令行二进制 | DTU Health Tech 学术许可（许可已核对） | 若对外服务扩展到 CD4+ 表位，用它替换 MHCnuggets 的 class II 通道。 |
| [MoPepGen](https://github.com/uclahs-cds/package-mopepgen) | 1.x | Python 包 | MIT（见仓库 LICENSE）（许可**待核对**） | 覆盖 circRNA / ncORF / 融合等非经典来源，可作为非经典肽段的扩展入口。 |
| [NeoFuse](https://github.com/icbi-lab/NeoFuse) | 1.x | 容器流程 | MIT（见仓库 LICENSE）（许可**待核对**） | 融合基因来源的新抗原，是剪接来源之外最值得补的一类。 |
| [nf-core/epitopeprediction](https://github.com/nf-core/epitopeprediction) | 2.x | 容器流程 | MIT（流程代码）（许可**待核对**） | 把多个预测器编排进统一容器，适合作为批量对照臂的编排层；外部工具许可仍需逐项处理。 |

## 五、自研软件接入位（张英海团队）

- 自研软件与外部软件共用同一接入位，不需要修改上游流程代码：
- 1. 调用 `register_custom(...)` 注册条目（`key` 唯一、`stage` 取自流程环节枚举），默认状态为 `reserved`，不进入对外服务承诺；
- 2. 按 `software_catalog.Adapter` 契约实现 `predict(peptides, alleles)`，返回记录字段与 `epitoperank/peptide/iedb.py` 保持一致（`peptide`/`allele`/`mhc_class`/`method`/`method_label`/`score`/`percentile_rank`）；
- 3. 回归测试通过后调用 `mark_status(key, 'builtin')` 正式纳入服务。
- 预留槽位建议：`zhang_yinghai_*` 前缀分别占用 `presentation`、`immunogenicity`、`pipeline` 三个环节各一条，即「自研呈递模型」「自研免疫原性模型」「自研优选流程」，与该团队交付节奏对齐后再落具体名字。

## 六、需要拍板的事项

- 1. 商用授权：若服务面向医院/企业收费，DTU 系与 PRIME 必须走商业许可，需先确认预算与采购路径。
- 2. 深度学习推理资源：BigMHC（CPU 可跑）与自研 ESM-2 是否需要 GPU 节点，决定部署形态（单机 vs 推理服务）。
- 3. 数据许可：HLA Ligand Atlas 与 IEDB 数据的再分发条款，决定正常 HLA 多肽组库能否随服务包一同交付。
- 4. 对外口径：20 个软件中许可待核对的条目，在对外材料中只能写「已评估」，不能写「已商用授权」。

## 七、选型分批建议

- **第一批（MVP，先跑通端到端）**：netmhcpan、mhcflurry、bigmhc_el、bigmhc_im、netchop、pvacseq
- **第二批（补全流程证据链）**：netctlpan、netmhcstabpan、mixmhcpred、prime、mhcnuggets、neofox
- **第三批（对照与验证臂）**：deepimmuno、iedb_immunogenicity、hlathena、antigen_garnish、neopredpipe、iris、nettcr、mhcquant2

---

生成时间：2026-12-02｜条目数：核心 20 + 备选 4｜待核对许可：11 条
