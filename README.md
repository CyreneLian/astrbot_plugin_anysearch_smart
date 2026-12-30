# 🌸 Anysearch智能搜索插件 (`astrbot_plugin_anysearch_smart`)

为 **AstrBot** 提供基于 Anysearch 官方远程 MCP 接口的每日 1000次 的免费实时联网检索能力。支持通用网页搜索、垂直领域检索、最多 5 个查询的并行批量搜索，以及公开网页 Markdown 正文提取。插件**支持大模型工具和专用联网模型**，大模型可直接理解用户的自然语言检索诉求并自动调用，无需记忆指令格式并且不会被无关搜索结果挤占对话上下文。

---

## ✨ 核心特性

1. **多种检索能力一体覆盖**：
   - `anysearch_search`：通用网页实时搜索，也可切换学术、金融、代码、健康、法律等垂直领域检索。
   - `anysearch_sub_domains`：查询垂直领域可用的子领域（`sub_domain`）与参数定义，避免盲猜参数。
   - `anysearch_batch_search`：一次并行执行 1–5 个独立查询，适合对比资料或快速收集多条线索。
   - `anysearch_extract`：提取公开网页的可读 Markdown 正文，支持一次传入多个链接。
2. **垂直领域精细检索**：
   - 支持 `academic`、`agriculture`、`business`、`code`、`cybersecurity`、`energy`、`environment`、`film`、`finance`、`gaming`、`health`、`ip`、`legal`、`resource`、`social_media`、`travel` 等垂直领域。
   - 每个领域包含一个或多个子领域及参数定义，可先通过 `anysearch_sub_domains` 查询后再检索。
3. **灵活的检索参数**：
   - `max_results`：返回结果数量 1–10，默认 5。
   - `domain` / `sub_domain` / `sub_domain_params`：垂直领域、子领域及其结构化参数。
4. **安全网页提取**：
   - 仅允许公开的 `http` / `https` 链接，拒绝本地地址、回环地址、私网 IP 等不安全目标。
   - 正文由 Anysearch 服务端提取并转为 Markdown，单页上限约 50,000 字符。
   - 可在插件设置中配置「单条结果正文字数上限」（默认 `0` 不限制），对每条搜索结果正文及单个网页提取正文统一截断。
5. **零额外第三方依赖**：仅用标准库 + `aiohttp`，直接请求 Anysearch 官方远程 MCP 端点 `https://api.anysearch.com/mcp`。
6. **可选的联网模型总结模式**：
   - 开启后对话模型不再直接看到原始搜索工具，只暴露新的 `anysearch_research` 工具。
   - 对话模型只需说明想搜索的内容，插件会交给单独配置的联网模型；由它按需调用 Anysearch 搜索工具，并把相关内容较详细地总结后返回，避免大量原始搜索结果挤占对话上下文。
   - 开启后 `/anysearch` 等指令也会经过联网模型检索并总结后返回；关闭开关时保持原有直接返回原始搜索结果的行为。

---

## 🚀 大模型工具使用方法与指令范例

插件注册了以下工具：默认暴露 `anysearch_search`、`anysearch_extract`、`anysearch_batch_search`、`anysearch_sub_domains`；开启联网模型总结后只暴露 `anysearch_research`。也可以直接用自然语言要求进行查询。

### 工具参数（`anysearch_search`）

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `query` | string | 必填。搜索关键词或自然语言问题。 |
| `max_results` | int | 可选。返回结果数量，1–10，默认 `5`。 |
| `domain` | string | 可选。垂直领域，如 `academic`、`code`、`finance`、`health`、`legal`、`travel` 等；普通搜索留空。 |
| `sub_domain` | string | 可选。垂直子领域，需来自 `anysearch_sub_domains` 的返回值，如 `finance.quote`；普通搜索留空。 |
| `sub_domain_params` | string | 可选。垂直子领域参数，JSON 对象字符串，如 `{"market":"US","type":"stock"}`；普通搜索留空。 |

### 其他原始工具

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `anysearch_extract` | `url`（string，必填） | 提取公开网页的可读 Markdown 正文；支持用逗号、分号或空白分隔多个链接，结果按顺序合并返回。 |
| `anysearch_batch_search` | `queries`（string，必填）、`max_results`（int，默认 5） | 并行执行 1–5 个查询；`queries` 可为 JSON 数组或逗号分隔的查询字符串。 |
| `anysearch_sub_domains` | `domains`（string，必填） | 查询一个或多个垂直领域的可用子领域与参数定义，领域用逗号分隔，最多 5 个。 |

