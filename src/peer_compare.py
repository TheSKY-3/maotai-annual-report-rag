"""Answer annual peer questions from the source-linked, consolidated report figures."""
from decimal import Decimal
import logging
import re

from src.peer_reports import COMPARISON_DATA


ROUTE = "peer_comparison"
YEARS = COMPARISON_DATA["years"]
METRICS = (
    ("营业收入", "amount_yuan", r"营业收入|营收"),
    ("经营现金流净额", "operating_cash_flow_yuan", r"经营活动(?:产生的)?现金流(?:量)?(?:净额)?|经营(?:性)?现金流(?:量)?(?:净额)?"),
    ("销售收款", "sales_receipts", r"销售收款|销售回款|销售商品[、，,及和]?提供劳务收到的现金"),
)
_CAUSE = re.compile(r"原因|为何|为什么|为啥|归因|解释|怎么回事|导致|驱动")
_OTHER_SCOPE = re.compile(
    r"季度|单季|[一二三四1234]季|[Qq][1-4]|上半年|下半年|半年报|月度|\d+月|"
    r"母公司|单体|重述|追溯|调整前|调整后|预测|预估"
)
_OTHER_METRIC = re.compile(
    r"营业总收入|营业成本|主营业务收入|利息收入|净利|毛利|资产|负债|分红|股息|研发|销量|产量|应收|"
    r"利润|RO[AE]|EPS|筹资|投资(?:活动|现金流)|自由现金流|收入占比|收入构成|现金流入|现金流出|渠道|直销|经销",
    re.IGNORECASE,
)
_YOY = re.compile(r"同比|降幅|降得|跌|掉得|增幅|涨|增速|下降|下滑|增长|减少|增加|去年|上年|变化|变动|增减|近[两2]年")
_YEAR = re.compile(r"(?<!\d)20\d{2}(?!\d)")


def asks_cash_flow_cause(question: str) -> bool:
    return bool(re.search(METRICS[1][2], question)
                and (_CAUSE.search(question) or re.search(r"拉低|哪些项目|拖累", question)))


def report_amount(report: dict, field: str) -> tuple[str, int]:
    if field == "sales_receipts":
        return report[field]["amount_yuan"], report[field]["page"]
    return report[field], report["page"]


def yoy_percent(previous: str, current: str) -> Decimal:
    return (Decimal(current) / Decimal(previous) - 1) * 100


def _query(question: str, selected_year: int | None) -> tuple[list[int], list[tuple[str, str]]]:
    if _CAUSE.search(question):
        raise ValueError("同业问答支持指标对比。查变化原因时，请分别提问公司。")
    if _OTHER_SCOPE.search(question):
        raise ValueError("同业问答目前支持年度合并口径。请使用 2024 或 2025 年报的数据。")
    metrics = [(label, field) for label, field, pattern in METRICS if re.search(pattern, question)]
    if not metrics or _OTHER_METRIC.search(question):
        raise ValueError("同业问答支持营业收入、经营现金流净额和销售收款。")

    requested = sorted({int(match[0]) for match in _YEAR.finditer(question)})
    if selected_year is not None and requested and requested != [selected_year]:
        raise ValueError(f"当前筛选为 {selected_year} 年，请调整年份筛选。")
    years = requested or [selected_year if selected_year is not None else YEARS[-1]]
    if any(year not in YEARS for year in years):
        raise ValueError("两家公司可对比的年报年份是 2024 和 2025。")
    if len(years) == 1 and _YOY.search(question):
        previous_year = years[0] - 1
        if previous_year not in YEARS:
            raise ValueError(f"同业对比暂缺 {previous_year} 年基期数据，可查 {years[0]} 年金额或 2025 年同比。")
        years.insert(0, previous_year)
    return years, metrics


def _amount(yuan: str | Decimal) -> str:
    return f"{Decimal(yuan) / 100_000_000:,.2f} 亿元"


def _company_conclusion(company: str, changes: dict[str, Decimal]) -> str:
    lowest, highest = min(changes.values()), max(changes.values())
    if lowest == highest:
        return f"{company}的所选指标同比变动幅度相同。"
    if lowest < 0:
        metrics = '、'.join(label for label, change in changes.items() if change == lowest)
        if sum(change < 0 for change in changes.values()) == 1:
            return f"{company}只有{metrics}同比下降。"
        return f"{company}的{metrics}降幅更大。"
    metrics = '、'.join(label for label, change in changes.items() if change == highest)
    return f"{company}的{metrics}增幅更大。"


