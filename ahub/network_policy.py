"""Shared outbound-network policy for model provider requests."""

from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit


# These endpoints are normally reachable directly in the desktop app's primary
# market.  Bypassing inherited shell proxies also prevents a stale VPN proxy
# from making health checks disagree with real chat requests.
DIRECT_MODEL_HOSTS = (
    "deepseek.com",
    "aliyuncs.com",
    "aliyun.com",
    "kimi.com",
    "moonshot.cn",
    "minimaxi.com",
    "minimax.chat",
    "baichuan-ai.com",
    "zhipuai.cn",
    "bigmodel.cn",
    "volces.com",
    "doubao.com",
    "stepfun.com",
    "sensenova.cn",
    "127.0.0.1",
    "localhost",
)


def trust_environment_proxy(base_url: Optional[str]) -> bool:
    """Return whether a provider request should inherit proxy environment vars."""
    hostname = (urlsplit(base_url or "").hostname or "").lower().rstrip(".")
    return not any(
        hostname == host or hostname.endswith(f".{host}")
        for host in DIRECT_MODEL_HOSTS
    )
