import json
import os
import sys
import unittest

PLUGINS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PLUGINS_DIR not in sys.path:
    sys.path.insert(0, PLUGINS_DIR)

from astrbot_plugin_anysearch_smart.client import AnySearchClient, AnySearchError
from astrbot_plugin_anysearch_smart.tools import (
    _clamp_max_results,
    _normalize_params,
    is_safe_http_url,
    parse_batch_queries,
    run_batch_search,
    run_extract,
    run_search,
    run_sub_domains,
)


class FakeClient:
    def __init__(self, error_on=None):
        self.search_calls = []
        self.batch_calls = []
        self.extract_calls = []
        self.sub_domain_calls = []
        self.error_on = error_on or set()

    async def search(self, query, **kwargs):
        self.search_calls.append((query, kwargs))
        if "search" in self.error_on:
            raise AnySearchError("boom")
        return f"RESULTS:{query}"

    async def batch_search(self, queries):
        self.batch_calls.append(queries)
        return "BATCH_RESULTS"

    async def extract(self, url):
        self.extract_calls.append(url)
        if "extract" in self.error_on:
            raise AnySearchError("fetch failed")
        return f"CONTENT:{url}"

    async def sub_domains(self, **kwargs):
        self.sub_domain_calls.append(kwargs)
        return "SUBDOMAINS"


class HelperTest(unittest.TestCase):
    def test_clamp_max_results(self):
        self.assertEqual(_clamp_max_results(0), 1)
        self.assertEqual(_clamp_max_results(1), 1)
        self.assertEqual(_clamp_max_results(5), 5)
        self.assertEqual(_clamp_max_results(10), 10)
        self.assertEqual(_clamp_max_results(99), 10)
        self.assertEqual(_clamp_max_results("bad"), 5)

    def test_parse_batch_queries(self):
        self.assertEqual(
            parse_batch_queries("a,b, c"),
            [{"query": "a"}, {"query": "b"}, {"query": "c"}],
        )
        items = parse_batch_queries(
            '[{"query":"q1","domain":"finance","max_results":2},"q2"]'
        )
        self.assertEqual(items[0]["query"], "q1")
        self.assertEqual(items[0]["domain"], "finance")
        self.assertEqual(items[1]["query"], "q2")

    def test_parse_batch_queries_limits_to_five(self):
        items = parse_batch_queries(["q1", "q2", "q3", "q4", "q5", "q6"])
        self.assertEqual(len(items), 5)

    def test_is_safe_http_url(self):
        self.assertTrue(is_safe_http_url("https://example.com/page"))
        self.assertTrue(is_safe_http_url("http://example.com"))
        self.assertFalse(is_safe_http_url("file:///etc/passwd"))
        self.assertFalse(is_safe_http_url("http://localhost:8080"))
        self.assertFalse(is_safe_http_url("http://127.0.0.1/"))
        self.assertFalse(is_safe_http_url("http://192.168.1.1/"))
        self.assertFalse(is_safe_http_url("http://10.0.0.1/"))
        self.assertFalse(is_safe_http_url("http://printer.local/"))
        self.assertFalse(is_safe_http_url("not a url"))

    def test_normalize_params(self):
        self.assertEqual(_normalize_params('{"market":"US","type":"stock"}'), {"market": "US", "type": "stock"})
        self.assertEqual(_normalize_params("market=US;type=stock"), {"market": "US", "type": "stock"})
        self.assertEqual(_normalize_params(""), {})


class RunnerTest(unittest.IsolatedAsyncioTestCase):
    async def test_run_search_normalizes_arguments(self):
        client = FakeClient()
        result = await run_search(
            client,
            "  hello  ",
            max_results=99,
            domain="Finance",
            sub_domain="finance.quote",
            sub_domain_params='{"market":"US"}',
        )
        self.assertEqual(result, "RESULTS:hello")
        self.assertEqual(
            client.search_calls[0][1],
            {
                "max_results": 10,
                "domain": "finance",
                "sub_domain": "finance.quote",
                "sub_domain_params": {"market": "US"},
            },
        )

    async def test_run_search_empty_query(self):
        result = await run_search(FakeClient(), "   ")
        self.assertIn("query 不能为空", result)

    async def test_run_search_reports_error(self):
        result = await run_search(FakeClient({"search"}), "q")
        self.assertIn("错误", result)

    async def test_run_extract_multiple_urls(self):
        client = FakeClient()
        result = await run_extract(
            client,
            "https://example.com/a, https://example.com/b; http://127.0.0.1/x",
        )
        self.assertEqual(client.extract_calls, ["https://example.com/a", "https://example.com/b"])
        self.assertIn("【1/2】CONTENT:https://example.com/a", result)
        self.assertIn("【2/2】CONTENT:https://example.com/b", result)

    async def test_run_extract_rejects_unsafe_url(self):
        result = await run_extract(FakeClient(), "http://127.0.0.1/a")
        self.assertIn("错误", result)

    async def test_run_batch_search_builds_payload(self):
        client = FakeClient()
        result = await run_batch_search(
            client,
            '[{"query":"q1","domain":"code","max_results":50},"q2"]',
            max_results=3,
        )
        self.assertIn("BATCH_RESULTS", result)
        self.assertEqual(
            client.batch_calls[0],
            [
                {"query": "q1", "max_results": 10, "domain": "code"},
                {"query": "q2", "max_results": 3},
            ],
        )

    async def test_run_sub_domains_limits_to_five(self):
        client = FakeClient()
        result = await run_sub_domains(
            client, "academic,finance,health,legal,travel,code"
        )
        self.assertEqual(result, "SUBDOMAINS")
        self.assertEqual(
            client.sub_domain_calls[0]["domains"],
            ["academic", "finance", "health", "legal", "travel"],
        )


