#!/usr/bin/env node
/**
 * FinLex 端到端静态冒烟测试（零第三方依赖，Node 18+）
 *
 * 校验内容：
 * 1. DOM 契约：外置 assets/app.css、零内联 <style>、SVG Sprite、#siteNavDock、#readerStickyBar、sw.js 版本号；
 * 2. index.js 列式 documents（columnar_v1）与紧凑 doc_links（packed_v1）水合后条数与零悬空边；
 * 3. link_pairs.js 懒加载水合后条文对照成功挂载；
 * 4. 16 桶 VLQ 倒排索引解码与高频财税审查询（CAS14 / IFRS 15 / ASC 606 / 增值税 / 收入）命中验证。
 */

import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SITE_DIR = path.resolve(__dirname, "..", "site");

function readUtf8(relPath) {
  return fs.readFileSync(path.join(SITE_DIR, relPath), "utf8");
}

// 1. DOM 与静态壳契约检查
const html = readUtf8("index.html");
const css = readUtf8("assets/app.css");
const sw = readUtf8("sw.js");

assert.ok(/<link\s+rel="stylesheet"\s+href="\.\/assets\/app\.css\?v=[a-f0-9]{8}"\s*\/?>/.test(html), "index.html 缺少带版本号的 assets/app.css 引用");
assert.ok(!/<style[\s>]/.test(html), "index.html 不应包含内联 <style>");
assert.ok(!html.includes("__SHELL_VER__"), "index.html 存在未替换的 __SHELL_VER__");
assert.ok(!sw.includes("__SHELL_VER__"), "sw.js 存在未替换的 __SHELL_VER__");
assert.ok(sw.includes("./assets/app.css?v="), "sw.js 未预缓存带版本号的 assets/app.css");
assert.ok(sw.includes("./assets/compare.js?v="), "sw.js 未预缓存带版本号的 assets/compare.js");
assert.ok(html.includes('id="compareModeBtn"') && html.includes('id="compareScroll"'), "index.html 缺少三体系差异对照台入口与容器");
assert.ok(html.includes('id="siteNavDock"'), "index.html 缺少 #siteNavDock");
assert.ok(html.includes('id="readerStickyBar"'), "index.html 缺少 #readerStickyBar");
assert.ok(html.includes('id="ico-pin"'), "index.html 缺少单色 SVG Sprite (#ico-pin)");
assert.ok(css.includes(".reader-sticky-bar") && css.includes(".site-nav-dock"), "assets/app.css 缺少 P0 新增样式类");

// 2. 在隔离 VM 中加载 index.js 与 link_pairs.js
const sandbox = { window: {} };
vm.createContext(sandbox);
vm.runInContext(readUtf8("data/index.js"), sandbox);

const DATA = sandbox.window.FINLEX_INDEX;
assert.ok(DATA && DATA.meta, "FINLEX_INDEX 加载失败");
assert.equal(DATA.meta.documents_format, "columnar_v1", "documents_format 应为 columnar_v1");
assert.equal(DATA.meta.doc_links_format, "packed_v1", "doc_links_format 应为 packed_v1");

const cols = DATA.documents.cols;
const docs = DATA.documents.rows.map((row) => {
  const obj = {};
  for (let i = 0; i < cols.length; i++) obj[cols[i]] = row[i];
  obj.is_case = Boolean(obj.is_case);
  return obj;
});
const docById = new Map(docs.map((d) => [d.id, d]));
assert.equal(docs.length, DATA.meta.document_count, "水合后文档数与 meta 不一致");
assert.ok(docs.length >= 480, `文档总数异常偏低: ${docs.length}`);

const links = DATA.doc_links.map((arr) => ({
  id: arr[0],
  from_doc_id: arr[1],
  to_doc_id: arr[2],
  rel_kind: arr[3],
  strength: arr[4],
  score: arr[5],
  tier: arr[6],
  count: arr[7],
  pairs: [],
}));
assert.equal(links.length, DATA.meta.doc_link_count, "水合后关联边数与 meta 不一致");
for (const e of links) {
  assert.ok(docById.has(e.from_doc_id) && docById.has(e.to_doc_id), `存在悬空关联边: ${e.id}`);
}

