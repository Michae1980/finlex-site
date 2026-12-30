#!/usr/bin/env python3
"""财税审计准则 · 本地离线法规检索 CLI（仅 Python 标准库）。

对应原 MCP 连接器的 6 个只读工具 + 目录概览。首次运行自动从包内
data/finlex_core.db.xz 解压出精简库，并在用户缓存目录重建 FTS5 全文索引。
"""
from __future__ import annotations

import argparse
import json
import lzma
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

CORE_ARCHIVE = SKILL_DIR / "data" / "finlex_core.db.xz"
CACHE_DIR = Path(os.environ.get("FINLEX_CACHE_DIR") or (Path.home() / ".cache" / "finlex-mcp"))
DB_PATH = Path(os.environ.get("FINLEX_DB_PATH") or (CACHE_DIR / "finlex_mcp.db"))

FTS_DDL = (
    "CREATE VIRTUAL TABLE articles_fts USING fts5("
    "doc_id UNINDEXED, seq UNINDEXED, no, heading, text, doc_title, doc_no, "
    "tokenize='trigram')"
)
FTS_POPULATE = """
INSERT INTO articles_fts (doc_id, seq, no, heading, text, doc_title, doc_no)
SELECT a.doc_id, a.seq, a.no, a.heading, a.text,
       trim(coalesce(d.title, '') || ' ' || coalesce(d.display_title, '')),
       coalesce(d.doc_no, '')
FROM articles a JOIN documents d ON d.id = a.doc_id
ORDER BY a.doc_id, a.seq
"""


def _ensure_db() -> Path:
    if DB_PATH.is_file() and DB_PATH.stat().st_size > 1_000_000:
        return DB_PATH
    if not CORE_ARCHIVE.is_file():
        raise SystemExit(f"[finlex] 缺少数据包: {CORE_ARCHIVE}")
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix="finlex-build-", suffix=".db", dir=str(DB_PATH.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with lzma.open(CORE_ARCHIVE, "rb") as fin, open(tmp, "wb") as fout:
            shutil.copyfileobj(fin, fout)
        con = sqlite3.connect(str(tmp))
        try:
            con.execute(FTS_DDL)
            con.execute(FTS_POPULATE)
            con.commit()
        finally:
            con.close()
        os.replace(tmp, DB_PATH)
    finally:
        if tmp.exists():
            tmp.unlink()
    return DB_PATH


def _engine():
    from finlex_mcp.engine import FinLexEngine

    db = _ensure_db()
    return FinLexEngine(db_path=db, readonly=True)


def _emit(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _cmd_search(args) -> None:
    _emit(
        _engine().search(
            query=args.query,
            framework=args.framework,
            domain=args.domain,
            doc_type=args.doc_type,
            status=args.status,
            include_cases=not args.exclude_cases,
            limit=args.limit,
        )
    )


def _cmd_articles(args) -> None:
    _emit(
        _engine().get_articles(
            doc_ref=args.doc_ref,
            article_nos=args.article_nos or None,
            offset=args.offset,
            limit=args.limit,
            include_article_links=not args.no_links,
        )
    )


def _cmd_graph(args) -> None:
    _emit(
        _engine().trace_graph(
            doc_ref=args.doc_ref,
            tiers=args.tiers or None,
            rel_types=args.rel_types or None,
            include_parallel=not args.no_parallel,
            include_article_pairs=args.article_pairs,
            limit=args.limit,
        )
    )


def _cmd_compare(args) -> None:
    _emit(_engine().compare_standards(topic=args.topic, include_quotes=not args.no_quotes))


def _cmd_verify(args) -> None:
    _emit(_engine().verify_citations(citations=args.citations))


def _cmd_updates(args) -> None:
    _emit(
        _engine().get_recent_updates(
            category=args.category,
            framework=args.framework,
            query=args.query,
            limit=args.limit,
        )
    )


def _cmd_catalog(_args) -> None:
    _emit(_engine().get_catalog())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="finlex.py",
        description="财税审计准则 · 本地离线财税审法规检索与引用查证（纯标准库）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("search", help="FTS5 全文检索（支持 CAS14 / 总额法 / 非标等简称扩展）")
    p.add_argument("query")
    p.add_argument("--framework", default="", help="CN / INTL / US")
    p.add_argument("--domain", default="", help="accounting / tax / audit / general")
    p.add_argument("--doc-type", default="", help="law / regulation / standard / rule / guidance / normative / interpretation / case")
    p.add_argument("--status", default="", help="in_force / will_replace / upcoming / outdated / pending")
    p.add_argument("--exclude-cases", action="store_true", help="不含实务案例类文档")
    p.add_argument("--limit", type=int, default=10)
    p.set_defaults(func=_cmd_search)

    p = sub.add_parser("articles", help="按 doc_id / 文号 / 标题 / 准则代号读取目录与条文原文")
    p.add_argument("doc_ref")
    p.add_argument("--article-nos", nargs="*", default=None, help="如 第一条 第三十四条")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=8)
    p.add_argument("--no-links", action="store_true", help="不返回条文级关联")
    p.set_defaults(func=_cmd_articles)

    p = sub.add_parser("graph", help="展开 L1–L5 依据图谱、平行准则与效力替代链")
    p.add_argument("doc_ref")
    p.add_argument("--tiers", nargs="*", default=None, help="如 L1 L2 L4")
    p.add_argument("--rel-types", nargs="*", default=None)
    p.add_argument("--no-parallel", action="store_true", help="不含平行同位准则")
    p.add_argument("--article-pairs", action="store_true", help="含条文级配对")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(func=_cmd_graph)

    p = sub.add_parser("compare", help="8 大跨体系（CAS / IFRS / US GAAP）对照专题；留空列目录")
    p.add_argument("topic", nargs="?", default="")
    p.add_argument("--no-quotes", action="store_true")
    p.set_defaults(func=_cmd_compare)

    p = sub.add_parser("verify", help="批量核验文号/条号真实性与替代链（每批 ≤20 条）")
    p.add_argument("citations", nargs="+")
    p.set_defaults(func=_cmd_verify)

    p = sub.add_parser("updates", help="近期财税政策动态（home_news）与配套实务解读（supplements）")
    p.add_argument("--category", default="")
    p.add_argument("--framework", default="")
    p.add_argument("--query", default="")
    p.add_argument("--limit", type=int, default=15)
    p.set_defaults(func=_cmd_updates)

    p = sub.add_parser("catalog", help="全库规模、三体系分布与索引元数据")
    p.set_defaults(func=_cmd_catalog)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        args.func(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"[finlex] 执行失败: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
