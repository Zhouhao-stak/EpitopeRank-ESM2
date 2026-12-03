"""云端预测器网关的契约测试。

守护三件事：没配置就安静降级、响应格式不对不造假、多个工具的地址能正确解析。
"""

import json
import types

import pytest

from epitoperank.peptide import remote_predictor as rp


class _FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload
        self.text = text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    """每个用例从"什么都没配"开始，避免环境变量串场。"""
    monkeypatch.delenv("EPITOPERANK_REMOTE_PREDICTORS", raising=False)
    for tool in ("NETCHOP", "PRIME", "DEEPIMMUNO"):
        for suffix in ("URL", "API_KEY", "TIMEOUT"):
            monkeypatch.delenv(f"EPITOPERANK_REMOTE_{tool}_{suffix}", raising=False)
    rp.reset_status_cache()
    yield


def test_endpoints_from_json(monkeypatch):
    """JSON 配置能解析多个工具，并去掉 URL 末尾斜杠。"""
    monkeypatch.setenv(
        "EPITOPERANK_REMOTE_PREDICTORS",
        json.dumps({"netchop": {"url": "https://host/predict/", "api_key": "k", "timeout": 12}}),
    )
    resolved = rp.endpoints()
    assert resolved["netchop"]["url"] == "https://host/predict"
    assert resolved["netchop"]["api_key"] == "k"
    assert resolved["netchop"]["timeout"] == 12


def test_endpoints_from_single_tool_env(monkeypatch):
    """单工具环境变量也能生效，JSON 里已有的工具不被覆盖。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_PRIME_URL", "https://host/prime/predict")
    monkeypatch.setenv("EPITOPERANK_REMOTE_PRIME_API_KEY", "secret")
    resolved = rp.endpoints()
    assert resolved["prime"]["url"] == "https://host/prime/predict"
    assert resolved["prime"]["api_key"] == "secret"


def test_invalid_json_is_ignored(monkeypatch, caplog):
    """配置写坏了只告警，不影响程序启动。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_PREDICTORS", "{not-json")
    assert rp.endpoints() == {}


def test_unconfigured_tool_returns_empty():
    """没配端点时必须安静返回空列表，由调用方按缺证据降级。"""
    assert rp.predict("netchop", ["SIINFEKL"]) == []


def test_predict_normalises_records(monkeypatch):
    """正常响应被补成平台统一字段，score 转 float。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "https://host/predict")
    fake_requests = types.SimpleNamespace(post=lambda *a, **k: _FakeResponse(
        200, {"predictions": [{"peptide": "siinfekl", "score": "0.93", "percentile_rank": 0.8}]}
    ))
    monkeypatch.setitem(__import__("sys").modules, "requests", fake_requests)

    rows = rp.predict("netchop", ["SIINFEKL"])
    assert len(rows) == 1
    record = rows[0]
    assert record["peptide"] == "SIINFEKL"
    assert record["score"] == 0.93
    assert record["percentile_rank"] == 0.8
    assert record["source"] == "remote:netchop"
    assert record["method_label"] == "netchop (remote)"


def test_predict_tolerates_error_status(monkeypatch):
    """服务端 5xx 时返回空列表而不是抛异常，避免阻断整条流水线。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_PRIME_URL", "https://host/prime/predict")
    fake_requests = types.SimpleNamespace(
        post=lambda *a, **k: _FakeResponse(500, None, text="boom")
    )
    monkeypatch.setitem(__import__("sys").modules, "requests", fake_requests)
    assert rp.predict("prime", ["SIINFEKL"]) == []


def test_predict_tolerates_non_json(monkeypatch):
    """返回 HTML 错误页时不崩，也不伪造分数。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_PRIME_URL", "https://host/prime/predict")
    fake_requests = types.SimpleNamespace(post=lambda *a, **k: _FakeResponse(200, None, text="<html>"))
    monkeypatch.setitem(__import__("sys").modules, "requests", fake_requests)
    assert rp.predict("prime", ["SIINFEKL"]) == []


def test_predict_accepts_results_alias(monkeypatch):
    """兼容服务端用 ``results`` 作为字段名的实现。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_DEEPIMMUNO_URL", "https://host/di/predict")
    fake_requests = types.SimpleNamespace(post=lambda *a, **k: _FakeResponse(
        200, {"results": [{"peptide": "GILGFVFTL", "score": 0.7}]}
    ))
    monkeypatch.setitem(__import__("sys").modules, "requests", fake_requests)
    rows = rp.predict("deepimmuno", ["GILGFVFTL"])
    assert rows and rows[0]["peptide"] == "GILGFVFTL"


def test_status_reports_configured_tools(monkeypatch):
    """状态摘要要能列出已配置端点，供界面/报告显示"云端通道是否就绪"。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "https://host/predict")
    summary = rp.status()
    assert "netchop" in summary["configured"]
    assert summary["endpoints"]["netchop"]["url"] == "https://host/predict"


def test_empty_timeout_env_and_root_health_url(monkeypatch):
    """空 TIMEOUT 环境变量不抛 ValueError，根路径 URL 能正确推导 /health。"""
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_URL", "https://host")
    monkeypatch.setenv("EPITOPERANK_REMOTE_NETCHOP_TIMEOUT", "")
    resolved = rp.endpoints()
    assert resolved["netchop"]["timeout"] == 45.0
    assert rp._health_url("https://host") == "https://host/health"
    assert rp._health_url("https://host/v1/predict") == "https://host/v1/health"
