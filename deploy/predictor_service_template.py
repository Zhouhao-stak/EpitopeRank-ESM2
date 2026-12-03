"""云端预测器服务端模板：把一个本地工具包成平台可调用的 HTTP 服务。

平台侧的客户端在 ``epitoperank/peptide/remote_predictor.py``，它只认契约、不认实现。
把本文件复制到你的推理服务器，按需替换 ``_run_tool`` 的实现即可上线一个工具。

契约::

    POST /predict
    body: {"tool": "netchop", "peptides": [...], "alleles": [...], "mhc_class": 1}
    200:  {"predictions": [{"peptide": "...", "allele": "...", "score": 0.9, "percentile_rank": 0.8}]}

启动::

    pip install fastapi uvicorn
    EPITOPERANK_PREDICTOR_API_KEY=secret uvicorn deploy.predictor_service_template:app --port 9100

平台侧配置（二选一）::

    EPITOPERANK_REMOTE_NETCHOP_URL=https://your-host/predict
    EPITOPERANK_REMOTE_NETCHOP_API_KEY=secret

注意事项：
1. DTU 系（NetChop / NetMHCpan / NetCTLpan / NetMHCstabpan）**只能在你自己控制的机器上**运行，
   服务不要对公网匿名开放，务必配 API Key；许可也不允许把二进制再分发给第三方。
2. 服务端要做限流与并发上限，很多学术工具是单线程脚本，并发过高会互相踩临时文件。
"""

from __future__ import annotations

import hmac
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

API_KEY = os.getenv("EPITOPERANK_PREDICTOR_API_KEY", "").strip()
#: 工具可执行文件的落盘位置（学术许可的二进制由**使用方**自行放置）
BIN_DIR = Path(os.getenv("EPITOPERANK_TOOLS_DIR", "/opt/epitoperank-tools")).expanduser()

app = FastAPI(title="EpitopeRank predictor service", version="1.0")


class PredictRequest(BaseModel):
    tool: str = Field(..., description="netchop / netmhcstabpan / prime / ...")
    peptides: list[str] = Field(default_factory=list)
    alleles: list[str] = Field(default_factory=list)
    mhc_class: int = 1


class Prediction(BaseModel):
    peptide: str
    allele: str = ""
    score: float | None = None
    percentile_rank: float | None = None
    method: str = ""
    method_label: str = ""


class PredictResponse(BaseModel):
    predictions: list[Prediction]


_LOCALHOST_CLIENTS = frozenset({"127.0.0.1", "::1", "localhost"})


def _require_key(key: str | None, client_host: str | None = None) -> None:
    """校验 API Key；服务端没配 key 时拒绝非本机调用，避免裸奔。"""
    if not API_KEY:
        if client_host not in _LOCALHOST_CLIENTS:
            raise HTTPException(
                status_code=403,
                detail="EPITOPERANK_PREDICTOR_API_KEY 未配置，仅允许本机访问",
            )
        return
    if not hmac.compare_digest((key or "").strip(), API_KEY):
        raise HTTPException(status_code=401, detail="invalid api key")


def _run_netchop(peptides: list[str]) -> list[dict[str, Any]]:
    """示例实现：调用 NetChop 打分（C 端切割概率）。

    真实接入时把 ``netchop`` 换成你申请到的可执行文件路径；
    这里只做"逐条喂入、解析最后一行得分"的最小演示。
    """
    binary = shutil.which("netchop") or str(BIN_DIR / "netchop-3.1" / "netchop")
    if not Path(binary).exists():
        raise HTTPException(status_code=503, detail=f"NetChop 未安装在服务端: {binary}")
    rows: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        infile = Path(tmp) / "peptides.txt"
        infile.write_text("\n".join(peptides), encoding="utf-8")
        result = subprocess.run(
            [binary, "-f", str(infile)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    if result.returncode != 0:
        raise HTTPException(status_code=502, detail=f"NetChop 退出码 {result.returncode}")
    for line in result.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].isalpha():
            try:
                rows.append(
                    {
                        "peptide": parts[0].upper(),
                        "score": float(parts[-1]),
                        "method": "netchop",
                        "method_label": "NetChop 3.1 (remote)",
                    }
                )
            except ValueError:
                continue
    return rows


#: 工具名 -> 实现。新增工具只要在这里注册一个函数。
RUNNERS = {
    "netchop": _run_netchop,
}


@app.get("/health")
def health() -> dict[str, Any]:
    """健康探针：平台 `status(force=True)` 会打这个接口。"""
    return {
        "status": "ok",
        "tools": sorted(RUNNERS),
        "tool_dir": str(BIN_DIR),
        "auth": bool(API_KEY),
    }


@app.post("/predict", response_model=PredictResponse)
def predict(
    payload: PredictRequest,
    request: Request,
    x_api_key: str | None = Header(default=None),
) -> PredictResponse:
    """统一预测入口：按 ``tool`` 分发到对应实现。"""
    client_host = request.client.host if request.client else None
    _require_key(x_api_key, client_host)
    runner = RUNNERS.get(payload.tool)
    if runner is None:
        raise HTTPException(status_code=404, detail=f"未实现的工具: {payload.tool}")
    if not payload.peptides:
        raise HTTPException(status_code=422, detail="peptides 不能为空")
    rows = runner(payload.peptides)
    return PredictResponse(predictions=[Prediction(**row) for row in rows])
