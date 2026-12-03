"""云端预测器网关（remote predictor gateway）。

平台的其余预测器（NetChop、NetCTLpan、NetMHCstabpan、PRIME、DeepImmuno…）没有稳定的
公共 REST 接口，DTU 系还存在"二进制禁止再分发"的许可约束。要把它们做成"云端调用"，
正确形态是：**在自己的推理服务器上包一层统一契约的 HTTP 服务**，平台侧只认契约、不认实现。

服务端契约（极简，任何语言都能实现）::

    POST {base_url}
    headers: {"X-API-Key": "<可选>"} , {"Content-Type": "application/json"}
    body: {"tool": "netchop", "peptides": ["SIINFEKL"], "alleles": ["HLA-A*02:01"], "mhc_class": 1}
    200:  {"predictions": [
             {"peptide": "SIINFEKL", "allele": "HLA-A*02:01",
              "score": 0.93, "percentile_rank": 0.8,
              "method": "netchop", "method_label": "NetChop 3.1"},
           ]}
    错误: 4xx/5xx + {"detail": "..."} 或纯文本

配置方式（二选一，JSON 优先）::

    # 多个工具一起配
    EPITOPERANK_REMOTE_PREDICTORS={"netchop": {"url": "https://host/predict", "api_key": "k"}}

    # 单工具更省事
    EPITOPERANK_REMOTE_NETCHOP_URL=https://host/predict
    EPITOPERANK_REMOTE_NETCHOP_API_KEY=k

未配置、超时或返回非 200 时，本模块安全返回空列表并记录告警——由调用方按既有
"缺证据就降级"的规则处理，绝不伪造分数。
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Mapping, Sequence
from urllib.parse import urlsplit, urlunsplit

from .compliance import (
    ERR_OFFLINE_BLOCKED,
    InsecureTransportError,
    is_offline_mode,
    validate_remote_url,
)

logger = logging.getLogger(__name__)

#: 与 iedb / esm2 记录对齐的字段，缺失项统一补空，避免下游 KeyError。
RECORD_FIELDS = (
    "peptide",
    "allele",
    "mhc_class",
    "method",
    "method_label",
    "score",
    "percentile_rank",
    "core",
    "source",
)

_STATUS_CACHE: dict[str, dict[str, Any]] = {}
_STATUS_CACHE_KEY: tuple[tuple[str, str], ...] = ()


def _parse_timeout(raw: object, default: float = 45.0) -> float:
    """把超时配置安全转为正浮点数，空串或非法值回退默认值。"""
    text = str(raw if raw is not None else "").strip()
    if not text:
        return default
    try:
        value = float(text)
    except ValueError:
        return default
    return value if value > 0 else default


def _health_url(predict_url: str) -> str:
    """从预测端点推导 /health 探针地址，兼容根路径与子路径。"""
    parts = urlsplit(predict_url)
    path = parts.path.rstrip("/")
    parent = path.rsplit("/", 1)[0] if "/" in path else ""
    health_path = f"{parent}/health" if parent else "/health"
    return urlunsplit((parts.scheme, parts.netloc, health_path, "", ""))


class RemotePredictorError(RuntimeError):
    """远程预测器调用失败（未配置 / 不可达 / 响应格式不符）。"""


def _env_suffix(tool: str) -> str:
    return tool.upper().replace("-", "_").replace(".", "_")


def endpoints() -> dict[str, dict[str, Any]]:
    """解析已配置的远端端点：``{tool: {"url", "api_key", "timeout"}}``。

    JSON 形式优先；单工具环境变量（``EPITOPERANK_REMOTE_<TOOL>_URL``）作为补充，
    两处都配同一工具时以 JSON 为准。
    """
    resolved: dict[str, dict[str, Any]] = {}
    raw = os.getenv("EPITOPERANK_REMOTE_PREDICTORS", "").strip()
    if raw:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            logger.warning("EPITOPERANK_REMOTE_PREDICTORS 不是合法 JSON，已忽略：%s", exc)
            parsed = {}
        if isinstance(parsed, dict):
            for tool, spec in parsed.items():
                if isinstance(spec, str):
                    spec = {"url": spec}
                if not isinstance(spec, Mapping):
                    continue
                url = str(spec.get("url") or "").strip()
                if not url:
                    continue
                resolved[str(tool)] = {
                    "url": url.rstrip("/"),
                    "api_key": str(spec.get("api_key") or "").strip(),
                    "timeout": _parse_timeout(spec.get("timeout")),
                }
    # 单工具环境变量
    known = {
        "netchop",
        "netctlpan",
        "netmhcstabpan",
        "mixmhcpred",
        "prime",
        "deepimmuno",
        "mhcnuggets",
        "mhcflurry",
        "pvacseq",
        "neofox",
        "nettcr",
        "hlathena",
        "netmhciipan",
    }
    for tool in sorted(known):
        if tool in resolved:
            continue
        suffix = _env_suffix(tool)
        url = os.getenv(f"EPITOPERANK_REMOTE_{suffix}_URL", "").strip()
        if not url:
            continue
        resolved[tool] = {
            "url": url.rstrip("/"),
            "api_key": os.getenv(f"EPITOPERANK_REMOTE_{suffix}_API_KEY", "").strip(),
            "timeout": _parse_timeout(os.getenv(f"EPITOPERANK_REMOTE_{suffix}_TIMEOUT")),
        }
    return resolved


def is_configured(tool: str) -> bool:
    """该工具是否配置了云端端点。"""
    return tool in endpoints()


def _normalise(item: Mapping[str, Any], tool: str) -> dict[str, Any]:
    """把服务端返回的一条记录补成平台统一结构。"""
    record = {field: item.get(field) for field in RECORD_FIELDS}
    record["peptide"] = str(item.get("peptide") or "").strip().upper()
    record["allele"] = str(item.get("allele") or "").strip().upper()
    record["mhc_class"] = int(item.get("mhc_class") or 1)
    record["method"] = str(item.get("method") or tool)
    record["method_label"] = str(item.get("method_label") or f"{tool} (remote)")
    record["core"] = str(item.get("core") or "")
    record["source"] = f"remote:{tool}"
    for numeric in ("score", "percentile_rank"):
        value = item.get(numeric)
        try:
            record[numeric] = None if value is None else float(value)
        except (TypeError, ValueError):
            record[numeric] = None
    record["raw"] = {key: value for key, value in item.items() if key not in record}
    return record


def predict(
    tool: str,
    peptides: Sequence[str],
    alleles: Sequence[str] | None = None,
    *,
    mhc_class: int = 1,
    timeout: float | None = None,
) -> list[dict[str, Any]]:
    """调用远端 ``POST {url}`` 预测，返回平台统一结构的记录列表。

    未配置该工具、网络失败或响应不合法时返回空列表（调用方据此降级），
    不抛异常是为了不让一个可选预测器阻断整条流水线。
    """
    spec = endpoints().get(tool)
    if not spec:
        return []
    if is_offline_mode():
        raise RemotePredictorError(
            f"{ERR_OFFLINE_BLOCKED}: EPITOPERANK_OFFLINE_MODE is enabled; "
            f"blocked remote predictor {tool!r}"
        )
    target_url = validate_remote_url(str(spec["url"]), service=f"remote predictor {tool}")
    peptide_list = [str(item).strip().upper() for item in peptides if str(item).strip()]
    if not peptide_list:
        return []
    try:
        import requests  # 局部导入：无网络依赖的场景不需要它
    except ImportError:  # pragma: no cover - 依赖缺失时降级
        logger.warning("未安装 requests，无法调用远程预测器 %s", tool)
        return []

    payload = {
        "tool": tool,
        "peptides": peptide_list[:2000],
        "alleles": [str(item).strip() for item in (alleles or [])],
        "mhc_class": int(mhc_class),
    }
    headers = {"Content-Type": "application/json"}
    if spec.get("api_key"):
        headers["X-API-Key"] = str(spec["api_key"])
    try:
        response = requests.post(
            target_url,
            json=payload,
            headers=headers,
            timeout=float(timeout or spec.get("timeout") or 45),
        )
    except Exception as exc:  # noqa: BLE001 - 网络不可达按降级处理
        logger.warning("远程预测器 %s 不可达（%s）：%s", tool, spec.get("url"), exc)
        return []
    if response.status_code != 200:
        logger.warning(
            "远程预测器 %s 返回 %s：%s",
            tool,
            response.status_code,
            str(response.text)[:180],
        )
        return []
    try:
        data = response.json()
    except ValueError:
        logger.warning("远程预测器 %s 返回了非 JSON 响应", tool)
        return []

    rows = data.get("predictions") or data.get("results") or []
    if not isinstance(rows, list):
        logger.warning("远程预测器 %s 的 predictions 字段不是列表", tool)
        return []
    records = [_normalise(item, tool) for item in rows if isinstance(item, Mapping)]
    return [record for record in records if record["peptide"]]


def status(*, force: bool = False) -> dict[str, Any]:
    """汇总云端预测器配置状态；不主动联网（``force=True`` 时才探测可达性）。"""
    global _STATUS_CACHE, _STATUS_CACHE_KEY
    configured = endpoints()
    cache_key = tuple(sorted((tool, str(spec["url"])) for tool, spec in configured.items()))
    if _STATUS_CACHE and _STATUS_CACHE_KEY == cache_key and not force:
        return {"configured": sorted(configured), "endpoints": _STATUS_CACHE}
    detail: dict[str, Any] = {}
    for tool, spec in configured.items():
        entry: dict[str, Any] = {"url": spec["url"], "api_key": bool(spec.get("api_key"))}
        if force:
            if is_offline_mode():
                entry["available"] = False
                entry["error_code"] = ERR_OFFLINE_BLOCKED
                entry["detail"] = f"{ERR_OFFLINE_BLOCKED}: EPITOPERANK_OFFLINE_MODE enabled"
            else:
                try:
                    safe_url = validate_remote_url(str(spec["url"]), service=f"remote predictor {tool}")
                    import requests

                    response = requests.get(
                        _health_url(safe_url),
                        timeout=3,
                        headers={"X-API-Key": spec["api_key"]} if spec.get("api_key") else {},
                    )
                    entry["available"] = response.status_code == 200
                except InsecureTransportError as exc:
                    entry["available"] = False
                    entry["error_code"] = exc.code
                    entry["detail"] = str(exc)[:180]
                except Exception as exc:  # noqa: BLE001 - 探测失败只要标记即可
                    entry["available"] = False
                    entry["detail"] = str(exc)[:120]
        detail[tool] = entry
    _STATUS_CACHE = detail
    _STATUS_CACHE_KEY = cache_key
    return {"configured": sorted(configured), "endpoints": detail}


def reset_status_cache() -> None:
    """清空状态缓存（配置变更或测试时使用）。"""
    global _STATUS_CACHE_KEY
    _STATUS_CACHE.clear()
    _STATUS_CACHE_KEY = ()
