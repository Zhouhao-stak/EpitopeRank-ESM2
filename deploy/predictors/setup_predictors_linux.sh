#!/usr/bin/env bash
# 在 Linux 服务器上安装新抗原预测器，并把它们包成平台可调用的 HTTP 服务。
#
# 为什么必须 Linux：这批学术工具的依赖在 Windows 上编译不过，且 mhcflurry 的模型
# 文件名含 HLA 等位基因的 ":"（Windows 非法字符），解压即失败。写在 Windows 上装
# 只会得到一堆半成品环境。
#
# 用法（Ubuntu 22.04 / Debian 12，root 或 sudo）：
#   bash deploy/predictors/setup_predictors_linux.sh              # 装 Python 系工具
#   bash deploy/predictors/setup_predictors_linux.sh --with-dtu   # 额外检查 DTU 二进制
#   WITH_NEOFOX=1 bash deploy/predictors/setup_predictors_linux.sh
#
# 装完启动网关服务：
#   bash deploy/predictors/setup_predictors_linux.sh --serve
#
set -euo pipefail

ROOT="${PREDICTOR_ROOT:-/opt/epitoperank-predictors}"
PORT="${PREDICTOR_PORT:-9100}"
API_KEY="${EPITOPERANK_PREDICTOR_API_KEY:-}"
PY_BIN="${PY_BIN:-python3.11}"
WITH_DTU=0
SERVE=0
for arg in "$@"; do
  case "$arg" in
    --with-dtu) WITH_DTU=1 ;;
    --serve) SERVE=1 ;;
    *) echo "未知参数: $arg"; exit 2 ;;
  esac
done

log() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

if [[ "$(uname -s)" != "Linux" ]]; then
  echo "本脚本只用于 Linux。Windows 上请勿安装这些工具，改用远程网关调用（见 deploy/predictors/README.md）。"
  exit 1
fi

log "系统依赖"
if have apt-get; then
  apt-get update -qq
  apt-get install -y -qq build-essential gfortran libgomp1 python3-venv python3-pip git curl \
    libbz2-dev liblzma-dev zlib1g-dev >/dev/null
else
  echo "非 apt 系统，请自行确保 build-essential / python3-venv / git 就绪"
fi

# 每个工具一个独立 venv：它们的 numpy/pandas 版本互相锁死，合装必然打架。
make_venv() {
  local name="$1"; shift
  local dir="$ROOT/$name"
  if [[ ! -x "$dir/bin/python" ]]; then
    log "创建 venv: $dir"
    "$PY_BIN" -m venv "$dir"
  fi
  "$dir/bin/python" -m pip install -q -U pip
  log "安装 $name 的依赖: $*"
  "$dir/bin/python" -m pip install -q "$@"
}

# ---- 1. MHCflurry（亲和力 + 呈递，纯 Python，Linux 上模型能正常解压） ----
make_venv mhcflurry mhcflurry
log "下载 MHCflurry 模型（约 100 MB）"
"$ROOT/mhcflurry/bin/mhcflurry-downloads" fetch >/dev/null
"$ROOT/mhcflurry/bin/python" - <<'PY'
import mhcflurry
p = mhcflurry.Class1AffinityPredictor.load()
print("MHCflurry OK:", mhcflurry.__version__)
PY

# ---- 2. NeoFox（注释与优选；依赖 numpy<1.27 / pandas<2.3） ----
if [[ "${WITH_NEOFOX:-0}" == "1" ]]; then
  make_venv neofox neofox
  log "下载 NeoFox 参考数据（数 GB，可先跳过）"
  "$ROOT/neofox/bin/neofox-conf" >/dev/null 2>&1 || echo "neofox-conf 需要手动执行：$ROOT/neofox/bin/neofox-conf"
fi

# ---- 3. pVACtools（锁定 numpy==1.26.4 / pandas<2.1 / mhcflurry==2.0.6） ----
if [[ "${WITH_PVACTOOLS:-0}" == "1" ]]; then
  make_venv pvactools pvactools
  echo "pVACseq 真正出结果还需要 NetMHCpan 等 IEDB 工具：$ROOT/pvactools/bin/pvacseq install"
fi

# ---- 4. DTU 系（需本人学术申请，二进制不可随镜像分发） ----
if [[ "$WITH_DTU" == "1" ]]; then
  log "检查 DTU 二进制（需你自行申请后放到 $ROOT/dtu/）"
  mkdir -p "$ROOT/dtu"
  for exe in netMHCpan netchop netMHCstabpan netMHCIIpan netctlpan; do
    found="$(find "$ROOT/dtu" -maxdepth 3 -type f -name "$exe*" 2>/dev/null | head -1 || true)"
    if [[ -n "$found" ]]; then
      echo "  [OK]   $exe -> $found"
    else
      echo "  [缺]   $exe （申请：https://services.healthtech.dtu.dk/ ，仅限本人学术使用）"
    fi
  done
fi

# ---- 5. 网关服务 ----
if [[ "$SERVE" == "1" ]]; then
  log "启动网关服务 :$PORT"
  SERVICE_VENV="$ROOT/mhcflurry"
  "$SERVICE_VENV/bin/python" -m pip install -q fastapi "uvicorn[standard]"
  echo "启动 MHCflurry 服务命令："
  echo "  EPITOPERANK_PREDICTOR_API_KEY=$API_KEY $SERVICE_VENV/bin/python -m uvicorn \\"
  echo "      deploy.predictor_service_mhcflurry:app --host 0.0.0.0 --port $PORT"
  echo "（如需托管 DTU / 自研工具，按需改写 RUNNERS 后改用 deploy.predictor_service_template:app）"
  echo
  echo "平台侧 .env 填："
  echo "  EPITOPERANK_REMOTE_PREDICTORS='{\"mhcflurry\": {\"url\": \"http://<server>:$PORT/predict\", \"api_key\": \"$API_KEY\"}}'"
fi

log "完成。工具目录：$ROOT"
echo "注意：MixMHCpred / PRIME 需从 GfellerLab 官网表单下载（无公开 release 资产），"
echo "      DeepImmuno 锁 TensorFlow 2.3（只能跑在 Python 3.6 容器里），"
echo "      NeoPredPipe 需注册 ANNOVAR，IRIS 依赖 NetMHCpan —— 这四个按 README 单独处理。"
