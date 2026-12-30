"""
AstrBot Anysearch智能搜索插件 v1.0.0 - 参数归一化与工具封装

功能描述：
- 对 Anysearch 检索参数（max_results、domain、sub_domain、sub_domain_params）做校验与归一化
- 封装 search / batch_search / extract / get_sub_domains 的共享执行逻辑
- 提供供联网模型循环使用的 FunctionTool 封装

作者: 往昔的涟漪
版本: 1.0.0
日期: 2026-12-30
"""

from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from astrbot.api import FunctionTool
from astrbot.api.event import AstrMessageEvent

from .client import AnySearchClient, AnySearchError


MAX_RESULTS_LIMIT = 10
MAX_BATCH_QUERIES = 5

VERTICAL_DOMAINS = (
    "academic",
    "agriculture",
    "business",
    "code",
    "cybersecurity",
    "energy",
    "environment",
    "film",
    "finance",
    "gaming",
    "health",
    "ip",
    "legal",
    "resource",
    "social_media",
    "travel",
)


def _split_csv(value: Any) -> list[str]:
    """把字符串/列表解析成去空白的字符串列表，支持逗号、分号与 JSON 数组。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [part.strip() for part in re.split(r"[,;，；]+", text) if part.strip()]


def _clamp_max_results(value: Any, default: int = 5) -> int:
    """把 max_results 限制在 1-10（Anysearch MCP 官方上限为 10）。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(number, MAX_RESULTS_LIMIT))


def _normalize_domain(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_sub_domain(value: Any) -> str:
    return str(value or "").strip().lower()


def _normalize_params(value: Any) -> dict[str, Any]:
    """解析 sub_domain_params：支持 JSON 对象字符串或 key=value;key2=value2。"""
    if isinstance(value, dict):
        return value
    if value is None:
        return {}
    text = str(value).strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    result: dict[str, Any] = {}
    for pair in re.split(r"[;；\n]+", text):
        if "=" not in pair:
            continue
        key, val = pair.split("=", 1)
        key = key.strip()
        if key:
            result[key] = val.strip()
    return result


def parse_batch_queries(queries: Any) -> list[dict[str, Any]]:
    """解析批量查询，保留 1-5 个非空查询及每项附加参数。"""
    if isinstance(queries, str):
        text = queries.strip()
        if not text:
            return []
        if text.startswith("["):
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                parsed = text.split(",")
        else:
            parsed = text.split(",")
    elif isinstance(queries, (list, tuple)):
        parsed = queries
    else:
        parsed = [queries]

    if not isinstance(parsed, (list, tuple)):
        parsed = [parsed]

    items: list[dict[str, Any]] = []
    for entry in parsed:
        item = dict(entry) if isinstance(entry, dict) else {"query": entry}
        raw_query = item.get("query")
        if raw_query is None:
            continue
        query = str(raw_query).strip()
        if not query:
            continue
        item["query"] = query
        items.append(item)
        if len(items) >= MAX_BATCH_QUERIES:
            break
    return items


def is_safe_http_url(url: str) -> bool:
    """只允许公开的 http(s) 地址，拒绝本地/私网/链路本地等目标。"""
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in {"http", "https"}:
        return False
    host = parsed.hostname
    if not host:
        return False
    host = host.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_unspecified
    )


async def run_search(
    client: AnySearchClient,
    query: str,
    *,
    max_results: int = 5,
    domain: str = "",
    sub_domain: str = "",
    sub_domain_params: Any = None,
) -> str:
    query = str(query or "").strip()
    if not query:
        return "错误：query 不能为空。"
    try:
        return await client.search(
            query,
            max_results=_clamp_max_results(max_results),
            domain=_normalize_domain(domain),
            sub_domain=_normalize_sub_domain(sub_domain),
            sub_domain_params=_normalize_params(sub_domain_params) or None,
        )
    except AnySearchError as exc:
        return f"错误：{exc}"


async def run_batch_search(
    client: AnySearchClient,
    queries: Any = None,
    *,
    max_results: int = 5,
) -> str:
    items = parse_batch_queries(queries)
    if not items:
        return "错误：queries 至少需要包含一个非空查询，最多 5 个。"

    normalized: list[dict[str, Any]] = []
    for item in items:
        payload: dict[str, Any] = {
            "query": item["query"],
            "max_results": _clamp_max_results(item.get("max_results", max_results)),
        }
        domain = _normalize_domain(item.get("domain", ""))
        sub_domain = _normalize_sub_domain(item.get("sub_domain", ""))
        params = _normalize_params(item.get("sub_domain_params"))
        if domain:
            payload["domain"] = domain
        if sub_domain:
            payload["sub_domain"] = sub_domain
        if params:
            payload["sub_domain_params"] = params
        normalized.append(payload)

    try:
        result = await client.batch_search(normalized)
    except AnySearchError as exc:
        return f"错误：{exc}"
    return (
        result
        + "\n\n"
        + "如需查看某条或某几条结果的详细内容，可调用 anysearch_extract 提取对应链接（支持一次提取多个链接）。"
    )


async def run_extract(client: AnySearchClient, url: str) -> str:
    raw_urls = [u.strip() for u in re.split(r"[,;，；\s]+", str(url or "")) if u.strip()]
    if not raw_urls:
        return "错误：url 不能为空，需要提供公开的 http(s) 网页地址。"
    urls = [u for u in raw_urls if is_safe_http_url(u)]
    if not urls:
        return "错误：只允许公开的 http(s) 网页地址。"

    results: list[str] = []
    for item in urls:
        try:
            results.append(await client.extract(item))
        except AnySearchError as exc:
            results.append(f"抓取失败 {item}：{exc}")

    if len(results) == 1:
        return results[0]
    blocks = [f"【{index}/{len(urls)}】{segment}" for index, segment in enumerate(results, 1)]
    return "\n\n".join(blocks)


