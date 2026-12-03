# BRCA EpitopeRank 运行分析报告

- 分析目录：`/home/wang_zi_wei/brca_epitoperank_run`
- 分析日期：2026-12-01
- 数据规模：30 对 BRCA 肿瘤/正常样本（60 个 BAM），目录共 253 GB

## 一句话结论

**剪接、HLA 分型、ESM-2 免疫原性打分三条线都成功了；真正的缺口是 IEDB 对服务器返回 403，导致 MHC 结合预测整层为空。** 原 `ranked_candidates.tsv` 的 1,955 条候选因此全是 `unknown / Tier-D`，不能直接当最终候选清单。

本次已用新部署的 **MHCflurry** 对 5,763 个 peptide–HLA 对补做亲和力预测（100% 成功），并与 ESM-2、剪接分数融合重排，产出了新的候选表。

## 1. 运行步骤核对

| 步骤 | 状态 | 证据 |
|---|---|---|
| STAR 比对 | ✅ 成功 | 60 个样本日志，0 个含 error/failed/killed |
| rMATS 剪接事件 | ✅ 成功 | `rmats_out/` 下 SE/RI/A3SS/A5SS/MXE 结果齐全 |
| HLA 分型 | ✅ 30/30 | `hla_t1k.log`：894.9 秒完成，输出 4 位分型表 |
| 显著事件筛选 | ✅ 成功 | 821 个显著事件（FDR<0.05，\|dPSI\|>0.1） |
| 候选肽生成 | ✅ 成功 | `splice_peptides.tsv` 1,955 条 |
| IEDB MHC-I 结合 | ❌ 失败 | HTTP 403，`mhc_predictions.tsv` 只有表头 |
| IEDB processing | ❌ 失败 | HTTP 403 |
| ESM-2 + BigMHC-IM 打分 | ✅ 成功 | 5,763 个 peptide–HLA 对，507 秒 |
| 功能富集 | ⚠️ 未运行 | 未提供 gene annotation table |
| 文献证据 | ⚠️ 报错 | agent 日志 `collect_literature_evidence: error` |
| 报告与图 | ✅ 已生成 | `report.html` / `report.pdf` + 6 张图 |

## 2. 三个关键发现

### 2.1 IEDB 403 让结合预测层整体缺失

`peptide_out/manifest.json` 与 `logs/peptide_run.log` 都记录：

```
mhc_i_binding: IEDB returned HTTP 403
mhc_i_processing: IEDB returned HTTP 403
prediction_count: 0
binding_tiers: unknown_count=1955
evidence_tiers: D=1955
```

**影响**：原 `composite_score` 里的 binding、processing、immunogenicity 三个分量都没有实际模型证据，排序主要靠 effect/expression。原表第 1 名 `AAQDSADI / COL6A3` 就是典型——`binding_tier=unknown`、`percentile_rank` 为空，不能据此判断它能不能被呈递。

当前从服务器再测 IEDB，GET 返回 **405**（方法不允许，说明服务可达，不是网络不通）。11-30 的 403 可能是当时限流、IP 策略或请求特征触发；可以重试，但不应把生产流程绑在单一云 API 上。

### 2.2 ESM-2 只覆盖了 3 个 HLA

HLA 分型产出多种等位基因（A/C/B 多个），但 `score_brca_esm2_v2.py` 把 `ALLELES` 写死为：

- HLA-A*02:01
- HLA-A*11:01
- HLA-A*24:02

因此 5,763 对 = **1,921 条肽 × 3 个 HLA**。其他 HLA 对应的 peptide–HLA 组合没有评估，存在覆盖缺口。

### 2.3 原 ESM-2 排名不含结合分数

原脚本的公式是：

```
combined_score = 0.65 × ESM2_prob + 0.35 × splicing_score
```

所以原 `brca_esm2_ranked_neoantigens.tsv` 的 Top 1（TSHRRSHGMKL / CLK1）只说明“免疫原性 + 剪接效应”较高，**不能说明它结合 HLA 强**。

