"""FinLex 只读本地查询引擎（零第三方依赖，基于 SQLite FTS5）。"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote

from .synonyms import (
    expand_article_no_candidates,
    normalize_article_no,
    normalize_standard_tokens,
)

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "finlex_mcp.db"

_FRAMEWORK_ORDER = {"CN": 0, "INTL": 1, "US": 2}
_TIER_ORDER = ["L1", "L2", "L3", "L4", "L5"]
_ARTICLE_REF_RE = re.compile(r"第[零一二两三四五六七八九十百千\d]+[条项款节]")
_DOC_NO_BRACKET_RE = re.compile(r"[^\s，。；、（）()]{1,12}[〔\[\(（]\d{4}[〕\]\)）]\d+号")
_STD_CODE_EXTRACT_RE = re.compile(
    r"\b(?:CAS|CSA|IFRS|IAS|IFRIC|SIC|ASC|ISA|IPSAS|SAB)\s*-?\s*\d+(?:-\d+)?\b",
    re.I,
)
_CN_STD_NO_RE = re.compile(r"(?:企业会计准则|中国注册会计师审计准则|会计准则|审计准则)?第\s*([零一二两三四五六七八九十百千\d]+)\s*号")


def _fts_quote(term: str) -> str:
    escaped = str(term).replace('"', '""')
    return f'"{escaped}"'


def _make_snippet(text: str, terms: List[str], max_len: int = 220) -> str:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) <= max_len:
        return clean
    pos = -1
    low = clean.lower()
    for t in terms:
        if not t:
            continue
        p = low.find(t.lower())
        if p != -1:
            pos = p
            break
    if pos == -1:
        return clean[:max_len] + "…"
    start = max(0, pos - 60)
    end = min(len(clean), start + max_len)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(clean) else ""
    return f"{prefix}{clean[start:end]}{suffix}"


def _doc_links(doc_id: int) -> Dict[str, str]:
    return {
        "doc": f"?doc={doc_id}",
        "graph": f"?view=graph&doc={doc_id}",
    }


class FinLexEngine:
    """面向 MCP Server 的只读 FinLex 查询引擎。"""

    def __init__(self, db_path: Path | None = None, readonly: bool = True) -> None:
        self.db_path = Path(db_path or DEFAULT_DB_PATH).resolve()
        self.readonly = readonly
        if not self.db_path.is_file():
            raise FileNotFoundError(f"FinLex MCP 索引库不存在: {self.db_path}")

    def _connect(self) -> sqlite3.Connection:
        if self.readonly:
            uri = f"file:{quote(str(self.db_path))}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        else:
            conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _open_conn(self):
        from contextlib import contextmanager

        @contextmanager
        def _ctx():
            conn = self._connect()
            try:
                yield conn
            finally:
                conn.close()

        return _ctx()

    def _doc_brief(self, row: sqlite3.Row | dict[str, Any]) -> Dict[str, Any]:
        d = dict(row)
        doc_id = int(d["id"])
        is_case = bool(d.get("is_case"))
        status = str(d.get("status") or "")
        return {
            "id": doc_id,
            "framework": d.get("framework", ""),
            "domain": d.get("domain", ""),
            "doc_type": d.get("doc_type", ""),
            "title": d.get("title", ""),
            "display_title": d.get("display_title", ""),
            "doc_no": d.get("doc_no", ""),
            "series_badge": d.get("series_badge", ""),
            "status": status,
            "is_normative": not is_case,
            "visibility": d.get("visibility", "public"),
            "deep_links": _doc_links(doc_id),
        }

    def _get_superseded_info(self, conn: sqlite3.Connection, doc_row: sqlite3.Row | dict[str, Any]) -> Optional[Dict[str, Any]]:
        d = dict(doc_row)
        doc_id = int(d["id"])
        status = str(d.get("status") or "")
        replaced_id = d.get("replaced_by_doc_id")
        replacements: List[Dict[str, Any]] = []

        if replaced_id is not None:
            rep = conn.execute(
                "SELECT id, title, display_title, doc_no, status, effective_date FROM documents WHERE id = ?",
                (int(replaced_id),),
            ).fetchone()
            if rep:
                replacements.append(
                    {
                        "id": int(rep["id"]),
                        "title": rep["title"],
                        "doc_no": rep["doc_no"],
                        "status": rep["status"],
                        "effective_date": rep["effective_date"],
                        "deep_link": f"?doc={rep['id']}",
                    }
                )

        # 同时检查 doc_links 中的 superseded_by 出边（避免仅字段空缺漏报）
        edges = conn.execute(
            """
            SELECT d.id, d.title, d.display_title, d.doc_no, d.status, d.effective_date
            FROM doc_links l
            JOIN documents d ON d.id = l.dst_id
            WHERE l.src_id = ? AND l.rel_type = 'superseded_by'
            """,
            (doc_id,),
        ).fetchall()
        seen_ids = {r["id"] for r in replacements}
        for e in edges:
            if int(e["id"]) not in seen_ids:
                replacements.append(
                    {
                        "id": int(e["id"]),
                        "title": e["title"],
                        "doc_no": e["doc_no"],
                        "status": e["status"],
                        "effective_date": e["effective_date"],
                        "deep_link": f"?doc={e['id']}",
                    }
                )
                seen_ids.add(int(e["id"]))

        if status == "in_force" and not replacements and not d.get("version_note"):
            return None
        if status == "in_force" and not replacements:
            return None

        warning = f"文档状态为 {status or 'non_active'}"
        if replacements:
            names = "、".join(f"{r['title']}({r['doc_no'] or r['id']})" for r in replacements[:3])
            warning = f"该法规/准则已非现行有效（{status}），存在替代文件：{names}"
        elif d.get("version_note"):
            warning = f"该法规/准则状态为 {status}：{d['version_note']}"

        return {
            "status": status,
            "warning": warning,
            "replaced_by": replacements,
            "version_note": d.get("version_note") or "",
        }

    def _find_matching_docs_for_group(
        self,
        conn: sqlite3.Connection,
        variants: List[str],
        framework: str = "",
        domain: str = "",
        doc_type: str = "",
        status: str = "",
        include_cases: bool = True,
    ) -> Tuple[Dict[int, float], Dict[int, List[Tuple[int, str, str, str]]]]:
        """为单个 AND 词组寻找匹配文档与命中条文。"""
        where_parts: List[str] = []
        base_params: List[Any] = []
        if framework:
            where_parts.append("d.framework = ?")
            base_params.append(framework.upper())
        if domain:
            where_parts.append("d.domain = ?")
            base_params.append(domain.lower())
        if doc_type:
            where_parts.append("d.doc_type = ?")
            base_params.append(doc_type.lower())
        if status:
            where_parts.append("d.status = ?")
            base_params.append(status.lower())
        if not include_cases:
            where_parts.append("d.is_case = 0")
        filter_sql = (" AND " + " AND ".join(where_parts)) if where_parts else ""

        doc_scores: Dict[int, float] = {}
        doc_hits: Dict[int, List[Tuple[int, str, str, str]]] = {}

        # 1. 元数据精准与模糊匹配（覆盖所有长度）
        meta_or = []
        meta_params: List[Any] = []
        for v in variants:
            like_v = f"%{v}%"
            meta_or.append("(d.title LIKE ? OR d.display_title LIKE ? OR d.doc_no LIKE ? OR d.series_badge LIKE ? OR d.summary LIKE ?)")
            meta_params.extend([like_v, like_v, like_v, like_v, like_v])

        if meta_or:
            sql_meta = (
                f"SELECT d.id, d.title, d.display_title, d.doc_no, d.series_badge, d.status, d.authority_rank, d.total_degree "
                f"FROM documents d WHERE ({' OR '.join(meta_or)}){filter_sql}"
            )
            for row in conn.execute(sql_meta, meta_params + base_params).fetchall():
                doc_id = int(row["id"])
                score = 0.0
                title_l = str(row["title"] or "").lower()
                disp_l = str(row["display_title"] or "").lower()
                docno_l = str(row["doc_no"] or "").lower()
                badge_l = str(row["series_badge"] or "").lower()
                for idx, v in enumerate(variants):
                    vl = v.lower()
                    decay = 1.0 if idx == 0 else 0.85
                    if vl == docno_l or vl == disp_l or vl == title_l:
                        score = max(score, 120.0 * decay)
                    elif vl in docno_l or vl in badge_l:
                        score = max(score, 85.0 * decay)
                    elif vl in disp_l or vl in title_l:
                        score = max(score, 75.0 * decay)
                    else:
                        score = max(score, 32.0 * decay)
                doc_scores[doc_id] = max(doc_scores.get(doc_id, 0.0), score)

        # 2. 正文检索：长度 >= 3 走 FTS5 trigram；长度 < 3 走 LIKE 回退
        fts_terms = [v for v in variants if len(v) >= 3]
        short_terms = [v for v in variants if 0 < len(v) < 3]

        if fts_terms:
            match_expr = " OR ".join(_fts_quote(v) for v in fts_terms)
            sql_fts = (
                f"SELECT f.doc_id, f.seq, a.no, a.heading, a.text "
                f"FROM articles_fts f "
                f"JOIN documents d ON d.id = f.doc_id "
                f"JOIN articles a ON a.doc_id = f.doc_id AND a.seq = f.seq "
                f"WHERE articles_fts MATCH ?{filter_sql} "
                f"LIMIT 400"
            )
            try:
                rows = conn.execute(sql_fts, [match_expr] + base_params).fetchall()
            except sqlite3.OperationalError:
                rows = []
            for row in rows:
                doc_id = int(row["doc_id"])
                doc_scores[doc_id] = doc_scores.get(doc_id, 0.0) + 6.0
                doc_hits.setdefault(doc_id, []).append((int(row["seq"]), str(row["no"]), str(row["heading"]), str(row["text"])))

        if short_terms:
            like_clauses = []
            like_params: List[Any] = []
            for v in short_terms:
                lv = f"%{v}%"
                like_clauses.append("(a.no LIKE ? OR a.heading LIKE ? OR a.text LIKE ?)")
                like_params.extend([lv, lv, lv])
            sql_like = (
                f"SELECT a.doc_id, a.seq, a.no, a.heading, a.text "
                f"FROM articles a "
                f"JOIN documents d ON d.id = a.doc_id "
                f"WHERE ({' OR '.join(like_clauses)}){filter_sql} "
                f"LIMIT 400"
            )
            for row in conn.execute(sql_like, like_params + base_params).fetchall():
                doc_id = int(row["doc_id"])
                doc_scores[doc_id] = doc_scores.get(doc_id, 0.0) + 5.0
                doc_hits.setdefault(doc_id, []).append((int(row["seq"]), str(row["no"]), str(row["heading"]), str(row["text"])))

        return doc_scores, doc_hits

    def search(
        self,
        query: str,
        framework: str = "",
        domain: str = "",
        doc_type: str = "",
        status: str = "",
        include_cases: bool = True,
        limit: int = 10,
    ) -> Dict[str, Any]:
        """FTS5 + 简称扩展 + 多维过滤检索。"""
        q = str(query or "").strip()
        lim = max(1, min(int(limit), 30))
        if not q:
            return {"query": q, "total_matched": 0, "results": [], "note": "请提供检索关键词"}

        groups = normalize_standard_tokens(q, include_fuzzy_hints=False)
        flat_terms = [t for g in groups for t in g]

        with self._open_conn() as conn:
            group_scores: List[Dict[int, float]] = []
            group_hits: List[Dict[int, List[Tuple[int, str, str, str]]]] = []

            for variants in groups:
                sc, ht = self._find_matching_docs_for_group(
                    conn,
                    variants,
                    framework=framework,
                    domain=domain,
                    doc_type=doc_type,
                    status=status,
                    include_cases=include_cases,
                )
                group_scores.append(sc)
                group_hits.append(ht)

            # AND 交集
            matched_ids = set(group_scores[0].keys())
            for sc in group_scores[1:]:
                matched_ids &= set(sc.keys())

            if not matched_ids:
                # 温和降级：启用模糊概念家族做 OR 提示候选
                hint_groups = normalize_standard_tokens(q, include_fuzzy_hints=True)
                hint_scores: Dict[int, float] = {}
                hint_hits: Dict[int, List[Tuple[int, str, str, str]]] = {}
                for hv in hint_groups:
                    sc, ht = self._find_matching_docs_for_group(
                        conn,
                        hv,
                        framework=framework,
                        domain=domain,
                        doc_type=doc_type,
                        status=status,
                        include_cases=include_cases,
                    )
                    for k, val in sc.items():
                        hint_scores[k] = hint_scores.get(k, 0.0) + val * 0.5
                    for k, val in ht.items():
                        hint_hits.setdefault(k, []).extend(val)
                if not hint_scores:
                    return {
                        "query": q,
                        "expanded_terms": groups,
                        "total_matched": 0,
                        "results": [],
                    }
                matched_ids = set(hint_scores.keys())
                combined_scores = hint_scores
                combined_hits = hint_hits
                fallback_mode = True
            else:
                combined_scores = {
                    doc_id: sum(sc.get(doc_id, 0.0) for sc in group_scores)
                    for doc_id in matched_ids
                }
                combined_hits = {}
                for doc_id in matched_ids:
                    merged: Dict[int, Tuple[int, str, str, str]] = {}
                    for ht in group_hits:
                        for item in ht.get(doc_id, []):
                            merged.setdefault(item[0], item)
                    combined_hits[doc_id] = sorted(merged.values(), key=lambda x: x[0])
                fallback_mode = False

            # 拉取候选文档详情并做权威度与状态加权
            placeholders = ",".join(["?"] * len(matched_ids))
            rows = conn.execute(
                f"SELECT * FROM documents WHERE id IN ({placeholders})",
                list(matched_ids),
            ).fetchall()

            ranked: List[Tuple[float, sqlite3.Row]] = []
            for r in rows:
                doc_id = int(r["id"])
                base = min(combined_scores.get(doc_id, 0.0), 320.0)
                if str(r["status"]) == "in_force":
                    base += 20.0
                if not bool(r["is_case"]):
                    base += 12.0
                auth_rank = int(r["authority_rank"] or 99)
                base += max(0.0, 20.0 - min(auth_rank, 20))
                base += min(float(r["total_degree"] or 0) * 0.4, 15.0)
                ranked.append((base, r))

            ranked.sort(key=lambda x: (-x[0], int(x[1]["authority_rank"] or 99), int(x[1]["id"])))

            results = []
            for score, r in ranked[:lim]:
                doc_id = int(r["id"])
                sup_info = self._get_superseded_info(conn, r)
                hits = combined_hits.get(doc_id, [])
                matched_articles = []
                # 优先展示同时命中更多词的条文
                def _hit_rank(item: Tuple[int, str, str, str]) -> Tuple[int, int]:
                    blob = f"{item[1]} {item[2]} {item[3]}".lower()
                    cov = sum(1 for g in groups if any(v.lower() in blob for v in g))
                    return (-cov, item[0])

                for seq, no, heading, text in sorted(hits, key=_hit_rank)[:3]:
                    matched_articles.append(
                        {
                            "seq": seq,
                            "no": no,
                            "heading": heading,
                            "snippet": _make_snippet(text, flat_terms, max_len=200),
                        }
                    )

                entry = {
                    "id": doc_id,
                    "framework": r["framework"],
                    "domain": r["domain"],
                    "doc_type": r["doc_type"],
                    "title": r["title"],
                    "display_title": r["display_title"],
                    "doc_no": r["doc_no"],
                    "issuer": r["issuer"],
                    "effective_date": r["effective_date"],
                    "status": r["status"],
                    "authority_rank": int(r["authority_rank"] or 99),
                    "is_normative": not bool(r["is_case"]),
                    "article_count": int(r["article_count"] or 0),
                    "total_degree": int(r["total_degree"] or 0),
                    "score": round(score, 1),
                    "matched_article_count": len(hits),
                    "matched_articles": matched_articles,
                    "visibility": r["visibility"],
                    "deep_links": _doc_links(doc_id),
                }
                if sup_info:
                    entry["superseded_warning"] = sup_info["warning"]
                    entry["replaced_by"] = sup_info["replaced_by"]
                if not matched_articles and r["first_preview"]:
                    entry["preview"] = _make_snippet(r["first_preview"], flat_terms, max_len=180)
                results.append(entry)

            return {
                "query": q,
                "expanded_terms": groups,
                "match_mode": "relaxed_topic_hint" if fallback_mode else "and",
                "total_matched": len(matched_ids),
                "results": results,
            }

    def _resolve_doc_row(self, conn: sqlite3.Connection, doc_ref: str | int) -> Optional[sqlite3.Row]:
        raw = str(doc_ref or "").strip()
        if not raw:
            return None

        # 1. 纯数字 doc_id
        if raw.isdigit():
            row = conn.execute("SELECT * FROM documents WHERE id = ?", (int(raw),)).fetchone()
            if row:
                return row

        # 2. 精确 doc_no / title / display_title
        row = conn.execute(
            "SELECT * FROM documents WHERE doc_no = ? OR title = ? OR display_title = ? ORDER BY authority_rank ASC LIMIT 1",
            (raw, raw, raw),
        ).fetchone()
        if row:
            return row

        # 3. 通过准则代号或同义归一化检索最匹配项
        groups = normalize_standard_tokens(raw, include_fuzzy_hints=False)
        candidates: Dict[int, float] = {}
        for variants in groups:
            sc, _ = self._find_matching_docs_for_group(conn, variants)
            for doc_id, val in sc.items():
                candidates[doc_id] = candidates.get(doc_id, 0.0) + val

        if not candidates:
            return None

        # 优先取包含所有词组的文档
        full_hits = []
        placeholders = ",".join(["?"] * len(candidates))
        rows = conn.execute(f"SELECT * FROM documents WHERE id IN ({placeholders})", list(candidates.keys())).fetchall()
        for r in rows:
            doc_id = int(r["id"])
            title_blob = f"{r['title']} {r['display_title']} {r['doc_no']} {r['series_badge']}".lower()
            meta_cov = sum(1 for g in groups if any(v.lower() in title_blob for v in g))
            score = candidates[doc_id] + meta_cov * 60.0 + (15.0 if r["status"] == "in_force" else 0.0)
            full_hits.append((meta_cov, score, -int(r["authority_rank"] or 99), r))

        full_hits.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        return full_hits[0][3] if full_hits else None

    def get_articles(
        self,
        doc_ref: str | int,
        article_nos: Optional[List[str]] = None,
        offset: int = 0,
        limit: int = 8,
        include_article_links: bool = True,
    ) -> Dict[str, Any]:
        """按文档 ID/文号/简称精确读取指定条文或分页区间（防爆窗）。"""
        lim = max(1, min(int(limit), 20))
        off = max(0, int(offset))

        with self._open_conn() as conn:
            doc_row = self._resolve_doc_row(conn, doc_ref)
            if not doc_row:
                sugg = self.search(str(doc_ref), limit=5).get("results", [])
                return {
                    "error": "document_not_found",
                    "query": str(doc_ref),
                    "suggestions": sugg,
                }

            doc_id = int(doc_row["id"])
            sup_info = self._get_superseded_info(conn, doc_row)

            all_arts = conn.execute(
                "SELECT seq, article_id, no, heading, text, links_json FROM articles WHERE doc_id = ? ORDER BY seq ASC",
                (doc_id,),
            ).fetchall()

            outline = [
                {"seq": int(a["seq"]), "no": a["no"], "heading": a["heading"]}
                for a in all_arts[:80]
            ]

            selected: List[sqlite3.Row] = []
            if article_nos:
                wanted_norms = {normalize_article_no(x) for x in article_nos if str(x).strip()}
                wanted_cands = set()
                for x in article_nos:
                    for c in expand_article_no_candidates(str(x)):
                        wanted_cands.add(c.lower())
                for a in all_arts:
                    no_s = str(a["no"] or "")
                    head_s = str(a["heading"] or "")
                    no_norm = normalize_article_no(no_s)
                    if (
                        (no_norm and no_norm in wanted_norms)
                        or no_s.lower() in wanted_cands
                        or any(c and c in f"{no_s} {head_s}".lower() for c in wanted_cands)
                    ):
                        selected.append(a)
                selected = selected[:lim]
            else:
                selected = list(all_arts[off : off + lim])

            # 预取条文关联涉及的目标文档标题
            linked_doc_ids = set()
            if include_article_links:
                for a in selected:
                    try:
                        for lnk in json.loads(a["links_json"] or "[]"):
                            if "doc_id" in lnk:
                                linked_doc_ids.add(int(lnk["doc_id"]))
                    except Exception:
                        pass

            doc_title_map: Dict[int, Dict[str, Any]] = {}
            if linked_doc_ids:
                ph = ",".join(["?"] * len(linked_doc_ids))
                for r in conn.execute(
                    f"SELECT id, title, display_title, doc_no, status, is_case FROM documents WHERE id IN ({ph})",
                    list(linked_doc_ids),
                ).fetchall():
                    doc_title_map[int(r["id"])] = {
                        "title": r["display_title"] or r["title"],
                        "doc_no": r["doc_no"],
                        "status": r["status"],
                        "is_normative": not bool(r["is_case"]),
                    }

            articles_out = []
            for a in selected:
                text = str(a["text"] or "")
                truncated = False
                if len(text) > 2200:
                    text = text[:2200] + "…"
                    truncated = True
                item: Dict[str, Any] = {
                    "seq": int(a["seq"]),
                    "no": a["no"],
                    "heading": a["heading"],
                    "text": text,
                    "truncated": truncated,
                }
                if include_article_links:
                    parsed_links = []
                    try:
                        for lnk in json.loads(a["links_json"] or "[]")[:8]:
                            lid = int(lnk.get("doc_id"))
                            meta = doc_title_map.get(lid, {})
                            parsed_links.append(
                                {
                                    "doc_id": lid,
                                    "title": meta.get("title", ""),
                                    "doc_no": meta.get("doc_no", ""),
                                    "tier": lnk.get("tier", ""),
                                    "rel_kind": lnk.get("rel_kind", ""),
                                    "target_art_no": lnk.get("target_art_no", ""),
                                    "dir": lnk.get("dir", ""),
                                    "note": lnk.get("note", ""),
                                }
                            )
                    except Exception:
                        pass
                    if parsed_links:
                        item["links"] = parsed_links
                articles_out.append(item)

            doc_info = self._doc_brief(doc_row)
            doc_info.update(
                {
                    "issuer": doc_row["issuer"],
                    "pub_date": doc_row["pub_date"],
                    "effective_date": doc_row["effective_date"],
                    "summary": doc_row["summary"],
                    "source_name": doc_row["source_name"],
                    "source_url": doc_row["source_url"],
                    "authority_rank": int(doc_row["authority_rank"] or 99),
                    "total_articles": len(all_arts),
                }
            )
            return {
                "document": doc_info,
                "superseded_info": sup_info,
                "outline_total": len(all_arts),
                "outline": outline,
                "offset": off,
                "returned_count": len(articles_out),
                "articles": articles_out,
            }

    def trace_graph(
        self,
        doc_ref: str | int,
        tiers: Optional[List[str]] = None,
        rel_types: Optional[List[str]] = None,
        include_parallel: bool = True,
        include_article_pairs: bool = False,
        limit: int = 30,
    ) -> Dict[str, Any]:
        """沿 L1–L5 依据分级、平行准则与效力替代链展开文档关系网络。"""
        lim = max(1, min(int(limit), 60))
        tier_filter = {t.upper().strip() for t in tiers} if tiers else None
        rel_filter = {r.lower().strip() for r in rel_types} if rel_types else None

        with self._open_conn() as conn:
            doc_row = self._resolve_doc_row(conn, doc_ref)
            if not doc_row:
                return {"error": "document_not_found", "query": str(doc_ref)}

            doc_id = int(doc_row["id"])
            rows = conn.execute(
                """
                SELECT l.edge_id, l.src_id, l.dst_id, l.rel_type, l.strength, l.weight, l.tier, l.pair_count,
                       CASE WHEN l.src_id = ? THEN 'out' ELSE 'in' END AS direction,
                       d.id AS peer_id, d.framework AS peer_fw, d.domain AS peer_domain,
                       d.doc_type AS peer_type, d.title AS peer_title, d.display_title AS peer_disp,
                       d.doc_no AS peer_no, d.status AS peer_status, d.is_case AS peer_is_case
                FROM doc_links l
                JOIN documents d ON d.id = CASE WHEN l.src_id = ? THEN l.dst_id ELSE l.src_id END
                WHERE l.src_id = ? OR l.dst_id = ?
                ORDER BY l.weight DESC, l.pair_count DESC
                """,
                (doc_id, doc_id, doc_id, doc_id),
            ).fetchall()

            superseded_chain: List[Dict[str, Any]] = []
            parallel_standards: List[Dict[str, Any]] = []
            by_tier: Dict[str, List[Dict[str, Any]]] = {t: [] for t in _TIER_ORDER}
            total_edges = 0

            def _build_edge(r: sqlite3.Row) -> Dict[str, Any]:
                item: Dict[str, Any] = {
                    "edge_id": r["edge_id"],
                    "direction": r["direction"],
                    "rel_type": r["rel_type"],
                    "tier": r["tier"],
                    "strength": r["strength"],
                    "weight": int(r["weight"] or 0),
                    "pair_count": int(r["pair_count"] or 0),
                    "peer": {
                        "id": int(r["peer_id"]),
                        "framework": r["peer_fw"],
                        "domain": r["peer_domain"],
                        "doc_type": r["peer_type"],
                        "title": r["peer_disp"] or r["peer_title"],
                        "doc_no": r["peer_no"],
                        "status": r["peer_status"],
                        "is_normative": not bool(r["peer_is_case"]),
                        "deep_link": f"?doc={r['peer_id']}",
                    },
                }
                if include_article_pairs and int(r["pair_count"] or 0) > 0:
                    pairs = conn.execute(
                        "SELECT src_art_no, dst_art_no, note FROM link_pairs WHERE edge_id = ? LIMIT 5",
                        (r["edge_id"],),
                    ).fetchall()
                    item["article_pairs"] = [
                        {"src": p["src_art_no"], "dst": p["dst_art_no"], "note": p["note"]}
                        for p in pairs
                    ]
                return item

            for r in rows:
                rel = str(r["rel_type"] or "")
                tier = str(r["tier"] or "L3")
                if rel == "superseded_by":
                    superseded_chain.append(_build_edge(r))
                    continue
                if rel == "intl_mapping":
                    if include_parallel:
                        parallel_standards.append(_build_edge(r))
                    continue
                if tier_filter and tier not in tier_filter:
                    continue
                if rel_filter and rel.lower() not in rel_filter:
                    continue
                if total_edges >= lim:
                    continue
                by_tier.setdefault(tier, []).append(_build_edge(r))
                total_edges += 1

            parallel_standards.sort(
                key=lambda x: (_FRAMEWORK_ORDER.get(x["peer"]["framework"], 9), x["peer"]["doc_no"] or "")
            )
            by_tier = {k: v for k, v in by_tier.items() if v}

            return {
                "document": self._doc_brief(doc_row),
                "superseded_info": self._get_superseded_info(conn, doc_row),
                "deep_link": f"?view=graph&doc={doc_id}",
                "superseded_chain": superseded_chain,
                "parallel_standards": parallel_standards,
                "by_tier": by_tier,
                "tier_counts": {k: len(v) for k, v in by_tier.items()},
                "returned_tier_edges": total_edges,
            }

    def compare_standards(self, topic: str = "", include_quotes: bool = True) -> Dict[str, Any]:
        """查询 8 大跨体系（CAS / IFRS / US GAAP）深度对照专题。"""
        q = str(topic or "").strip().lower()
        with self._open_conn() as conn:
            rows = conn.execute("SELECT topic_id, title, domain, badge, summary, payload_json FROM standards_compare").fetchall()
            if not q:
                catalog = []
                for r in rows:
                    payload = json.loads(r["payload_json"])
                    catalog.append(
                        {
                            "topic_id": r["topic_id"],
                            "title": r["title"],
                            "domain": r["domain"],
                            "badge": r["badge"],
                            "summary": r["summary"],
                            "core_docs": payload.get("core_docs", {}),
                            "dimension_count": len(payload.get("dimensions", [])),
                        }
                    )
                return {"total_topics": len(catalog), "topics": catalog}

            matched = []
            exact_rows = [r for r in rows if str(r["topic_id"] or "").lower() == q]
            candidate_rows = exact_rows if exact_rows else rows
            for r in candidate_rows:
                payload = json.loads(r["payload_json"])
                hay = f"{r['topic_id']} {r['title']} {r['badge']} {r['summary']} {json.dumps(payload, ensure_ascii=False)}".lower()
                if exact_rows or q in hay:
                    core_meta = {}
                    for fw, did in (payload.get("core_docs") or {}).items():
                        drow = conn.execute("SELECT id, title, display_title, doc_no, status FROM documents WHERE id = ?", (int(did),)).fetchone()
                        if drow:
                            core_meta[fw] = {
                                "id": int(drow["id"]),
                                "title": drow["display_title"] or drow["title"],
                                "doc_no": drow["doc_no"],
                                "status": drow["status"],
                                "deep_link": f"?doc={drow['id']}",
                            }
                    dims = payload.get("dimensions", [])
                    if not include_quotes:
                        slim_dims = []
                        for dim in dims:
                            sd = {k: v for k, v in dim.items() if k not in ("cn_ref", "intl_ref", "us_ref")}
                            slim_dims.append(sd)
                        dims = slim_dims
                    matched.append(
                        {
                            "topic_id": r["topic_id"],
                            "title": r["title"],
                            "domain": r["domain"],
                            "badge": r["badge"],
                            "summary": r["summary"],
                            "core_docs": core_meta,
                            "dimensions": dims,
                        }
                    )
            return {"query": topic, "matched_count": len(matched), "topics": matched}

    def verify_citations(self, citations: List[str]) -> Dict[str, Any]:
        """批量核验文稿中的法条/准则引用真实性与现行效力（含替代链告警）。"""
        items = [str(c or "").strip() for c in (citations or []) if str(c or "").strip()][:20]
        results = []

        with self._open_conn() as conn:
            for raw in items:
                art_match = _ARTICLE_REF_RE.search(raw)
                art_ref = art_match.group(0) if art_match else ""
                doc_part = raw.replace(art_ref, " ").strip() if art_ref else raw

                # 提取更精准的文号/准则代号片段
                code_m = _STD_CODE_EXTRACT_RE.search(doc_part)
                docno_m = _DOC_NO_BRACKET_RE.search(doc_part)
                cn_no_m = _CN_STD_NO_RE.search(doc_part)

                probe = doc_part
                if docno_m:
                    probe = docno_m.group(0)
                elif code_m:
                    probe = code_m.group(0)
                elif cn_no_m and len(doc_part) > 20:
                    probe = cn_no_m.group(0)

                doc_row = self._resolve_doc_row(conn, probe)
                if not doc_row and probe != doc_part:
                    doc_row = self._resolve_doc_row(conn, doc_part)

                if not doc_row:
                    results.append(
                        {
                            "citation": raw,
                            "status": "not_found",
                            "message": "本地 FinLex 库中未匹配到对应法规或准则",
                        }
                    )
                    continue

                # 防止无关词强行命中：要求核心代号或显著子串与目标文档匹配
                title_blob = f"{doc_row['title']} {doc_row['display_title']} {doc_row['doc_no']} {doc_row['series_badge']}".lower()
                check_groups = normalize_standard_tokens(probe, include_fuzzy_hints=False)
                group_matched = all(any(v.lower() in title_blob for v in g) for g in check_groups) if check_groups else False
                if not group_matched:
                    # 再放宽检查原始 probe 中文 2 字子串是否出现在标题中
                    has_overlap = len(probe) >= 2 and (probe.lower() in title_blob)
                    if not has_overlap:
                        results.append(
                            {
                                "citation": raw,
                                "status": "not_found",
                                "message": "未找到足够匹配的法规/准则（已排除低置信度候选）",
                            }
                        )
                        continue

                doc_id = int(doc_row["id"])
                sup_info = self._get_superseded_info(conn, doc_row)
                res_entry: Dict[str, Any] = {
                    "citation": raw,
                    "doc_id": doc_id,
                    "title": doc_row["title"],
                    "doc_no": doc_row["doc_no"],
                    "doc_status": doc_row["status"],
                    "is_normative": not bool(doc_row["is_case"]),
                    "deep_link": f"?doc={doc_id}",
                }

                # 核对条号
                if art_ref:
                    art_norm = normalize_article_no(art_ref)
                    art_cands = {c.lower() for c in expand_article_no_candidates(art_ref)}
                    all_arts = conn.execute(
                        "SELECT seq, no, heading, text FROM articles WHERE doc_id = ? ORDER BY seq ASC",
                        (doc_id,),
                    ).fetchall()
                    matched_art = None
                    for a in all_arts:
                        if normalize_article_no(a["no"]) == art_norm or str(a["no"]).lower() in art_cands:
                            matched_art = a
                            break
                    if not matched_art:
                        res_entry["status"] = "article_not_found"
                        res_entry["message"] = f"已匹配文档《{doc_row['title']}》，但未找到条号「{art_ref}」"
                        if sup_info:
                            res_entry["superseded_info"] = sup_info
                        results.append(res_entry)
                        continue
                    res_entry["matched_article"] = {
                        "no": matched_art["no"],
                        "heading": matched_art["heading"],
                        "excerpt": _make_snippet(matched_art["text"], [art_ref], max_len=240),
                    }

                if sup_info:
                    res_entry["status"] = "superseded"
                    res_entry["superseded_info"] = sup_info
                    res_entry["message"] = sup_info["warning"]
                else:
                    res_entry["status"] = "verified"
                    res_entry["message"] = "引用有效且现行" if not bool(doc_row["is_case"]) else "已命中（属 L5 案例/参考资料，非强制法条）"

                results.append(res_entry)

        summary = {
            "total": len(results),
            "verified": sum(1 for r in results if r["status"] == "verified"),
            "superseded": sum(1 for r in results if r["status"] == "superseded"),
            "article_not_found": sum(1 for r in results if r["status"] == "article_not_found"),
            "not_found": sum(1 for r in results if r["status"] == "not_found"),
        }
        return {"summary": summary, "results": results}

    def get_recent_updates(
        self,
        category: str = "",
        framework: str = "",
        query: str = "",
        limit: int = 15,
    ) -> Dict[str, Any]:
        """读取首页政策动态（home_news）与补充实务解读（supplements）。"""
        lim = max(1, min(int(limit), 30))
        cat_l = str(category or "").strip().lower()
        fw_u = str(framework or "").strip().upper()
        q_l = str(query or "").strip().lower()

        with self._open_conn() as conn:
            row = conn.execute("SELECT value FROM meta WHERE key = 'home_news'").fetchone()
            raw_news = json.loads(row["value"]) if row else []
            news_out = []
            for it in raw_news:
                if cat_l and str(it.get("category") or "").lower() != cat_l:
                    continue
                if q_l and q_l not in json.dumps(it, ensure_ascii=False).lower():
                    continue
                news_out.append(it)

            sup_where = []
            sup_params: List[Any] = []
            if fw_u:
                sup_where.append("framework = ?")
                sup_params.append(fw_u)
            if cat_l:
                sup_where.append("kind = ?")
                sup_params.append(cat_l)
            if q_l:
                lv = f"%{q_l}%"
                sup_where.append("(title LIKE ? OR summary LIKE ? OR issuer LIKE ?)")
                sup_params.extend([lv, lv, lv])
            sql_sup = "SELECT id, source_doc_id, kind, framework, domain, title, issuer, summary, bound_doc_ids_json FROM supplements"
            if sup_where:
                sql_sup += " WHERE " + " AND ".join(sup_where)
            sql_sup += " LIMIT ?"
            sup_rows = conn.execute(sql_sup, sup_params + [lim]).fetchall()
            sup_out = [
                {
                    "id": r["id"],
                    "source_doc_id": r["source_doc_id"],
                    "kind": r["kind"],
                    "framework": r["framework"],
                    "domain": r["domain"],
                    "title": r["title"],
                    "issuer": r["issuer"],
                    "summary": r["summary"],
                    "bound_doc_ids": json.loads(r["bound_doc_ids_json"] or "[]"),
                }
                for r in sup_rows
            ]

            return {
                "news_count": len(news_out[:lim]),
                "news": news_out[:lim],
                "supplements_count": len(sup_out),
                "supplements": sup_out,
            }

    # ── Resources 辅助方法 ──

    def get_catalog(self) -> Dict[str, Any]:
        with self._open_conn() as conn:
            meta_rows = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM meta").fetchall()}
            finlex_meta = json.loads(meta_rows.get("finlex_meta", "{}"))
            taxonomy = json.loads(meta_rows.get("taxonomy", "{}"))
            by_fw = {
                r["framework"]: int(r["cnt"])
                for r in conn.execute("SELECT framework, COUNT(*) AS cnt FROM documents GROUP BY framework").fetchall()
            }
            by_domain = {
                r["domain"]: int(r["cnt"])
                for r in conn.execute("SELECT domain, COUNT(*) AS cnt FROM documents GROUP BY domain").fetchall()
            }
            by_status = {
                r["status"]: int(r["cnt"])
                for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM documents GROUP BY status").fetchall()
            }
            return {
                "schema_version": finlex_meta.get("schema_version"),
                "site_built_at": finlex_meta.get("built_at"),
                "index_built_at": meta_rows.get("built_at"),
                "visibility": meta_rows.get("visibility", "public"),
                "counts": {
                    "documents": conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
                    "articles": conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0],
                    "doc_links": conn.execute("SELECT COUNT(*) FROM doc_links").fetchone()[0],
                    "link_pairs": conn.execute("SELECT COUNT(*) FROM link_pairs").fetchone()[0],
                    "compare_topics": conn.execute("SELECT COUNT(*) FROM standards_compare").fetchone()[0],
                    "supplements": conn.execute("SELECT COUNT(*) FROM supplements").fetchone()[0],
                },
                "by_framework": by_fw,
                "by_domain": by_domain,
                "by_status": by_status,
                "taxonomy": taxonomy,
            }

    def get_doc_outline(self, doc_id: str | int) -> Dict[str, Any]:
        return self.get_articles(doc_id, offset=0, limit=1, include_article_links=False)

    def get_compare_resource(self, topic_id: str) -> Dict[str, Any]:
        return self.compare_standards(topic=topic_id, include_quotes=True)

    def get_graph_resource(self, doc_id: str | int) -> Dict[str, Any]:
        return self.trace_graph(doc_id, include_parallel=True, include_article_pairs=False, limit=40)
