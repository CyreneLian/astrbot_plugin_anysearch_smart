"""
AstrBot Anysearch智能搜索插件 v1.0.0

功能描述：
- 基于 Anysearch 官方 MCP（Streamable HTTP）接口的实时联网检索
- 支持通用网页搜索、垂直领域检索、批量搜索与公开网页正文提取
- 支持联网模型总结模式：由单独配置的联网模型调用检索工具并把结果总结后返回
- 指令：anysearch
- 大模型工具：anysearch_search / anysearch_extract / anysearch_batch_search / anysearch_sub_domains
  以及 anysearch_research（联网模型总结）

作者: 往昔的涟漪
版本: 1.0.0
日期: 2026-12-30
"""

from __future__ import annotations

import json
from typing import AsyncGenerator

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register
from astrbot.core.message.message_event_result import MessageEventResult
from astrbot.core.star.filter.command import GreedyStr

from .client import AnySearchClient
from .research import run_research
from .tools import (
    AnySearchBatchTool,
    AnySearchExtractTool,
    AnySearchSearchTool,
    AnySearchSubDomainsTool,
    _clamp_max_results,
    _normalize_domain,
    _normalize_params,
    _normalize_sub_domain,
    is_safe_http_url,
    parse_batch_queries,
    run_batch_search,
    run_extract,
    run_search,
    run_sub_domains,
)


RAW_TOOL_NAMES = (
    "anysearch_search",
    "anysearch_extract",
    "anysearch_batch_search",
    "anysearch_sub_domains",
)