// 3. 验证 link_pairs.js 懒加载水合
let pairsMapLoaded = null;
sandbox.window.__finlexLinkPairsLoaded = (pm) => {
  pairsMapLoaded = pm;
};
vm.runInContext(readUtf8("data/link_pairs.js"), sandbox);
assert.ok(pairsMapLoaded && Object.keys(pairsMapLoaded).length > 1000, "link_pairs.js 载荷过小或未触发回调");
let attachedPairsEdges = 0;
for (const e of links) {
  if (pairsMapLoaded[e.id] && pairsMapLoaded[e.id].length > 0) attachedPairsEdges += 1;
}
assert.ok(attachedPairsEdges > 1000, `成功挂载 pairs 的边数偏低: ${attachedPairsEdges}`);

// 4. 验证 16 桶 VLQ 倒排索引解码与核心查询
const idxBuckets = {};
sandbox.window.__finlexIdxShardLoaded = (bid, bmap) => {
  idxBuckets[bid] = bmap;
};
assert.equal(DATA.meta.idx_shards.length, 16, "VLQ 倒排索引分桶数应为 16");
for (const sh of DATA.meta.idx_shards) {
  vm.runInContext(readUtf8(`data/${sh.file}`), sandbox);
}
assert.equal(Object.keys(idxBuckets).length, 16, "16 桶回调未全部触发");

const VLQ_ALPHA = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
const VLQ_REV = Object.fromEntries([...VLQ_ALPHA].map((c, i) => [c, i]));

function decodeVlq(str) {
  const out = [];
  let i = 0;
  let prev = 0;
  while (i < str.length) {
    let shift = 0, delta = 0, b = 0;
    do {
      b = VLQ_REV[str[i++]];
      delta |= (b & 31) << shift;
      shift += 5;
    } while (b & 32);
    prev += delta;
    shift = 0;
    let cnt = 0;
    do {
      b = VLQ_REV[str[i++]];
      cnt |= (b & 31) << shift;
      shift += 5;
    } while (b & 32);
    out.push([prev, cnt]);
  }
  return out;
}

function extractTerms(q) {
  const out = [];
  const seen = new Set();
  const re = /[\u4e00-\u9fff]+|[a-z0-9]+/g;
  let m;
  while ((m = re.exec(q.toLowerCase())) !== null) {
    const seg = m[0];
    if (seg.charCodeAt(0) > 127) {
      if (seg.length === 1) {
        if (!seen.has(seg)) { seen.add(seg); out.push(seg); }
      } else {
        for (let j = 0; j < seg.length - 1; j++) {
          const bg = seg.slice(j, j + 2);
          if (!seen.has(bg)) { seen.add(bg); out.push(bg); }
        }
      }
    } else if (seg.length >= 2) {
      if (!seen.has(seg)) { seen.add(seg); out.push(seg); }
    }
  }
  return out;
}

function queryIdx(q) {
  const terms = extractTerms(q);
  let intersect = null;
  for (const t of terms) {
    const bid = (t.charCodeAt(0) & 15).toString(16);
    const enc = idxBuckets[bid]?.[t];
    if (!enc) return [];
    const ids = new Set(decodeVlq(enc).map(([di]) => DATA.meta.idx_doc_ids[di]));
    intersect = intersect === null ? ids : new Set([...intersect].filter((x) => ids.has(x)));
  }
  return intersect ? [...intersect] : [];
}

const probeQueries = ["增值税", "收入", "ifrs 15", "asc 606", "audit"];
const probeStats = {};
for (const q of probeQueries) {
  const hits = queryIdx(q);
  assert.ok(hits.length > 0, `VLQ 倒排检索未命中预期高频词: ${q}`);
  probeStats[q] = hits.length;
}

// 5. 验证 P1 三体系差异对照台、配套解读层与 Markdown / UTF-8 BOM CSV 导出
let comparePayload = null;
let supplementsPayload = null;
sandbox.window.__finlexCompareDataLoaded = (p) => { comparePayload = p; };
sandbox.window.__finlexSupplementsLoaded = (p) => { supplementsPayload = p; };
vm.runInContext(readUtf8("data/standards_compare.js"), sandbox);
vm.runInContext(readUtf8("data/supplements.js"), sandbox);
vm.runInContext(readUtf8("assets/compare.js"), sandbox);

