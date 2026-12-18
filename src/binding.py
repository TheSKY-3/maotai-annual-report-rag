"""问句主体/期间绑定：确定“问谁、问哪一年”，并校验证据归属。

- 期间：问句显式年份或 API 年份筛选作为硬约束；只有“最近三个会计年度”等
  相对窗口、没有截止年时返回确定性澄清，不静默按最新年报作答。
- 主体：证据 company_code 必须匹配问句公司（跨公司题允许两者）；未指定
  标的的“某集团持股比例”默认指持有本公司，回答指向银行等其他主体时拒绝。
- 口径：未明确问母公司时，母公司报表页不能作为 claim 证据。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from src.config import YEARS
from src.peer_reports import COMPANY_NAMES, MOUTAI_CODE, mentioned_companies

_DATE_RE = re.compile(r"20\d{2}\s*年\s*\d{1,2}\s*月(?:\s*\d{1,2}\s*日)?")
_YEAR_RE = re.compile(r"(20\d{2})\s*年")
_RELATIVE_PERIOD_RE = re.compile(
    r"(?:最近|近)\s*[一二两三四五六七八九十\d]+\s*(?:个)?\s*(?:会计)?\s*(?:年度|年)"
    r"|(?:最近|最新)\s*一?\s*期"
    r"|近几\s*(?:年|年度)"
)
_IMPLICIT_HOLDING_RE = re.compile(
    r"(?P<holder>[\u4e00-\u9fa5A-Za-z0-9（）()]{1,18}?"
    r"(?:集团|公司|股东|实际控制人))\s*的?\s*持股(?:比例|占比)"
)
_ASKED_HOLDING_RE = re.compile(
    r"持有(?P<obj>[^，。；;？?\n]{1,24}?)(?=多少|什么|的|股份|股权|股票|比例|[\d%]|$)"
)
_HOLDING_CLAIM_RE = re.compile(
    r"(?:持有|持股)(?P<obj>[^，。；;,\n]{0,24}?)[^，。；;,\n\d]{0,6}?"
    r"(?:比例|占比)?\s*(?:为|是|达|约)?\s*\d[\d,，]*(?:\.\d+)?\s*[%％]"
)
_EXTERNAL_OBJECT_RE = re.compile(r"银行|证券|保险|基金|酒业|实业|能源|科技|股份|有限|集团|公司")
_SELF_MARKERS = ("公司", "本公司", "上市公司", "贵州茅台", "茅台酒股份有限公司", "茅台")


@dataclass(frozen=True)
class QuestionBinding:
    companies: frozenset[str]
    years: frozenset[int]
    explicit_years: frozenset[int] = frozenset()
    ambiguous_period: str | None = None


def _normalize_obj(text: str) -> str:
    return re.sub(r"\s+", "", text or "").strip("的为是达约：:")


def _is_self_object(obj: str) -> bool:
    return not obj or any(obj.startswith(marker) for marker in _SELF_MARKERS)


def explicit_years(question: str) -> frozenset[int]:
    """提取年报期间年份；去掉“截至2023年3月29日”这类日期。"""
    text = _DATE_RE.sub(" ", question or "")
    return frozenset(int(y) for y in _YEAR_RE.findall(text))


def detect(question: str, selected_year: int | None = None,
           default_company: str = MOUTAI_CODE) -> QuestionBinding:
    text = question or ""
    explicit = explicit_years(text)
    years = frozenset({int(selected_year)}) if selected_year is not None else explicit
    companies = frozenset(mentioned_companies(text) or {default_company})
    ambiguous = None
    if not years:
        match = _RELATIVE_PERIOD_RE.search(text)
        if match:
            ambiguous = re.sub(r"\s+", "", match.group(0))
    return QuestionBinding(companies=companies, years=years,
                           explicit_years=explicit, ambiguous_period=ambiguous)


def clarification(question: str, selected_year: int | None = None) -> str | None:
    """相对期间缺截止年时返回澄清/拒答文本，否则返回 None。"""
    period = detect(question, selected_year).ambiguous_period
    if not period:
        return None
    return (f"无法回答：问题中的“{period}”没有指明截止年度。"
            f"请补充具体年份或截止年度（例如“截至2024年的最近三个会计年度”），"
            f"以免误取最新年报口径。")


def evidence_issue(year: int, company_code: str, binding: QuestionBinding
                  ) -> str | None:
    if binding.companies and company_code not in binding.companies:
        want = "、".join(COMPANY_NAMES.get(c, c) for c in sorted(binding.companies))
        got = COMPANY_NAMES.get(company_code, company_code)
        return f"证据主体不匹配：问句涉及{want}，证据来自{got}"
    if binding.years and int(year) not in binding.years:
        want = "、".join(str(y) for y in sorted(binding.years))
        return f"证据期间不匹配：问句限定 {want} 年报，证据来自 {year} 年报"
    return None


def hit_issue(hit: dict, binding: QuestionBinding) -> str | None:
    return evidence_issue(int(hit["year"]),
                          hit.get("company_code", MOUTAI_CODE), binding)


def filter_hits(hits: list[dict], binding: QuestionBinding
                ) -> tuple[list[dict], list[str]]:
    kept: list[dict] = []
    issues: list[str] = []
    for hit in hits:
        issue = hit_issue(hit, binding)
        if issue:
            if issue not in issues:
                issues.append(issue)
            continue
        kept.append(hit)
    return kept, issues


def parent_scope_issue(question: str, year: int, page: int,
                       company_code: str = MOUTAI_CODE) -> str | None:
    """问句未明确问母公司时，拒绝把母公司报表页当作证据。"""
    if "母公司" in (question or "") or company_code != MOUTAI_CODE:
        return None
    from src import report_scope

    if report_scope.page_scope(int(year), int(page)).get("level") == "母公司":
        return (f"报表口径不匹配：问句未指定母公司，"
                f"证据来自 {year}年报 P{page} 母公司报表")
    return None


def holding_object_issue(question: str, text: str) -> str | None:
    """“某集团持股比例”未写标的时，拒绝指向其他公司的持股陈述。"""
    implicit = _IMPLICIT_HOLDING_RE.search(question or "")
    if not implicit:
        return None
    asked = {_normalize_obj(m.group("obj"))
             for m in _ASKED_HOLDING_RE.finditer(question or "")}
    asked.discard("")
    for match in _HOLDING_CLAIM_RE.finditer(text or ""):
        obj = _normalize_obj(match.group("obj"))
        if _is_self_object(obj) or not _EXTERNAL_OBJECT_RE.search(obj):
            continue
        if any(a in obj or obj in a for a in asked):
            continue
        return (f"问句的“{implicit.group('holder')}持股比例”默认指持有本公司，"
                f"回答却指向“{obj}”")
    return None


def valid_years() -> frozenset[int]:
    return frozenset(YEARS)
