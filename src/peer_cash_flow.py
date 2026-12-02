"""Source checks and calculations for the two-company cash flow investigation."""
from decimal import Decimal
from pathlib import Path
import re

from src import peer_compare, peer_reports


ROUTE = "peer_cash_flow_agent"
YEAR = 2025
_REPORTS = {company["company_code"]: company["reports"][str(YEAR)]
            for company in peer_reports.COMPARISON_DATA["companies"]}


def report_path(company_code: str, year: int) -> Path | None:
    report = _REPORTS.get(company_code) if year == YEAR else None
    return peer_reports.REPORT_DIR / report["filename"] if report else None


def validate_question(question: str, selected_year: int | None) -> None:
    years = {int(year) for year in re.findall(r"(?<!\d)20\d{2}(?!\d)", question)}
    if selected_year not in (None, YEAR) or years - {YEAR - 1, YEAR} or years == {YEAR - 1}:
        raise ValueError(f"两家公司现金流原因目前覆盖 {YEAR} 年比 {YEAR - 1} 年，请检查问题年份和筛选。")
    if re.search(r"季度|[一二三四1234]季|[Qq][1-4]|半年|\d+月|母公司|单体", question):
        raise ValueError("两家公司现金流原因目前覆盖年度合并报表。")


def read_report_page(company_code: str, year: int, page: int) -> dict | None:
    if not isinstance(company_code, str) or company_code not in _REPORTS or type(year) is not int or year != YEAR:
        return None
    if type(page) is not int or not 1 <= page <= 200:
        return None
    report = _REPORTS[company_code]
    text = peer_reports.read_pdf_page(report["filename"], page)
    if not text.strip():
        return None
    name = peer_reports.COMPANY_NAMES[company_code]
    return {"id": f"{company_code}-{year}-p{page}", "company_code": company_code,
            "year": year, "page": page, "score": 1.0, "text": text,
            "source": f"{name} {year}年报 P{page}", "report_url": f"{report['url']}#page={page}"}


def disclosure_requests() -> list[dict]:
    return [{"company_code": code, "year": YEAR, "page": report["cash_flow_note"]["page"]}
            for code, report in _REPORTS.items()]


def _rmb(yuan: str | Decimal) -> str:
    return f"{abs(Decimal(yuan)) / 100_000_000:,.2f} 亿元"


def _verified_numbers(hit: dict, operands: list[str]) -> bool:
    text = re.sub(r"\s+", "", hit["text"])
    return all(f"{Decimal(amount):,.2f}" in text for amount in operands)


def statements() -> list[tuple[str, str, list[dict]]]:
    """Reconcile the comparison and check its inputs against the current report's columns."""
    result = []
    sales_name = "销售商品、提供劳务收到的现金"
    for company in peer_reports.COMPARISON_DATA["companies"]:
        name, code = company["company_name"], company["company_code"]
        report, prior = _REPORTS[code], company["reports"][str(YEAR - 1)]
        sales = [dict(row["sales_receipts"], source_url=row["url"], year=year)
                 for year, row in ((YEAR - 1, prior), (YEAR, report))]
        net = [row["operating_cash_flow_yuan"] for row in (prior, report)]
        lines = report["cash_flow_lines"]
        breakdown = peer_compare.cash_flow_breakdown(lines, sales, [{"amount_yuan": amount} for amount in net])
        if breakdown is None:
            continue
        sales_page = sales[1]["page"]
        pages = sorted({sales_page, *(line["page"] for line in lines)})
        hits = {page: read_report_page(code, YEAR, page) for page in pages}
        if any(hit is None for hit in hits.values()):
            continue
        operands = {page: [] for page in pages}
        operands[sales_page].extend(row["amount_yuan"] for row in sales)
        operands[pages[-1]].extend(net)
        for line in lines:
            operands[line["page"]].extend([line["current_yuan"], line["prior_yuan"]])
        if not all(_verified_numbers(hits[page], values) for page, values in operands.items()):
            continue

        pct = peer_compare.yoy_percent(*net)
        text = [f"{name}的经营现金流净额同比减少 {_rmb(breakdown['total_yuan'])}（{abs(pct):.2f}%）。"]
        payments = []
        for item in breakdown["items"]:
            label, amount = item["label"], Decimal(item["impact_yuan"])
            if label.startswith(("购买商品", "支付的各项税费")) and amount > 0:
                payments.append(("采购付款" if label.startswith("购买商品") else "支付税费", amount))
                continue
            text.append(f"{('销售收款' if label == sales_name else label)}{'压低' if amount < 0 else '拉高'}净额 {_rmb(amount)}。")
        if payments:
            labels = "和".join(label for label, _ in payments)
            text.append(f"{labels}减少，合计抵消 {_rmb(sum(amount for _, amount in payments))}的降幅。")
        citations = "；".join(hit["source"] for hit in hits.values())
        result.append((code, "".join(text) + f" [来源: {citations}]", list(hits.values())))
    return result


def disclosure(hit: dict) -> str:
    note = _REPORTS[hit["company_code"]]["cash_flow_note"]
    if hit["page"] != note["page"]:
        return ""
    text = re.sub(r"\s+", "", hit["text"])
    anchors = ("成员单位存款减少", "不可随时支取的同业存款增加") if note["kind"] == "company_explanation" else (
        "经营活动现金流入小计", "-10.00%", "经营活动现金流出小计", "-8.82%",
    )
    if all(anchor in text for anchor in anchors):
        return f"{note['text']} [来源: {hit['source']}]"
    return ""


def tool_context(hits: list[dict]) -> str:
    excerpts = []
    for hit in hits:
        lines = [line.strip() for line in hit["text"].splitlines() if line.strip()]
        related = [line for line in lines if re.search(r"现金流|同业|成员单位|销售商品|购买商品|各项税费", line)]
        excerpts.append(f"{hit['source']}\n" + "\n".join((related or lines)[:8]))
    return "\n\n".join(excerpts)
