"""零第三方依赖索引构建器：将 finlex-site 静态产物编译为本地 SQLite FTS5 数据库。"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, List, Tuple

MCP_DIR = Path(__file__).resolve().parent.parent
SITE_ROOT = MCP_DIR.parent
DEFAULT_SITE_DIR = SITE_ROOT / "site"
DEFAULT_DB_PATH = MCP_DIR / "data" / "finlex_mcp.db"


def load_jsonp_object(path: Path) -> Any:
    """解析 FinLex 静态 JS 数据文件（支持 window.VAR = {...}; 以及单参/双参 JSONP 回调）。"""
    raw = path.read_text(encoding="utf-8").strip()

    # 1. 处理赋值形式: window.FINLEX_INDEX = {...};
    if raw.startswith("window.") and "=" in raw.split("{", 1)[0]:
        eq_idx = raw.find("=")
        payload = raw[eq_idx + 1 :].strip().rstrip(";").strip()
        return json.loads(payload)

    # 2. 处理纯 JSON
    if raw.startswith(("{", "[")):
        return json.loads(raw)

    # 3. 处理回调形式: fn({...}) 或 fn(docId, {...})（含 prefix&&fn(...)）
    l_idx = raw.find("(")
    r_idx = raw.rfind(")")
    if l_idx == -1 or r_idx == -1 or r_idx <= l_idx:
        raise ValueError(f"无法识别的数据文件格式: {path}")

    inner = raw[l_idx + 1 : r_idx].strip()
    if not inner.startswith(("{", "[")):
        comma_idx = inner.find(",")
        if comma_idx == -1:
            raise ValueError(f"双参 JSONP 缺少逗号分隔: {path}")
        inner = inner[comma_idx + 1 :].strip()

    return json.loads(inner)


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE documents (
            id INTEGER PRIMARY KEY,
            framework TEXT,
            domain TEXT,
            doc_type TEXT,
            title TEXT,
            display_title TEXT,
            series_badge TEXT,
            revision_badge TEXT,
            doc_no TEXT,
            issuer TEXT,
            pub_date TEXT,
            effective_date TEXT,
            status TEXT,
            version_level TEXT,
            version_note TEXT,
            date_warning TEXT,
            replaced_by_doc_id INTEGER,
            source_name TEXT,
            source_url TEXT,
            source_kind TEXT,
            summary TEXT,
            first_preview TEXT,
            article_count INTEGER,
            authority_rank INTEGER,
            is_case INTEGER,
            topic_id TEXT,
            topic_label TEXT,
            out_degree INTEGER,
            in_degree INTEGER,
            total_degree INTEGER,
            visibility TEXT NOT NULL DEFAULT 'public'
        );

        CREATE INDEX idx_documents_framework ON documents(framework);
        CREATE INDEX idx_documents_domain ON documents(domain);
        CREATE INDEX idx_documents_status ON documents(status);
        CREATE INDEX idx_documents_doc_no ON documents(doc_no);

        CREATE TABLE articles (
            doc_id INTEGER NOT NULL,
            seq INTEGER NOT NULL,
            article_id INTEGER,
            no TEXT,
            heading TEXT,
            text TEXT,
            links_json TEXT,
            PRIMARY KEY (doc_id, seq)
        );

        CREATE VIRTUAL TABLE articles_fts USING fts5(
            doc_id UNINDEXED,
            seq UNINDEXED,
            no,
            heading,
            text,
            doc_title,
            doc_no,
            tokenize='trigram'
        );

        CREATE TABLE doc_links (
            edge_id TEXT PRIMARY KEY,
            src_id INTEGER NOT NULL,
            dst_id INTEGER NOT NULL,
            rel_type TEXT NOT NULL,
            strength TEXT,
            weight INTEGER,
            tier TEXT,
            pair_count INTEGER
        );

        CREATE INDEX idx_doc_links_src ON doc_links(src_id);
        CREATE INDEX idx_doc_links_dst ON doc_links(dst_id);
        CREATE INDEX idx_doc_links_rel ON doc_links(rel_type);
        CREATE INDEX idx_doc_links_tier ON doc_links(tier);

        CREATE TABLE link_pairs (
            edge_id TEXT NOT NULL,
            src_art_no TEXT,
            src_seq INTEGER,
            dst_art_no TEXT,
            dst_seq INTEGER,
            note TEXT
        );

        CREATE INDEX idx_link_pairs_edge ON link_pairs(edge_id);

        CREATE TABLE standards_compare (
            topic_id TEXT PRIMARY KEY,
            title TEXT,
            domain TEXT,
            badge TEXT,
            summary TEXT,
            payload_json TEXT NOT NULL
        );

        CREATE TABLE supplements (
            id TEXT PRIMARY KEY,
            source_doc_id INTEGER,
            kind TEXT,
            framework TEXT,
            domain TEXT,
            title TEXT,
            issuer TEXT,
            summary TEXT,
            bound_doc_ids_json TEXT,
            payload_json TEXT NOT NULL
        );
        """
    )


