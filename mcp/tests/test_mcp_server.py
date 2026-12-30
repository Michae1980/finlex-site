"""FinLex MCP Server 单元测试、单入口工具校验、STDIO 协议握手与安装脚本验证。"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import unittest
from pathlib import Path

MCP_DIR = Path(__file__).resolve().parent.parent
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

import server as mcp_server  # noqa: E402


class TestFinLexMCP(unittest.TestCase):
    def test_01_catalog_counts(self):
        cat = json.loads(mcp_server.resource_catalog())
        counts = cat["counts"]
        self.assertEqual(counts["documents"], 520)
        self.assertEqual(counts["articles"], 6965)
        self.assertEqual(counts["doc_links"], 2144)
        self.assertEqual(counts["compare_topics"], 8)
        self.assertEqual(counts["supplements"], 53)
        self.assertEqual(cat["visibility"], "public")

    def test_02_search_synonyms_and_short_terms(self):
        res1 = json.loads(mcp_server.finlex_query("search", {"query": "CAS14 总额法", "limit": 5}))
        self.assertGreater(res1["total_matched"], 0)
        ids1 = [r["id"] for r in res1["results"]]
        self.assertIn(15, ids1)
        doc15 = next(r for r in res1["results"] if r["id"] == 15)
        self.assertTrue(doc15["is_normative"])
        self.assertEqual(doc15["deep_links"]["graph"], "?view=graph&doc=15")

        res2 = json.loads(mcp_server.finlex_query("search", {"query": "非标", "limit": 8}))
        self.assertGreater(res2["total_matched"], 0)
        joined_titles = " ".join(r["title"] for r in res2["results"])
        self.assertTrue(any(k in joined_titles for k in ("非无保留意见", "审计报告", "非标准")), joined_titles)

        res3 = json.loads(mcp_server.finlex_query("search", {"query": "商誉", "limit": 5}))
        self.assertGreater(res3["total_matched"], 0)

    def test_03_get_articles_and_size_budget(self):
        raw = mcp_server.finlex_query(
            "get_articles",
            {"doc_ref": "15", "article_nos": ["第一条", "第三十四条"], "include_article_links": True},
        )
        self.assertLess(len(raw), 18000)
        data = json.loads(raw)
        self.assertEqual(data["document"]["id"], 15)
        nos = [a["no"] for a in data["articles"]]
        self.assertIn("第一条", nos)
        self.assertIn("第三十四条", nos)
        self.assertGreater(data["outline_total"], 40)

        ifrs = json.loads(mcp_server.finlex_query("get_articles", {"doc_ref": "IFRS 15", "offset": 0, "limit": 2}))
        self.assertEqual(ifrs["document"]["id"], 10080)
        self.assertEqual(ifrs["returned_count"], 2)

    def test_04_trace_graph_tiers_and_parallel(self):
        g = json.loads(
            mcp_server.finlex_query(
                "trace_graph",
                {"doc_ref": "15", "tiers": ["L1", "L2", "L4"], "include_parallel": True, "include_article_pairs": True},
            )
        )
        self.assertEqual(g["document"]["id"], 15)
        self.assertEqual(g["deep_link"], "?view=graph&doc=15")
        self.assertGreater(len(g["parallel_standards"]), 0)
        peer_fws = {p["peer"]["framework"] for p in g["parallel_standards"]}
        self.assertTrue("INTL" in peer_fws or "US" in peer_fws)
        self.assertIn("L2", g["by_tier"])

    def test_05_compare_standards(self):
        all_topics = json.loads(mcp_server.finlex_query("compare_standards", {"topic": ""}))
        self.assertEqual(all_topics["total_topics"], 8)

        rev = json.loads(mcp_server.finlex_query("compare_standards", {"topic": "revenue"}))
        self.assertEqual(rev["matched_count"], 1)
        t = rev["topics"][0]
        self.assertEqual(t["core_docs"]["CN"]["id"], 15)
        self.assertEqual(t["core_docs"]["INTL"]["id"], 10080)
        self.assertEqual(t["core_docs"]["US"]["id"], 10214)
        self.assertGreaterEqual(len(t["dimensions"]), 2)

    def test_06_verify_citations_and_superseded(self):
        citations = [
            "CAS 14 第一条",
            "企业会计准则第30号",
            "IAS 30",
            "不存在的神秘准则第999号",
        ]
        out = json.loads(mcp_server.finlex_query("verify_citations", {"citations": citations}))
        by_cit = {r["citation"]: r for r in out["results"]}
        self.assertEqual(by_cit["CAS 14 第一条"]["status"], "verified")
        self.assertIn("matched_article", by_cit["CAS 14 第一条"])
        self.assertEqual(by_cit["IAS 30"]["status"], "superseded")
        self.assertEqual(by_cit["不存在的神秘准则第999号"]["status"], "not_found")
        self.assertIn(by_cit["企业会计准则第30号"]["status"], ("superseded", "verified"))

    def test_07_recent_updates_resources_prompts_and_validation(self):
        upd = json.loads(mcp_server.finlex_query("recent_updates", {"limit": 5}))
        self.assertGreater(upd["news_count"], 0)
        self.assertGreater(upd["supplements_count"], 0)

        # 非法 action / 缺失或未知参数应返回精确 schema_hint
        bad_act = json.loads(mcp_server.finlex_query("bogus_action", {}))  # type: ignore[arg-type]
        self.assertEqual(bad_act["error"], "invalid_action")
        self.assertIn("valid_actions", bad_act)

        bad_params = json.loads(mcp_server.finlex_query("search", {"wrong_key": 1}))
        self.assertEqual(bad_params["error"], "invalid_params")
        self.assertIn("query", bad_params["missing"])
        self.assertIn("wrong_key", bad_params["unknown"])
        self.assertIn("schema_hint", bad_params)

        outline = json.loads(mcp_server.resource_doc_outline("15"))
        self.assertEqual(outline["document"]["id"], 15)
        cmp_res = json.loads(mcp_server.resource_compare_topic("revenue"))
        self.assertEqual(cmp_res["matched_count"], 1)
        graph_res = json.loads(mcp_server.resource_doc_graph("15"))
        self.assertEqual(graph_res["document"]["id"], 15)

        p1 = mcp_server.finlex_transaction_memo("软件许可与定制开发捆绑销售")
        p2 = mcp_server.finlex_gaap_reconcile("租赁售后租回")
        p3 = mcp_server.finlex_citation_audit("根据 CAS 14 第三十四条规定……")
        self.assertIn("finlex_query", p1)
        self.assertIn("trace_graph", p1)
        self.assertIn("compare_standards", p2)
        self.assertIn("verify_citations", p3)

    def test_08_stdio_jsonrpc_handshake(self):
        server_script = str(MCP_DIR / "server.py")
        requests = [
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "finlex-test", "version": "0.1.0"},
                },
            },
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
            {"jsonrpc": "2.0", "id": 3, "method": "resources/list", "params": {}},
            {"jsonrpc": "2.0", "id": 4, "method": "resources/templates/list", "params": {}},
            {"jsonrpc": "2.0", "id": 5, "method": "prompts/list", "params": {}},
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "finlex_query",
                    "arguments": {"action": "compare_standards", "params": {"topic": ""}},
                },
            },
        ]
        proc = subprocess.Popen(
            [sys.executable, server_script],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        by_id = {}
        stderr_text = ""
        try:
            proc.stdin.write(json.dumps(requests[0], ensure_ascii=False) + "\n")
            proc.stdin.flush()
            init_msg = json.loads(proc.stdout.readline())
            by_id[init_msg["id"]] = init_msg

            for r in requests[1:]:
                proc.stdin.write(json.dumps(r, ensure_ascii=False) + "\n")
            proc.stdin.flush()

            deadline = time.time() + 15
            while len(by_id) < 6 and time.time() < deadline:
                line = proc.stdout.readline()
                if not line:
                    break
                if line.strip():
                    msg = json.loads(line)
                    if "id" in msg:
                        by_id[msg["id"]] = msg
        finally:
            proc.stdin.close()
            stderr_text = proc.stderr.read()
            proc.stdout.close()
            proc.stderr.close()
            proc.wait(timeout=10)

        self.assertEqual(proc.returncode, 0, msg=f"stderr: {stderr_text}")
        self.assertEqual(stderr_text, "")
        self.assertIn(1, by_id)
        self.assertEqual(by_id[1]["result"]["serverInfo"]["name"], "FinLex")

        tools = by_id[2]["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], ["finlex_query"])
        ann = tools[0].get("annotations") or {}
        self.assertIs(ann.get("readOnlyHint"), True)
        self.assertIs(ann.get("destructiveHint"), False)
        self.assertIs(ann.get("idempotentHint"), True)
        self.assertIs(ann.get("openWorldHint"), False)

        self.assertGreaterEqual(len(by_id[3]["result"]["resources"]), 1)
        self.assertGreaterEqual(len(by_id[4]["result"]["resourceTemplates"]), 3)
        self.assertEqual(len(by_id[5]["result"]["prompts"]), 3)

        call_res = by_id[6]["result"]
        self.assertFalse(call_res.get("isError", False))
        self.assertEqual(json.loads(call_res["content"][0]["text"])["total_topics"], 8)

    def test_09_install_script_print_json(self):
        proc = subprocess.run(
            [sys.executable, str(MCP_DIR / "install.py"), "--target", "print-json"],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        cfg = json.loads(proc.stdout)
        srv = cfg["mcpServers"]["finlex"]
        self.assertTrue(srv["args"][0].endswith("mcp/server.py"))
        self.assertEqual(srv["env"]["FINLEX_DB_READONLY"], "true")


if __name__ == "__main__":
    unittest.main()