### 联网模型工具（`anysearch_research`）

开启 **使用联网模型总结** 后，对话模型只会看到 `anysearch_research`；它会将需求交给单独配置的联网模型，由联网模型按需调用 `anysearch_search` / `anysearch_batch_search` / `anysearch_sub_domains` / `anysearch_extract` 检索并把相关内容较详细地总结后返回，原始搜索结果不会进入对话模型上下文。

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| `query` | string | 必填。想搜索或想了解的问题、内容，也可以直接提供要查看的公开网页链接。 |

示例：用户说「帮我查一下最近人工智能领域有什么重要新闻」，对话模型会自动调用 `anysearch_research(query="最近人工智能领域有什么重要新闻")`，最终只会收到总结后的内容。

### 指令范例

| 指令 | 说明 |
| --- | --- |
| `/anysearch 崩坏星穹铁道 4.6 版本` | 基础搜索，返回 5 条结果 |
| `/anysearch 人工智能产业报告 max_results=10` | 指定返回 10 条结果 |
| `/anysearch 英伟达股价 domain=finance sub_domain=finance.quote params={"market":"US","type":"stock"}` | 垂直领域检索（建议先用 `/anysearch domains finance` 查看子领域与参数） |
| `/anysearch extract https://example.com` | 提取网页正文 |
| `/anysearch extract https://example.com/a,https://example.com/b` | 一次提取多个网页正文 |
| `/anysearch batch 关键词1,关键词2` | 批量搜索，最多 5 个查询 |
| `/anysearch domains academic,finance` | 查看垂直领域可用的子领域与参数定义 |

> **提示**：指令支持以 `key=value` 形式附加检索策略，参数顺序不限；未识别的参数会作为关键词的一部分。

> **提示**：指令别名还包括 `/搜索` 与 `/websearch`。

---

## 🧠 联网模型总结模式

当对话模型直接调用原始搜索工具时，原始搜索结果（可能包含大量无关内容）会进入对话模型的上下文。开启联网模型总结模式后，可以把检索与总结交给一个单独的模型，对话模型只拿到最终总结。

### 开启方式

在 AstrBot 插件配置里：

1. 打开 **使用联网模型总结**（`use_research_model`）；
2. 在 **联网模型**（`research_model_provider_id`）中选择一个支持工具调用（function calling）的模型；
3. 保存后插件会自动热重载生效。

> 联网模型留空时会回退到当前对话模型（仍会做总结隔离原始结果，但推荐单独指定一个模型，例如响应较快的轻量模型）。

> **提示**：开启此功能后建议在 AstrBot 设置中调大工具调用超时时间，避免联网模型检索耗时较长时超时无法返回结果。

### 开启后的行为

- **LLM 工具**：对话模型不再直接看到原始搜索工具，只暴露 `anysearch_research`。
  - `anysearch_research(query)` 中直接写明想搜索或想了解的内容即可，也可以直接提供公开网页链接。
  - 插件会把需求交给联网模型，由联网模型按需调用 `anysearch_search`、`anysearch_batch_search`、`anysearch_sub_domains`、`anysearch_extract`（`max_results`、`domain`、`sub_domain`、`sub_domain_params` 等参数均由它自行决定），再把相关、较详细的内容总结后返回。
  - 原始搜索结果与工具调用过程不会进入对话模型的上下文。
- **聊天指令**：`/anysearch`（及别名）在开启后也会走联网模型，输出总结后的内容；指令里的 `max_results=/domain=/sub_domain=/params=` 参数会作为检索要求转交给联网模型。`extract` 与 `batch` 指令同样经过联网模型检索并总结；关闭开关时恢复直接返回原始搜索结果的行为。
- **插件详情**：`anysearch_research` 与原始搜索工具都会出现在插件详情的 LLM 工具列表中；实际暴露给对话模型的工具随开关切换。

---

## 💬 聊天指令

| 指令 | 说明 |
| --- | --- |
| `/anysearch <关键词>` | 按关键词检索并返回结果列表 |
| `/anysearch help` / `帮助` | 显示完整用法说明 |
| `/anysearch extract <URL...>` | 提取公开网页正文，支持多个链接 |
| `/anysearch batch <关键词1,关键词2>` | 批量搜索，最多 5 个查询 |
| `/anysearch domains <领域1,领域2>` | 查看垂直领域可用子领域与参数定义 |
| `/搜索 <关键词>` | 同上（中文别名） |
| `/websearch <关键词>` | 同上（英文别名） |