class ContentLimitTest(unittest.IsolatedAsyncioTestCase):
    SEARCH_TEXT = (
        "## Search Results (2 results, 10ms)\n\n"
        "### 1. 标题一\n"
        "- **URL**: https://example.com/1\n"
        "- **Published**: 2026-12-30T00:00:00Z\n"
        "- " + "甲" * 40 + "\n\n"
        "### 2. 标题二\n"
        "- **URL**: https://example.com/2\n"
        "- " + "乙" * 40 + "\n\n"
        "```yaml\nrequest_id: abc\n```\n"
    )

    def _client(self, raw, limit):
        client = AnySearchClient(max_content_chars=limit)

        async def fake_call(tool_name, arguments):
            return raw

        client._call = fake_call
        return client

    async def test_default_zero_does_not_truncate(self):
        client = self._client(self.SEARCH_TEXT, 0)
        self.assertEqual(await client.search("q"), self.SEARCH_TEXT)

        raw_extract = json.dumps(
            {"url": "https://example.com", "title": "T", "content": "正" * 100},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        client_extract = self._client(raw_extract, 0)
        self.assertEqual(await client_extract.extract("https://example.com"), raw_extract)

    async def test_search_results_are_truncated_per_result(self):
        client = self._client(self.SEARCH_TEXT, 10)
        result = await client.search("q")

        self.assertIn("### 1. 标题一", result)
        self.assertIn("### 2. 标题二", result)
        self.assertIn("- **URL**: https://example.com/1", result)
        self.assertIn("- **URL**: https://example.com/2", result)
        self.assertIn("- **Published**: 2026-12-30T00:00:00Z", result)
        self.assertNotIn("甲" * 11, result)
        self.assertNotIn("乙" * 11, result)
        self.assertIn("甲" * 10 + "\n…（已截断，原文 40 字，单条结果正文上限 10 字）", result)
        self.assertEqual(result.count("…（已截断"), 2)
        self.assertIn("request_id: abc", result)

    async def test_batch_search_results_are_truncated(self):
        raw = (
            "## Query 1: 甲\n\n## Search Results (1 results, 5ms)\n\n"
            "### 1. 一\n- **URL**: https://example.com/a\n- " + "甲" * 30 + "\n\n"
            "---\n\n## Query 2: 乙\n\n## Search Results (1 results, 5ms)\n\n"
            "### 1. 二\n- **URL**: https://example.com/b\n- " + "乙" * 30 + "\n"
        )
        client = self._client(raw, 8)
        result = await client.batch_search([{"query": "甲"}, {"query": "乙"}])

        self.assertNotIn("甲" * 9, result)
        self.assertNotIn("乙" * 9, result)
        self.assertEqual(result.count("…（已截断"), 2)
        self.assertIn("## Query 2: 乙", result)

    async def test_extract_content_is_truncated_and_json_kept(self):
        raw = json.dumps(
            {
                "url": "https://example.com/page",
                "title": "示例",
                "content": "正" * 100,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        client = self._client(raw, 12)
        result = await client.extract("https://example.com/page")
        data = json.loads(result)

        self.assertEqual(data["url"], "https://example.com/page")
        self.assertEqual(data["title"], "示例")
        self.assertTrue(data["content"].startswith("正" * 12))
        self.assertIn("已截断", data["content"])
        self.assertIn("原文 100 字", data["content"])
        self.assertLess(len(data["content"]), 100)


if __name__ == "__main__":
    unittest.main()
