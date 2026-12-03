"""合规与离线门禁工具（EPITOPERANK_OFFLINE_MODE / HTTPS 强制 / 本地优先策略）。

统一管控对外网络请求（IEDB REST、Ensembl REST、远程预测器、远程 ESM-2、外部 LLM），
满足医院内网离线部署及《人类遗传资源管理条例》关于人遗衍生信息出境管控的工程红线。
"""

from __future__ import annotations

import os
from urllib.parse import urlsplit

#: 全局离线总闸拦截错误码
ERR_OFFLINE_BLOCKED = "ERR_OFFLINE_BLOCKED"
#: 离线模式下未提供本地 GTF+FASTA 参考基因组时的明确错误码
ERR_MISSING_LOCAL_REF_OFFLINE = "ERR_MISSING_LOCAL_REF_OFFLINE"
#: 非本机远程端点使用明文 HTTP 时的拦截错误码
ERR_INSECURE_HTTP_BLOCKED = "ERR_INSECURE_HTTP_BLOCKED"

_TRUTHY: frozenset[str] = frozenset({"true", "1", "yes", "on"})
_LOCAL_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})


class OfflineModeError(RuntimeError):
    """全局离线模式开启时拦截任何外部网络调用。"""

    def __init__(self, message: str, *, code: str = ERR_OFFLINE_BLOCKED) -> None:
        self.code = code
        if code not in message:
            message = f"{code}: {message}"
        super().__init__(message)


class InsecureTransportError(ValueError):
    """非本机远程服务使用明文 http:// 且未显式允许时抛出。"""

    def __init__(self, message: str, *, code: str = ERR_INSECURE_HTTP_BLOCKED) -> None:
        self.code = code
        if code not in message:
            message = f"{code}: {message}"
        super().__init__(message)


def is_offline_mode() -> bool:
    """检查全局离线总闸 ``EPITOPERANK_OFFLINE_MODE`` 是否开启（true/1/yes）。"""
    return os.getenv("EPITOPERANK_OFFLINE_MODE", "").strip().lower() in _TRUTHY


def allow_insecure_http() -> bool:
    """检查是否显式允许非本机明文 HTTP（``EPITOPERANK_ALLOW_INSECURE_HTTP``）。"""
    return os.getenv("EPITOPERANK_ALLOW_INSECURE_HTTP", "").strip().lower() in _TRUTHY


def is_local_url(url: str) -> bool:
    """判断 URL 是否指向本机回环地址（127.0.0.1 / localhost / ::1）。"""
    text = str(url or "").strip()
    if not text:
        return False
    try:
        host = (urlsplit(text).hostname or "").strip().lower()
    except ValueError:
        return False
    return host in _LOCAL_HOSTS


def require_online(service: str, *, url: str = "", code: str = ERR_OFFLINE_BLOCKED) -> None:
    """离线模式下阻断外部网络请求并抛出带明确错误码的 :class:`OfflineModeError`。"""
    if is_offline_mode():
        target = f" ({url})" if url else ""
        raise OfflineModeError(
            f"EPITOPERANK_OFFLINE_MODE 已开启，已阻断对 {service}{target} 的外发请求",
            code=code,
        )


def validate_remote_url(url: str, *, service: str) -> str:
    """校验远程端点协议：非 127.0.0.1/localhost 默认强制 https://。"""
    cleaned = str(url or "").strip()
    if not cleaned:
        return cleaned
    parts = urlsplit(cleaned)
    scheme = (parts.scheme or "").lower()
    if scheme == "https":
        return cleaned
    if scheme == "http" and (is_local_url(cleaned) or allow_insecure_http()):
        return cleaned
    raise InsecureTransportError(
        f"{service} 远程地址 {cleaned!r} 必须使用 https://（仅 127.0.0.1/localhost "
        f"或显式设置 EPITOPERANK_ALLOW_INSECURE_HTTP=true 时允许 http://）"
    )