## 3. MHCflurry 补强结果（本次新增）

对全部 5,763 对调用云端 MHCflurry：

| 指标 | 结果 |
|---|---|
| 输入 peptide–HLA 对 | 5,763 |
| 成功打分 | **5,763（100%）** |
| 独特肽 | 1,921 |
| 错误 | 0 |
| 融合分中位数 / P90 / 最大值 | 0.2376 / 0.3649 / **0.7686** |

融合公式（可复现）：

```
integrated_score = 0.45 × ESM2_prob
                 + 0.30 × MHCflurry_score
                 + 0.25 × splicing_score
MHCflurry_score = 1 / (1 + IC50_nM / 500)
```

### 新 Top 10

| 排名 | 肽 | HLA | 基因 | 事件 | ESM2 | MHCflurry IC50 (nM) | 融合分 |
|---:|---|---|---|---|---:|---:|---:|
| 1 | RTLSGTPEESK | A*11:01 | COL6A3 | SE | 0.7970 | 45.45 | **0.7686** |
| 2 | SMKSWTLWV | A*02:01 | CLK4 | SE | 0.7638 | 27.15 | 0.7493 |
| 3 | KLGLDFPNV | A*02:01 | GSTM4 | SE | 0.7599 | 24.19 | 0.7360 |
| 4 | SSHQSRSMK | A*11:01 | CLK4 | SE | 0.7262 | 46.46 | 0.7223 |
| 5 | LTAQVEELSKK | A*11:01 | NUMA1 | SE | 0.7210 | 60.50 | 0.7121 |
| 6 | AQVEELSKK | A*11:01 | NUMA1 | SE | 0.6986 | 41.97 | 0.7112 |
| 7 | GITPNIQTV | A*02:01 | BLTP1 | SE | 0.6929 | 104.33 | 0.7094 |
| 8 | RSMKSWTLWVK | A*11:01 | CLK4 | SE | 0.7811 | 138.61 | 0.7074 |
| 9 | SMKSWTLWVK | A*11:01 | CLK4 | SE | 0.6715 | 29.20 | 0.7066 |
| 10 | QTVVKCSIAK | A*11:01 | BLTP1 | SE | 0.6194 | 68.04 | 0.6922 |

Top 100 候选的基因集中度：BLTP1（13）、NUMA1（8）、COL6A3（7）、CLK4（6）、TARS2（6）。HLA 分布：A*11:01（43）、A*02:01（32）、A*24:02（25）。

## 3.5 六工具合并结果（本次收尾新增）

把 20 个核心预测软件里**当前所有能跑的 6 个**全部接到 BRCA 的 1,921 条肽 / 5,763 个 peptide–HLA 对上，
按「按肽取各工具最佳分」融合（不同工具 HLA 写法不一致：`HLA-A*02:01` / `A0201` / `A02:01`，
精确匹配会漏，所以每工具先取该肽最佳，再加权）：

| # | 工具 | 证据类型 | 数据量 | 权重 |
|---|---|---|---|---|
| 1 | BigMHC-IM / ESM-2（esm2.immich.pw） | 免疫原性 | 5,763 对 | 0.28 |
| 2 | MHCflurry 2.5.31（服务器 9110） | 结合亲和力 IC50 | 5,763 对 | 0.15 |
| 3 | NetMHCpan-4.1（IEDB API） | 呈递 %Rank_EL | 5,763 对 | 0.15 |
| 4 | MixMHCpred v3.0（服务器本地） | 结合 %Rank | 1,921 肽 | 0.12 |
| 5 | PRIME v2.1（服务器本地） | 结合×TCR 识别 | 1,921 肽 | 0.10 |
| 6 | MHCnuggets 2.4.1（服务器本地） | 结合亲和力 | 42,262 对 | 0.08 |
| — | 剪接分数（rMATS dPSI） | 肿瘤特异性 | 全量 | 0.12 |

**覆盖率 100%**：1,921 条肽每条都有 7 个分数（6 个工具 + 剪接），无缺失。

