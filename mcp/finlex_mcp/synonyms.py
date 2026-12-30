"""财税审实务简称、概念家族与条号归一化工具（对齐 prototype/template.html）。"""

from __future__ import annotations

import re
from typing import Dict, List

# 财税审高频简称与标准编号同义扩展词典（与 prototype/template.html SEARCH_SYNONYMS 保持一致）
SEARCH_SYNONYMS: Dict[str, List[str]] = {
    "长投": ["长期股权投资"],
    "固资": ["固定资产"],
    "无资": ["无形资产"],
    "非货": ["非货币性资产交换"],
    "投房": ["投资性房地产"],
    "合报": ["合并财务报表"],
    "现流": ["现金流量表"],
    "现流表": ["现金流量表"],
    "股支": ["股份支付"],
    "债重": ["债务重组"],
    "政补": ["政府补助"],
    "职薪": ["职工薪酬"],
    "金工": ["金融工具"],
    "企税": ["企业所得税"],
    "个税": ["个人所得税"],
    "增税": ["增值税"],
    "土增": ["土地增值税"],
    "土增税": ["土地增值税"],
    "印花": ["印花税"],
    "征管法": ["税收征收管理法"],
    "专票": ["增值税专用发票", "专用发票"],
    "普票": ["普通发票"],
    "加计扣除": ["研发费用"],
    "留抵": ["留抵退税", "留抵税额"],
    "注会法": ["注册会计师法"],
    "非标": ["非无保留意见", "非标准审计"],
    "底稿": ["审计工作底稿"],
    "内控": ["内部控制"],
    "联方": ["关联方"],
    "esg": ["可持续披露", "可持续信息披露"],
    "小企业": ["小企业会计准则"],
    "总额法": ["主要责任人"],
    "净额法": ["代理人"],
    "政府会计": ["政府会计准则", "政府会计制度"],
    "民间非营利": ["民间非营利组织会计制度"],
}

# 模糊概念家族扩展词典（与 prototype/template.html FUZZY_TOPIC_HINTS 保持一致）
FUZZY_TOPIC_HINTS: Dict[str, List[str]] = {
    "金融工具": ["金融工具确认和计量", "金融资产转移", "套期会计", "金融工具列报", "金融工具", "套期", "预期信用损失"],
    "金工": ["金融工具确认和计量", "金融资产转移", "套期会计", "金融工具列报"],
    "套期": ["套期会计", "金融工具确认和计量", "金融工具列报"],
    "收入": ["收入", "主要责任人", "合同资产", "合同负债", "履约义务", "可变对价", "增值税"],
    "租赁": ["租赁", "使用权资产", "租赁负债", "售后租回"],
    "合并": ["企业合并", "合并财务报表", "长期股权投资", "合营安排", "商誉"],
    "长投": ["长期股权投资", "企业合并", "合并财务报表", "合营安排"],
    "所得税": ["所得税", "企业所得税", "个人所得税", "递延所得税", "研发费用"],
    "减值": ["资产减值", "金融工具确认和计量", "存货", "商誉"],
    "存货": ["存货", "存货监盘", "特定项目获取审计证据"],
    "固定资产": ["固定资产", "持有待售", "借款费用", "无形资产"],
    "无形资产": ["无形资产", "研发费用", "资产减值"],
    "股份支付": ["股份支付", "职工薪酬", "个人所得税"],
    "关联方": ["关联方披露", "关联方", "资金占用", "税收征收管理法"],
    "舞弊": ["舞弊", "职业怀疑", "风险评估", "内部控制", "函证"],
    "审计意见": ["非无保留意见", "审计报告", "关键审计事项", "持续经营", "审计类第1号"],
    "非标": ["非无保留意见", "审计报告", "审计类第1号"],
    "增值税": ["增值税", "发票管理", "收入", "小规模纳税人"],
    "可持续": ["可持续披露", "气候", "可持续信息鉴证"],
}

# 准则编号正则（用于 CAS14 / IFRS15 / ASC606 / CSA1502 等紧凑写法归一化）
_STD_CODE_PATTERNS = [
    (re.compile(r"^cas\s*-?\s*(\d+)$", re.I), lambda m: [f"CAS {m.group(1)}", f"第{m.group(1)}号", f"企业会计准则第{m.group(1)}号"]),
    (re.compile(r"^csa\s*-?\s*(\d+)$", re.I), lambda m: [f"CSA {m.group(1)}", f"第{m.group(1)}号", f"审计准则第{m.group(1)}号"]),
    (re.compile(r"^ifrs\s*-?\s*(\d+)$", re.I), lambda m: [f"IFRS {m.group(1)}"]),
    (re.compile(r"^ias\s*-?\s*(\d+)$", re.I), lambda m: [f"IAS {m.group(1)}"]),
    (re.compile(r"^ifric\s*-?\s*(\d+)$", re.I), lambda m: [f"IFRIC {m.group(1)}"]),
    (re.compile(r"^sic\s*-?\s*(\d+)$", re.I), lambda m: [f"SIC {m.group(1)}"]),
    (re.compile(r"^asc\s*-?\s*(\d+(?:-\d+)?)$", re.I), lambda m: [f"ASC {m.group(1)}"]),
    (re.compile(r"^isa\s*-?\s*(\d+)$", re.I), lambda m: [f"ISA {m.group(1)}"]),
    (re.compile(r"^ipsas\s*-?\s*(\d+)$", re.I), lambda m: [f"IPSAS {m.group(1)}"]),
    (re.compile(r"^sab\s*-?\s*(\d+)$", re.I), lambda m: [f"SAB {m.group(1)}"]),
]

