"""
AstrBot Anysearch智能搜索插件 v1.0.0 - Anysearch MCP 客户端

功能描述：
- 通过 Anysearch 官方 MCP（Streamable HTTP）接口调用 search / batch_search / extract / get_sub_domains
- 支持可选的 API Key（匿名访问也可用，但速率与额度较低）
- 纯标准库 + aiohttp 实现，无额外第三方依赖

作者: 往昔的涟漪
版本: 1.0.0
日期: 2026-12-30
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import aiohttp

from astrbot.api import logger


class AnySearchError(RuntimeError):
    """Raised when the Anysearch API returns an HTTP, JSON-RPC or protocol error."""


class AnySearchClient:
    """Anysearch MCP 客户端，封装官方 tools/call 调用。"""

    endpoint = "https://api.anysearch.com/mcp"
    client_header = "mcp/1.0.0"

    def __init__(
        self,
        api_key: str = "",
        timeout: int = 60,
        endpoint: str | None = None,
        max_content_chars: int = 0,
    ) -> None:
        self.api_key = (api_key or "").strip()
        self.timeout = timeout
        try:
            limit = int(max_content_chars or 0)
        except (TypeError, ValueError):
            limit = 0
        self.max_content_chars = max(0, limit)
        if endpoint:
            self.endpoint = endpoint

    def _truncate_content(self, text: str, original_length: int | None = None) -> str:
        """按 max_content_chars 截断单条正文；0 表示不限制。"""
        limit = self.max_content_chars
        if limit <= 0 or len(text) <= limit:
            return text
        total = original_length if original_length is not None else len(text)
        return (
            text[:limit].rstrip()
            + f"\n…（已截断，原文 {total} 字，单条结果正文上限 {limit} 字）"
        )

    def _limit_search_results(self, text: str) -> str:
        """限制搜索/批量搜索中每条结果的正文（摘要）字数。"""
        limit = self.max_content_chars
        if limit <= 0 or not text:
            return text
        lines = text.split("\n")
        out: list[str] = []
        index = 0
        while index < len(lines):
            line = lines[index]
            if not line.startswith("### "):
                out.append(line)
                index += 1
                continue
            out.append(line)
            index += 1
            meta: list[str] = []
            body: list[str] = []
            while index < len(lines):
                current = lines[index]
                if (
                    current.startswith("### ")
                    or current.startswith("## ")
                    or current.startswith("```")
                    or current.startswith("---")
                ):
                    break
                if current.startswith("- **") and "**:" in current:
                    meta.append(current)
                else:
                    body.append(current)
                index += 1
            while body and not body[0].strip():
                body.pop(0)
            while body and not body[-1].strip():
                body.pop()
            out.extend(meta)
            if body:
                joined = "\n".join(body).strip()
                had_bullet = joined.startswith("- ")
                if had_bullet:
                    joined = joined[2:].lstrip()
                joined = self._truncate_content(joined)
                body_lines = joined.split("\n")
                if had_bullet and body_lines:
                    body_lines[0] = "- " + body_lines[0]
                out.extend(body_lines)
            if index < len(lines) and lines[index].strip():
                out.append("")
        return "\n".join(out)

    def _limit_extract_content(self, text: str) -> str:
        """限制网页提取结果中单个网页正文的字数。"""
        limit = self.max_content_chars
        if limit <= 0 or not text:
            return text
        try:
            data = json.loads(text)
        except (TypeError, ValueError):
            return self._truncate_content(text)
        if isinstance(data, dict) and isinstance(data.get("content"), str):
            content = data["content"]
            if len(content) > limit:
                data["content"] = self._truncate_content(
                    content, original_length=len(content)
                )
                return json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        return text

    def _headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "X-Anysearch-Client": self.client_header,
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    @staticmethod
    def _parse_body(text: str) -> dict[str, Any]:
        """解析普通 JSON 或 SSE（text/event-stream）响应体。"""
        try:
            data = json.loads(text)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

        # 兼容 Streamable HTTP 以 SSE 事件流返回的情况
        last_obj: dict[str, Any] | None = None
        for line in text.splitlines():
            line = line.strip()
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            try:
                obj = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                last_obj = obj
        if last_obj is None:
            raise AnySearchError(f"Anysearch 返回了无效 JSON：{text[:500]}")
        return last_obj

    @staticmethod
    def _extract_text(result: Any) -> str:
        if isinstance(result, dict):
            content = result.get("content")
            if isinstance(content, list):
                texts = []
                for item in content:
                    if isinstance(item, dict) and item.get("type") == "text":
                        texts.append(str(item.get("text", "")))
                if texts:
                    return "\n".join(texts)
        if result is None:
            return ""
        return json.dumps(result, ensure_ascii=False, indent=2)

    async def _call(self, tool_name: str, arguments: dict[str, Any]) -> str:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        timeout = aiohttp.ClientTimeout(total=self.timeout)
        async with aiohttp.ClientSession(timeout=timeout, trust_env=True) as session:
            try:
                async with session.post(
                    self.endpoint,
                    json=payload,
                    headers=self._headers(),
                ) as response:
                    text = await response.text()
                    status = response.status
            except (asyncio.TimeoutError, TimeoutError) as exc:
                raise AnySearchError("Anysearch 请求超时。") from exc
            except aiohttp.ClientError as exc:
                raise AnySearchError(f"Anysearch 连接失败：{exc}") from exc

        if status >= 400:
            raise AnySearchError(f"Anysearch HTTP {status}：{text[:500]}")

        data = self._parse_body(text)
        if "error" in data:
            error = data["error"]
            if isinstance(error, dict):
                message = error.get("message") or json.dumps(error, ensure_ascii=False)
            else:
                message = str(error)
            raise AnySearchError(f"Anysearch API 错误：{message}")

        result = data.get("result", {})
        text_result = self._extract_text(result)
        if isinstance(result, dict) and result.get("isError"):
            raise AnySearchError(f"Anysearch 工具 {tool_name} 执行失败：{text_result[:500]}")
        if not text_result.strip():
            logger.debug(f"Anysearch 工具 {tool_name} 返回空结果。")
        return text_result

    async def search(
        self,
        query: str,
        *,
        max_results: int | None = 5,
        domain: str = "",
        sub_domain: str = "",
        sub_domain_params: dict[str, Any] | None = None,
    ) -> str:
        """调用 Anysearch 搜索工具，支持普通网页搜索与垂直领域搜索。"""
        arguments: dict[str, Any] = {"query": query}
        if max_results is not None:
            arguments["max_results"] = max_results
        if domain:
            arguments["domain"] = domain
        if sub_domain:
            arguments["sub_domain"] = sub_domain
        if sub_domain_params:
            arguments["sub_domain_params"] = sub_domain_params
        return self._limit_search_results(await self._call("search", arguments))

    async def batch_search(self, queries: list[dict[str, Any]]) -> str:
        """并行执行 1-5 个搜索查询。"""
        return self._limit_search_results(
            await self._call("batch_search", {"queries": queries})
        )

    async def extract(self, url: str) -> str:
        """提取公开网页正文（Markdown）。"""
        return self._limit_extract_content(await self._call("extract", {"url": url}))

    async def sub_domains(
        self,
        *,
        domain: str = "",
        domains: list[str] | None = None,
    ) -> str:
        """查询垂直领域的可用子领域与参数定义。"""
        arguments: dict[str, Any] = {}
        if domains:
            arguments["domains"] = domains
        elif domain:
            arguments["domain"] = domain
        return await self._call("get_sub_domains", arguments)