### 融合 Top 10

| 排名 | 肽 | HLA | 基因 | 六工具分 | ESM2 | MHCflurry | NetMHCpan | MixMHCpred | PRIME | MHCnuggets |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | GITPNIQTV | A*02:01 | BLTP1 | 0.6851 | 0.693 | 0.827 | 0.901 | 0.960 | 0.137 | 0.391 |
| 2 | RTLSGTPEESK | A*11:01 | COL6A3 | 0.6761 | 0.797 | 0.917 | 0.962 | 0.735 | 0.021 | 0.202 |
| 3 | KLTAQVEEL | A*02:01 | NUMA1 | 0.6660 | 0.612 | 0.935 | 0.943 | 0.975 | 0.115 | 0.336 |
| 4 | KLGLDFPNV | A*02:01 | GSTM4 | 0.6574 | 0.760 | 0.954 | 0.926 | 0.672 | 0.098 | 0.257 |
| 5 | VVFVPRPSRK | A*11:01 | INSR | 0.6482 | 0.750 | 0.822 | 0.885 | 0.940 | 0.051 | 0.202 |
| 6 | AQVEELSKK | A*11:01 | NUMA1 | 0.6280 | 0.699 | 0.923 | 0.787 | 0.809 | 0.051 | 0.201 |
| 7 | MLPTAQWSV | A*02:01 | LSP1 | 0.6262 | 0.636 | 0.984 | 0.917 | 0.660 | 0.134 | 0.270 |
| 8 | RSMKSWTLWVK | A*11:01 | CLK4 | 0.6123 | 0.781 | 0.783 | 0.658 | 0.819 | 0.048 | 0.203 |
| 9 | SSHQSRSMK | A*11:01 | CLK4 | 0.5867 | 0.726 | 0.915 | 0.781 | 0.435 | 0.024 | 0.203 |
| 10 | EFLYVILFF | A*24:02 | BLTP1 | 0.5830 | 0.536 | 0.650 | 0.709 | 0.933 | 0.247 | 0.202 |

**读法提示**：PRIME 分数量级天然低（0.02–0.25），它是「结合×TCR 识别」的联合概率，不是 0-1 归一化的
呈递分；MHCnuggets 对 8 mer 走的是最近邻等位基因模型，分数偏低。两者只用作**相对排序**，
不要横向比绝对值。真正的门槛仍应看 NetMHCpan %Rank_EL 与 MHCflurry IC50。

### 与之前两工具版的差别

| 版本 | 工具数 | Top 1 | 说明 |
|---|---|---|---|
| 原运行 | 1（BigMHC-IM） | RTLSGTPEESK / COL6A3 | 结合层整体缺失 |
| MHCflurry 补强版 | 2 | RTLSGTPEESK / COL6A3 | 融合 0.7686 |
| **六工具版** | **6** | **GITPNIQTV / BLTP1** | 7 项证据 100% 覆盖，0.6851 |

Top 1 从 COL6A3 换成 BLTP1：原因是 GITPNIQTV 在 MixMHCpred（0.96）和 NetMHCpan（0.90）
两个结合证据上都更强，而 RTLSGTPEESK 的 PRIME 分偏低（0.021）。**这说明多工具确实改变了排序，
不是走过场**。两个都建议进入实验验证候选池。

## 4. 为什么其他应用没“安装好”

这里要分清两件事：**这次运行没调用**，和 **工具本身没装上**。

### 4.1 这次运行只配置了两条调用通道

- **IEDB**：云 API，不需要本地安装；但当时服务器被 403。
- **ESM-2 + BigMHC-IM**：已有微服务，打分成功。
- **MHCflurry**：今天（12-01）才部署完成，所以 11-30 那次运行根本没调用它。

因此“其他应用没跑”首先是**编排配置问题**，不是全部没装。

### 4.2 工具本身没装好的四类原因