def compare_question(question: str, selected_year: int | None) -> tuple[str, list[dict], dict]:
    years, metrics = _query(question, selected_year)
    rows = []
    sources = {}
    details = []
    conclusions = []
    for company in COMPARISON_DATA["companies"]:
        name = company["company_name"]
        code = company["company_code"]
        changes = {}
        for label, field in metrics:
            cells = []
            citations = []
            for year in years:
                report = company["reports"][str(year)]
                amount, page = report_amount(report, field)
                url = f"{report['url']}#page={page}"
                cells.append({"year": year, "page": page, "amount_yuan": amount, "public_source_url": url})
                citations.append(f"{name} {year}年报 P{page}")
                source = sources.setdefault((code, year, page), {
                    "company_code": code, "year": year, "page": page, "report_url": url,
                    "score": 1.0, "text": "",
                })
                source["text"] += f"{label} {Decimal(amount):,.2f} 元\n"

            amounts = "，".join(f"{cell['year']} 年为 {_amount(cell['amount_yuan'])}" for cell in cells)
            pct = None
            if len(cells) == 2:
                change = yoy_percent(cells[0]["amount_yuan"], cells[1]["amount_yuan"])
                changes[label] = change
                pct = f"{change:.2f}"
                amounts += f"，同比 {pct}%（程序计算）"
            rows.append({"company_code": code, "company_name": name, "metric": label,
                         "cells": cells, "yoy_pct": pct})
            details.append(f"{name}{label}，{amounts}。 [来源: {'；'.join(citations)}]")

        if len(changes) > 1:
            conclusions.append(_company_conclusion(name, changes))

    for label, _ in metrics:
        left, right = [row for row in rows if row["metric"] == label]
        difference = Decimal(left["cells"][-1]["amount_yuan"]) - Decimal(right["cells"][-1]["amount_yuan"])
        if difference:
            larger = left if difference > 0 else right
            conclusions.append(f"{years[-1]} 年{larger['company_name']}的{label}高出 {_amount(abs(difference))}。")
        else:
            conclusions.append(f"{years[-1]} 年两家公司的{label}相同。")
        if len(years) == 2 and len(metrics) == 1:
            left_pct, right_pct = Decimal(left["yoy_pct"]), Decimal(right["yoy_pct"])
            if left_pct < 0 and right_pct < 0 and left_pct != right_pct:
                larger = left if left_pct < right_pct else right
                conclusions.append(f"{larger['company_name']}的{label}降幅更大。")

    conclusion = "".join(conclusions)
    return "\n".join([conclusion, *details]), list(sources.values()), {
        "years": years, "rows": rows, "conclusion": conclusion,
    }


def cash_flow_breakdown(lines: list[dict], sales_receipts: list[dict], cash_flow: list[dict]) -> dict | None:
    previous_sales, current_sales = sales_receipts
    sales_label = "销售商品、提供劳务收到的现金"
    previous_net = Decimal(previous_sales["amount_yuan"])
    current_net = Decimal(current_sales["amount_yuan"])
    sales_impact = current_net - previous_net

    # 销售收款的上年数已与最新年报的比较列核对。
    impacts = [(sales_label, sales_impact, current_sales["page"])]
    for line in lines:
        sign = {"inflow": 1, "outflow": -1}[line["direction"]]
        previous_amount = sign * Decimal(line["prior_yuan"])
        current_amount = sign * Decimal(line["current_yuan"])
        previous_net += previous_amount
        current_net += current_amount
        impacts.append((line["label"], current_amount - previous_amount, line["page"]))

    reported_nets = tuple(Decimal(cell["amount_yuan"]) for cell in cash_flow)
    if (previous_net, current_net) != reported_nets:
        logging.getLogger(__name__).warning("经营现金流变动明细无法与报表净额对齐：%s", current_sales["source_url"])
        return None

    impacts.sort(key=lambda item: abs(item[1]), reverse=True)
    # 保留销售收款，方便从对比表里的销售收款一行接着看。
    shown = [item for rank, item in enumerate(impacts) if rank < 3 or item[0] == sales_label]
    total = current_net - previous_net
    other = total - sum(impact for _, impact, _ in shown)

    report_url = current_sales["source_url"].partition("#")[0]
    return {
        "items": [
            {"label": label, "impact_yuan": f"{impact:.2f}", "year": current_sales["year"],
             "page": page, "source_url": f"{report_url}#page={page}"}
            for label, impact, page in shown
        ],
        "other_yuan": f"{other:.2f}",
        "total_yuan": f"{total:.2f}",
    }