---

## 插件目录结构

```text
astrbot_plugin_anysearch_smart/
├── main.py              # 插件主入口：anysearch 指令、大模型工具注册与联网模型调用
├── research.py          # 联网模型工具循环：由指定 Provider 调用 Anysearch 工具并总结返回
├── client.py            # Anysearch MCP 客户端：JSON-RPC 请求、SSE 兼容解析与错误处理
├── tools.py             # 参数归一化、URL 安全检查、共享执行逻辑与内部 FunctionTool 封装
├── _conf_schema.json    # AstrBot 插件配置项 schema 定义（API Key / 联网模型总结）
├── metadata.yaml        # 插件元数据：名称、版本、作者、描述等
├── requirements.txt     # 依赖列表（aiohttp）
├── tests/               # 单元测试（test_research.py、test_tools.py）
├── README.md            # 插件说明文档
├── CHANGELOG.md         # 更新日志
├── LICENSE              # MIT 许可证
└── logo.png             # 插件图标
```

---

## ⚙️ 配置说明

| 字段 | 说明 | 默认值 |
| --- | --- | --- |
| `api_key` | Anysearch API Key。前往 https://anysearch.com/console/api-keys 免费注册获取；留空时仍可匿名访问，但速率与额度较低。 | 空 |
| `max_content_chars` | 单条结果正文字数上限。限制搜索时每条结果正文（摘要）的字数，以及网页提取时单个网页正文的字数；超出部分会截断并附加提示。`0` 表示不限制。 | `0` |
| `use_research_model` | 使用联网模型总结。开启后对话模型只看到 `anysearch_research`，指令与工具均由联网模型检索并总结后返回；关闭时保持原有直接返回原始搜索结果的行为。 | `false` |
| `research_model_provider_id` | 联网模型，仅在上面的开关开启时生效。选择支持工具调用的模型；留空回退到当前对话模型。 | 空 |
| `research_request_max_retries` | 调用尝试次数。联网模型请求遇到连接异常、超时或 429/5xx 等可重试错误时的最大尝试次数（包含首次请求）；填 `1` 表示不重试。仅在上面的开关开启时生效。 | `2` |

> 插件不内置任何默认 API Key。Key 仅保存在本地配置中，插件直接请求 Anysearch 官方接口，不经过任何第三方中转。

> **提示**：匿名访问与 API Key 访问都受 Anysearch 账户或 IP 速率限制约束；接口返回 429 时请稍后重试或检查额度。

---

## ❓ 常见问题 (FAQ)

**Q: 为什么有时垂直领域搜索报错或没有结果？**

A: 垂直领域搜索需要先知道该领域的有效子领域与参数定义。请先调用 `anysearch_sub_domains`（或指令 `/anysearch domains 领域`）查看 `sub_domain` 和 `sub_domain_params`，再把返回值原样传给 `anysearch_search` / `anysearch_batch_search`，不要自行猜测子领域名称或必填参数。

**Q: `anysearch_extract` 提取内容有多长？**

A: Anysearch 服务端对网页正文提取的上限约为单页 50,000 字符；超出部分会被服务端截断。插件设置里的「单条结果正文字数上限」默认为 `0`（不限制），设置大于 0 后会对每条搜索结果正文和单个网页提取正文按该字数截断。`extract` 仅支持公开的 HTTP/HTTPS 网页，不支持 PDF、图片等二进制文件，也不能访问需要登录或付费的内容。

**Q: 搜索结果显示超时或连接失败怎么办？**

A: 检查 AstrBot 所在服务器能否访问 `https://api.anysearch.com/mcp`；若只是偶发超时，可重试，或在联网模型总结模式下将「调用尝试次数」调大（如 3–5）。接口返回 429 表示触发速率限制，请稍后再试或配置 API Key。

**Q: 为什么 `max_results` 最大只能填 10？**

A: 这是 Anysearch 官方 MCP 搜索工具的 `max_results` 上限（1–10）；插件会将超出范围的值自动限制在 1–10 内。

---

## 作者

- 往昔的涟漪

## 联系方式

- QQ: 1158026885

## 🤝 贡献与支持

欢迎提交 Issue 和 Pull Request 来帮助改进本插件。

## 如果这个插件对你有帮助，欢迎给个 ⭐ Star！