@register(
    "astrbot_plugin_anysearch_smart",
    "往昔的涟漪",
    "为 AstrBot 提供每日 1000次 的免费实时联网检索能力。支持通用网页搜索、垂直领域检索、批量查询与公开网页 Markdown 正文提取，并支持专用联网模型总结，避免无关搜索结果挤占对话上下文。",
    "1.0.0",
    "",
)
class AnySearchSmartPlugin(Star):
    def __init__(
        self,
        context: Context,
        config: AstrBotConfig | dict | None = None,
    ) -> None:
        super().__init__(context)
        self.config = config or {}
        api_key = str(self.config.get("api_key", "")).strip()
        self.max_content_chars = self._get_max_content_chars_config()
        self.use_research_model = self._get_bool_config("use_research_model", False)
        self.research_model_provider_id = str(
            self.config.get("research_model_provider_id", "") or ""
        ).strip()
        self.research_request_max_retries = self._get_research_retry_config()
        self.client = AnySearchClient(
            api_key=api_key,
            max_content_chars=self.max_content_chars,
        )
        if api_key:
            logger.info(
                f"Anysearch智能搜索插件初始化完成，使用 API Key {self._mask(api_key)}"
            )
        else:
            logger.warning(
                "Anysearch智能搜索插件未配置 API Key，将以匿名方式访问（速率与额度较低）。"
            )

        if self.use_research_model:
            # 联网模型总结模式：对话模型只看到 anysearch_research。
            for name in RAW_TOOL_NAMES:
                self.context.provider_manager.llm_tools.remove_func(name)
            logger.info(
                "Anysearch智能搜索联网模型总结模式已开启，已隐藏原始搜索工具，仅注册 anysearch_research。"
            )
        else:
            self.context.provider_manager.llm_tools.remove_func("anysearch_research")

    @staticmethod
    def _mask(secret: str) -> str:
        """脱敏显示密钥，避免日志泄露完整凭据。"""
        if not secret or len(secret) < 8:
            return "***"
        return f"{secret[:4]}...{secret[-4:]}"

    def _get_max_content_chars_config(self) -> int:
        value = self.config.get("max_content_chars", 0)
        try:
            limit = int(value)
        except (TypeError, ValueError):
            return 0
        return max(0, limit)

    def _get_research_retry_config(self) -> int:
        value = self.config.get("research_request_max_retries", 2)
        try:
            attempts = int(value)
        except (TypeError, ValueError):
            return 2
        return max(1, attempts)

    def _get_bool_config(self, key: str, default: bool) -> bool:
        value = self.config.get(key, default)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on", "启用", "开启"}
        return bool(value)

    async def terminate(self) -> None:
        for name in (*RAW_TOOL_NAMES, "anysearch_research"):
            self.context.provider_manager.llm_tools.remove_func(name)
        logger.info("Anysearch智能搜索插件已停止。")

    @staticmethod
    def _with_extract_hint(text: str) -> str:
        if text.startswith("错误："):
            return text
        return (
            text
            + "\n\n"
            + "如需查看某条或某几条结果的详细内容，可调用 anysearch_extract 提取对应链接（支持一次提取多个链接）。"
        )

    @filter.llm_tool(name="anysearch_search")
    async def anysearch_search(
        self,
        event: AstrMessageEvent,
        query: str,
        max_results: int = 5,
        domain: str = "",
        sub_domain: str = "",
        sub_domain_params: str = "",
    ) -> str:
        """使用 Anysearch 进行实时联网搜索。适合查询最新事实、新闻、文档、资料检索和一般网页信息。当需要当前资料、网页信息、事实核验、产品信息或资料出处时优先调用本工具。支持垂直领域检索：使用 domain 与 sub_domain 前，建议先调用 anysearch_sub_domains 查询有效子领域与参数。

        Args:
            query(string): 必填。搜索关键词或自然语言问题。
            max_results(int, optional): 可选。返回结果数量，1 到 10，默认 5。
            domain(string, optional): 可选。垂直领域，如 academic、code、finance、health、legal、travel 等；普通搜索留空。
            sub_domain(string, optional): 可选。垂直子领域，需来自 anysearch_sub_domains 的返回值，如 finance.quote；普通搜索留空。
            sub_domain_params(string, optional): 可选。垂直子领域参数，JSON 对象字符串，如 {"market":"US","type":"stock"}；普通搜索留空。
        """
        _ = event
        result = await run_search(
            self.client,
            query,
            max_results=_clamp_max_results(max_results),
            domain=_normalize_domain(domain),
            sub_domain=_normalize_sub_domain(sub_domain),
            sub_domain_params=_normalize_params(sub_domain_params),
        )
        return self._with_extract_hint(result)

    @filter.llm_tool(name="anysearch_extract")
    async def anysearch_extract(
        self,
        event: AstrMessageEvent,
        url: str,
    ) -> str:
        """使用 Anysearch 提取公开网页的可读 Markdown 正文。适合在搜索摘要不够或用户提供网页链接时读取内容。url 支持一次传入多个链接（用逗号、分号或空白分隔），结果按顺序合并返回。不要用于本地地址、内网地址、私有页面或包含敏感信息的 URL。

        Args:
            url(string): 必填。要提取正文的公开 http(s) 网页 URL；支持多个链接，用逗号或分号分隔。
        """
        _ = event
        return await run_extract(self.client, url)

    @filter.llm_tool(name="anysearch_batch_search")
    async def anysearch_batch_search(
        self,
        event: AstrMessageEvent,
        queries: str,
        max_results: int = 5,
    ) -> str:
        """使用 Anysearch 并行执行 1 到 5 个搜索查询。适合一次查询多个相关关键词或对比多个主题。

        Args:
            queries(string): 必填。JSON 数组或逗号分隔的多个查询，最多 5 个。
            max_results(int, optional): 可选。每个查询返回的结果数，1 到 10，默认 5。
        """
        _ = event
        return await run_batch_search(
            self.client,
            queries,
            max_results=_clamp_max_results(max_results),
        )

    @filter.llm_tool(name="anysearch_sub_domains")
    async def anysearch_sub_domains(
        self,
        event: AstrMessageEvent,
        domains: str,
    ) -> str:
        """查询 Anysearch 垂直领域可用的子领域（sub_domain）与参数定义。进行垂直领域搜索前必须先调用本工具获取有效的 sub_domain 与 sub_domain_params，不要自行猜测。

        Args:
            domains(string): 必填。一个或多个垂直领域名称，用逗号分隔，最多 5 个，如 academic,finance,health。
        """
        _ = event
        return await run_sub_domains(self.client, domains)

    @filter.llm_tool(name="anysearch_research")
    async def anysearch_research(
        self,
        event: AstrMessageEvent,
        query: str,
    ) -> str:
        """通过专门的联网检索模型使用 Anysearch 进行实时联网搜索并返回总结。当需要查询最新信息、核实事实、了解陌生主题、查找资料或查看网页内容时调用本工具。也可以直接提供公开的网页链接，让联网模型读取并总结该网页内容。只需在 query 中写明你想搜索或想了解的内容：工具会交给专门的联网模型，由它按需调用 Anysearch 搜索、垂直领域、批量搜索和网页提取工具检索，并把与问题相关的内容较详细地总结后返回给你。本工具返回的是总结而不是大量原始搜索结果，不会挤占对话上下文。请尽量把完整问题一次说清楚，不要拆成很多次琐碎调用。

        Args:
            query(string): 必填。你想搜索或了解的问题/内容，也可以直接提供要查看的公开网页链接。
        """
        query = (query or "").strip()
        if not query:
            return "错误：query 不能为空。"
        return await self._research(event, query)

    @filter.command(
        "anysearch",
        alias={"搜索", "websearch"},
        desc="Anysearch智能搜索：支持网页搜索、垂直领域检索、网页正文提取和批量搜索。",
    )
    async def search_command(
        self,
        event: AstrMessageEvent,
        query: GreedyStr,
    ) -> AsyncGenerator[MessageEventResult | None, None]:
        """Anysearch智能搜索：支持网页搜索、垂直领域检索、网页正文提取和批量搜索。

        Args:
            event: 消息事件上下文。
            query: 搜索关键词或子指令，支持以 key=value 形式附加 max_results/domain/sub_domain/params 参数。
        """
        query = query.strip()
        if not query:
            yield event.plain_result(self._usage_text())
            return

        parts = query.split()
        action = parts[0].lower() if parts else ""

        if action in {"help", "帮助", "用法"}:
            yield event.plain_result(self._usage_text())
            return

        if action in {"extract", "网页", "提取", "网页提取"}:
            url = query[len(parts[0]) :].strip()
            async for result in self._handle_extract(event, url):
                yield result
            return

        if action in {"batch", "批量", "批量搜索"}:
            queries = query[len(parts[0]) :].strip()
            async for result in self._handle_batch(event, queries):
                yield result
            return

        if action in {"domains", "domain", "subdomains", "子领域", "领域"}:
            domains = query[len(parts[0]) :].strip()
            result = await run_sub_domains(self.client, domains)
            yield event.plain_result(result)
            return

        if is_safe_http_url(query):
            async for result in self._handle_extract(event, query):
                yield result
            return

        options: dict = {}
        keyword_parts: list[str] = []
        for token in parts:
            if token.startswith("max_results="):
                options["max_results"] = _clamp_max_results(token.split("=", 1)[1])
            elif token.startswith("domain="):
                options["domain"] = _normalize_domain(token.split("=", 1)[1])
            elif token.startswith("sub_domain="):
                options["sub_domain"] = _normalize_sub_domain(token.split("=", 1)[1])
            elif token.startswith("params="):
                options["sub_domain_params"] = _normalize_params(token.split("=", 1)[1])
            else:
                keyword_parts.append(token)

        keyword = " ".join(keyword_parts).strip() or query

        if self.use_research_model:
            result = await self._research(
                event,
                self._build_research_query(keyword, options),
            )
            yield event.plain_result(result)
            return

        result = await run_search(
            self.client,
            keyword,
            max_results=options.get("max_results", 5),
            domain=options.get("domain", ""),
            sub_domain=options.get("sub_domain", ""),
            sub_domain_params=options.get("sub_domain_params"),
        )
        yield event.plain_result(self._with_extract_hint(result))

    @staticmethod
    def _build_research_query(keyword: str, options: dict) -> str:
        lines = [f"请联网搜索并详细总结以下内容：{keyword}"]
        requirements = []
        if options.get("max_results") is not None:
            requirements.append(f"max_results={options['max_results']}")
        if options.get("domain"):
            requirements.append(f"domain={options['domain']}")
        if options.get("sub_domain"):
            requirements.append(f"sub_domain={options['sub_domain']}")
        if options.get("sub_domain_params"):
            requirements.append(
                "sub_domain_params="
                + json.dumps(options["sub_domain_params"], ensure_ascii=False)
            )
        if requirements:
            lines.append("检索要求：" + "；".join(requirements))
        lines.append(
            "请使用 anysearch_search / anysearch_batch_search / anysearch_sub_domains / anysearch_extract 工具按需检索，并给出较详细的总结。"
        )
        return "\n".join(lines)

    async def _handle_extract(
        self,
        event: AstrMessageEvent,
        url: str,
    ):
        url = url.strip()
        if not url:
            yield event.plain_result("用法：/anysearch extract https://example.com/page")
            return
        if self.use_research_model:
            result = await self._research(
                event,
                f"请提取并详细总结这个网页的内容：{url}",
            )
            yield event.plain_result(result)
            return
        result = await run_extract(self.client, url)
        yield event.plain_result(result)

    async def _handle_batch(
        self,
        event: AstrMessageEvent,
        queries: str,
    ):
        items = parse_batch_queries(
            queries if queries.lstrip().startswith("[") else queries.split(",")
        )
        if not items:
            yield event.plain_result("用法：/anysearch batch 关键词1,关键词2,关键词3")
            return
        if self.use_research_model:
            lines = "\n".join(
                f"{index}. {item['query']}" for index, item in enumerate(items, 1)
            )
            result = await self._research(
                event,
                f"请分别联网搜索并逐项总结以下内容：\n{lines}",
            )
            yield event.plain_result(result)
            return
        result = await run_batch_search(self.client, items, max_results=3)
        yield event.plain_result(result)

    async def _resolve_research_provider(self, event: AstrMessageEvent):
        provider_id = self.research_model_provider_id
        if provider_id:
            provider = self.context.get_provider_by_id(provider_id)
            if provider is None:
                logger.warning(
                    f"Anysearch智能搜索联网模型 Provider 未找到：{provider_id}，请检查插件设置。"
                )
                return None
        else:
            umo = getattr(event, "unified_msg_origin", None)
            provider = None
            getter = getattr(self.context, "get_using_provider_async", None)
            if getter is not None:
                try:
                    provider = await getter(umo=umo)
                except Exception as exc:
                    logger.warning(f"Anysearch智能搜索获取当前对话模型失败：{exc}")
            if provider is None:
                try:
                    provider = self.context.get_using_provider(umo=umo)
                except Exception:
                    provider = None
            if provider is None:
                logger.warning(
                    "Anysearch智能搜索未配置联网模型，且无法获取当前对话模型。"
                )
                return None
        if not callable(getattr(provider, "text_chat", None)):
            logger.warning(
                f"Anysearch智能搜索所选的联网模型不是可用的对话模型：{provider_id or type(provider).__name__}"
            )
            return None
        return provider

    async def _research(self, event: AstrMessageEvent, query: str) -> str:
        provider = await self._resolve_research_provider(event)
        if provider is None:
            return (
                "错误：未找到可用的联网模型。请在插件设置中检查“联网模型”配置，"
                "并确认对应模型已启用。"
            )
        tools = [
            AnySearchSearchTool(client=self.client),
            AnySearchExtractTool(client=self.client),
            AnySearchBatchTool(client=self.client),
            AnySearchSubDomainsTool(client=self.client),
        ]
        return await run_research(
            provider,
            tools,
            event,
            query,
            logger=logger,
            request_max_retries=self.research_request_max_retries,
        )

    def _usage_text(self) -> str:
        text = """🔍 Anysearch智能搜索插件帮助
━━━━━━━━━━━━
🌸 核心指令：
• anysearch <关键词> - 搜索并返回结果
• anysearch 帮助 - 查看此菜单
• anysearch extract <链接...> - 提取网页正文（支持多个链接）
• anysearch batch <关键词1,关键词2> - 批量搜索（最多 5 个）
• anysearch domains <领域1,领域2> - 查看垂直领域可用子领域与参数

💡 可选参数（跟在关键词后，顺序不限）：
• max_results=1-10 - 返回结果条数，默认 5
• domain=领域 - 垂直领域，如 academic/finance/code/health/legal/travel 等
• sub_domain=子领域 - 如 finance.quote（建议先用 domains 命令查询）
• params={...} - 垂直领域参数 JSON，如 params={"market":"US","type":"stock"}

📝 示例：
anysearch 崩坏星穹铁道 4.6 版本
anysearch 人工智能产业报告 max_results=10
anysearch 英伟达股价 domain=finance sub_domain=finance.quote params={"market":"US","type":"stock"}
anysearch extract https://example.com
anysearch batch 关键词1,关键词2
anysearch domains academic,finance

📌 其他别名：/搜索、/websearch
"""
        if self.use_research_model:
            text += "\n🧠 当前已开启联网模型总结模式：搜索指令和工具都会由联网模型检索并总结后返回。\n"
        return text
