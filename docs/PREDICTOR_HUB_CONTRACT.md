# SG_T7 预测证据注册与任务契约

Python 3.11+。核心模块仅依赖标准库；测试需要 pytest。从工作区根目录运行：

```powershell
python -m pytest ./sg_t7_registry/test_predictor_hub.py
```

## 配置项

`config_example.yaml` 使用 YAML 1.2 的 JSON 子集；`load_config(Path(...))` 不接受 YAML 缩进语法。

| 键 | 含义 |
| --- | --- |
| `gates.offline_mode` | 阻止涉衍生肽/HLA/坐标的远程后端。模板默认启用；不代表进程级断网。 |
| `gates.commercial_mode` | 商用审核门禁；请求级授权声明不是许可证核验。 |
| `jobs.timeout_sec` | 每次尝试的协作式超时，不含排队和退避。 |
| `jobs.max_retries` / `jobs.retry_backoff_sec` | 额外尝试次数 / 指数退避基数。 |
| `jobs.max_concurrent` / `jobs.seed` | 并发上限 / 原样传至每次尝试的种子，不修改全局 RNG。 |
| `scoring.ic50_cap_nm` / `scoring.half_life_k_hours` | IC50 封顶值 / 半衰期半饱和常数。 |
| `scoring.dimension_weights` | 五维权重，缺失维度不进入分母。 |
| `tools.<tool_id>.model_version` | 部署端登记的实际模型版本。 |
| `tools.<tool_id>.supported_lengths` / `supported_alleles` | 部署端核实后的支持肽长及 HLA 白名单；空集合不放行。ESM2 填入后须为 18 个不同的 I 类条目。 |
| `tools.<tool_id>.executable_path` | 可选 BYOB 路径声明；模块不读取、不探测、不启动该文件。 |

## 挂载

- `build_registry(config.tools)` 返回工具 ID 到能力元组的映射。静态目录是项目策略模板，不证明发行版许可或预测能力；实际版本、输入支持集和原生输出单位需由接入方核实。未配置不会放行，不猜测 ESM2 的 18 个具体等位基因。
- `adapt_mhctools_backend` 仅封装接入方已发现的本地后端能力，保留实际底层许可、执行隔离、模型版本、分数单位与同源族；门禁使用底层工具的白名单。无自动探测、导入、CLI/HTTP/容器执行或预测模型绑定。占位目录项不能作为实际后端。
- 执行前调用 `validate_prediction_request(capability, request, config.gates, settings.supported_alleles)`；`None` 表示通过，错误码表示禁止调度，违规捆绑抛 `PredictorError`。任务队列只运行调用方提供的异步操作，不会自行推断输入字段或进行后端校验。
- `deduplicate_and_rank_evidence` 消费既有预测分，不生成候选序列。维度、隔离、工具 ID 依次决定代表；同优先级的矛盾分数拒绝处理。各维度内先平均该肽的有效代表分（不同等位基因、不同独立模型仍分别保留），再按有效维度加权。无预测分返回 `None`，排在同层有分候选后；肽文本平分按降序。实验标签不进预测分，自身命中排在同类其他候选后。
- `AsyncPredictorJobManager(config.jobs, result_dir)` 在单个 asyncio 事件循环中使用。调用方先创建结果目录；显式传 `idempotent=True` 才重试超时与 `TransientJobError`。`PredictorError` 及其他未知异常不重试。任务必须可取消，不能在事件循环中同步阻塞；硬超时需要调用方隔离执行。日志只含状态和尝试次数，不记录异常原文、输入、样本标识或任务结果。
- 成功结果原子替换为 `<job_id>_result.json`；重启后可凭 UUID 调用 `load_result` 跳过已完成步骤。未完成任务不恢复内部状态，由调用方重新提交。结果文件的内容与访问控制归调用方负责。

## 失败语义

保留卡片规定的门禁错误码。附加失败：`ERR_OUTBOUND_FORBIDDEN`（禁止外传类别）、`ERR_BACKEND_UNSUPPORTED`（不可绑定的后端）、`ERR_CONFIG_INVALID` / `ERR_SCORING_CONFIG` / `ERR_JOB_CONFIG`（配置）、`ERR_INVALID_SCORE` / `ERR_INVALID_SCORE_UNIT` / `ERR_CONFLICTING_EVIDENCE`（评分）、`ERR_JOB_UNKNOWN`、`ERR_JOB_CANCELED`、`ERR_JOB_TIMEOUT`、`ERR_JOB_TRANSIENT`、`ERR_JOB_EXECUTION`、`ERR_RESULT_NOT_FOUND` / `ERR_RESULT_READ_FAILED` / `ERR_RESULT_WRITE_FAILED`（任务及结果）。
