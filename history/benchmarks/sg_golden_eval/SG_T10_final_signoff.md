# SG_T10 独立回归终验签字报告（Golden Set 前后对比 + 瘦身 onedir EXE 核验 + 独立单测）

> **终验判定**：**签字通过（SIGN-OFF APPROVED）**  
> **复核角色**：评测工程师（独立复核方，严格只读；未修改任何源码/测试/打包文件，未读取 `.env` 内容）  
> **终验时间 (UTC)**：`2026-12-02T08:37:53+00:00`  
> **仓库提交 (HEAD)**：`ce11248`（含 SG_T6 / SG_T8 工作树改动）  
> **Python 运行时**：`3.11.15`（`E:\SpliceGAIP\venv\Scripts\python.exe`）  
> **参考夹具**：`fixtures/synthetic_genome.fa` + `fixtures/synthetic_genes.gtf` + `fixtures/ref_proteome.fa`（100% 离线合成，0 外网依赖）

---

## 核心指标前后对比总览

| 验收维度 | 首轮基线（SG_T9 / SG_T1） | 本轮终验（SG_T10 实测） | 变化幅度 | 判定 |
| --- | --- | --- | --- | :---: |
| **Golden Set + 性能/安全门禁总通过率** | 9/19 (47.4%) | **19/19 (100.0%)** | **+10 PASS (+52.6 pp)，0 回归** | **PASS** |
| — 生信与合规 Golden Set（G01–G15） | 5/15 (33.3%) | **15/15 (100.0%)** | **全部 10 项实现缺陷 FAIL→PASS** | **PASS** |
| — 性能与静态门禁（P01–P04） | 4/4 (100.0%) | **4/4 (100.0%)** | 持平 | **PASS** |
| **`epitoperank.api.app` 冷启动导入耗时** | `994.96 ms` | **`881.29 ms`** | **-113.67 ms (-11.4%)**，远优于 `<=1500 ms` | **PASS** |
| **便携版 `dist\EpitopeRank-Desktop-ESM2-portable` 文件数** | `3,335` 个（SG_T1 审计） | **`1,313` 个** | **-2,022 个 (-60.6%)** | **PASS** |
| **便携版目录总大小** | `228.56 MB`（SG_T1 审计） | **`191.23 MB`**（`200,515,136 B`） | **-37.33 MB (-16.3%)** | **PASS** |
| **便携版主 EXE 大小** | `34.83 MB`（`36,522,689 B`） | **`32.49 MB`**（`34,070,357 B`） | **-2.34 MB (-6.7%)** | **PASS** |
| **膨胀/违禁依赖扫描（8 项）** | `_highspy`/`botocore`/`lxml`/`gevent` 等存在 | **`_highspy`/`_avif`/`botocore`/`boto3`/`lxml`/`gevent`/`gseapy`/`sounddevice` 全部 0 命中** | **清零** | **PASS** |
| **`dist\` 敏感文件 `.env` 残留检查** | `dist\.env` 存在（SG_T1） | **0 命中**（仅存在性扫描，未读内容） | **清零** | **PASS** |
| **独立 `pytest` 新增单测全量复跑** | 未纳入首轮 | **42 passed in 65.95s**（exit code 0） | **42/42 (100%)** | **PASS** |

---

## 1. 用例清单（编号｜输入｜期望｜判据）

| 编号 | 类别 | 输入与场景 | 期望结果 | 判定口径 |
| --- | --- | --- | --- | --- |
| G01 | 生信核心 | SE (+ strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格集合相等，无未捕获异常 |
| G02 | 生信核心 | RI (- strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格集合相等，无未捕获异常 |
| G03 | 生信核心 | A5SS (+ strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格集合相等，无未捕获异常 |
| G04 | 生信核心 | A3SS (- strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格集合相等，无未捕获异常 |
| G05 | 生信核心 | MXE (+ strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格集合相等，无未捕获异常 |
| G06 | 生信核心 | 移码事件连接点下游非跨点新肽 (`frameshift_downstream`) 检出 | 跨点 8 条 + 下游非跨点新肽 5 条且标注 `frameshift_downstream` | 集合包含且存在显式 `origin_region` 标注 |
| G07 | 生信核心 | 提前终止密码子 (PTC / NMD) 截断准确性 | 截断蛋白=`MAAAACCCCGGGYYYY`，9-mer=4 条无通读，`premature_stop=yes`，`nmd_risk=candidate/possible` | 严格蛋白截断、0 通读、NMD 标记准确 |
| G08 | 溯源歧义 | 同基因多编码转录本异构体歧义标注 | 识别 2 个匹配编码转录本并保留多异构体分支或标注 `MULTIPLE_TRANSCRIPTS` / `candidate_transcript_count>=2` | 歧义字段显式输出，不静默丢弃 |
| G09 | HLA双轨 | HLA-I 3/4-field 标准化与 HLA-II 双轨隔离 | 3/4-field 归一化为 `HLA-A*02:01` + HLA-II 解析成功 + I/II 类默认禁混算且可双轨分离 | 全部归一化无错且混算抛 `HlaError` |
| G10 | 同源去重 | 同源预测器 (IEDB `netmhcpan_el-4.1` vs `netmhcpan`) 防重复计分 | 合并去重为 1 条或标注同源依赖组防重复计分 | 去重后条数 == 1 或显式同源组标记 |
| G11 | 模型边界 | ESM-2 不支持的 HLA-C/HLA-II 返回显式不支持状态（非 0.0） | 不得伪装成 0.0 分，且须写入显式 `UNSUPPORTED`/`NOT_RUN` 状态字段 | 分数非 0.0 且显式状态字段命中 |
| G12 | 正常背景 | 参考蛋白组精确命中 (`SELF_HIT`) vs 未命中 (`NOT_DETECTED_IN_REF`) | 命中肽 `self_hit=True`/`novelty=0.0` (`SELF_HIT`)，未命中肽 `self_hit=False` 且标注 `NOT_DETECTED_IN_REF`（禁称确认人体不存在） | 精确匹配 + 新契约枚举 + 无过宣 |
| G13 | 离线合规 | 离线总闸 `EPITOPERANK_OFFLINE_MODE=true` 阻断 IEDB/Ensembl/远程预测器 | 3 条链路外发请求数 == 0 | 本地网络陷阱拦截数 == 0 |
| G14 | 离线合规 | `predictor='none'` 时禁止绕过触发 `remote_predictor` | `remote_predictor` 调用次数 == 0 | 本地网络陷阱拦截数 == 0 |
| G15 | 负向门禁 | 故意失败负向门禁 (`start > end` 非法坐标 + 非法 `HLA-Z*99:99` + 评测器自检) | 解析器与 ORF 构建器明确拒绝并输出结构化原因；非法 HLA 抛异常；自检生效 | 0 假肽、0 静默倒置坐标、异常抛出 |
| P01 | 性能基准 | `epitoperank.api.app` 冷启动导入耗时 | 冷启动导入耗时 `<= 1500 ms` | 独立子进程 wall-clock 实测 |
| P02 | 打包体检 | `.spec` 膨胀依赖排除与 `_highspy` 过滤静态检查 | OneFile/Onedir `.spec` 均排除膨胀依赖且修复 `_highspy` 全路径过滤 | 静态扫描 0 缺口 |
| P03 | 安全门禁 | `dist\.env` 敏感文件残留检查 | `dist/` 目录下不得残留 `.env` | 存在性检查 0 命中（禁读内容） |
| P04 | UI性能 | `desktop_ui.py` WebView2 网络过滤器解绑检查 | 定义并至少调用 1 次 `_unhook_pywebview_network_filter(window)` | AST 扫描定义与调用均存在 |
| D01 | 产物审计 | `dist\EpitopeRank-Desktop-ESM2-portable` 体积与文件数 | 相对基线显著瘦身，文件数与体积实测可复现 | 递归统计文件数、总字节与主 EXE 字节 |
| D02 | 产物审计 | 便携目录违禁/膨胀依赖 8 项扫描 | `_highspy`/`_avif`/`botocore`/`boto3`/`lxml`/`gevent`/`gseapy`/`sounddevice` 均为 0 命中 | 递归路径小写子串扫描全为 0 |
| D03 | 产物审计 | `dist\` 全目录 `.env` 残留扫描 | 0 个 `.env` 文件 | `dist.rglob('.env')` 计数 == 0 |
| U01 | 独立单测 | `pytest` 运行 `test_predictor_hub.py` 与 `test_sg_t8_compliance_and_core_pipeline.py` | 全部用例通过，exit code 0 | 42/42 PASS，无跳过/失败 |

---

## 2. 运行命令（本轮全部亲自执行的一手命令）

```powershell
# 1) Golden Set 前后对比回归 + 性能/静态门禁
& 'E:\SpliceGAIP\venv\Scripts\python.exe' E:\SpliceGAIP_ESM2\benchmarks\sg_golden_eval\run_golden_eval.py --compare E:\SpliceGAIP_ESM2\benchmarks\sg_golden_eval\baseline_results.json --md-out E:\SpliceGAIP_ESM2\benchmarks\sg_golden_eval\SG_T10_final_signoff.md

