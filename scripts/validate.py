#!/usr/bin/env python3
"""
FinLex 静态站点（site/ PWA）与数据校验脚本（零第三方依赖，需 Python 3.9+）

检查项：
1. PWA 必备静态资源齐全（index.html / assets/app.css / manifest.webmanifest / sw.js / 图标 / data/index.js / data/link_pairs.js）；
2. Schema 契约校验（schema/intl-data.v1.schema.json 与 schema/cn-finlex.v1.schema.json）；
3. 体积门禁（index.html <= 400 KB、index.js <= 600 KB、16 桶 VLQ 倒排索引单桶 <= 1,024 KB）；
4. 16 桶 VLQ 倒排索引（data/idx/idx_0..f.js）结构与解码抽检、全量文档分片（doc_<id>.js）完整；
5. 悬空关联边为 0、空白条文与私用区乱码（PUA）为 0；
6. Node.js 语法门禁（node --check 校验 index.html 内联脚本与 sw.js）；
7. 全站静态文件零本机路径隐私泄漏。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = PROJECT_ROOT / "site"
LOCAL_PATH_RE = re.compile(r"(/Users/[^\s\"'<>]+|[A-Za-z]:\\Users\\[^\s\"'<>]+)")

REQUIRED_FILES = [
    "index.html",
    ".nojekyll",
    "manifest.webmanifest",
    "sw.js",
    "icon.svg",
    "icon-192.png",
    "icon-512.png",
    "assets/app.css",
    "assets/compare.js",
    "assets/bg-light.webp",
    "assets/bg-dark.webp",
    "assets/brand-mark.png",
    "data/index.js",
    "data/link_pairs.js",
    "data/standards_compare.js",
    "data/supplements.js",
]

MAX_INDEX_HTML_KB = 400.0
MAX_INDEX_JS_KB = 600.0
MAX_IDX_SHARD_KB = 1024.0

PUA_RE = re.compile(r"[\ue000-\uf8ff\U00100000-\U0010ffff]")
INTL_DATA_DIR = PROJECT_ROOT / "intl_data"
INTL_SCHEMA_PATH = PROJECT_ROOT / "schema" / "intl-data.v1.schema.json"
CN_SCHEMA_PATH = PROJECT_ROOT / "schema" / "cn-finlex.v1.schema.json"
COMPARE_SCHEMA_PATH = PROJECT_ROOT / "schema" / "standards-compare.v1.schema.json"
SUPPLEMENTS_SCHEMA_PATH = PROJECT_ROOT / "schema" / "supplements.v1.schema.json"
COMPARE_DATA_PATH = PROJECT_ROOT / "data" / "standards_compare.json"
SUPPLEMENTS_DATA_PATH = PROJECT_ROOT / "data" / "supplements.json"

VALID_INTL_FRAMEWORKS = {"INTL", "US"}
VALID_DOMAINS = {"accounting", "audit", "tax", "general"}
VALID_DOC_TYPES = {"law", "regulation", "standard", "rule", "guidance", "normative", "interpretation", "case"}
VALID_STATUSES = {"in_force", "will_replace", "upcoming", "outdated", "pending"}
VALID_SOURCE_KINDS = {"official", "third_party", "official_pending", "user_submitted"}
REQUIRED_INTL_DOC_KEYS = {
    "code",
    "framework",
    "domain",
    "doc_type",
    "title",
    "display_title",
    "series_badge",
    "doc_no",
    "issuer",
    "pub_date",
    "effective_date",
    "status",
    "version_level",
    "version_note",
    "source_name",
    "source_url",
    "source_kind",
    "summary",
    "cited_codes",
    "cas_links",
    "articles",
}
ALLOWED_INTL_DOC_KEYS = REQUIRED_INTL_DOC_KEYS | {"slug", "replaced_by_code", "ifrs_links"}
REQUIRED_CN_DOC_KEYS = {
    "id",
    "framework",
    "domain",
    "doc_type",
    "title",
    "display_title",
    "doc_no",
    "issuer",
    "pub_date",
    "effective_date",
    "status",
    "source_name",
    "source_kind",
    "article_count",
    "authority_rank",
    "topic_id",
    "topic_label",
}

VLQ_ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
VLQ_REV = {ch: idx for idx, ch in enumerate(VLQ_ALPHA)}


def decode_vlq_postings(encoded: str) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    i = 0
    n = len(encoded)
    prev_doc = 0
    while i < n:
        shift = 0
        delta = 0
        while True:
            b = VLQ_REV[encoded[i]]
            i += 1
            delta |= (b & 31) << shift
            shift += 5
            if not (b & 32):
                break
        prev_doc += delta
        shift = 0
        cnt = 0
        while True:
            b = VLQ_REV[encoded[i]]
            i += 1
            cnt |= (b & 31) << shift
            shift += 5
            if not (b & 32):
                break
        out.append((prev_doc, cnt))
    return out


def hydrate_documents(raw_docs: object, meta: dict) -> list[dict]:
    if meta.get("documents_format") == "columnar_v1" and isinstance(raw_docs, dict):
        cols = raw_docs.get("cols") or []
        rows = raw_docs.get("rows") or []
        docs: list[dict] = []
        for row in rows:
            d = {cols[i]: row[i] for i in range(min(len(cols), len(row)))}
            d["is_case"] = bool(d.get("is_case"))
            docs.append(d)
        return docs
    if isinstance(raw_docs, list):
        return raw_docs
    return []


def hydrate_doc_links(raw_links: object, meta: dict) -> list[dict]:
    if meta.get("doc_links_format") == "packed_v1" and isinstance(raw_links, list) and raw_links and isinstance(raw_links[0], list):
        return [
            {
                "id": a[0],
                "from_doc_id": a[1],
                "to_doc_id": a[2],
                "rel_kind": a[3],
                "strength": a[4],
                "score": a[5],
                "tier": a[6],
                "count": a[7],
            }
            for a in raw_links
        ]
    if isinstance(raw_links, list):
        return raw_links
    return []


def validate_intl_data_packs(errors: list[str], warnings: list[str]) -> dict[str, int]:
    """零依赖校验 intl_data/*.json 是否符合 schema/intl-data.v1.schema.json 契约与全局 code 唯一性。"""
    if not INTL_SCHEMA_PATH.exists():
        errors.append("缺少 Schema 契约文件：schema/intl-data.v1.schema.json")
    else:
        try:
            json.loads(INTL_SCHEMA_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"schema/intl-data.v1.schema.json JSON 解析失败：{exc}")

    pack_count = 0
    doc_count = 0
    seen_codes: dict[str, str] = {}
    if not INTL_DATA_DIR.exists():
        return {"packs": 0, "docs": 0}

    for jf in sorted(INTL_DATA_DIR.glob("*.json")):
        if jf.name == "home_news.json":
            continue
        pack_count += 1
        try:
            pack = json.loads(jf.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"intl_data/{jf.name} JSON 解析失败：{exc}")
            continue
        docs = pack.get("documents")
        if not isinstance(docs, list) or not docs:
            errors.append(f"intl_data/{jf.name} 缺少非空 documents 数组")
            continue
        for idx, doc in enumerate(docs):
            doc_count += 1
            if not isinstance(doc, dict):
                errors.append(f"intl_data/{jf.name} documents[{idx}] 必须为对象")
                continue
            code = str(doc.get("code") or f"<idx:{idx}>")
            missing = REQUIRED_INTL_DOC_KEYS - set(doc.keys())
            extra = set(doc.keys()) - ALLOWED_INTL_DOC_KEYS
            if missing:
                errors.append(f"intl_data/{jf.name}[{code}] 缺少必填字段：{sorted(missing)}")
            if extra:
                errors.append(f"intl_data/{jf.name}[{code}] 含未定义字段：{sorted(extra)}")
            if code in seen_codes:
                errors.append(f"intl_data 全局 code 冲突：{code}（{seen_codes[code]} 与 {jf.name}）")
            else:
                seen_codes[code] = jf.name
            if doc.get("framework") not in VALID_INTL_FRAMEWORKS:
                errors.append(f"intl_data/{jf.name}[{code}] framework 非法：{doc.get('framework')}")
            if doc.get("domain") not in VALID_DOMAINS:
                errors.append(f"intl_data/{jf.name}[{code}] domain 非法：{doc.get('domain')}")
            if doc.get("doc_type") not in VALID_DOC_TYPES:
                errors.append(f"intl_data/{jf.name}[{code}] doc_type 非法：{doc.get('doc_type')}")
            if doc.get("status") not in VALID_STATUSES:
                errors.append(f"intl_data/{jf.name}[{code}] status 非法：{doc.get('status')}")
            if doc.get("source_kind") not in VALID_SOURCE_KINDS:
                errors.append(f"intl_data/{jf.name}[{code}] source_kind 非法：{doc.get('source_kind')}")
            surl = str(doc.get("source_url") or "")
            if not (surl.startswith("http://") or surl.startswith("https://")):
                errors.append(f"intl_data/{jf.name}[{code}] source_url 非法：{surl}")
            for lk_field in ("cas_links", "ifrs_links"):
                if lk_field in doc:
                    pairs = doc[lk_field]
                    if not isinstance(pairs, list) or any(
                        not isinstance(p, list) or len(p) != 2 or not all(isinstance(x, str) and x.strip() for x in p)
                        for p in pairs
                    ):
                        errors.append(f"intl_data/{jf.name}[{code}] {lk_field} 须为二元字符串数组")
            arts = doc.get("articles")
            if not isinstance(arts, list) or not arts:
                errors.append(f"intl_data/{jf.name}[{code}] articles 必须为非空数组")
            else:
                for a_idx, a in enumerate(arts):
                    if not isinstance(a, dict) or not (a.get("no") or "").strip() or not (a.get("text") or "").strip():
                        errors.append(f"intl_data/{jf.name}[{code}] articles[{a_idx}] 缺少非空 no 或 text")
    return {"packs": pack_count, "docs": doc_count}


def validate_cn_schema(docs: list[dict], errors: list[str]) -> int:
    """校验 schema/cn-finlex.v1.schema.json 存在合法，并核验全部 CN 规范文档字段契约。"""
    if not CN_SCHEMA_PATH.exists():
        errors.append("缺少 Schema 契约文件：schema/cn-finlex.v1.schema.json")
    else:
        try:
            json.loads(CN_SCHEMA_PATH.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"schema/cn-finlex.v1.schema.json JSON 解析失败：{exc}")

    cn_docs = [d for d in docs if (d.get("framework") or "CN") == "CN"]
    for d in cn_docs:
        did = d.get("id")
        missing = REQUIRED_CN_DOC_KEYS - set(d.keys())
        if missing:
            errors.append(f"CN doc_id={did} 缺少必填字段：{sorted(missing)}")
        if d.get("domain") not in VALID_DOMAINS:
            errors.append(f"CN doc_id={did} domain 非法：{d.get('domain')}")
        if d.get("doc_type") not in VALID_DOC_TYPES:
            errors.append(f"CN doc_id={did} doc_type 非法：{d.get('doc_type')}")
        if d.get("status") not in VALID_STATUSES:
            errors.append(f"CN doc_id={did} status 非法：{d.get('status')}")
        if d.get("source_kind") not in VALID_SOURCE_KINDS:
            errors.append(f"CN doc_id={did} source_kind 非法：{d.get('source_kind')}")
        if not isinstance(d.get("article_count"), int) or d.get("article_count", -1) < 0:
            errors.append(f"CN doc_id={did} article_count 非法：{d.get('article_count')}")
    return len(cn_docs)


def check_node_syntax(errors: list[str]) -> bool:
    """使用 node --check 校验 site/index.html 全部内联脚本与 site/sw.js 语法。"""
    node_bin = shutil.which("node")
    if not node_bin:
        for cand in ("/opt/homebrew/bin/node", "/usr/local/bin/node"):
            if os.path.isfile(cand) and os.access(cand, os.X_OK):
                node_bin = cand
                break
    if not node_bin:
        errors.append("未找到 node 可执行文件，无法完成 JS 语法门禁校验")
        return False

    # 校验 sw.js 与 assets/compare.js
    for js_rel in ("sw.js", "assets/compare.js"):
        res_js = subprocess.run([node_bin, "--check", str(SITE_DIR / js_rel)], capture_output=True, text=True)
        if res_js.returncode != 0:
            errors.append(f"{js_rel} 语法错误：{res_js.stderr.strip()[:200]}")
            return False

    # 提取并校验 index.html 中全部无 src 的内联 <script> 块
    html = (SITE_DIR / "index.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", html, re.S | re.I)
    if not scripts:
        errors.append("site/index.html 未检测到内联 <script> 块")
        return False
    for idx, code in enumerate(scripts):
        with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
            tf.write(code)
            tmp_path = Path(tf.name)
        try:
            res = subprocess.run([node_bin, "--check", str(tmp_path)], capture_output=True, text=True)
            if res.returncode != 0:
                errors.append(f"index.html 内联脚本[{idx}] 语法错误：{res.stderr.strip()[:200]}")
                return False
        finally:
            tmp_path.unlink(missing_ok=True)
    return True




def validate_p1_compare_and_supplements(
    doc_ids: set[int],
    articles_by_doc_seq: dict[int, dict[int, dict]],
    errors: list[str],
) -> dict[str, object]:
    """校验 P1 三体系差异对照库（100% 原文子串核验）与配套解读层（100% doc_id 绑定核验）。"""
    stats: dict[str, object] = {
        "compare_topics": 0,
        "compare_dimensions": 0,
        "compare_quotes_verified": 0,
        "supplements_items": 0,
        "supplements_bound_rate": 0.0,
    }
    for sp in (COMPARE_SCHEMA_PATH, SUPPLEMENTS_SCHEMA_PATH):
        if not sp.exists():
            errors.append(f"缺少 P1 Schema 文件：{sp.relative_to(PROJECT_ROOT)}")
        else:
            try:
                json.loads(sp.read_text(encoding="utf-8"))
            except Exception as exc:
                errors.append(f"{sp.relative_to(PROJECT_ROOT)} JSON 解析失败：{exc}")

    # 1. 差异对照库校验与 100% 原文子串核验
    if not COMPARE_DATA_PATH.exists():
        errors.append("缺少 data/standards_compare.json")
    else:
        cmp_obj = json.loads(COMPARE_DATA_PATH.read_text(encoding="utf-8"))
        topics = cmp_obj.get("topics") or []
        stats["compare_topics"] = len(topics)
        dim_cnt = 0
        quote_ok = 0
        valid_levels = {"实质差异", "表述差异", "趋同"}
        for t in topics:
            tid = t.get("topic_id", "<unknown>")
            for fw_k in ("CN", "INTL", "US"):
                cdid = (t.get("core_docs") or {}).get(fw_k)
                if cdid not in doc_ids:
                    errors.append(f"standards_compare[{tid}] core_docs.{fw_k}={cdid} 不存在")
            for dim in t.get("dimensions") or []:
                dim_cnt += 1
                did_lbl = dim.get("dim_id", "<dim>")
                if dim.get("divergence_level") not in valid_levels:
                    errors.append(f"standards_compare[{tid}.{did_lbl}] divergence_level 非法：{dim.get('divergence_level')}")
                for rk in ("cn_ref", "intl_ref", "us_ref"):
                    r = dim.get(rk) or {}
                    rdid = r.get("doc_id")
                    rseq = r.get("article_seq")
                    quote = (r.get("quote") or "").strip()
                    if rdid not in doc_ids:
                        errors.append(f"standards_compare[{tid}.{did_lbl}.{rk}] doc_id={rdid} 不存在")
                        continue
                    art = (articles_by_doc_seq.get(rdid) or {}).get(rseq)
                    if not art:
                        errors.append(f"standards_compare[{tid}.{did_lbl}.{rk}] doc_id={rdid} 缺少 seq={rseq}")
                        continue
                    hay = f"{art.get('heading') or ''} {art.get('text') or ''}"
                    if not quote or quote not in hay:
                        errors.append(f"standards_compare[{tid}.{did_lbl}.{rk}] 引文非原文真实子串：{quote[:40]}")
                    else:
                        quote_ok += 1
        stats["compare_dimensions"] = dim_cnt
        stats["compare_quotes_verified"] = quote_ok

    # 校验编译后的 site/data/standards_compare.js
    try:
        parse_js_json(
            SITE_DIR / "data" / "standards_compare.js",
            "window.__finlexCompareDataLoaded&&window.__finlexCompareDataLoaded(",
            ");",
        )
    except Exception as exc:
        errors.append(f"site/data/standards_compare.js 解析失败：{exc}")

    # 2. 配套解读层校验与 100% 绑定率核验
    if not SUPPLEMENTS_DATA_PATH.exists():
        errors.append("缺少 data/supplements.json")
    else:
        sup_obj = json.loads(SUPPLEMENTS_DATA_PATH.read_text(encoding="utf-8"))
        items = sup_obj.get("items") or []
        stats["supplements_items"] = len(items)
        bound_ok = 0
        for item in items:
            sid = item.get("id", "<sup?>")
            src_did = item.get("source_doc_id")
            if src_did not in doc_ids:
                errors.append(f"supplements[{sid}] source_doc_id={src_did} 不存在")
            bids = item.get("bound_doc_ids") or []
            if not bids:
                errors.append(f"supplements[{sid}] bound_doc_ids 为空")
            elif all(b in doc_ids for b in bids):
                bound_ok += 1
            else:
                bad = [b for b in bids if b not in doc_ids]
                errors.append(f"supplements[{sid}] 存在无效 bound_doc_ids：{bad}")
        stats["supplements_bound_rate"] = round(bound_ok * 100.0 / len(items), 1) if items else 0.0

    try:
        parse_js_json(
            SITE_DIR / "data" / "supplements.js",
            "window.__finlexSupplementsLoaded&&window.__finlexSupplementsLoaded(",
            ");",
        )
    except Exception as exc:
        errors.append(f"site/data/supplements.js 解析失败：{exc}")

    return stats


def parse_js_json(path: Path, prefix: str, suffix: str) -> object:
    raw = path.read_text(encoding="utf-8").strip()
    if not raw.startswith(prefix) or not raw.endswith(suffix):
        raise ValueError(f"{path.name} 封装格式不匹配")
    return json.loads(raw[len(prefix) : len(raw) - len(suffix)])


def main() -> int:
    errors: list[str] = []
    warnings: list[str] = []

    intl_schema_stats = validate_intl_data_packs(errors, warnings)

    if not SITE_DIR.exists():
        print("ERROR: 缺少 site/ 目录，请先运行 python3 scripts/build_site.py", file=sys.stderr)
        return 1

    for rel in REQUIRED_FILES:
        if not (SITE_DIR / rel).exists():
            errors.append(f"缺少必需文件：site/{rel}")

    if errors:
        for e in errors:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1

    # 校验 index.html 与 sw.js 已替换 __SHELL_VER__ 且未残留占位符
    index_html_text = (SITE_DIR / "index.html").read_text(encoding="utf-8")
    sw_text = (SITE_DIR / "sw.js").read_text(encoding="utf-8")
    if "__SHELL_VER__" in index_html_text:
        errors.append("site/index.html 存在未替换的 __SHELL_VER__ 占位符")
    if "__SHELL_VER__" in sw_text:
        errors.append("site/sw.js 存在未替换的 __SHELL_VER__ 占位符")
    if "<style>" in index_html_text:
        errors.append("site/index.html 仍包含内联 <style> 标签，CSS 抽离不完整")

    index_html_kb = round((SITE_DIR / "index.html").stat().st_size / 1024, 1)
    app_css_kb = round((SITE_DIR / "assets" / "app.css").stat().st_size / 1024, 1)
    index_js_kb = round((SITE_DIR / "data" / "index.js").stat().st_size / 1024, 1)
    link_pairs_kb = round((SITE_DIR / "data" / "link_pairs.js").stat().st_size / 1024, 1)

    if index_html_kb > MAX_INDEX_HTML_KB:
        errors.append(f"site/index.html 体积超预算（{index_html_kb} KB > {MAX_INDEX_HTML_KB} KB）")
    if index_js_kb > MAX_INDEX_JS_KB:
        errors.append(f"site/data/index.js 体积超预算（{index_js_kb} KB > {MAX_INDEX_JS_KB} KB）")

    # 校验 manifest.webmanifest JSON 合法性
    try:
        manifest = json.loads((SITE_DIR / "manifest.webmanifest").read_text(encoding="utf-8"))
        for k in ("name", "short_name", "start_url", "display", "icons"):
            if k not in manifest:
                errors.append(f"manifest.webmanifest 缺少字段：{k}")
    except Exception as exc:
        errors.append(f"manifest.webmanifest 解析失败：{exc}")

    # 校验 index.js（兼容 columnar_v1 与 packed_v1）
    index_data = parse_js_json(SITE_DIR / "data" / "index.js", "window.FINLEX_INDEX = ", ";")
    meta = index_data.get("meta", {})
    docs = hydrate_documents(index_data.get("documents", []), meta)
    links = hydrate_doc_links(index_data.get("doc_links", []), meta)
    home_news = index_data.get("home_news", [])
    doc_ids = {d["id"] for d in docs}

    cn_schema_docs = validate_cn_schema(docs, errors)

    # 校验 link_pairs.js 合法性
    try:
        lp_data = parse_js_json(
            SITE_DIR / "data" / "link_pairs.js",
            "window.__finlexLinkPairsLoaded&&window.__finlexLinkPairsLoaded(",
            ");",
        )
        if not isinstance(lp_data, dict) or not lp_data:
            errors.append("site/data/link_pairs.js 内容为空或格式非法")
    except Exception as exc:
        errors.append(f"site/data/link_pairs.js 解析失败：{exc}")

    # 校验首页动态 doc_query 全部可解析
    unresolved_news: list[str] = []
    for item in home_news:
        dq = (item.get("doc_query") or "").strip()
        if not dq:
            continue
        dq_low = dq.lower()
        matched = any(
            dq_low in (d.get("title") or "").lower()
            or dq_low in (d.get("display_title") or "").lower()
            or dq_low in (d.get("doc_no") or "").lower()
            for d in docs
        )
        if not matched:
            unresolved_news.append(dq)
    if unresolved_news:
        errors.append(f"首页动态存在无法解析的 doc_query：{unresolved_news}")

    # 校验每份文档的分片文件存在、案例摘要合规及正文无空条文/私用区乱码
    missing_shards = 0
    empty_articles = 0
    pua_hits = 0
    total_articles_verified = 0
    articles_by_doc_seq: dict[int, dict[int, dict]] = {}
    for d in docs:
        shard = SITE_DIR / "data" / "docs" / f"doc_{d['id']}.js"
        if not shard.exists():
            missing_shards += 1
        else:
            raw_doc = shard.read_text(encoding="utf-8")
            m_doc = re.search(r"window\.__finlexDocLoaded\(\d+,(\{.*\})\);", raw_doc, re.S)
            if m_doc:
                dj = json.loads(m_doc.group(1))
                arts = dj.get("articles") or []
                total_articles_verified += len(arts)
                articles_by_doc_seq[d["id"]] = {int(a.get("seq", 0)): a for a in arts}
                for art in arts:
                    txt = (art.get("text") or "").strip()
                    if not txt:
                        empty_articles += 1
                    if PUA_RE.search(txt):
                        pua_hits += 1
        if d.get("doc_type") == "case":
            if not d.get("is_case"):
                errors.append(f"案例 doc_id={d['id']} 缺少 is_case=true 标识")
            if len((d.get("summary") or "").strip()) < 20:
                warnings.append(f"案例 doc_id={d['id']} 摘要少于 20 字")
    if missing_shards:
        errors.append(f"缺少 {missing_shards} 份文档分片文件（site/data/docs/doc_*.js）")
    if empty_articles:
        errors.append(f"检测到 {empty_articles} 条空白条文正文")
    if pua_hits:
        errors.append(f"检测到 {pua_hits} 条含私用区乱码（PUA）的条文正文")

    expected_arts = int(meta.get("article_count", 0))
    if expected_arts and total_articles_verified != expected_arts:
        errors.append(f"文档分片条文总数（{total_articles_verified}）与 meta.article_count（{expected_arts}）不一致")

    # 校验悬空关联边与图谱连通性/跨体系映射巡检
    dangling = sum(1 for e in links if e["from_doc_id"] not in doc_ids or e["to_doc_id"] not in doc_ids)
    if dangling:
        errors.append(f"检测到 {dangling} 条悬空关联边")

    deg: dict[int, int] = {did: 0 for did in doc_ids}
    intl_map_deg: dict[int, int] = {did: 0 for did in doc_ids}
    for e in links:
        f_id, t_id = e["from_doc_id"], e["to_doc_id"]
        if f_id in deg:
            deg[f_id] += 1
        if t_id in deg:
            deg[t_id] += 1
        if e.get("rel_kind") == "intl_mapping":
            if f_id in intl_map_deg:
                intl_map_deg[f_id] += 1
            if t_id in intl_map_deg:
                intl_map_deg[t_id] += 1
    isolated_docs = sum(1 for did in doc_ids if deg[did] == 0)
    connected_docs = len(doc_ids) - isolated_docs
    unmapped_intl_us_standards = sum(
        1
        for d in docs
        if d.get("framework") in ("INTL", "US")
        and d.get("doc_type") == "standard"
        and intl_map_deg.get(d["id"], 0) == 0
    )

    # 校验 16 桶 VLQ 倒排索引（data/idx/idx_0..f.js）
    idx_shards = meta.get("idx_shards", [])
    idx_doc_ids = meta.get("idx_doc_ids", [])
    max_idx_kb = 0.0
    total_idx_terms = 0
    idx_scan_paths: list[Path] = []
    if len(idx_shards) != 16:
        errors.append(f"VLQ 倒排索引分桶数应为 16，当前为 {len(idx_shards)}")
    if len(idx_doc_ids) != len(docs):
        errors.append(f"meta.idx_doc_ids 长度（{len(idx_doc_ids)}）与文档数（{len(docs)}）不一致")
    for sh in idx_shards:
        fpath = SITE_DIR / "data" / sh["file"]
        if not fpath.exists():
            errors.append(f"缺少 VLQ 索引分桶：site/data/{sh['file']}")
            continue
        idx_scan_paths.append(fpath)
        kb = round(fpath.stat().st_size / 1024, 1)
        if kb > max_idx_kb:
            max_idx_kb = kb
        if kb > MAX_IDX_SHARD_KB:
            errors.append(f"VLQ 索引分桶超预算（{kb} KB > {MAX_IDX_SHARD_KB} KB）：{sh['file']}")
        prefix = f'window.__finlexIdxShardLoaded&&window.__finlexIdxShardLoaded("{sh["id"]}",'
        try:
            bmap = parse_js_json(fpath, prefix, ");")
        except Exception as exc:
            errors.append(f"VLQ 索引分桶解析失败：{sh['file']} ({exc})")
            continue
        if not isinstance(bmap, dict) or not bmap:
            errors.append(f"VLQ 索引分桶为空或格式非法：{sh['file']}")
            continue
        total_idx_terms += len(bmap)
        # 抽检每桶前 30 个词项的 VLQ 解码正确性
        for term, enc in list(bmap.items())[:30]:
            try:
                postings = decode_vlq_postings(enc)
                if not postings:
                    errors.append(f"VLQ 解码结果为空：{sh['file']} term={term}")
                    break
                for doc_i, cnt in postings:
                    if doc_i < 0 or doc_i >= len(idx_doc_ids) or cnt <= 0:
                        errors.append(f"VLQ 解码索引越界：{sh['file']} term={term} ({doc_i}, {cnt})")
                        break
            except Exception as exc:
                errors.append(f"VLQ 解码异常：{sh['file']} term={term} ({exc})")
                break

    # P1 三体系差异对照库与配套解读层校验
    p1_stats = validate_p1_compare_and_supplements(doc_ids, articles_by_doc_seq, errors)

    # Node.js 语法校验
    node_syntax_checked = check_node_syntax(errors)

    # 隐私扫描（HTML / CSS / manifest / sw / index.js / link_pairs.js / 全部分桶与文档分片）
    privacy_leaks = 0
    scan_targets = [
        SITE_DIR / "index.html",
        SITE_DIR / "assets" / "app.css",
        SITE_DIR / "assets" / "compare.js",
        SITE_DIR / "manifest.webmanifest",
        SITE_DIR / "sw.js",
        SITE_DIR / "data" / "index.js",
        SITE_DIR / "data" / "link_pairs.js",
        SITE_DIR / "data" / "standards_compare.js",
        SITE_DIR / "data" / "supplements.js",
        *idx_scan_paths,
        *sorted((SITE_DIR / "data" / "docs").glob("doc_*.js")),
    ]
    for path in scan_targets:
        text = path.read_text(encoding="utf-8")
        hits = LOCAL_PATH_RE.findall(text)
        if hits:
            privacy_leaks += len(hits)
            errors.append(f"隐私红线违规：{path.relative_to(PROJECT_ROOT)} 含本机路径 {hits[:2]}")

    # 8. 静态 UI 去 AI 味与克制设计门禁
    ui_err_start = len(errors)
    css_text = (SITE_DIR / "assets" / "app.css").read_text(encoding="utf-8")
    for tok in ("--fs-2xs", "--fs-xs", "--fs-sm", "--fs-base", "--fs-md", "--fs-lg", "--fs-xl", "--fs-2xl"):
        if tok not in css_text:
            errors.append(f"UI 门禁失败：assets/app.css 缺少字号令牌 {tok}")
    css_no_root = re.sub(r":root\s*\{[^}]*\}", "", css_text, flags=re.DOTALL)
    raw_fs = re.findall(r"font-size:\s*\d+(?:\.\d+)?px", css_no_root)
    if raw_fs:
        errors.append(f"UI 门禁失败：assets/app.css 在 :root 外仍有裸 px 字号：{raw_fs[:5]}")
    thick_bl = re.findall(r"border-left:\s*[3-9]\d*px", css_text)
    if thick_bl:
        errors.append(f"UI 门禁失败：assets/app.css 存在 >=3px 粗左边框：{thick_bl[:5]}")
    for req_css in ("body::before", "bg-light.webp", "bg-dark.webp", "@media print", "nth-child(even)", "overflow-x: auto"):
        if req_css not in css_text:
            errors.append(f"UI 门禁失败：assets/app.css 缺少 `{req_css}`")
    if "animate-pulse" in css_text or "animate-pulse" in index_html_text:
        errors.append("UI 门禁失败：检测到禁止的 animate-pulse")
    if "brand-mark.png" not in index_html_text:
        errors.append("UI 门禁失败：index.html 缺少 brand-mark.png")
    if re.search(r"https?://(cdn\.|unpkg\.com|fonts\.googleapis\.com|cdnjs\.cloudflare\.com)", index_html_text):
        errors.append("UI 门禁失败：index.html 存在外部 CDN 链接")
    static_html = re.sub(r"<script[\s\S]*?</script>", "", index_html_text, flags=re.IGNORECASE)
    emoji_hits = re.findall(r"[\U0001F300-\U0001FAFF]", static_html)
    if emoji_hits:
        errors.append(f"UI 门禁失败：静态 HTML 存在装饰性 emoji：{emoji_hits[:5]}")
    ui_anti_slop = "PASS" if len(errors) == ui_err_start else "FAIL"

    summary = {
        "site_dir": "site/",
        "ui_anti_slop": ui_anti_slop,
        "intl_schema_packs": intl_schema_stats["packs"],
        "intl_schema_docs": intl_schema_stats["docs"],
        "cn_schema_docs": cn_schema_docs,
        "documents": len(docs),
        "connected_docs": connected_docs,
        "isolated_docs": isolated_docs,
        "unmapped_intl_us_standards": unmapped_intl_us_standards,
        "articles_verified": total_articles_verified,
        "idx_shards": len(idx_shards),
        "idx_terms": total_idx_terms,
        "idx_max_shard_kb": max_idx_kb,
        "index_html_kb": index_html_kb,
        "app_css_kb": app_css_kb,
        "index_js_kb": index_js_kb,
        "link_pairs_kb": link_pairs_kb,
        "doc_links": len(links),
        "missing_shards": missing_shards,
        "dangling_links": dangling,
        "empty_articles": empty_articles,
        "pua_hits": pua_hits,
        "unresolved_news": len(unresolved_news),
        "compare_topics": p1_stats["compare_topics"],
        "compare_dimensions": p1_stats["compare_dimensions"],
        "compare_quotes_verified": p1_stats["compare_quotes_verified"],
        "supplements_items": p1_stats["supplements_items"],
        "supplements_bound_rate": p1_stats["supplements_bound_rate"],
        "node_syntax_checked": node_syntax_checked,
        "privacy_leaks": privacy_leaks,
        "errors": len(errors),
        "warnings": len(warnings),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for w in warnings:
        print(f"WARNING: {w}", file=sys.stderr)
    for e in errors:
        print(f"ERROR: {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
