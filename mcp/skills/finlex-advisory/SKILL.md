---
name: finlex-advisory
description: >-
  当用户询问中国会计准则（CAS）、国际准则（IFRS/IAS/ISA/IPSAS）、美国准则（US GAAP/ASC/PCAOB/SEC）、
  税法、审计准则（CSA），或需要跨准则平行对照、会—税—审三视角交易分析、以及核查研报/咨询稿中的法规引用真实性与新旧替代时触发。
  必须优先协同调用 FinLex 连接器（MCP）的统一只读工具 finlex_query(action, params) 核实原文依据。
---

# FinLex 财税审查证与依据分级协同 SOP

本技能与 `finlex` 连接器（FinLex MCP Server）配合使用，建议同时启用：为避免多次弹窗授权，`finlex` MCP 收敛暴露 **1 个统一只读调度工具 `finlex_query(action, params)`**（带 `readOnlyHint=True` 标准注解，仅需授权一次）。

若 `finlex` 连接器不可用或返回需要授权，请停止重试，告知用户先开启并授权 `finlex` 插件/工具。

## 统一工具 `finlex_query(action, params)` 速查表

| `action` | 必选 `params` | 可选 `params` | 职责 |
| --- | --- | --- | --- |
| `search` | `query` | `framework`(CN\|INTL\|US), `domain`(accounting\|tax\|audit\|general), `doc_type`, `status`, `include_cases`, `limit`(1..30) | FTS5 全文检索与实务简称扩展 |
| `get_articles` | `doc_ref` | `article_nos`(list[str]), `offset`, `limit`(1..20), `include_article_links` | 读取目录或指定条文原文 |
| `trace_graph` | `doc_ref` | `tiers`(如 `["L1","L2","L4"]`), `rel_types`, `include_parallel`, `include_article_pairs`, `limit`(1..60) | 展开 L1–L5 依据网络与平行准则 |
| `compare_standards` | （无） | `topic`(留空返 8 大专题目录), `include_quotes` | 跨体系（CAS/IFRS/US GAAP）对照 |
| `verify_citations` | `citations`(list[str]) | （无） | 批量核验文号/条号与 `superseded_by` 替代链 |
| `recent_updates` | （无） | `category`, `framework`, `query`, `limit`(1..30) | 政策动态与 53 项补充修订 |

## 四条硬性执行纪律

1. **两段式查证（防爆窗、禁编造）**
   - 先调用 `finlex_query(action="search", params={...})` 获取候选摘要、`doc_id`、权威等级与命中条号，再用 `action="get_articles"` 按条号或小区间读取原文。
   - 严禁凭记忆编造文号、条号、生效日期或原文表述；查不到时明确标注「本地 FinLex 库未收录，待核实」。

2. **复杂交易四步闭环（会—税—审全覆盖）**
   - 第 1 步：`action="search"` 定位核心会计准则、相关税法与审计准则。
   - 第 2 步：`action="trace_graph"`（`tiers=["L1", "L2", "L4"]`, `include_parallel=True`）展开官方配套问答、修订解释、跨域会税/会审衔接与平行准则。
   - 第 3 步：`action="get_articles"` 精读关键条款原文。
   - 第 4 步：`action="verify_citations"` 复核准备写入结论的全部引用。

3. **依据分级与现行效力红线**
   - 凡 `is_normative: false` 或来自 `L5`（财政部案例、ESMA/SEC 执法案例等）的内容，必须显式标注「非规范参考依据」，不得当成强制法条引用。
   - 凡返回 `superseded_warning` 或 `superseded_info`，必须向用户告警该文件已废止/被替代，并优先改引 `replaced_by` 中的现行替代准则或新文号。

4. **三准则对照与人机协同精读**
   - 跨体系比较（CN ↔ INTL ↔ US）时，先调用 `action="compare_standards"` 查阅 8 大预置专题，再沿 `core_docs` 下钻原文。
   - 每条关键依据尽量附上 FinLex Deep Link 参数（如 `?doc=15`、`?view=graph&doc=15`），便于用户在本地静态工作台点开图谱核验上下游关系。

## 与其他工作流联动

- 公司财报核查（`company-researcher`）：涉及收入确认总额/净额法、商誉减值、租赁、金融工具减值与研发加计扣除时，调用 `finlex_query`（`search` + `get_articles`）补全依据。
- 文稿质检复核（`research-verifier`）：提取文稿中出现的文号/条号，批量交给 `finlex_query(action="verify_citations", ...)` 输出 `verified / superseded / article_not_found / not_found` 四态核查表。
