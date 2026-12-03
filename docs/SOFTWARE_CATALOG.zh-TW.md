# 新抗原分析軟件清單（可對外服務版）

本清單覆蓋新抗原分析的完整鏈路：蛋白酶體切割 → TAP 轉運 → HLA 呈遞 → 結合親和力 → 複合物穩定性 → 免疫原性/TCR 識別 → 端到端流程 → 實驗驗證。核心 20 個軟件用於對外服務的完整性承諾；備選池不計入數量，僅在選型替換時啓用。

> 清單的唯一事實源是 `epitoperank/peptide/software_catalog.py`，本文件由 `scripts/render_software_catalog.py` 生成。修改軟件條目請改代碼後重新生成，不要直接編輯 Markdown。

## 一、環節覆蓋總覽

| 環節 | 核心條數 | 軟件 |
|---|---:|---|
| 蛋白酶體切割 | 1 | NetChop |
| TAP 轉運 | 1 | NetCTLpan |
| HLA 呈遞 | 3 | BigMHC-EL、HLAthena、MixMHCpred |
| 結合親和力 | 3 | MHCflurry、MHCnuggets、NetMHCpan |
| 複合物穩定性 | 1 | NetMHCstabpan |
| 免疫原性 / TCR 識別 | 5 | BigMHC-IM、DeepImmuno-CNN、IEDB Class I Immunogenicity、NetTCR、PRIME |
| 端到端流程與優選 | 5 | antigen.garnish、IRIS、NeoFox、NeoPredPipe、pVACtools (pVACseq) |
| 實驗與質譜驗證 | 1 | MHCquant2 |

核心 **20** 條（對外服務承諾），備選 **4** 條（不計入核心數量）；許可待覈對 **11** 條。

## 二、逐環節清單

