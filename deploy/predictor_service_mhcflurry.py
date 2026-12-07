"""MHCflurry 云端预测服务（FastAPI，供平台 remote_predictor 调用）。

契约：
    POST /predict
    {"tool":"mhcflurry","peptides":["GILGFVFTL"],"alleles":["HLA-A*02:01"],"mhc_class":1}
    -> {"predictions":[{"peptide":"GILGFVFTL","allele":"HLA-A*02:01","score":0.95,"affinity_nm":25.8}]}

模型目录通过 MHCFLURRY_MODELS_DIR 指定，默认 /tmp/epitoperank-mhcflurry/...
模型在启动时加载一次，后续请求直接复用。
"""

from __future__ import annotations

import hmac
import logging
import os
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field
from mhcflurry import Class1AffinityPredictor

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("predictor.mhcflurry")

API_KEY = os.getenv("EPITOPERANK_PREDICTOR_API_KEY", "").strip()
MODELS_DIR = os.getenv(
    "MHCFLURRY_MODELS_DIR",
    "/tmp/epitoperank-mhcflurry/models_class1_presentation/models",
)
_predictor: Any = None

app = FastAPI(title="EpitopeRank MHCflurry service", version="1.0")


class PredictRequest(BaseModel):
    tool: str = "mhcflurry"
    peptides: list[str] = Field(default_factory=list)
    alleles: list[str] = Field(default_factory=list)
    mhc_class: int = 1


class Prediction(BaseModel):
    peptide: str
    allele: str
    score: float
    percentile_rank: float | None = None
    affinity_nm: float
    method: str = "mhcflurry"
    method_label: str = "MHCflurry 2.5.31 (remote)"


class PredictResponse(BaseModel):
    predictions: list[Prediction]


def get_predictor():
    """懒加载并缓存 affinity predictor（190 MB 模型，只加载一次）。"""
    global _predictor
    if _predictor is None:
        logger.info("loading MHCflurry affinity model from %s", MODELS_DIR)
        _predictor = Class1AffinityPredictor.load(
            models_dir=os.path.join(MODELS_DIR, "affinity_predictor")
        )
        logger.info("MHCflurry model loaded")
    return _predictor
# 中文维护说明：处理 warmup；输入参数：无显式参数；具体约束见函数体及原有文档。
@app.on_event("startup")
def warmup() -> None:
    get_predictor()


@app.get("/health")
def health() -> dict[str, Any]:
    """健康探针：模型已加载 + 支持的工具列表。"""
    ready = _predictor is not None
    return {
        "status": "ok" if ready else "loading",
        "model_loaded": ready,
        "models_dir": MODELS_DIR,
        "tools": ["mhcflurry"],
        "auth": bool(API_KEY),
    }


def _positive_int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


_LOCALHOST_CLIENTS = frozenset({"127.0.0.1", "::1", "::ffff:127.0.0.1", "localhost"})
MAX_PEPTIDES = _positive_int_env("EPITOPERANK_MAX_PREDICT_PEPTIDES", 5000)
MAX_ALLELES = _positive_int_env("EPITOPERANK_MAX_PREDICT_ALLELES", 50)
MAX_PAIRS = _positive_int_env("EPITOPERANK_MAX_PREDICT_PAIRS", 50000)


def _require_key(key: str | None, request: Request | None = None) -> None:
    """校验 API Key；服务端未配置 key 时仅允许本机直连回环调用（拒绝经反代转发的请求）。"""
    if not API_KEY:
        if request is None:
            raise HTTPException(
                status_code=403,
                detail="EPITOPERANK_PREDICTOR_API_KEY 未配置，仅允许本机访问",
            )
        if (
            request.headers.get("X-Forwarded-For")
            or request.headers.get("X-Real-IP")
            or request.headers.get("Forwarded")
        ):
            raise HTTPException(
                status_code=403,
                detail="EPITOPERANK_PREDICTOR_API_KEY 未配置，拒绝经反向代理转发的访问",
            )
        client_host = (request.client.host if request.client else "").strip().lower()
        if client_host not in _LOCALHOST_CLIENTS:
            raise HTTPException(
                status_code=403,
                detail="EPITOPERANK_PREDICTOR_API_KEY 未配置，仅允许本机访问",
            )
        return
    if not hmac.compare_digest((key or "").strip(), API_KEY):
        raise HTTPException(status_code=401, detail="invalid api key")


@app.post("/predict", response_model=PredictResponse)
def predict(
    payload: PredictRequest,
    request: Request,
    x_api_key: str | None = Header(default=None),
) -> PredictResponse:
    """批量预测肽-HLA 亲和力；score 归一化为 0–1（越高越强）。"""
    _require_key(x_api_key, request)
    if payload.tool != "mhcflurry":
        raise HTTPException(status_code=404, detail=f"unknown tool: {payload.tool}")
    if len(payload.peptides) > MAX_PEPTIDES or len(payload.alleles) > MAX_ALLELES:
        raise HTTPException(
            status_code=422,
            detail=f"batch too large (max {MAX_PEPTIDES} peptides, {MAX_ALLELES} alleles, {MAX_PAIRS} pairs)",
        )
    peptides = [str(p).strip().upper() for p in payload.peptides if str(p).strip()]
    if not peptides:
        raise HTTPException(status_code=422, detail="peptides must not be empty")
    alleles = [str(a).strip() for a in payload.alleles if str(a).strip()] or ["HLA-A*02:01"]
    if len(peptides) * len(alleles) > MAX_PAIRS:
        raise HTTPException(
            status_code=422,
            detail=f"batch too large (max {MAX_PEPTIDES} peptides, {MAX_ALLELES} alleles, {MAX_PAIRS} pairs)",
        )
    predictor = get_predictor()
    rows: list[Prediction] = []
    for allele in alleles:
        # 2.5.x 的 allele= 路径返回 ndarray；alleles= 列表路径在 pandas 3 下有兼容问题。
        values = predictor.predict(peptides=peptides, allele=allele)
        for peptide, nm in zip(peptides, values):
            affinity = float(nm)
            score = 1.0 / (1.0 + affinity / 500.0)
            rows.append(
                Prediction(
                    peptide=peptide,
                    allele=allele,
                    score=round(score, 6),
                    affinity_nm=round(affinity, 6),
                )
            )
    return PredictResponse(predictions=rows)