| 原因 | 涉及工具 | 具体表现 |
|---|---|---|
| Python/依赖版本互相锁死 | NeoFox、pVACtools、MHCnuggets | NeoFox 要 Python<3.12；pVACtools 锁 numpy==1.26.4/pandas<2.1/biopython==1.77；MHCnuggets 要 TF/Keras。不能和 MHCflurry 2.5 共用一个环境 |
| 操作系统/文件系统限制 | MHCflurry（已解决）、所有 NFS 缓存 | Windows 不允许 HLA 文件名里的 `:`；HPC 的 NFS 不支持 `flock`。MHCflurry 模型最终放 `/tmp` 本地盘才跑起来 |
| 学术许可/禁止再分发 | NetMHCpan、NetChop、NetCTLpan、NetMHCstabpan、NetTCR | 需本人向 DTU 申请，二进制不能随镜像/服务包分发 |
| 无公开下载或特殊运行时 | MixMHCpred/PRIME、DeepImmuno、NeoPredPipe、IRIS、HLAthena | 官网表单下载；TF 2.3/Python≤3.8；ANNOVAR 注册；依赖 DTU；作者申请 |

**目前已解决**：MHCflurry（服务器 venv + 模型 + 9110 服务 + 公网 quick tunnel + 客户端配置）。

## 5. 产出文件

原有：

- `peptide_out/brca_esm2_all_pmhc.tsv` — 5,763 对 ESM-2 结果
- `peptide_out/brca_esm2_ranked_neoantigens.tsv` — 原 ESM-2 Top 1,921
- `peptide_out/ranked_candidates.tsv` — 原平台候选（结合层缺失，不建议直接使用）
- `epitoperank_out/SPN-6D302E35/report.html` / `report.pdf` — 剪接分析报告

本次新增：

- `peptide_out/brca_esm2_mhcflurry_integrated.tsv` — 5,763 对 ESM2+MHCflurry 融合
- `peptide_out/brca_esm2_mhcflurry_top.tsv` — 1,921 条两工具融合排名
- `peptide_out/brca_mhcflurry_integration_stats.json` — 统计与 Top 20
- `brca_integrate_mhcflurry.py` — 可复现脚本

六工具收尾新增：

- `peptide_out/brca_iedb_netmhcpan_checkpoint.json` / `brca_iedb_netmhcpan_stats.json` — NetMHCpan 5,763 对
- `peptide_out/brca_mixmhcpred.tsv` — MixMHCpred 1,921 肽 × 3 等位基因
- `peptide_out/brca_prime` — PRIME 1,921 肽 × 22 等位基因
- `peptide_out/brca_mhcnuggets.csv` — MHCnuggets 42,262 对
- `peptide_out/brca_sixtool_integrated.tsv` — **六工具全量合并表（最终版）**
- `peptide_out/brca_sixtool_top.tsv` — 1,921 条每肽最佳 HLA 的六工具排名
- `peptide_out/brca_sixtool_stats.json` — 覆盖率、权重、Top 20
- `brca_sixtool_integrate.py` — 六工具融合可复现脚本

## 6. 建议顺序

1. **用六工具融合表** `peptide_out/brca_sixtool_top.tsv` 作为最终候选清单（不要再用原 `ranked_candidates.tsv` 的 Top 20，也不要用两工具版）。
2. **扩大 HLA 覆盖**：把 30 位患者实际分型出的全部 HLA 加入评估，而不只 3 个。
3. **正常组织双重过滤**：GTEx（表达层）+ 正常 HLA 配体组（呈递层），优先剔除 `excluded_dual`。
4. **补 gene annotation**：当前富集未运行，补上即可重跑 GO/KEGG。
5. **生产环境稳定域名**：MHCflurry 当前用 quick tunnel，重启会变；应在 Cloudflare named tunnel 里固定 hostname。
6. **按需再上工具**：优先 NetMHCstabpan（稳定性）和 PRIME（第二免疫原性模型），而不是一次性装全套。

> 边界：MHC 结合预测 ≠ 抗原呈递 ≠ 免疫原性 ≠ 临床有效。融合分只用于候选排序，不能替代实验验证。