def build_index(
    site_dir: Path | None = None,
    out_path: Path | None = None,
    include_private: bool = False,
) -> dict[str, Any]:
    """构建 FinLex SQLite FTS5 索引并原子替换目标数据库文件。"""
    visibility = "public"
    if site_dir is None:
        private_dir = SITE_ROOT / "site_private"
        if include_private and (private_dir / "data" / "index.js").is_file():
            site_dir = private_dir
            visibility = "private"
        else:
            site_dir = DEFAULT_SITE_DIR
    elif include_private and "private" in site_dir.name.lower():
        visibility = "private"

    target_db = Path(out_path or DEFAULT_DB_PATH).resolve()
    target_db.parent.mkdir(parents=True, exist_ok=True)
    tmp_db = target_db.with_suffix(".db.tmp")
    if tmp_db.exists():
        tmp_db.unlink()

    index_js = site_dir / "data" / "index.js"
    if not index_js.is_file():
        raise FileNotFoundError(f"找不到静态索引文件: {index_js}")

    idx_data = load_jsonp_object(index_js)
    finlex_meta = idx_data.get("meta", {})
    taxonomy = idx_data.get("taxonomy", {})
    home_news = idx_data.get("home_news", [])
    doc_cols: List[str] = idx_data["documents"]["cols"]
    doc_rows: List[List[Any]] = idx_data["documents"]["rows"]
    doc_links_rows: List[List[Any]] = idx_data.get("doc_links", [])

    conn = sqlite3.connect(str(tmp_db))
    try:
        conn.execute("PRAGMA journal_mode = OFF")
        conn.execute("PRAGMA synchronous = OFF")
        _create_schema(conn)

        # 1. 元数据
        meta_entries = [
            ("finlex_meta", json.dumps(finlex_meta, ensure_ascii=False)),
            ("taxonomy", json.dumps(taxonomy, ensure_ascii=False)),
            ("home_news", json.dumps(home_news, ensure_ascii=False)),
            ("visibility", visibility),
            ("source_site_dir", site_dir.name),
            ("built_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        ]
        conn.executemany("INSERT INTO meta(key, value) VALUES (?, ?)", meta_entries)

        # 2. 文档表（按列名动态映射以防后续增列偏移）
        expected_cols = [
            "id", "framework", "domain", "doc_type", "title", "display_title",
            "series_badge", "revision_badge", "doc_no", "issuer", "pub_date",
            "effective_date", "status", "version_level", "version_note", "date_warning",
            "replaced_by_doc_id", "source_name", "source_url", "source_kind", "summary",
            "first_preview", "article_count", "authority_rank", "is_case", "topic_id",
            "topic_label", "out_degree", "in_degree", "total_degree",
        ]
        doc_lookup: dict[int, Tuple[str, str]] = {}
        doc_insert_rows = []
        for row in doc_rows:
            d = dict(zip(doc_cols, row))
            doc_id = int(d["id"])
            title_val = str(d.get("title") or "")
            display_title_val = str(d.get("display_title") or "")
            doc_no_val = str(d.get("doc_no") or "")
            doc_lookup[doc_id] = (f"{title_val} {display_title_val}".strip(), doc_no_val)
            vals = []
            for col in expected_cols:
                v = d.get(col)
                if col == "is_case":
                    vals.append(1 if v else 0)
                elif col in ("id", "article_count", "authority_rank", "out_degree", "in_degree", "total_degree"):
                    vals.append(int(v) if v is not None else 0)
                elif col == "replaced_by_doc_id":
                    vals.append(int(v) if v is not None else None)
                else:
                    vals.append("" if v is None else str(v))
            vals.append(visibility)
            doc_insert_rows.append(tuple(vals))

        placeholders = ",".join(["?"] * (len(expected_cols) + 1))
        col_list = ",".join(expected_cols + ["visibility"])
        conn.executemany(f"INSERT INTO documents({col_list}) VALUES ({placeholders})", doc_insert_rows)

        # 3. 条文表与 FTS5 倒排表
        docs_dir = site_dir / "data" / "docs"
        article_rows = []
        fts_rows = []
        for doc_id in sorted(doc_lookup.keys()):
            doc_path = docs_dir / f"doc_{doc_id}.js"
            if not doc_path.is_file():
                continue
            payload = load_jsonp_object(doc_path)
            doc_title_blob, doc_no_blob = doc_lookup[doc_id]
            for idx, art in enumerate(payload.get("articles", [])):
                seq = int(art.get("seq", idx))
                art_id = int(art["id"]) if art.get("id") is not None else None
                no = str(art.get("no") or "")
                heading = str(art.get("heading") or "")
                text = str(art.get("text") or "")
                links = art.get("links") or []
                links_json = json.dumps(links, ensure_ascii=False) if links else "[]"
                article_rows.append((doc_id, seq, art_id, no, heading, text, links_json))
                fts_rows.append((doc_id, seq, no, heading, text, doc_title_blob, doc_no_blob))

        conn.executemany(
            "INSERT INTO articles(doc_id, seq, article_id, no, heading, text, links_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            article_rows,
        )
        conn.executemany(
            "INSERT INTO articles_fts(doc_id, seq, no, heading, text, doc_title, doc_no) VALUES (?, ?, ?, ?, ?, ?, ?)",
            fts_rows,
        )

        # 4. 文档级关联边
        link_rows = []
        for edge in doc_links_rows:
            edge_id, src_id, dst_id, rel_type, strength, weight, tier, pair_count = edge
            link_rows.append(
                (str(edge_id), int(src_id), int(dst_id), str(rel_type), str(strength or ""), int(weight or 0), str(tier or ""), int(pair_count or 0))
            )
        conn.executemany(
            "INSERT INTO doc_links(edge_id, src_id, dst_id, rel_type, strength, weight, tier, pair_count) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            link_rows,
        )

        # 5. 条文对条文精确映射
        pair_count_total = 0
        link_pairs_js = site_dir / "data" / "link_pairs.js"
        if link_pairs_js.is_file():
            lp_data = load_jsonp_object(link_pairs_js)
            pair_rows = []
            for edge_id, pairs in lp_data.items():
                for p in pairs:
                    if not isinstance(p, list) or len(p) < 5:
                        continue
                    pair_rows.append((str(edge_id), str(p[0] or ""), int(p[1] or 0), str(p[2] or ""), int(p[3] or 0), str(p[4] or "")))
            conn.executemany(
                "INSERT INTO link_pairs(edge_id, src_art_no, src_seq, dst_art_no, dst_seq, note) VALUES (?, ?, ?, ?, ?, ?)",
                pair_rows,
            )
            pair_count_total = len(pair_rows)

        # 6. 跨体系对比专题
        compare_count = 0
        compare_json = SITE_ROOT / "data" / "standards_compare.json"
        if compare_json.is_file():
            cmp_data = json.loads(compare_json.read_text(encoding="utf-8"))
            cmp_rows = []
            for topic in cmp_data.get("topics", []):
                cmp_rows.append(
                    (
                        str(topic["topic_id"]),
                        str(topic.get("title") or ""),
                        str(topic.get("domain") or ""),
                        str(topic.get("badge") or ""),
                        str(topic.get("summary") or ""),
                        json.dumps(topic, ensure_ascii=False),
                    )
                )
            conn.executemany(
                "INSERT INTO standards_compare(topic_id, title, domain, badge, summary, payload_json) VALUES (?, ?, ?, ?, ?, ?)",
                cmp_rows,
            )
            compare_count = len(cmp_rows)

        # 7. 配套补充解读
        sup_count = 0
        sup_json = SITE_ROOT / "data" / "supplements.json"
        if sup_json.is_file():
            sup_data = json.loads(sup_json.read_text(encoding="utf-8"))
            sup_rows = []
            for item in sup_data.get("items", []):
                sup_rows.append(
                    (
                        str(item["id"]),
                        int(item["source_doc_id"]) if item.get("source_doc_id") is not None else None,
                        str(item.get("kind") or ""),
                        str(item.get("framework") or ""),
                        str(item.get("domain") or ""),
                        str(item.get("title") or ""),
                        str(item.get("issuer") or ""),
                        str(item.get("summary") or ""),
                        json.dumps(item.get("bound_doc_ids") or [], ensure_ascii=False),
                        json.dumps(item, ensure_ascii=False),
                    )
                )
            conn.executemany(
                "INSERT INTO supplements(id, source_doc_id, kind, framework, domain, title, issuer, summary, bound_doc_ids_json, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                sup_rows,
            )
            sup_count = len(sup_rows)

        conn.commit()
    except Exception:
        conn.close()
        if tmp_db.exists():
            tmp_db.unlink()
        raise
    else:
        conn.close()

    os.replace(tmp_db, target_db)
    size_kb = round(target_db.stat().st_size / 1024, 1)
    return {
        "db_path": str(target_db),
        "visibility": visibility,
        "documents": len(doc_insert_rows),
        "articles": len(article_rows),
        "doc_links": len(link_rows),
        "link_pairs": pair_count_total,
        "compare_topics": compare_count,
        "supplements": sup_count,
        "size_kb": size_kb,
    }


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build SQLite FTS5 index for FinLex MCP server.")
    parser.add_argument("--site-dir", type=Path, default=None, help="Static site directory (default: site/)")
    parser.add_argument("--out", type=Path, default=DEFAULT_DB_PATH, help="Output SQLite DB path")
    parser.add_argument("--include-private", action="store_true", help="Prefer site_private/ when present")
    args = parser.parse_args(argv)

    summary = build_index(site_dir=args.site_dir, out_path=args.out, include_private=args.include_private)
    print(json.dumps(summary, ensure_ascii=False, indent=2), file=sys.stderr if os.environ.get("FINLEX_QUIET_BUILD") else sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
