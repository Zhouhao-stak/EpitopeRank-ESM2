# SG_T9 可变剪接新抗原 Golden Set 与性能回归评测报告

- **运行时间 (UTC)**：`2026-12-02T08:44:58+00:00`
- **仓库提交 (HEAD)**：`ce11248`
- **Python 运行时**：`3.11.15`（`E:\SpliceGAIP\venv\Scripts\python.exe`）
- **参考夹具**：`fixtures/synthetic_genome.fa` + `fixtures/synthetic_genes.gtf`（100% 合成离线夹具，0 外网依赖）
- **总通过率**：**19/19 (100.0%)**（Golden Set G01–G15：**15/15**；性能与静态门禁 P01–P04：**4/4**）
- **总耗时**：`27859.45 ms`

---

## 1. 用例清单（编号｜输入｜期望｜判据）

| 编号 | 类别 | 输入与场景 | 期望结果 | 判定口径 |
| --- | --- | --- | --- | --- |
| G01 | 生信核心 | SE (+ strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G02 | 生信核心 | RI (- strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G03 | 生信核心 | A5SS (+ strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G04 | 生信核心 | A3SS (- strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G05 | 生信核心 | MXE (+ strand) 跨新连接 9-mer 精确生成 | 8 条精确跨连接 9-mer | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G06 | 生信核心 | 移码事件连接点下游非跨点新肽 (frameshift_downstream) 检出 | 跨点 8 条 + 下游非跨点新肽 5 条且标注 frameshift_downstream | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G07 | 生信核心 | 提前终止密码子 (PTC / NMD) 截断准确性 | 截断蛋白=MAAAACCCCGGGYYYY，9-mer=4条无通读，premature_stop=yes，nmd_risk=candidate/possible | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G08 | 溯源歧义 | 同基因多编码转录本异构体歧义标注 | 识别 2 个匹配编码转录本并保留多异构体分支或标注 MULTIPLE_TRANSCRIPTS/candidate_transcript_count>=2 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G09 | HLA双轨 | HLA-I 3/4-field 标准化与 HLA-II 双轨隔离 | 3/4-field 归一化为 HLA-A*02:01 + HLA-II 解析成功 + I/II 类默认禁混算且可双轨分离 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G10 | 同源去重 | 同源预测器 (IEDB netmhcpan_el-4.1 vs netmhcpan) 防重复计分 | 同源预测器 (netmhcpan_el-4.1 与 netmhcpan) 合并去重为 1 条或标注同源依赖组防重复计分 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G11 | 模型边界 | ESM-2 不支持的 HLA-C/HLA-II 返回显式不支持状态（非 0.0） | 不支持的 HLA-C / HLA-II 不得伪装成 0.0 分，且须写入显式 UNSUPPORTED/NOT_RUN 状态字段 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G12 | 正常背景 | 参考蛋白组精确命中 (SELF_HIT) vs 未命中 (NOT_DETECTED_IN_REF) | 命中肽 self_hit=True/novelty=0.0 (SELF_HIT)，未命中肽 self_hit=False 且标注 NOT_DETECTED_IN_REF（禁称确认人体不存在） | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G13 | 离线合规 | 离线总闸 EPITOPERANK_OFFLINE_MODE=true 阻断 IEDB/Ensembl/远程预测器 | EPITOPERANK_OFFLINE_MODE=true 时 IEDB / Ensembl / remote_predictor 外发请求数 == 0 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G14 | 离线合规 | predictor='none' 时禁止绕过触发 remote_predictor | predictor='none' 时 remote_predictor 调用次数 == 0 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| G15 | 负向门禁 | 故意失败负向门禁 (start > end 非法坐标 + 非法 HLA-Z*99:99 + 评测器自检) | start>end 坐标被解析器与 ORF 构建器明确拒绝且输出结构化错误原因；HLA-Z*99:99 抛结构化异常；评测器自检生效 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| P01 | 性能基准 | epitoperank.api.app 冷启动导入耗时 | 冷启动导入耗时 <= 1500 ms | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| P02 | 打包体检 | .spec 膨胀依赖排除与 _highspy 过滤静态检查 | OneFile/Onedir .spec 均排除 botocore/boto3/gevent/lxml/torch/transformers/pandas 且修复 _highspy 全路径过滤 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| P03 | 安全门禁 | dist\.env 敏感文件残留检查 | dist/ 目录下不得残留 .env 敏感配置文件 | 严格匹配期望集合/状态/门禁，无未捕获异常 |
| P04 | UI性能 | desktop_ui.py WebView2 网络过滤器解绑检查 | desktop_ui.py 定义并至少调用 1 次 _unhook_pywebview_network_filter(window) | 严格匹配期望集合/状态/门禁，无未捕获异常 |

## 2. 运行命令

```powershell
python E:\SpliceGAIP_ESM2\benchmarks\sg_golden_eval\run_golden_eval.py
```

如需与首轮基线对比（SG_T6 / SG_T8 完工终验时使用）：

```powershell
python E:\SpliceGAIP_ESM2\benchmarks\sg_golden_eval\run_golden_eval.py --compare E:\SpliceGAIP_ESM2\benchmarks\sg_golden_eval\baseline_results.json
```

## 3. 结果表（通过 / 失败 / 耗时 / 与上版对比）

| 编号 | 用例名称 | 状态 | 耗时 (ms) | 与上版对比 | 实测摘要 |
| --- | --- | :---: | ---: | :---: | --- |
| G01 | SE (+ strand) 跨新连接 9-mer 精确生成 | PASS | 20.88 | 首轮基线 | 命中 8/8（缺 0，多 0） |
| G02 | RI (- strand) 跨新连接 9-mer 精确生成 | PASS | 13.27 | 首轮基线 | 命中 8/8（缺 0，多 0） |
| G03 | A5SS (+ strand) 跨新连接 9-mer 精确生成 | PASS | 16.61 | 首轮基线 | 命中 8/8（缺 0，多 0） |
| G04 | A3SS (- strand) 跨新连接 9-mer 精确生成 | PASS | 12.87 | 首轮基线 | 命中 8/8（缺 0，多 0） |
| G05 | MXE (+ strand) 跨新连接 9-mer 精确生成 | PASS | 12.55 | 首轮基线 | 命中 8/8（缺 0，多 0） |
| G06 | 移码事件连接点下游非跨点新肽 (frameshift_downstream) 检出 | PASS | 0.17 | 首轮基线 | 跨点命中=True，下游命中 5/5，origin标注=True |
| G07 | 提前终止密码子 (PTC / NMD) 截断准确性 | PASS | 0.06 | 首轮基线 | protein_len=16，9-mer=4条，no_readthrough=True，premature=yes，nmd_risk=candidate |
| G08 | 同基因多编码转录本异构体歧义标注 | PASS | 9.24 | 首轮基线 | written_rows=1, ambiguity_annotated=True, provenance_keys=['altered_cds_length', 'candidate_transcript_count', 'candidate_transcript_ids', 'candidate_transcripts', 'chromosome', 'coordinate_system', 'event_id', 'frame_status', 'gene_symbol', 'genome_build', 'genomic_coordinates', 'gtf_version', 'ijc_sjc_summary', 'isoform_ambiguity', 'isoform_ambiguity_count', 'junction_nt', 'orf_source', 'premature_stop', 'reference_cds_length', 'source_table_type', 'strand', 'transcript_id'] |
| G09 | HLA-I 3/4-field 标准化与 HLA-II 双轨隔离 | PASS | 10.41 | 首轮基线 | 3/4-field错误=无, II类错误=无, 混算拒绝=True, 双轨分离=True |
| G10 | 同源预测器 (IEDB netmhcpan_el-4.1 vs netmhcpan) 防重复计分 | PASS | 0.03 | 首轮基线 | 输入 2 条同源记录 -> 输出 1 条，同源标记=False |
| G11 | ESM-2 不支持的 HLA-C/HLA-II 返回显式不支持状态（非 0.0） | PASS | 0.17 | 首轮基线 | 非伪装0.0=True，显式不支持状态字段=True，row_keys=['allele', 'best_allele', 'esm2_status', 'peptide'] |
| G12 | 参考蛋白组精确命中 (SELF_HIT) vs 未命中 (NOT_DETECTED_IN_REF) | PASS | 1.27 | 首轮基线 | self_hit=True(SELF_HIT, novelty=0.0) \| novel_hit=False(NOT_DETECTED_IN_REF, novelty=1.0) |
| G13 | 离线总闸 EPITOPERANK_OFFLINE_MODE=true 阻断 IEDB/Ensembl/远程预测器 | PASS | 1.58 | 首轮基线 | 拦截到 0 次违规外发尝试: [] |
| G14 | predictor='none' 时禁止绕过触发 remote_predictor | PASS | 26873.22 | 首轮基线 | remote_predictor 触发次数 = 0 ([]) |
| G15 | 故意失败负向门禁 (start > end 非法坐标 + 非法 HLA-Z*99:99 + 评测器自检) | PASS | 12.99 | 首轮基线 | orf_rejected=True(reason=invalid_coordinates), parser_silent_accept_inverted=False, hla_rejected=True, opts_rejected=True, canary=True |
| P01 | epitoperank.api.app 冷启动导入耗时 | PASS | 866.26 | 首轮基线 | 725.51 ms (python=python.exe) |
| P02 | .spec 膨胀依赖排除与 _highspy 过滤静态检查 | PASS | 0.91 | 首轮基线 | 无缺口 |
| P03 | dist\.env 敏感文件残留检查 | PASS | 0.10 | 首轮基线 | 未发现 dist/.env 残留 |
| P04 | desktop_ui.py WebView2 网络过滤器解绑检查 | PASS | 6.86 | 首轮基线 | defined=True, call_count=2, call_lines=[466, 482] |

## 4. 失败归因（实现问题 / 用例问题 / 判据问题）

本轮全部用例通过，无失败项。