### 蛋白酶體切割

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [NetChop](https://services.healthtech.dtu.dk/services/NetChop-3.1/) | 3.1 | 1 類 | 命令行二進制 | DTU Health Tech 學術許可（非商業、單站點、禁止再分發）（許可已覈對） | 待接入 | C 端切割概率決定表位末端是否真實產生；只喫單條肽段序列，需按 8–11 aa 窗口逐段喂入。 |

- **NetChop** 安裝/調用：`DTU 學術申請後解壓；netchop-3.1/netchop -f <peptide_file> 逐條 peptide 打分`
  - 文獻：Nielsen et al., PLoS Comput Biol 2005 (NetChop); Kesmir et al., Immunogenetics 2002

### TAP 轉運

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [NetCTLpan](https://services.healthtech.dtu.dk/services/NetCTLpan-1.1/) | 1.1 | 1 類 | 命令行二進制 | DTU Health Tech 學術許可（非商業、單站點、禁止再分發）（許可已覈對） | 待接入 | 一次把蛋白酶體切割、TAP 轉運效率與 NetMHCpan 結合統一加權，是本平臺缺失的“上游加工”證據來源。 |

- **NetCTLpan** 安裝/調用：`DTU 學術申請；netctlpan-1.1/Linux_x86_64/bin/netctlpan -f <fasta> -a <alleles> -l 9`
  - 文獻：Stranzl et al., Immunogenetics 2010

### HLA 呈遞

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [BigMHC-EL](https://github.com/karchinlab/bigmhc) | 1.0 (2023-01 更新版) | 1 類 | Python 包 | 見倉庫 LICENSE（學術用途，商用需向上遊確認）（許可**待覈對**） | 已內置 | 已在雙引擎裏作爲 EL 對照；倉庫約 5 GB，入鏡像前需裁剪 models/ 與 data/。 |
| [HLAthena](https://hlathena.tools/) | 1.0 | 1 類 | 網頁/API | 學術使用（需向作者申請）（許可**待覈對**） | 待接入 | 覆蓋數百個 HLA-I 等位基因的呈遞模型；無離線包是主要落地障礙，建議只作外部對照。 |
| [MixMHCpred](https://github.com/GfellerLab/MixMHCpred) | 3.0 | 1 類 | 命令行二進制 | 學術免費；商業用途需向 Ludwig / 上游申請（許可已覈對） | 待接入 | 基於 MS 洗脫配體訓練的位置權重矩陣，速度快、可解釋；同時是 PRIME 2.1 的必備依賴。 |

- **BigMHC-EL** 安裝/調用：`pip install git+https://github.com/karchinlab/bigmhc.git；bigmhc_predict -i in.csv -m el -d cpu`
  - 文獻：Albert et al., Nature Machine Intelligence 2023
- **HLAthena** 安裝/調用：`hlathena.tools 網頁提交或聯繫作者獲取權重；無公開 pip 包`
  - 文獻：Sarkizova et al., Nat Biotechnol 2020
- **MixMHCpred** 安裝/調用：`從 GfellerLab 下載 MixMHCpred 包，解壓後調用 MixMHCpred -i <peptides> -a <alleles> -o <out>`
  - 文獻：Gfeller et al., Cell Systems 2023 (MixMHCpred2.2); Bassani-Sternberg et al., PNAS 2017

### 結合親和力

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [MHCflurry](https://github.com/openvax/mhcflurry) | 2.0 | 1 類 | Python 包 | Apache-2.0（見倉庫 LICENSE）（許可已覈對） | 已內置 | 已內置：Class1AffinityPredictor / Class1PresentationPredictor，可在無網絡、無 DTU 許可的環境離線跑通。 |
| [MHCnuggets](https://github.com/KarchinLab/mhcnuggets) | 2.4 | 1 類/2 類 | Python 包 | 見倉庫 LICENSE（學術免費）（許可**待覈對**） | 待接入 | 覆蓋 NetMHCpan 未收錄的冷門等位基因，是“患者 HLA 不在 18 個高頻位點”時的兜底。 |
| [NetMHCpan](https://services.healthtech.dtu.dk/services/NetMHCpan-4.2/) | 4.2 | 1 類 | 命令行二進制 | DTU Health Tech 學術許可（非商業、單站點、禁止再分發；商業需單獨授權）（許可已覈對） | 已內置 | 行業基準，一次運行同時給出 %Rank_BA 與 %Rank_EL；許可禁止隨鏡像再分發，容器內須由使用方掛載自有二進制。 |

- **MHCflurry** 安裝/調用：`pip install mhcflurry && mhcflurry-downloads fetch`
  - 文獻：O'Donnell et al., Cell Systems 2018; O'Donnell et al., 2020 (presentation)
- **MHCnuggets** 安裝/調用：`pip install mhcnuggets；下載對應 class 模型後按 pandas 批量預測`
  - 文獻：Shao et al., Bioinformatics 2020
- **NetMHCpan** 安裝/調用：`DTU 學術申請後解壓；netMHCpan -p <peptide_file> -a <alleles> -BA -EL -l 8,9,10,11`
  - 文獻：Reynisson et al., Nucleic Acids Res 2020 (NetMHCpan-4.1); DTU 4.2 更新說明

### 複合物穩定性

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [NetMHCstabpan](https://services.healthtech.dtu.dk/services/NetMHCstabpan-1.0/) | 1.0 | 1 類 | 命令行二進制 | DTU Health Tech 學術許可（非商業、單站點、禁止再分發）（許可已覈對） | 待接入 | 半衰期（小時）與親和力是不同量綱，報告裏必須分列，不能合成一個“結合分”。 |

- **NetMHCstabpan** 安裝/調用：`DTU 學術申請；netMHCstabpan -p <peptides> -a <alleles>`
  - 文獻：Rasmussen et al., J Immunol 2016

### 免疫原性 / TCR 識別

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [BigMHC-IM](https://github.com/karchinlab/bigmhc) | 1.0 (2023-01 更新版) | 1 類 | Python 包 | 見倉庫 LICENSE（學術用途，商用需向上遊確認）（許可**待覈對**） | 已內置 | 本平臺雙引擎的另一半，零泄露 Spearman ρ=0.2489 證明與 ESM-2 互補，是本項目核心論據。 |
| [DeepImmuno-CNN](https://github.com/JEstabrook/DeepImmuno) | 1.0 | 1 類 | Python 包 | 見倉庫 LICENSE（許可**待覈對**） | 待接入 | 只接受 9/10 mer，其他長度會靜默返回 0 分——接入層必須按長度分流，否則會污染排序。 |
| [IEDB Class I Immunogenicity](http://tools.iedb.org/immunogenicity/) | 2.0 (web) | 1 類 | 網頁/API | IEDB 公共資源使用條款（免費）（許可已覈對） | 待接入 | 最輕量的基線，適合做“新模型 vs 經典迴歸”的對外對照；調用需限速並緩存。 |
| [NetTCR](https://github.com/mnielLab/NetTCR-2.2) | 2.2 | 1 類 | Python 包 | DTU 學術許可（許可**待覈對**） | 待接入 | 需要患者 TCR  repertoire 才能跑；沒有 TCR 數據的項目裏不能作爲默認環節，只能作爲可選增項。 |
| [PRIME](https://github.com/GfellerLab/PRIME) | 2.1 | 1 類 | 命令行二進制 | 學術免費；商業用途需 Ludwig Institute 單獨授權（許可已覈對） | 待接入 | 把結合傾向與 TCR 識別傾向相乘，是“能結合≠能激活”這條主線最直接的外部對照；必須與 MixMHCpred 同裝。 |

- **BigMHC-IM** 安裝/調用：`bigmhc_predict -i in.csv -m im -d cpu`
  - 文獻：Albert et al., Nature Machine Intelligence 2023
- **DeepImmuno-CNN** 安裝/調用：`克隆倉庫後用 TensorFlow 2.3 環境運行 deepimmuno-cnn.py（僅支持 9–10 mer）`
  - 文獻：Li et al., Briefings in Bioinformatics 2021
- **IEDB Class I Immunogenicity** 安裝/調用：`POST http://tools.iedb.org/immunogenicity/ 或走 IEDB API；無需本地安裝`
  - 文獻：Calis et al., PLoS Comput Biol 2012
- **NetTCR** 安裝/調用：`克隆 NetTCR-2.2 倉庫並按 README 安裝；輸入爲 CDR3α/β + 肽 + HLA`
  - 文獻：Montemurro et al., Bioinformatics 2021; Jensen et al., 2023
- **PRIME** 安裝/調用：`解壓 PRIME2.1.zip 並編譯 lib/PRIME.cc；PRIME -i peptides.txt -o out.txt -a A0101,A0201,B0702`
  - 文獻：Gfeller et al., Cell Systems 2023; Schmidt et al., Cell Rep Med 2021

### 端到端流程與優選

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [antigen.garnish](https://github.com/andrewrech/antigen.garnish) | 2.x (R) | 1 類/2 類 | 源碼腳本 | 見倉庫 LICENSE（許可**待覈對**） | 待接入 | “與自身蛋白組差異度”可量化，和本平臺的正常 HLA 多肽組過濾互補：一個看序列相似度，一個看是否真被呈遞。 |
| [IRIS](https://github.com/irisproject/IRIS) | 1.0 | 1 類 | 源碼腳本 | 見倉庫 LICENSE（許可**待覈對**） | 待接入 | 直接競品，且是本平臺基準隊列之一；接入主要目的是同隊列可比，而非替代自身流程。 |
| [NeoFox](https://github.com/TRON-Bioinformatics/neofox) | 2.x | 1 類/2 類 | Python 包 | MIT（見倉庫 LICENSE）（許可**待覈對**） | 待接入 | 自帶近百項註釋與可配置打分，是本平臺“6 維透明加權”最直接的對標實現。 |
| [NeoPredPipe](https://github.com/MathOnco/NeoPredPipe) | 1.x | 1 類/2 類 | 源碼腳本 | LGPL-3.0（見倉庫 LICENSE）（許可已覈對） | 待接入 | 含 recognition potential（Luksza 2017）打分，可作爲“免疫編輯感知”排序的外部驗證；流程重、依賴 ANNOVAR。 |
| [pVACtools (pVACseq)](https://github.com/griffithlab/pVACtools) | 5.x | 1 類/2 類 | Python 包 | BSD-3-Clause（見倉庫 LICENSE）（許可**待覈對**） | 待接入 | 工業界最常用的 SNV/InDel 新抗原流程，可作本平臺“剪接來源”之外的對照臂；內部依賴 NetMHCpan 需另行授權。 |

- **antigen.garnish** 安裝/調用：`R: remotes::install_github('andrewrech/antigen.garnish')`
  - 文獻：Richman et al., Cell Systems 2019
- **IRIS** 安裝/調用：`R 腳本 + NetMHCpan；輸入 RNA-seq BAM/VCF 與 HLA 分型`
  - 文獻：Pan et al., PNAS 2023 (IRIS)
- **NeoFox** 安裝/調用：`pip install neofox && neofox-conf 下載參考數據；neofox -c candidates.tsv -o out/`
  - 文獻：Lang et al., Cancer Immunol Immunother 2021
- **NeoPredPipe** 安裝/調用：`克隆倉庫並配置 usr_paths.ini（ANNOVAR + NetMHCpan 路徑）`
  - 文獻：Schenck et al., BMC Bioinformatics 2019
- **pVACtools (pVACseq)** 安裝/調用：`pip install pvactools && pvacseq install 相關 IEDB/NetMHCpan 組件`
  - 文獻：Hundal et al., Cancer Immunol Res 2020

### 實驗與質譜驗證

| 軟件 | 版本 | MHC | 運行形態 | 許可 | 接入狀態 | 在本平臺中的角色 |
|---|---|---|---|---|---|---|
| [MHCquant2](https://github.com/nf-core/mhcquant) | 2.x | 1 類/2 類 | 容器流程 | BSD-3-Clause（OpenMS 生態）（許可**待覈對**） | 待接入 | 把預測拉回實測：MS 鑑定的 HLA 配體既可用於驗證候選，也可反哺正常多肽組過濾庫。 |

- **MHCquant2** 安裝/調用：`docker pull ghcr.io/nf-core/mhcquant 或 OpenMS 工作流；輸入 mzML + FASTA`
  - 文獻：Bichmann et al., Proteomics 2019; MHCquant2 2025 更新

## 三、部署與許可風險

- **DTU 系（NetMHCpan / NetChop / NetCTLpan / NetMHCstabpan）不可再分發**：鏡像裏不能打包二進制，部署時由使用方掛載自有安裝目錄，環境變量指向可執行文件；商用需單獨向 `health-software@dtu.dk` 申請。
- **pip 類（MHCflurry / BigMHC / DeepImmuno / MHCnuggets）可入鏡像**，但 BigMHC 倉庫約 5 GB，需只保留 `models/` 與 `src/`，避免鏡像膨脹。
- **網頁/API 類（IEDB、HLAthena）**依賴外部網絡與限速，必須在編排層加重試與緩存，否則批量任務會被限流中斷。
- **R 與 Nextflow 類（antigen.garnish、NeoPredPipe、MHCquant2）**建議獨立容器按需啓動，不進入主進程依賴樹。

## 四、備選擴展池

| 軟件 | 版本 | 運行形態 | 許可 | 在本平臺中的角色 |
|---|---|---|---|---|
| [NetMHCIIpan](https://services.healthtech.dtu.dk/services/NetMHCIIpan-4.3/) | 4.3 | 命令行二進制 | DTU Health Tech 學術許可（許可已覈對） | 若對外服務擴展到 CD4+ 表位，用它替換 MHCnuggets 的 class II 通道。 |
| [MoPepGen](https://github.com/uclahs-cds/package-mopepgen) | 1.x | Python 包 | MIT（見倉庫 LICENSE）（許可**待覈對**） | 覆蓋 circRNA / ncORF / 融合等非經典來源，可作爲非經典肽段的擴展入口。 |
| [NeoFuse](https://github.com/icbi-lab/NeoFuse) | 1.x | 容器流程 | MIT（見倉庫 LICENSE）（許可**待覈對**） | 融合基因來源的新抗原，是剪接來源之外最值得補的一類。 |
| [nf-core/epitopeprediction](https://github.com/nf-core/epitopeprediction) | 2.x | 容器流程 | MIT（流程代碼）（許可**待覈對**） | 把多個預測器編排進統一容器，適合作爲批量對照臂的編排層；外部工具許可仍需逐項處理。 |

## 五、自研軟件接入位（張英海團隊）

- 自研軟件與外部軟件共用同一接入位，不需要修改上游流程代碼：
- 1. 調用 `register_custom(...)` 註冊條目（`key` 唯一、`stage` 取自流程環節枚舉），默認狀態爲 `reserved`，不進入對外服務承諾；
- 2. 按 `software_catalog.Adapter` 契約實現 `predict(peptides, alleles)`，返回記錄字段與 `epitoperank/peptide/iedb.py` 保持一致（`peptide`/`allele`/`mhc_class`/`method`/`method_label`/`score`/`percentile_rank`）；
- 3. 迴歸測試通過後調用 `mark_status(key, 'builtin')` 正式納入服務。
- 預留槽位建議：`zhang_yinghai_*` 前綴分別佔用 `presentation`、`immunogenicity`、`pipeline` 三個環節各一條，即「自研呈遞模型」「自研免疫原性模型」「自研優選流程」，與該團隊交付節奏對齊後再落具體名字。

## 六、需要拍板的事項

- 1. 商用授權：若服務面向醫院/企業收費，DTU 系與 PRIME 必須走商業許可，需先確認預算與採購路徑。
- 2. 深度學習推理資源：BigMHC（CPU 可跑）與自研 ESM-2 是否需要 GPU 節點，決定部署形態（單機 vs 推理服務）。
- 3. 數據許可：HLA Ligand Atlas 與 IEDB 數據的再分發條款，決定正常 HLA 多肽組庫能否隨服務包一同交付。
- 4. 對外口徑：20 個軟件中許可待覈對的條目，在對外材料中只能寫「已評估」，不能寫「已商用授權」。

## 七、選型分批建議

- **第一批（MVP，先跑通端到端）**：netmhcpan、mhcflurry、bigmhc_el、bigmhc_im、netchop、pvacseq
- **第二批（補全流程證據鏈）**：netctlpan、netmhcstabpan、mixmhcpred、prime、mhcnuggets、neofox
- **第三批（對照與驗證臂）**：deepimmuno、iedb_immunogenicity、hlathena、antigen_garnish、neopredpipe、iris、nettcr、mhcquant2

---

生成時間：2026-12-02｜條目數：核心 20 + 備選 4｜待覈對許可：11 條