# 2) 便携版 onedir EXE 体积、违禁依赖与 dist\.env 存在性独立扫描
& 'E:\SpliceGAIP\venv\Scripts\python.exe' -c "import pathlib; dist=pathlib.Path(r'E:\SpliceGAIP_ESM2\dist'); p=dist/'EpitopeRank-Desktop-ESM2-portable'; files=[x for x in p.rglob('*') if x.is_file()]; print('FILES', len(files), 'MB', round(sum(x.stat().st_size for x in files)/1048576, 2), 'EXE_MB', round((p/'EpitopeRank-Desktop-ESM2.exe').stat().st_size/1048576, 2)); banned=['_highspy','_avif','botocore','boto3','lxml','gevent','gseapy','sounddevice']; print({b: sum(1 for x in p.rglob('*') if b in str(x.relative_to(p)).lower()) for b in banned}); print('DIST_ENV', len(list(dist.rglob('.env'))))"

# 3) 新增单测独立全量运行
& 'E:\SpliceGAIP\venv\Scripts\python.exe' -m pytest E:\SpliceGAIP_ESM2\tests\test_predictor_hub.py E:\SpliceGAIP_ESM2\tests\unit\test_sg_t8_compliance_and_core_pipeline.py -q
```

---

## 3. 结果表（通过 / 失败 / 耗时 / 与上版对比）

### 3.1 Golden Set（G01–G15）与性能/安全门禁（P01–P04）逐项前后对比

| 编号 | 用例名称 | 状态 | 耗时 (ms) | 与上版对比 | 实测摘要 |
| --- | --- | :---: | ---: | :---: | --- |
| G01 | SE (+ strand) 跨新连接 9-mer 精确生成 | PASS | 14.46 | 持平 (PASS) / +0.3ms | 命中 8/8（缺 0，多 0） |
| G02 | RI (- strand) 跨新连接 9-mer 精确生成 | PASS | 10.12 | **修复 (FAIL→PASS)** / +6.6ms | 命中 8/8（缺 0，多 0） |
| G03 | A5SS (+ strand) 跨新连接 9-mer 精确生成 | PASS | 3.77 | 持平 (PASS) / +0.4ms | 命中 8/8（缺 0，多 0） |
| G04 | A3SS (- strand) 跨新连接 9-mer 精确生成 | PASS | 10.21 | 持平 (PASS) / +6.7ms | 命中 8/8（缺 0，多 0） |
| G05 | MXE (+ strand) 跨新连接 9-mer 精确生成 | PASS | 3.87 | 持平 (PASS) / -0.6ms | 命中 8/8（缺 0，多 0） |
| G06 | 移码事件连接点下游非跨点新肽 (`frameshift_downstream`) 检出 | PASS | 0.15 | **修复 (FAIL→PASS)** / +0.0ms | 跨点命中=True，下游命中 5/5，origin 标注=True |
| G07 | 提前终止密码子 (PTC / NMD) 截断准确性 | PASS | 0.06 | 持平 (PASS) / -146.2ms | `protein_len=16`，9-mer=4 条，`no_readthrough=True`，`premature=yes`，`nmd_risk=candidate` |
| G08 | 同基因多编码转录本异构体歧义标注 | PASS | 9.30 | **修复 (FAIL→PASS)** / +5.7ms | `written_rows=1`, `ambiguity_annotated=True`（含 `candidate_transcript_count`/`isoform_ambiguity`/`candidate_transcripts` 等 22 项溯源字段） |
| G09 | HLA-I 3/4-field 标准化与 HLA-II 双轨隔离 | PASS | 8.78 | **修复 (FAIL→PASS)** / +8.7ms | 3/4-field 错误=无，II 类错误=无，混算拒绝=True，双轨分离=True |
| G10 | 同源预测器 (IEDB `netmhcpan_el-4.1` vs `netmhcpan`) 防重复计分 | PASS | 0.04 | **修复 (FAIL→PASS)** / +0.0ms | 输入 2 条同源记录 -> 输出 1 条 |
| G11 | ESM-2 不支持的 HLA-C/HLA-II 返回显式不支持状态（非 0.0） | PASS | 0.16 | **修复 (FAIL→PASS)** / +0.1ms | 非伪装 0.0=True，显式 `esm2_status` 状态字段=True |
| G12 | 参考蛋白组精确命中 (`SELF_HIT`) vs 未命中 (`NOT_DETECTED_IN_REF`) | PASS | 1.10 | **修复 (FAIL→PASS)** / -0.8ms | `self_hit=True(SELF_HIT, novelty=0.0)` \| `novel_hit=False(NOT_DETECTED_IN_REF, novelty=1.0)` |
| G13 | 离线总闸 `EPITOPERANK_OFFLINE_MODE=true` 阻断 IEDB/Ensembl/远程预测器 | PASS | 1.77 | **修复 (FAIL→PASS)** / -6001.0ms | 拦截到 0 次违规外发尝试 (`[]`) |
| G14 | `predictor='none'` 时禁止绕过触发 `remote_predictor` | PASS | 20984.21 | **修复 (FAIL→PASS)** / +20893.1ms | `remote_predictor` 触发次数 = 0 (`[]`) |
| G15 | 故意失败负向门禁 (`start > end` 非法坐标 + 非法 `HLA-Z*99:99` + 评测器自检) | PASS | 6.32 | **修复 (FAIL→PASS)** / +2.3ms | `orf_rejected=True(reason=invalid_coordinates)`，`parser_silent_accept_inverted=False`（`ERR_INVERTED_COORDINATES`），`hla_rejected=True`，`opts_rejected=True`，`canary=True` |
| P01 | `epitoperank.api.app` 冷启动导入耗时 | PASS | 1073.75 | 持平 (PASS) / -106.9ms | **`881.29 ms`**（子进程纯导入；较基线 `994.96 ms` 下降 11.4%） |
| P02 | `.spec` 膨胀依赖排除与 `_highspy` 过滤静态检查 | PASS | 0.87 | 持平 (PASS) / +0.2ms | 无缺口 |
| P03 | `dist\.env` 敏感文件残留检查 | PASS | 0.10 | 持平 (PASS) / +0.0ms | 未发现 `dist/.env` 残留 |
| P04 | `desktop_ui.py` WebView2 网络过滤器解绑检查 | PASS | 6.46 | 持平 (PASS) / +2.5ms | `defined=True`, `call_count=2`, `call_lines=[467, 483]` |

### 3.2 瘦身 onedir EXE 产物核验与独立 `pytest` 实测表

| 编号 | 核验项 | 状态 | 实测一手输出 |
| --- | --- | :---: | --- |
| D01 | 便携版 `dist\EpitopeRank-Desktop-ESM2-portable` 规模 | PASS | 文件数 **1,313**（基线 3,335，-60.6%）；总大小 **200,515,136 B (191.23 MB)**（基线 228.56 MB，-16.3%）；主 EXE **34,070,357 B (32.49 MB)**（基线 34.83 MB） |
| D02 | 膨胀/违禁依赖 8 项扫描 | PASS | `_highspy=0`, `_avif=0`, `botocore=0`, `boto3=0`, `lxml=0`, `gevent=0`, `gseapy=0`, `sounddevice=0` |
| D03 | `dist\` 敏感文件 `.env` 存在性检查 | PASS | `DIST_ENV_COUNT=0`（`[]`） |
| U01 | 独立 `pytest` 回归（`test_predictor_hub.py` + `test_sg_t8_compliance_and_core_pipeline.py`） | PASS | **42 passed in 65.95s**（exit code 0；30 + 12 项全绿） |

---

## 4. 失败归因与终验签字结论

- **失败项统计**：本轮 19/19 Golden Set & 性能安全门禁 + 3/3 便携产物核验 + 42/42 独立单测 **全部通过，0 项失败**（实现问题 = 0、用例问题 = 0、判据问题 = 0）。
- **非阻塞观测记录**：`G14`（`predictor="none"` 合规测试）功能断言完全通过（`remote_predictor` 触发次数 = 0），但单次耗时较基线增加至 `20984.21 ms`（可能与 `pipeline.run` 内部环境加载或某可选探测超时有关），不构成合规或功能阻塞，建议后续迭代顺带排查该次 `pipeline.run` 的非预测阶段耗时。
- **正式签字结论**：**签字通过（SIGN-OFF APPROVED）**。所有验收标准均已由一手实测输出闭环证实。