async def run_sub_domains(client: AnySearchClient, domains: Any = "") -> str:
    items = _split_csv(domains)
    if not items:
        return "错误：domains 不能为空，请填写一个或多个垂直领域名称（如 academic,finance）。"
    items = items[:MAX_BATCH_QUERIES]
    try:
        return await client.sub_domains(domains=items)
    except AnySearchError as exc:
        return f"错误：{exc}"


# ---------------------------------------------------------------------------
# 供联网模型循环使用的 FunctionTool 封装
# ---------------------------------------------------------------------------


@dataclass
class AnySearchSearchTool(FunctionTool):
    client: AnySearchClient = field(repr=False, default_factory=AnySearchClient)
    name: str = "anysearch_search"
    description: str = (
        "使用 Anysearch 进行实时联网搜索。适合查询最新事实、新闻、文档、资料检索和一般网页信息。"
        "当需要当前资料、网页信息、事实核验、产品信息或资料出处时优先调用本工具。"
        "支持垂直领域检索：使用 domain 与 sub_domain 前，建议先调用 anysearch_sub_domains 查询有效子领域与参数。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "必填。搜索关键词或自然语言问题。",
                },
                "max_results": {
                    "type": "integer",
                    "description": "可选。返回结果数量，范围 1-10，默认 5。",
                },
                "domain": {
                    "type": "string",
                    "description": "可选。垂直领域，如 academic、code、finance、health、legal、travel 等；普通搜索留空。",
                },
                "sub_domain": {
                    "type": "string",
                    "description": "可选。垂直子领域，需来自 anysearch_sub_domains 的返回值，如 finance.quote；普通搜索留空。",
                },
                "sub_domain_params": {
                    "type": "object",
                    "description": "可选。垂直子领域参数对象，需来自 anysearch_sub_domains 的参数定义；普通搜索留空。",
                },
            },
            "required": ["query"],
        }
    )

    async def run(
        self,
        event: AstrMessageEvent,
        query: str,
        max_results: int = 5,
        domain: str = "",
        sub_domain: str = "",
        sub_domain_params: Any = None,
    ) -> str:
        _ = event
        result = await run_search(
            self.client,
            query,
            max_results=max_results,
            domain=domain,
            sub_domain=sub_domain,
            sub_domain_params=sub_domain_params,
        )
        if result.startswith("错误："):
            return result
        return (
            result
            + "\n\n"
            + "如需查看某条或某几条结果的详细内容，可调用 anysearch_extract 提取对应链接（支持一次提取多个链接）。"
        )


@dataclass
class AnySearchBatchTool(FunctionTool):
    client: AnySearchClient = field(repr=False, default_factory=AnySearchClient)
    name: str = "anysearch_batch_search"
    description: str = (
        "使用 Anysearch 并行执行 1 到 5 个搜索查询。适合一次查询多个相关关键词或对比多个主题。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "queries": {
                    "type": "string",
                    "description": "必填。JSON 数组或逗号分隔的多个查询，最多 5 个。",
                },
                "max_results": {
                    "type": "integer",
                    "description": "可选。每个查询返回的结果数，1 到 10，默认 5。",
                },
            },
            "required": ["queries"],
        }
    )

    async def run(
        self,
        event: AstrMessageEvent,
        queries: str,
        max_results: int = 5,
    ) -> str:
        _ = event
        return await run_batch_search(
            self.client,
            queries=queries,
            max_results=max_results,
        )


@dataclass
class AnySearchExtractTool(FunctionTool):
    client: AnySearchClient = field(repr=False, default_factory=AnySearchClient)
    name: str = "anysearch_extract"
    description: str = (
        "使用 Anysearch 提取公开网页的可读 Markdown 正文。适合在搜索摘要不够时读取网页内容。"
        "支持一次提取多个链接：url 参数可用逗号或分号分隔多个链接，结果按顺序合并返回。"
        "不要用于本地地址、内网地址、私有页面或包含敏感信息的 URL。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "必填。要提取正文的公开 http(s) 网页 URL；支持多个链接，用逗号或分号分隔。",
                }
            },
            "required": ["url"],
        }
    )

    async def run(self, event: AstrMessageEvent, url: str) -> str:
        _ = event
        return await run_extract(self.client, url)


@dataclass
class AnySearchSubDomainsTool(FunctionTool):
    client: AnySearchClient = field(repr=False, default_factory=AnySearchClient)
    name: str = "anysearch_sub_domains"
    description: str = (
        "查询 Anysearch 垂直领域的可用子领域（sub_domain）与参数定义。"
        "进行垂直领域搜索前必须先调用本工具获取有效的 sub_domain 与 sub_domain_params，不要自行猜测。"
    )
    parameters: dict = field(
        default_factory=lambda: {
            "type": "object",
            "properties": {
                "domains": {
                    "type": "string",
                    "description": "必填。一个或多个垂直领域名称，用逗号分隔，最多 5 个，如 academic,finance,health。",
                }
            },
            "required": ["domains"],
        }
    )

    async def run(self, event: AstrMessageEvent, domains: str) -> str:
        _ = event
        return await run_sub_domains(self.client, domains)