assert.ok(comparePayload && comparePayload.topics.length >= 8, "standards_compare.js 专题数不足 8");
assert.ok(supplementsPayload && supplementsPayload.items.length >= 40, "supplements.js 配套解读条目偏少");
assert.ok(sandbox.window.FinlexCompareWorkbench, "FinlexCompareWorkbench 未正确导出");

const docByIdObj = Object.fromEntries(docs.map((d) => [d.id, d]));
const supByDoc = {};
for (const item of supplementsPayload.items) {
  for (const did of item.bound_doc_ids) {
    if (!supByDoc[did]) supByDoc[did] = [];
    supByDoc[did].push(item);
  }
}
const mdSample = sandbox.window.FinlexCompareWorkbench.buildMarkdownMemo(comparePayload.topics[0], docByIdObj, supByDoc);
assert.ok(mdSample.includes(comparePayload.topics[0].title) && mdSample.includes("规范依据索引"), "Markdown 对比备忘录内容不完整");
const csvSample = sandbox.window.FinlexCompareWorkbench.buildCsvTable(comparePayload.topics, false);
assert.ok(csvSample.startsWith("\uFEFF"), "导出的 CSV 缺少 UTF-8 BOM");
const csvRows = csvSample.trim().split(/\r?\n/);
const totalDims = comparePayload.topics.reduce((acc, t) => acc + t.dimensions.length, 0);
assert.equal(csvRows.length, totalDims + 1, "CSV 行数与差异维度总数不匹配");

// 7. P2 回归验证：浅/深双主题、体系与缩写速查抽屉、移动端滑动切面板、US GAAP & PCAOB 扩容
const htmlSrc = readUtf8("index.html");
const cssSrc = readUtf8("assets/app.css");
assert.ok(htmlSrc.includes('id="themeToggleBtn"') && htmlSrc.includes("finlex_theme_v1"), "缺少双主题切换按钮或持久化键");
assert.ok(cssSrc.includes('[data-theme="dark"]') && cssSrc.includes("--accent:"), "app.css 缺少深色主题变量或 --accent 定义");
assert.ok(htmlSrc.includes('id="glossaryToggleBtn"') && htmlSrc.includes('id="glossaryDrawer"') && htmlSrc.includes("toggleGlossaryPopover"), "缺少体系与缩写速查抽屉或 ? 气泡逻辑");
assert.ok(htmlSrc.includes("initMobileSwipeNavigation"), "缺少移动端左右滑动手势切换函数");

const p2DeepTargets = [
  "CON 8", "ASC 205", "ASC 210", "ASC 220", "ASC 230", "ASC 250",
  "ASC 260", "ASC 280", "ASC 320", "ASC 321", "ASC 323", "ASC 820",
  "PCAOB AS 1000", "PCAOB QC 1000", "PCAOB AS 2110", "PCAOB AS 2201",
  "PCAOB AS 2301", "PCAOB AS 2401", "PCAOB AS 3101",
];
let p2DeepVerified = 0;
for (const code of p2DeepTargets) {
  const match = docs.find((d) => d.doc_no === code || (d.title || "").startsWith(code + " ") || (d.short_title || "").startsWith(code));
  assert.ok(match, `P2 扩容目标准则未在索引中找到: ${code}`);
  assert.ok((match.article_count || 0) >= 5, `P2 扩容目标准则条文数不足 5: ${code} (${match.article_count})`);
  p2DeepVerified += 1;
}

console.log(JSON.stringify({
  status: "PASS",
  documents: docs.length,
  doc_links: links.length,
  attached_pairs_edges: attachedPairsEdges,
  idx_buckets_loaded: Object.keys(idxBuckets).length,
  compare_topics: comparePayload.topics.length,
  compare_dimensions: totalDims,
  supplements_items: supplementsPayload.items.length,
  csv_has_utf8_bom: true,
  p2_deep_standards_verified: p2DeepVerified,
  probe_hits: probeStats,
}, null, 2));
