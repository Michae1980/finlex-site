"""FinLex 财税法规通本地 MCP Server（STDIO / 可选 Streamable HTTP，纯只读、单入口调度）。

为防止客户端多次弹窗授权与授权清单杂乱，仅暴露 **1 个统一只读调度工具**
`finlex_query(action, params)`（覆盖 search / get_articles / trace_graph /
compare_standards / verify_citations / recent_updates 6 大动作），
并保留 4 个 Resources（含 URI 模板）与 3 个 Prompts。

启动方式（位于 mcp/ 目录内）：
    ../.venv/bin/python server.py
    ../.venv/bin/python server.py --transport streamable-http
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

# STDIO 铁律：stdout 仅允许输出 JSON-RPC 消息，所有日志一律导向 stderr
logging.basicConfig(
    level=logging.WARNING,
    stream=sys.stderr,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

MCP_DIR = Path(__file__).resolve().parent
if str(MCP_DIR) not in sys.path:
    sys.path.insert(0, str(MCP_DIR))

try:
    from mcp.server.mcpserver import MCPServer  # mcp 2.x
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer  # type: ignore[no-redef]  # mcp 1.x

try:
    from mcp.types import ToolAnnotations

    _READONLY_TOOL = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
except Exception:
    _READONLY_TOOL = None

from finlex_mcp.build_index import DEFAULT_DB_PATH, build_index  # noqa: E402
from finlex_mcp.engine import FinLexEngine  # noqa: E402

_ENGINE: Optional[FinLexEngine] = None

ACTION_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "search": {
        "required": ["query"],
        "optional": {
            "framework": "str (CN|INTL|US)",
            "domain": "str (accounting|tax|audit|general)",
            "doc_type": "str",
            "status": "str (in_force|outdated)",
            "include_cases": "bool (default True)",
            "limit": "int (1..30, default 10)",
        },
    },
    "get_articles": {
        "required": ["doc_ref"],
        "optional": {
            "article_nos": "list[str] | None",
            "offset": "int (default 0)",
            "limit": "int (1..20, default 8)",
            "include_article_links": "bool (default True)",
        },
    },
    "trace_graph": {
        "required": ["doc_ref"],
        "optional": {
            "tiers": "list[str] | None (e.g. ['L1','L2','L4'])",
            "rel_types": "list[str] | None",
            "include_parallel": "bool (default True)",
            "include_article_pairs": "bool (default False)",
            "limit": "int (1..60, default 30)",
        },
    },
    "compare_standards": {
        "required": [],
        "optional": {
            "topic": "str (empty returns 8-topic catalog)",
            "include_quotes": "bool (default True)",
        },
    },
    "verify_citations": {
        "required": ["citations"],
        "optional": {},
    },
    "recent_updates": {
        "required": [],
        "optional": {
            "category": "str",
            "framework": "str",
            "query": "str",
            "limit": "int (1..30, default 15)",
        },
    },
}


def _get_engine() -> FinLexEngine:
    global _ENGINE
    if _ENGINE is not None:
        return _ENGINE
    db_path = Path(os.environ.get("FINLEX_DB_PATH") or DEFAULT_DB_PATH).resolve()
    readonly = os.environ.get("FINLEX_DB_READONLY", "true").lower() not in ("0", "false", "no")
    if not db_path.is_file():
        logging.warning("Index DB missing at %s; building from static site/ ...", db_path)
        with contextlib.redirect_stdout(sys.stderr):
            build_index(out_path=db_path)
    _ENGINE = FinLexEngine(db_path=db_path, readonly=readonly)
    return _ENGINE


def _dump(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2)


mcp = MCPServer(
    "FinLex",
    instructions=(
        "FinLex 财税法规通本地只读知识库（CN / INTL / US 三大体系，含 L1–L5 依据分级、"
        "平行准则对照与 superseded_by 效力替代链）。"
        "全部检索与核验能力收敛于单一只读工具 `finlex_query(action, params)`（共 6 个 action："
        "search / get_articles / trace_graph / compare_standards / verify_citations / recent_updates）。"
        "请遵守两段式查证：先 finlex_query(action='search', ...) 定位摘要，再 finlex_query(action='get_articles', ...) 精读指定条号；"
        "遇 L5 案例须标注非规范参考依据；遇 superseded_warning 须优先改引现行替代条文。"
    ),
)


# ── 单一统一只读调度工具（仅占 1 条授权记录）──


@mcp.tool(annotations=_READONLY_TOOL)
def finlex_query(
    action: Literal[
        "search",
        "get_articles",
        "trace_graph",
        "compare_standards",
        "verify_citations",
        "recent_updates",
    ],
    params: Optional[Dict[str, Any]] = None,
) -> str:
    """FinLex 统一只读查询入口（6 合 1，仅需一次授权）。

    支持动作与参数：
    - action="search": 必选 query；可选 framework(CN|INTL|US), domain(accounting|tax|audit|general), doc_type, status, include_cases, limit(1..30)
    - action="get_articles": 必选 doc_ref；可选 article_nos(list[str]), offset, limit(1..20), include_article_links
    - action="trace_graph": 必选 doc_ref；可选 tiers(list[str]), rel_types(list[str]), include_parallel, include_article_pairs, limit(1..60)
    - action="compare_standards": 可选 topic(留空返回8大专题目录), include_quotes
    - action="verify_citations": 必选 citations(list[str], 最多20条)
    - action="recent_updates": 可选 category, framework, query, limit(1..30)
    """
    if action not in ACTION_SCHEMAS:
        return _dump(
            {
                "error": "invalid_action",
                "action": action,
                "valid_actions": list(ACTION_SCHEMAS.keys()),
                "schemas": ACTION_SCHEMAS,
            }
        )

    schema = ACTION_SCHEMAS[action]
    args = dict(params or {})
    allowed = set(schema["required"]) | set(schema["optional"].keys())
    missing = [k for k in schema["required"] if k not in args or args[k] is None]
    unknown = [k for k in args.keys() if k not in allowed]
    if missing or unknown:
        return _dump(
            {
                "error": "invalid_params",
                "action": action,
                "missing": missing,
                "unknown": unknown,
                "schema_hint": schema,
            }
        )

    eng = _get_engine()
    if action == "search":
        return _dump(
            eng.search(
                query=str(args["query"]),
                framework=str(args.get("framework", "")),
                domain=str(args.get("domain", "")),
                doc_type=str(args.get("doc_type", "")),
                status=str(args.get("status", "")),
                include_cases=bool(args.get("include_cases", True)),
                limit=int(args.get("limit", 10)),
            )
        )
    if action == "get_articles":
        return _dump(
            eng.get_articles(
                doc_ref=str(args["doc_ref"]),
                article_nos=args.get("article_nos"),
                offset=int(args.get("offset", 0)),
                limit=int(args.get("limit", 8)),
                include_article_links=bool(args.get("include_article_links", True)),
            )
        )
    if action == "trace_graph":
        return _dump(
            eng.trace_graph(
                doc_ref=str(args["doc_ref"]),
                tiers=args.get("tiers"),
                rel_types=args.get("rel_types"),
                include_parallel=bool(args.get("include_parallel", True)),
                include_article_pairs=bool(args.get("include_article_pairs", False)),
                limit=int(args.get("limit", 30)),
            )
        )
    if action == "compare_standards":
        return _dump(
            eng.compare_standards(
                topic=str(args.get("topic", "")),
                include_quotes=bool(args.get("include_quotes", True)),
            )
        )
    if action == "verify_citations":
        raw_cits = args["citations"]
        if not isinstance(raw_cits, list):
            return _dump(
                {
                    "error": "invalid_params",
                    "action": action,
                    "missing": [],
                    "unknown": [],
                    "detail": "citations 必须为字符串列表 list[str]",
                    "schema_hint": schema,
                }
            )
        return _dump(eng.verify_citations(citations=[str(c) for c in raw_cits]))

    # action == "recent_updates"
    return _dump(
        eng.get_recent_updates(
            category=str(args.get("category", "")),
            framework=str(args.get("framework", "")),
            query=str(args.get("query", "")),
            limit=int(args.get("limit", 15)),
        )
    )


# ── Resources（4 个只读资源 / URI 模板）──


@mcp.resource("finlex://meta/catalog")
def resource_catalog() -> str:
    """FinLex 全库规模、三体系分布、领域分布与索引元数据。"""
    return _dump(_get_engine().get_catalog())


@mcp.resource("finlex://doc/{doc_id}/outline")
def resource_doc_outline(doc_id: str) -> str:
    """单篇法规/准则元数据、替代告警与章节条文目录。"""
    return _dump(_get_engine().get_doc_outline(doc_id))


@mcp.resource("finlex://compare/{topic_id}")
def resource_compare_topic(topic_id: str) -> str:
    """单个跨体系对比专题的完整结构化内容。"""
    return _dump(_get_engine().get_compare_resource(topic_id))


@mcp.resource("finlex://graph/{doc_id}")
def resource_doc_graph(doc_id: str) -> str:
    """单篇法规/准则的 L1–L5 分级邻居边、平行准则与效力替代快照。"""
    return _dump(_get_engine().get_graph_resource(doc_id))


# ── Prompts（3 个专业查证工作流模板）──


@mcp.prompt()
def finlex_transaction_memo(transaction_desc: str) -> str:
    """复杂交易「会—税—审」三视角合规备忘录工作流。"""
    return (
        "请围绕以下交易事项，使用 FinLex MCP 完成「会—税—审」三视角合规分析：\n"
        f"交易描述：{transaction_desc}\n\n"
        "执行步骤：\n"
        "1. 先调用 `finlex_query(action='search', params={'query': ...})` 定位核心会计准则（CAS）、相关税法及审计准则（CSA）。\n"
        "2. 对核心准则调用 `finlex_query(action='trace_graph', params={'doc_ref': ..., 'tiers': ['L1','L2','L4'], 'include_parallel': True})` 展开配套解释与跨域衔接。\n"
        "3. 用 `finlex_query(action='get_articles', params={'doc_ref': ..., 'article_nos': [...]})` 精读关键条号原文（禁止凭记忆编造条号）。\n"
        "4. 用 `finlex_query(action='verify_citations', params={'citations': [...]})` 复核拟引用的全部文号与条号是否现行有效。\n"
        "5. 输出结构化备忘录：会计处理 / 税务影响与税会差异 / 审计关注点 / 依据清单（标注 L1–L5 与 Deep Link，L5 须标非规范参考）。"
    )


@mcp.prompt()
def finlex_gaap_reconcile(topic_or_standard: str) -> str:
    """CAS / IFRS / US GAAP 三准则差异调节简报工作流。"""
    return (
        f"请对比中国准则（CAS）、国际准则（IFRS）与美国准则（US GAAP）在以下议题上的核心差异：{topic_or_standard}\n\n"
        "执行步骤：\n"
        "1. 先调用 `finlex_query(action='compare_standards', params={'topic': ...})` 查阅是否已有结构化对照专题。\n"
        "2. 若命中专题，沿 `core_docs` 用 `finlex_query(action='get_articles', ...)` 补充核验关键原文条款；若未命中，先用 `search` + `trace_graph(include_parallel=True)` 定位三体系对应准则。\n"
        "3. 输出差异调节表（维度 / CAS / IFRS / US GAAP / 实务报表影响 / 依据链接），明确区分“趋同”与“实质差异”。"
    )


@mcp.prompt()
def finlex_citation_audit(draft_text: str) -> str:
    """研报/咨询稿/审计底稿法条引用防幻觉与效力体检工作流。"""
    return (
        "请对以下文稿中的所有会计准则、税法、审计准则引用进行防幻觉与现行效力核查：\n"
        f"{draft_text}\n\n"
        "执行步骤：\n"
        "1. 提取文中出现的全部文号、准则简称、法规名称与具体条号。\n"
        "2. 调用 `finlex_query(action='verify_citations', params={'citations': [...]})` 批量核查（最多 20 条/批）。\n"
        "3. 输出红黄绿灯体检表：\n"
        "   - 绿灯（verified 且规范性依据）：原文核实无误；\n"
        "   - 黄灯（is_normative=false 或 article_not_found）：提示非规范案例或条号待核；\n"
        "   - 红灯（superseded 或 not_found）：给出替代新规建议或标待核实。"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FinLex MCP Server")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http"),
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    args = parser.parse_args(argv)
    mcp.run(transport=args.transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
