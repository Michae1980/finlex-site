---
name: caishui-shenji-zhunze
display_name: 财税审计准则
display_name_en: Accounting, Tax & Audit Standards
description: >-
  财税审计准则 — 中/国际/美国三大体系财税审法规离线检索与引用查证技能（内置 520 部法规、6,965 条款、
  L1–L5 依据图谱、8 个跨准则对照专题、引用真伪四态校验；首次运行自动解压建索引，其后离线可用）。
  当用户询问中国会计准则（CAS）、国际准则（IFRS/IAS/ISA/IPSAS）、美国准则（US GAAP/ASC/PCAOB/SEC）、
  税法、审计准则（CSA），或需要跨准则平行对照、会—税—审三视角交易分析、核查研报/咨询稿的法规引用
  真实性与新旧替代时触发。查法规原文、核引用、做对照，必须运行本技能自带 scripts/finlex.py。
description_zh: 内置中/国际/美国三体系财税审法规库（520 部、6,965 条款、L1–L5 依据图谱、8 个跨准则对照专题），离线检索、条文精读、引用四态校验。当用户查询会计准则、税法、审计准则，或需跨准则对照、会—税—审交易分析、核查文稿法规引用真伪与新旧替代时触发。
description_en: Offline accounting, tax and audit standards knowledge base covering CN, IFRS and US GAAP (520 documents, 6,965 articles, L1-L5 authority graph, 8 cross-standard comparison topics) with full-text search, article reading and citation verification. Use for accounting/tax/audit standards questions, cross-standard comparisons, transaction memos and citation audits.
category: finance
version: 1.0.0
author: Michael
---

# 财税审计准则 · 查证与依据分级协同 SOP（离线技能版）

本技能自包含：法规库、检索引擎与命令行都在技能包内，**不依赖 MCP 连接器，也不需联网**。首次运行会在本机解压数据并重建全文索引（约数秒），之后直接使用缓存。

脚本：`scripts/finlex.py`（仅 Python 3.10+ 标准库）。下文 `<SKILL>` 指本技能所在目录；执行时使用技能目录的真实路径，例如：

```bash
python3 ~/.workbuddy/skills/caishui-shenji-zhunze/scripts/finlex.py search "CAS14 总额法" --limit 5
```

## 命令速查（6 个查证动作 + 目录）

| 动作 | 命令 |
|---|---|
| 全文检索（先定位） | `python3 <SKILL>/scripts/finlex.py search "<关键词>" [--limit 10] [--framework CN\|INTL\|US] [--domain accounting\|tax\|audit\|general] [--doc-type ...] [--status in_force] [--exclude-cases]` |
| 读原文（按条号精读） | `python3 <SKILL>/scripts/finlex.py articles <doc_id\|文号\|标题\|CAS 14> [--article-nos 第一条 第三十四条] [--offset 0] [--limit 8] [--no-links]` |
| 依据图谱（上下游） | `python3 <SKILL>/scripts/finlex.py graph <doc> [--tiers L1 L2 L4] [--rel-types ...] [--no-parallel] [--article-pairs] [--limit 30]` |
| 跨准则对照（8 专题） | `python3 <SKILL>/scripts/finlex.py compare [topic] [--no-quotes]` |
| 引用真伪校验 | `python3 <SKILL>/scripts/finlex.py verify "CAS 14 第一条" "IAS 30" ...`（每批 ≤20 条） |
| 近期动态 / 增补解读 | `python3 <SKILL>/scripts/finlex.py updates [--query ...] [--framework ...] [--category ...] [--limit 15]` |
| 库规模与分类目录 | `python3 <SKILL>/scripts/finlex.py catalog` |

所有子命令输出 JSON。缓存默认 `~/.cache/finlex-mcp/finlex_mcp.db`，可用 `FINLEX_CACHE_DIR` 自定义。若脚本报缺数据包或首次建索引失败，停止重试，告知用户检查技能包是否完整。

## 四条硬性执行纪律

1. **两段式查证（防爆窗、禁编造）**
   - 先运行 `search` 获取候选摘要、doc_id、权威等级与命中条号，再用 `articles` 按条号或小区间读取原文。
   - 严禁凭记忆编造文号、条号、生效日期或原文表述；查不到时明确标注「本地库未收录，待核实」。

2. **复杂交易四步闭环（会—税—审全覆盖）**
   - 第 1 步：`search` 定位核心会计准则、相关税法与审计准则。
   - 第 2 步：`graph <doc> --tiers L1 L2 L4` 展开官方配套问答、修订解释、跨域会税/会审衔接与平行准则（`--article-pairs` 可加条文级配对）。
   - 第 3 步：`articles` 精读关键条款原文。
   - 第 4 步：`verify` 复核准备写入结论的全部引用。

3. **依据分级与现行效力红线**
   - 凡 `is_normative: false` 或来自 `L5`（财政部案例、ESMA/SEC 执法案例等）的内容，必须显式标注「非规范参考依据」，不得当成强制法条引用。
   - 凡返回 `superseded_warning` 或 `superseded_info`，必须向用户告警该文件已废止/被替代，并优先改引 `replaced_by` 中的现行替代准则或新文号。

4. **三准则对照与人机协同精读**
   - 跨体系比较（CN ↔ INTL ↔ US）时，先运行 `compare` 查阅 8 大预置专题；再沿 `core_docs` 用 `articles` 下钻原文。
   - 每条关键依据尽量附上 Deep Link 参数（如 `?doc=15`、`?view=graph&doc=15`），便于用户在本地静态工作台点开图谱核验上下游关系。

## 与其他工作流联动

- 公司财报核查（`company-researcher`）：涉及收入确认总额/净额法、商誉减值、租赁、金融工具减值与研发加计扣除时，直跑 `search` + `articles` 补全依据。
- 文稿质检复核（`research-verifier`）：提取文稿中出现的文号/条号，批量交给 `verify` 输出 `verified / superseded / article_not_found / not_found` 四态核查表。