# 合并空格分隔的标准代号（如 "CAS 14" -> "CAS14" 视为同一 token）
_MERGED_PREFIX_RE = re.compile(
    r"\b(CAS|CSA|IFRS|IAS|IFRIC|SIC|ASC|ISA|IPSAS|SAB)\s+(\d+(?:-\d+)?)\b",
    re.I,
)

# 中文数字 ↔ 阿拉伯数字映射（覆盖条号 1~999）
_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000}
_REV_CN_DIGITS = "零一二三四五六七八九"

_ARTICLE_NUM_RE = re.compile(r"^第?([零一二两三四五六七八九十百千\d]+)(条|项|款|节)?$")


def _dedupe_keep_order(items: List[str], cap: int = 6) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in items:
        v = str(item or "").strip()
        if not v:
            continue
        k = v.lower()
        if k in seen:
            continue
        seen.add(k)
        out.append(v)
        if len(out) >= cap:
            break
    return out


def normalize_standard_tokens(query: str, include_fuzzy_hints: bool = False) -> List[List[str]]:
    """将用户查询拆分为 AND 词组，并为每个词生成同义词/准则号归一化变体。"""
    cleaned = _MERGED_PREFIX_RE.sub(lambda m: f"{m.group(1).upper()}{m.group(2)}", str(query or "").strip())
    raw_tokens = [t.strip() for t in re.split(r"\s+", cleaned) if t.strip()]
    groups: List[List[str]] = []

    for tok in raw_tokens:
        variants: List[str] = []
        matched_code = False
        for pat, builder in _STD_CODE_PATTERNS:
            m = pat.match(tok)
            if m:
                variants.extend(builder(m))
                matched_code = True
                break

        if not matched_code:
            variants.append(tok)

        low = tok.lower()
        if low in SEARCH_SYNONYMS:
            variants.extend(SEARCH_SYNONYMS[low])
        if include_fuzzy_hints and low in FUZZY_TOPIC_HINTS:
            variants.extend(FUZZY_TOPIC_HINTS[low])

        groups.append(_dedupe_keep_order(variants, cap=8 if include_fuzzy_hints else 6))

    return groups


def chinese_to_int(text: str) -> int | None:
    """将中文数字（如 三十四 / 一百零二）或纯阿拉伯数字字符串转换为整数。"""
    s = str(text or "").strip()
    if not s:
        return None
    if s.isdigit():
        return int(s)

    total = 0
    current = 0
    for ch in s:
        if ch in _CN_DIGITS:
            current = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if current == 0:
                current = 1
            total += current * unit
            current = 0
        else:
            return None
    return total + current


def int_to_chinese(num: int) -> str:
    """将 0~9999 的非负整数转换为常用中文条号数字。"""
    if num < 0 or num >= 10000:
        return str(num)
    if num < 10:
        return _REV_CN_DIGITS[num]
    if num == 10:
        return "十"
    if num < 20:
        return "十" + _REV_CN_DIGITS[num % 10]

    parts: List[str] = []
    thousands = num // 1000
    hundreds = (num % 1000) // 100
    tens = (num % 100) // 10
    ones = num % 10

    if thousands:
        parts.append(_REV_CN_DIGITS[thousands] + "千")
    if hundreds:
        parts.append(_REV_CN_DIGITS[hundreds] + "百")
    elif parts and (tens or ones):
        parts.append("零")
    if tens:
        if parts and tens == 1:
            parts.append("一十")
        else:
            parts.append(_REV_CN_DIGITS[tens] + "十")
    elif hundreds and ones:
        parts.append("零")
    if ones:
        parts.append(_REV_CN_DIGITS[ones])

    return "".join(parts)


def normalize_article_no(raw: str) -> str:
    """归一化条号用于宽松比对（如 '34' / '第34条' / '第三十四条' -> '34'）。"""
    s = str(raw or "").strip()
    if not s:
        return ""
    m = _ARTICLE_NUM_RE.match(s)
    if m:
        num = chinese_to_int(m.group(1))
        if num is not None:
            unit = m.group(2) or "条"
            return f"num:{unit}:{num}"
    return s.lower().replace(" ", "")


def expand_article_no_candidates(raw: str) -> List[str]:
    """给定条号输入（如 '34' 或 '第三十四条'），生成常见匹配候选。"""
    s = str(raw or "").strip()
    if not s:
        return []
    cands = [s]
    m = _ARTICLE_NUM_RE.match(s)
    if m:
        num = chinese_to_int(m.group(1))
        if num is not None:
            units = [m.group(2)] if m.group(2) else ["条", "项", "款", "节"]
            cn = int_to_chinese(num)
            for u in units:
                cands.append(f"第{cn}{u}")
                cands.append(f"第{num}{u}")
    return _dedupe_keep_order(cands, cap=10)
