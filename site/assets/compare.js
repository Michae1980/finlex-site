/* FinLex 三体系核心准则差异对照台（懒加载独立模块，兼容 file:// 离线） */
(function (global) {
  "use strict";

  const LEVEL_META = {
    "实质差异": { cls: "cmp-lv-sub", short: "实质差异" },
    "表述差异": { cls: "cmp-lv-phr", short: "表述差异" },
    "趋同": { cls: "cmp-lv-con", short: "趋同" },
  };

  const SUP_KIND_LABELS = {
    esma_case: "ESMA 案例",
    mof_qa: "财政部问答",
    audit_qa: "审计问答",
    big4_guide: "四大实务指南",
    ifric_agenda: "IFRIC 议程决议",
  };

  function esc(str) {
    return String(str == null ? "" : str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function csvCell(val) {
    const s = String(val == null ? "" : val).replace(/\r?\n/g, " ");
    return `"${s.replace(/"/g, '""')}"`;
  }

  function buildMarkdownMemo(topic, docById, supplementsByDocId) {
    const lines = [];
    const today = new Date().toISOString().slice(0, 10);
    lines.push(`# ${topic.title} — 三体系准则差异对比备忘录`);
    lines.push("");
    lines.push(`- 准则对照范围：${topic.badge}`);
    lines.push(`- 导出日期：${today}（来源：财税法规通 FinLex）`);
    lines.push(`- 专题概述：${topic.summary}`);
    lines.push("");

    const subCnt = topic.dimensions.filter((d) => d.divergence_level === "实质差异").length;
    const phrCnt = topic.dimensions.filter((d) => d.divergence_level === "表述差异").length;
    const conCnt = topic.dimensions.filter((d) => d.divergence_level === "趋同").length;
    lines.push(`## 一、差异密度概览`);
    lines.push("");
    lines.push(`共评估 **${topic.dimensions.length}** 个核心维度：实质差异 **${subCnt}** 项、表述差异 **${phrCnt}** 项、趋同 **${conCnt}** 项。`);
    lines.push("");
    lines.push(`| 维度 | 核心议题 | 差异评级 | 实务影响摘要 |`);
    lines.push(`| :--- | :--- | :--- | :--- |`);
    topic.dimensions.forEach((dim) => {
      lines.push(`| ${dim.dimension} | ${dim.aspect} | **${dim.divergence_level}** | ${dim.practical_impact} |`);
    });
    lines.push("");

    lines.push(`## 二、逐维度三方条文对照`);
    lines.push("");
    const citedDocIds = new Set([topic.core_docs.CN, topic.core_docs.INTL, topic.core_docs.US]);
    topic.dimensions.forEach((dim, idx) => {
      lines.push(`### ${idx + 1}. [${dim.dimension}] ${dim.aspect}（${dim.divergence_level}）`);
      lines.push("");
      lines.push(`- **实务影响**：${dim.practical_impact}`);
      [
        ["中国准则（CN）", dim.cn_ref],
        ["国际准则（IFRS / OECD）", dim.intl_ref],
        ["美国准则（US GAAP / IRC）", dim.us_ref],
      ].forEach(([fwName, r]) => {
        citedDocIds.add(r.doc_id);
        lines.push(`- **${fwName} · ${r.label}**：${r.summary}`);
        lines.push(`  > 原文摘录：「${r.quote}」`);
      });
      lines.push("");
    });

    const relatedSups = [];
    const seenSup = new Set();
    citedDocIds.forEach((did) => {
      ((supplementsByDocId && supplementsByDocId[did]) || []).forEach((s) => {
        if (!seenSup.has(s.id)) {
          seenSup.add(s.id);
          relatedSups.push(s);
        }
      });
    });

    if (relatedSups.length) {
      lines.push(`## 三、配套实务解读与执法案例（Supplements）`);
      lines.push("");
      relatedSups.slice(0, 12).forEach((s) => {
        lines.push(`- [${SUP_KIND_LABELS[s.kind] || s.kind}] **${s.title}**（${s.issuer}）`);
      });
      lines.push("");
    }

    lines.push(`## 四、规范依据索引`);
    lines.push("");
    Array.from(citedDocIds).forEach((did) => {
      const d = docById && docById[did];
      if (d) {
        lines.push(`- 《${d.title}》（${d.doc_no || "待核实"}，${d.issuer || ""}，生效：${d.effective_date || "待核实"}）`);
      }
    });
    lines.push("");
    return lines.join("\n");
  }

  function buildCsvTable(topics, onlySubstantive) {
    const header = [
      "专题",
      "准则对照",
      "维度",
      "核心议题",
      "差异评级",
      "实务影响摘要",
      "中国准则依据",
      "中国准则要点",
      "中国原文摘录",
      "国际准则依据",
      "国际准则要点",
      "国际原文摘录",
      "美国准则依据",
      "美国准则要点",
      "美国原文摘录",
    ];
    const rows = [header.map(csvCell).join(",")];
    (topics || []).forEach((topic) => {
      (topic.dimensions || []).forEach((dim) => {
        if (onlySubstantive && dim.divergence_level !== "实质差异") return;
        rows.push(
          [
            topic.title,
            topic.badge,
            dim.dimension,
            dim.aspect,
            dim.divergence_level,
            dim.practical_impact,
            dim.cn_ref.label,
            dim.cn_ref.summary,
            dim.cn_ref.quote,
            dim.intl_ref.label,
            dim.intl_ref.summary,
            dim.intl_ref.quote,
            dim.us_ref.label,
            dim.us_ref.summary,
            dim.us_ref.quote,
          ]
            .map(csvCell)
            .join(",")
        );
      });
    });
    return "\uFEFF" + rows.join("\r\n") + "\r\n";
  }

  function triggerDownload(filename, content, mimeType) {
    const blob = new Blob([content], { type: mimeType });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  const uiState = {
    activeTopicId: null,
    onlySubstantive: false,
    layoutMode: "card", // "card" | "table"
    expandedDimIds: new Set(),
  };

  function render(container, ctx) {
    if (!container) return;
    const compareData = ctx.compareData;
    const topics = (compareData && Array.isArray(compareData.topics)) ? compareData.topics : [];
    if (!topics.length) {
      container.innerHTML = `<div class="empty-state" style="min-height:240px;">正在加载三体系准则差异对照库...</div>`;
      return;
    }

    if (!uiState.activeTopicId || !topics.some((t) => t.topic_id === uiState.activeTopicId)) {
      uiState.activeTopicId = (ctx.initialTopicId && topics.some((t) => t.topic_id === ctx.initialTopicId))
        ? ctx.initialTopicId
        : topics[0].topic_id;
    }
    const activeTopic = topics.find((t) => t.topic_id === uiState.activeTopicId) || topics[0];
    const dimsAll = activeTopic.dimensions || [];
    const dimsShown = uiState.onlySubstantive
      ? dimsAll.filter((d) => d.divergence_level === "实质差异")
      : dimsAll;

    const totalSub = dimsAll.filter((d) => d.divergence_level === "实质差异").length;
    const totalPhr = dimsAll.filter((d) => d.divergence_level === "表述差异").length;
    const totalCon = dimsAll.filter((d) => d.divergence_level === "趋同").length;

    const railHtml = topics
      .map((t) => {
        const sub = (t.dimensions || []).filter((d) => d.divergence_level === "实质差异").length;
        const activeCls = t.topic_id === activeTopic.topic_id ? " active" : "";
        return `
          <button type="button" class="cmp-rail-item${activeCls}" data-cmp-topic="${esc(t.topic_id)}">
            <div class="cmp-rail-top">
              <span class="cmp-rail-title">${esc(t.title)}</span>
              ${sub > 0 ? `<span class="cmp-lv-pill cmp-lv-sub">实质 ${sub}</span>` : `<span class="cmp-lv-pill cmp-lv-con">趋同</span>`}
            </div>
            <div class="cmp-rail-badge">${esc(t.badge)}</div>
          </button>
        `;
      })
      .join("");

    const renderThreeCols = (dim) => {
      const cols = [
        { fw: "CN", title: "中国准则（CN）", cls: "fw-badge-cn", ref: dim.cn_ref },
        { fw: "INTL", title: "国际准则（INTL）", cls: "fw-badge-intl", ref: dim.intl_ref },
        { fw: "US", title: "美国准则（US）", cls: "fw-badge-us", ref: dim.us_ref },
      ];
      return `
        <div class="cmp-drawer">
          <div class="cmp-grid-3">
            ${cols
              .map((c) => {
                const r = c.ref;
                const sups = ((ctx.supplementsByDocId && ctx.supplementsByDocId[r.doc_id]) || []).slice(0, 3);
                const supHtml = sups.length
                  ? `<div class="cmp-col-sups">
                      <span class="cmp-col-sups-lbl">配套实务/案例：</span>
                      ${sups
                        .map(
                          (s) =>
                            `<button type="button" class="sup-pill" data-cmp-jump-doc="${s.source_doc_id}" title="${esc(s.title)}">${esc(SUP_KIND_LABELS[s.kind] || s.kind)} · ${esc(s.title.slice(0, 22))}${s.title.length > 22 ? "…" : ""}</button>`
                        )
                        .join("")}
                    </div>`
                  : "";
                return `
                  <div class="cmp-col">
                    <div class="cmp-col-head">
                      <span class="pill ${c.cls}">${esc(c.title)}</span>
                      <button type="button" class="mini-btn primary" data-cmp-jump-art="${r.doc_id}:${r.article_seq}" title="跳转主阅读器精准定位该条款">${esc(r.label)} ↗</button>
                    </div>
                    <div class="cmp-col-summary">${esc(r.summary)}</div>
                    <blockquote class="cmp-quote">“${esc(r.quote)}”</blockquote>
                    ${supHtml}
                  </div>
                `;
              })
              .join("")}
          </div>
        </div>
      `;
    };

    let bodyHtml = "";
    if (!dimsShown.length) {
      bodyHtml = `<div class="empty-state" style="min-height:160px;">当前专题下无实质差异项，可关闭「仅看实质差异」查看全部维度。</div>`;
    } else if (uiState.layoutMode === "table") {
      bodyHtml = `
        <div class="cmp-table-wrap">
          <table class="cmp-table">
            <thead>
              <tr>
                <th style="width:74px;">维度</th>
                <th style="width:22%;">核心议题</th>
                <th style="width:88px;">差异评级</th>
                <th>实务影响与三方要点（点击整行展开三栏原文抽屉）</th>
              </tr>
            </thead>
            <tbody>
              ${dimsShown
                .map((dim) => {
                  const lm = LEVEL_META[dim.divergence_level] || LEVEL_META["趋同"];
                  const isOpen = uiState.expandedDimIds.has(dim.dim_id);
                  return `
                    <tr class="cmp-tr${isOpen ? " expanded" : ""}" data-cmp-toggle-dim="${esc(dim.dim_id)}">
                      <td><span class="chip">${esc(dim.dimension)}</span></td>
                      <td><strong>${esc(dim.aspect)}</strong></td>
                      <td><span class="cmp-lv-pill ${lm.cls}">${esc(lm.short)}</span></td>
                      <td>
                        <div>${esc(dim.practical_impact)}</div>
                        <div class="cmp-tr-refs">
                          <span>CN: ${esc(dim.cn_ref.label)}</span> ·
                          <span>INTL: ${esc(dim.intl_ref.label)}</span> ·
                          <span>US: ${esc(dim.us_ref.label)}</span>
                        </div>
                      </td>
                    </tr>
                    ${isOpen ? `<tr class="cmp-tr-drawer"><td colspan="4">${renderThreeCols(dim)}</td></tr>` : ""}
                  `;
                })
                .join("")}
            </tbody>
          </table>
        </div>
      `;
    } else {
      bodyHtml = `<div class="cmp-cards">${dimsShown
        .map((dim) => {
          const lm = LEVEL_META[dim.divergence_level] || LEVEL_META["趋同"];
          const isOpen = uiState.expandedDimIds.has(dim.dim_id);
          return `
            <article class="cmp-card${isOpen ? " expanded" : ""}">
              <div class="cmp-card-head" data-cmp-toggle-dim="${esc(dim.dim_id)}">
                <div class="cmp-card-title-row">
                  <span class="chip">${esc(dim.dimension)}</span>
                  <h3 class="cmp-card-title">${esc(dim.aspect)}</h3>
                  <span class="cmp-lv-pill ${lm.cls}">${esc(lm.short)}</span>
                </div>
                <div class="cmp-card-impact">${esc(dim.practical_impact)}</div>
                <div class="cmp-card-foot">
                  <span>${esc(dim.cn_ref.label)} · ${esc(dim.intl_ref.label)} · ${esc(dim.us_ref.label)}</span>
                  <span class="cmp-expand-hint">${isOpen ? "收起三栏原文 ▲" : "展开三栏原文与案例 ▼"}</span>
                </div>
              </div>
              ${isOpen ? renderThreeCols(dim) : ""}
            </article>
          `;
        })
        .join("")}</div>`;
    }

    container.innerHTML = `
      <div class="cmp-layout">
        <aside class="cmp-rail" aria-label="三体系差异专题目录">
          <div class="cmp-rail-header">
            <strong>三体系准则差异专题</strong>
            <span class="chip">${topics.length} 专题</span>
          </div>
          <div class="cmp-rail-list">${railHtml}</div>
        </aside>
        <section class="cmp-main">
          <div class="cmp-hero">
            <div class="cmp-hero-top">
              <div>
                <h2 class="cmp-hero-title">${esc(activeTopic.title)}</h2>
                <div class="cmp-hero-badge">${esc(activeTopic.badge)}</div>
              </div>
              <div class="cmp-hero-jumps">
                <button type="button" class="mini-btn" data-cmp-jump-doc="${activeTopic.core_docs.CN}">中国原文 ↗</button>
                <button type="button" class="mini-btn" data-cmp-jump-doc="${activeTopic.core_docs.INTL}">国际原文 ↗</button>
                <button type="button" class="mini-btn" data-cmp-jump-doc="${activeTopic.core_docs.US}">美国原文 ↗</button>
              </div>
            </div>
            <p class="cmp-hero-summary">${esc(activeTopic.summary)}</p>
            <div class="cmp-toolbar">
              <div class="cmp-stats">
                <span class="cmp-lv-pill cmp-lv-sub">实质差异 ${totalSub}</span>
                <span class="cmp-lv-pill cmp-lv-phr">表述差异 ${totalPhr}</span>
                <span class="cmp-lv-pill cmp-lv-con">趋同 ${totalCon}</span>
              </div>
              <div class="cmp-actions">
                <label class="cmp-chk"><input type="checkbox" id="cmpOnlySubChk" ${uiState.onlySubstantive ? "checked" : ""} /> 仅看实质差异</label>
                <button type="button" class="mini-btn ${uiState.layoutMode === "card" ? "primary" : ""}" data-cmp-layout="card">卡片</button>
                <button type="button" class="mini-btn ${uiState.layoutMode === "table" ? "primary" : ""}" data-cmp-layout="table">紧凑表</button>
                <button type="button" class="mini-btn" id="cmpExpandAllBtn">${uiState.expandedDimIds.size >= dimsShown.length && dimsShown.length > 0 ? "全部收起" : "展开全部"}</button>
                <button type="button" class="mini-btn primary" id="cmpExportMdBtn">导出备忘录 (.md)</button>
                <button type="button" class="mini-btn" id="cmpExportCsvBtn">导出台账 (.csv)</button>
              </div>
            </div>
          </div>
          <div class="cmp-body">${bodyHtml}</div>
        </section>
      </div>
    `;

    // Bind events
    container.querySelectorAll("[data-cmp-topic]").forEach((btn) => {
      btn.onclick = () => {
        uiState.activeTopicId = btn.dataset.cmpTopic;
        uiState.expandedDimIds.clear();
        if (activeTopic && topics.length) {
          const nextT = topics.find((t) => t.topic_id === uiState.activeTopicId);
          if (nextT && nextT.dimensions && nextT.dimensions[0]) {
            uiState.expandedDimIds.add(nextT.dimensions[0].dim_id);
          }
        }
        if (ctx.onTopicChange) ctx.onTopicChange(uiState.activeTopicId);
        render(container, ctx);
        const mainEl = container.querySelector(".cmp-main");
        if (mainEl) mainEl.scrollTop = 0;
      };
    });

    container.querySelectorAll("[data-cmp-toggle-dim]").forEach((el) => {
      el.onclick = () => {
        const id = el.dataset.cmpToggleDim;
        if (uiState.expandedDimIds.has(id)) uiState.expandedDimIds.delete(id);
        else uiState.expandedDimIds.add(id);
        render(container, ctx);
      };
    });

    const subChk = container.querySelector("#cmpOnlySubChk");
    if (subChk) {
      subChk.onchange = () => {
        uiState.onlySubstantive = subChk.checked;
        render(container, ctx);
      };
    }

    container.querySelectorAll("[data-cmp-layout]").forEach((btn) => {
      btn.onclick = () => {
        uiState.layoutMode = btn.dataset.cmpLayout;
        render(container, ctx);
      };
    });

    const expAllBtn = container.querySelector("#cmpExpandAllBtn");
    if (expAllBtn) {
      expAllBtn.onclick = () => {
        if (uiState.expandedDimIds.size >= dimsShown.length && dimsShown.length > 0) {
          uiState.expandedDimIds.clear();
        } else {
          dimsShown.forEach((d) => uiState.expandedDimIds.add(d.dim_id));
        }
        render(container, ctx);
      };
    }

    const mdBtn = container.querySelector("#cmpExportMdBtn");
    if (mdBtn) {
      mdBtn.onclick = () => {
        const md = buildMarkdownMemo(activeTopic, ctx.docById, ctx.supplementsByDocId);
        triggerDownload(`finlex-compare-${activeTopic.topic_id}.md`, md, "text/markdown;charset=utf-8");
      };
    }

    const csvBtn = container.querySelector("#cmpExportCsvBtn");
    if (csvBtn) {
      csvBtn.onclick = () => {
        const csv = buildCsvTable(topics, uiState.onlySubstantive);
        triggerDownload("finlex-standards-compare.csv", csv, "text/csv;charset=utf-8");
      };
    }

    container.querySelectorAll("[data-cmp-jump-doc]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        const did = Number(btn.dataset.cmpJumpDoc);
        if (ctx.jumpToDoc) ctx.jumpToDoc(did);
      };
    });

    container.querySelectorAll("[data-cmp-jump-art]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        const [didStr, seqStr] = btn.dataset.cmpJumpArt.split(":");
        if (ctx.jumpToDocArticle) ctx.jumpToDocArticle(Number(didStr), Number(seqStr));
      };
    });
  }

  global.FinlexCompareWorkbench = {
    render,
    buildMarkdownMemo,
    buildCsvTable,
    SUP_KIND_LABELS,
    setActiveTopic(tid) {
      uiState.activeTopicId = tid;
    },
    getActiveTopic() {
      return uiState.activeTopicId;
    },
    ensureDefaultExpanded(topic) {
      if (topic && topic.dimensions && topic.dimensions[0] && uiState.expandedDimIds.size === 0) {
        uiState.expandedDimIds.add(topic.dimensions[0].dim_id);
      }
    },
  };
})(typeof window !== "undefined" ? window : globalThis);
