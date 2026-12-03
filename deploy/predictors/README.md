# 预测器部署指南（Windows 客户端 + Linux 推理端）

## 一句话结论

**这批学术工具不适合装在 Windows 上。** 正确形态是：Windows 只跑客户端（本仓库的桌面端），
预测器统一装在 Linux 服务器上、包成 HTTP 服务，通过 `epitoperank/peptide/remote_predictor.py`
网关调用。这也正好满足 DTU "二进制不得再分发" 的许可约束。

## 为什么 Windows 装不了（实测证据，非推测）

| 工具 | 在 Windows 上的实际结果 |
|---|---|
| mhcflurry | 包能装（2.5.31），但 `mhcflurry-downloads fetch` 解压模型时报 `unsafe archive member path: models/weights_HLA-A*02:06-...npz` —— 归档内文件名含 `:`（HLA 等位基因写法），Windows 不允许该字符，**无解** |
| neofox | `pip install neofox` 在构建阶段失败（biopython / pysam / cython 需编译），且它锁 `numpy<1.27`、`pandas<2.3` |
| pvactools | 依赖锁死 `numpy==1.26.4`、`pandas<2.1`、`mhcflurry==2.0.6`、`mhcnuggets==2.4.1`、`biopython==1.77`，与 mhcflurry 2.5.x 环境互斥，且 biopython 1.77 在 Python 3.11 上需自行编译 |
| MixMHCpred / PRIME | GitHub release **没有二进制资产**（`assets: []`），只能从 GfellerLab 官网表单下载 |
| NetChop / NetCTLpan / NetMHCstabpan / NetMHCIIpan | DTU 学术许可，需本人申请后邮件收到下载链接，禁止再分发 |
| DeepImmuno | 锁 TensorFlow 2.3（Python ≤3.8），现代环境装不上 |
| NeoPredPipe | 依赖 ANNOVAR（需注册，非免费） |
| IRIS | R 脚本 + NetMHCpan 二进制 |
| HLAthena | 无离线包，仅网页提交或向作者申请 |

**根因**：这些工具各自锁死不同版本的科学计算栈（numpy/pandas 互相冲突），天生要"一工具一环境"；
再加上 Windows 的文件名限制与缺少编译链，合装必然失败。

## 架构

```
Windows 桌面端（本仓库）
   └─ remote_predictor.py  ──HTTP──▶  Linux 推理服务器
                                       ├─ /opt/epitoperank-predictors/mhcflurry  (venv)
                                       ├─ /opt/epitoperank-predictors/neofox     (venv)
                                       ├─ /opt/epitoperank-predictors/pvactools  (venv)
                                       ├─ /opt/epitoperank-predictors/dtu/       (DTU 二进制，本人申请)
                                       └─ predictor_service_template.py (FastAPI, :9100)
```

## 部署步骤

### 1. 服务器（Linux）

```bash
git clone <本仓库> /opt/EpitopeRank-ESM2 && cd /opt/EpitopeRank-ESM2

# 基础工具（mhcflurry 必装，neofox/pvactools 按需）
WITH_NEOFOX=1 bash deploy/predictors/setup_predictors_linux.sh

# 若已拿到 DTU 二进制，放到 dtu/ 后检查
bash deploy/predictors/setup_predictors_linux.sh --with-dtu
```

脚本会为每个工具建独立 venv（避免版本互斥），并下载 mhcflurry 模型。

### 2. 起网关服务

```bash
export EPITOPERANK_PREDICTOR_API_KEY='换成你的密钥'
/opt/epitoperank-predictors/mhcflurry/bin/python -m uvicorn \
    deploy.predictor_service_template:app --host 0.0.0.0 --port 9100
```

服务端契约与扩展方式见 `deploy/predictor_service_template.py` 顶部注释：
在 `RUNNERS` 里注册一个函数即可新增一个工具。

### 3. 客户端（Windows）配置

`.env`（项目根与 `dist/.env` 都要写，桌面 exe 读同目录那份）：

```conf
EPITOPERANK_REMOTE_PREDICTORS={"mhcflurry": {"url": "http://<server>:9100/predict", "api_key": "<密钥>"}}
```

### 4. 验证

```bash
python scripts/check_predictors.py          # 应看到对应工具变成「云端可用」
```

## 各工具落位建议

| 工具 | 建议位置 | 说明 |
|---|---|---|
| IEDB（NetMHCpan-4.1 / NetMHCIIpan / processing / mhcnp） | ✅ 已在云端 | 平台默认通道，联网即用 |
| ESM-2 LoRA + BigMHC-IM | ✅ 已在云端 | `EPITOPERANK_ESM2_URL` 已配，实测可打分 |
| MHCflurry | 服务器 venv | 本地离线兜底，Linux 上模型可正常解压 |
| NeoFox | 服务器 venv | 参考数据大（数 GB），按需下载 |
| pVACtools | 服务器 venv | 与 mhcflurry 2.0.6 同环境；真跑还需 IEDB 工具 |
| NetChop / NetCTLpan / NetMHCstabpan | 服务器 `dtu/` | 学术申请后挂载，不进镜像 |
| MixMHCpred / PRIME | 服务器 `dtu/` 同级 | 官网表单下载后编译 `lib/PRIME.cc` |
| DeepImmuno | 单独 Docker（python 3.6 + TF 2.3） | 只在需要对照时启动 |
| NeoPredPipe / IRIS / MHCquant2 | 各自容器 | MHCquant2 直接用 nf-core 镜像 |
| HLAthena | 人工网页提交 | 无离线包，不纳入自动化 |

## 已知限制

- 平台侧 `apply_remote_predictors` 目前只消费 `netchop` / `netctlpan` / `netmhcstabpan` /
  `mixmhcpred` / `prime` / `deepimmuno` 六个工具的打分（见 `pipeline.REMOTE_FIELD_MAP`），
  新增工具需要在映射表里登记字段名。
- 云端预测器失败只让对应列留空，不会阻断主流程，也不会伪造分数。

## 已部署实例（2026-12-01）

| 项 | 值 |
|---|---|
| 服务器 | `wang_zi_wei@123.255.66.81:39145`（n001，CentOS 8，CPU） |
| 工具 | MHCflurry 2.5.31（affinity） |
| venv | `~/epitoperank-predictors/venv-mhcflurry`（复制 ESM-2 venv，复用 torch/numpy，不动生产环境） |
| 模型 | `/tmp/epitoperank-mhcflurry/models_class1_presentation/models`（190 MB，44 文件） |
| 服务 | `127.0.0.1:9110`，`predictor_service_mhcflurry.py` |
| 进程/日志 | `~/epitoperank-predictors/service.pid` / `service.log` |
| 密钥 | 服务器 `service.env`（chmod 600），客户端 `.env` 已配置 |
| 临时公网地址 | `https://leaf-clubs-animal-survey.trycloudflare.com`（quick tunnel，重启会变） |

重启服务（服务器上执行）：

```bash
cd ~/epitoperank-predictors
set -a; . ./service.env; set +a
export MHCFLURRY_MODELS_DIR=/tmp/epitoperank-mhcflurry/models_class1_presentation/models
nohup venv-mhcflurry/bin/python -m uvicorn predictor_service_mhcflurry:app \
    --host 127.0.0.1 --port 9110 > service.log 2>&1 &
echo $! > service.pid
```

**注意**：模型在 `/tmp`，机器重启后会清空。长期运行请：
1. 把模型复制到家目录（NFS 不能跑 filelock，但可作冷备）；
2. 重启后从冷备复制回 `/tmp`；
3. 用 named tunnel 固定公网域名（quick tunnel 地址每次启动都会变）。
