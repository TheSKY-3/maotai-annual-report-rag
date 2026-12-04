"""核对三季报、上年年报及全年预测的第四季度达标条件。"""

from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from src import interim_reports, peer_reports


ForecastCompany = Literal["600519", "000858"]
ForecastYear = Literal[2025, 2026]
ForecastMetric = Literal["revenue", "net_profit"]
ForecastAmount = Annotated[str, Field(pattern=r"^-?[0-9]{1,18}(?:\.[0-9]{1,2})?$")]


class ReportSource(BaseModel):
    page: int
    report_url: str
    public_source_url: str


class ReportRevision(ReportSource):
    text: str


class ForecastReviewResult(BaseModel):
    report_id: str
    actual_yuan: str
    prior_ytd_yuan: str
    prior_annual_yuan: str
    prior_q4_yuan: str
    required_q4_yuan: str
    required_q4_yoy_pct: str | None
    flat_annual_yuan: str
    flat_gap_yuan: str
    latest_source: ReportSource
    annual_source: ReportSource
    annual_revision: ReportRevision | None = None
    suggestion: str
    next_step: str


class MissingQuarterlyReport(ValueError):
    pass


_AMOUNT = r"([-−]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})"
_HEADING = re.compile(
    r"(?:\d+[、.])?(合并|母公司)(年初到报告期末)?"
    r"(资产负债表|利润表|现金流量表|所有者权益变动表|股东权益变动表)"
)
_PERIOD = r"(?:前三季度(?:[（(]1[-－—–至]9月[）)])?|1[-－—–至]9月)"
_Q3_LABEL = {
    "revenue": r"(?:其中[:：]\s*)?营业收入",
    "net_profit": (r"(?:\d+[.、])?\s*归属于母公司股东\s*的\s*净\s*利\s*润"
                   r"(?:\s*[（(]\s*净\s*亏损以[^）)]*号填列[）)])?"),
}
_ANNUAL_LABEL = {
    "revenue": r"营业收入",
    "net_profit": r"归属于上市公司股东\s*的\s*净\s*利\s*润",
}
_REVISION = "公司对2025年业务模式进行梳理，基于谨慎性原则，调整2025年部分业务收入确认相关核算。"


def _decimal(value: str) -> Decimal:
    return Decimal(value.replace(",", "").replace("−", "-"))


def _amount_row(label: str, count: int, *, exact: bool = True) -> re.Pattern:
    fields = "".join(r"[ \t]+" + _AMOUNT for _ in range(count))
    end = r"[ \t]*$" if exact else r"(?=\s|$)"
    return re.compile(rf"(?m)^[ \t]*{label}\s*" + fields + end)


def _quarter_amounts(reader: PdfReader, year: int, metric: str) -> tuple[int, Decimal, Decimal]:
    row_pattern = _amount_row(_Q3_LABEL[metric], 2)
    period = re.compile(rf"{year}年{_PERIOD}.*{year - 1}年{_PERIOD}")
    in_statement = cumulative_heading = has_yuan = has_period = False
    recent = []
    for page_number, page in enumerate(reader.pages, 1):
        lines = page.extract_text().replace("\xa0", " ").splitlines()
        for index, line in enumerate(lines):
            compact = interim_reports._compact(line)
            if heading := _HEADING.fullmatch(compact):
                in_statement = heading[1] == "合并" and heading[3] == "利润表"
                cumulative_heading = bool(heading[2])
                has_yuan = has_period = False
                recent.clear()
            if not in_statement:
                continue
            has_yuan |= bool(interim_reports._YUAN.fullmatch(compact))
            recent = (recent + [compact])[-5:]
            if cumulative_heading and compact == "项目本期发生额上期发生额":
                has_period = True
            if period.search("".join(recent)):
                has_period = True
            if not (has_yuan and has_period):
                continue
            # 行名在财报上可能换行，但两个金额必须属于同一行。
            candidate = "\n".join(lines[index:index + 3])
            if row := row_pattern.match(candidate):
                return page_number, *map(_decimal, row.groups())
    raise ValueError("未能在三季报合并前三季度累计利润表中核对本期金额及上年同期金额。")


@lru_cache(maxsize=64)
def _read_quarter_amounts(path: Path, year: int, metric: str, mtime_ns: int,
                          size: int) -> tuple[int, Decimal, Decimal]:
    with path.open("rb") as file:
        return _quarter_amounts(interim_reports.PdfReader(file), year, metric)


def _annual_report(company_code: str, year: int) -> dict:
    reports = next((company["reports"] for company in peer_reports.COMPARISON_DATA["companies"]
                    if company["company_code"] == company_code), {})
    if str(year) not in reports:
        raise ValueError(f"缺少可核对的 {year} 年年报。")
    return reports[str(year)]


def _annual_amounts(company_code: str, year: int, metric: str) -> tuple[Decimal, tuple[Decimal, ...], dict, dict | None]:
    report = _annual_report(company_code, year)
    path = peer_reports.REPORT_DIR / report["filename"]
    try:
        stat = path.stat()
        return _read_annual_amounts(path, company_code, year, metric, stat.st_mtime_ns, stat.st_size)
    except OSError as error:
        raise ValueError(f"缺少或无法读取 {year} 年年报原件。") from error


@lru_cache(maxsize=32)
def _read_annual_amounts(path: Path, company_code: str, year: int, metric: str,
                         mtime_ns: int, size: int) -> tuple[Decimal, tuple[Decimal, ...], dict, dict | None]:
    report = _annual_report(company_code, year)
    summary_page = report["page"]
    quarter_page = summary_page + (company_code == peer_reports.MOUTAI_CODE)

    def source(page: int) -> dict:
        return {
            "page": page,
            "report_url": f"/compare/revenue/reports/{company_code}-{year}#page={page}",
            "public_source_url": f"{report['url']}#page={page}",
        }

    try:
        with path.open("rb") as file:
            reader = PdfReader(file)
            cover = interim_reports._compact(reader.pages[0].extract_text())
            if (interim_reports._COVER_NAMES[company_code] not in cover
                    or not re.search(rf"{year}年?年度报告", cover)):
                raise ValueError(f"上一年度年报的公司或年份无法核实。")
            summary = reader.pages[summary_page - 1].extract_text().replace("\xa0", " ")
            quarters = reader.pages[quarter_page - 1].extract_text().replace("\xa0", " ")
            # 五粮液2024年分季度表跨页，归母净利润在下一页延续。
            if company_code == peer_reports.WULIANGYE_CODE and year == 2024 and metric == "net_profit":
                quarter_page += 1
                quarter_row_text = reader.pages[quarter_page - 1].extract_text().replace("\xa0", " ")
            else:
                quarter_row_text = quarters.split("分季度主要财务", 1)[-1]
            if ("分季度主要财务" not in quarters
                    or "第一季度" not in quarters or "第四季度" not in quarters
                    or "单位：元" not in interim_reports._compact(quarters)
                    or "主要会计数据" not in summary):
                raise ValueError("上一年度年报的年度或分季度财务指标表无法核实。")
            label = _ANNUAL_LABEL[metric]
            annual_row = _amount_row(label + r"(?:[（(]元[）)])?", 1, exact=False).search(summary)
            quarterly_row = _amount_row(label, 4).search(quarter_row_text)
            if annual_row is None or quarterly_row is None:
                raise ValueError("未能在上一年度年报核对全年及分季度同一指标。")
            annual_amount = _decimal(annual_row[1])
            quarterly = tuple(map(_decimal, quarterly_row.groups()))
            if sum(quarterly) != annual_amount:
                raise ValueError("上一年度年报的分季度数据与全年金额不一致。")
            revision = None
            if company_code == peer_reports.WULIANGYE_CODE and year == 2025:
                revision_page = 8
                revision_text = re.sub(r"\s+", "", reader.pages[revision_page - 1].extract_text())
                if _REVISION not in revision_text:
                    raise ValueError("未能核对五粮液2025年年报分季度收入确认口径调整说明。")
                revision = {"text": _REVISION, **source(revision_page)}
    except (OSError, PdfReadError, NotImplementedError, IndexError) as error:
        raise ValueError(f"缺少或无法读取 {year} 年年报原件。") from error

    return annual_amount, quarterly, source(quarter_page), revision


def _suggestion(metric: str, required: Decimal, prior_q4: Decimal) -> tuple[str, str]:
    subject = "营收" if metric == "revenue" else "归母净利润"
    assumptions = ("核查四季度销量、价格及收入确认节奏"
                   if metric == "revenue" else "核查四季度销量、价格、收入确认节奏、毛利率及费用假设")
    if required > prior_q4:
        suggestion = f"达成原全年{subject}预测需要四季度金额超过上年同期，建议核查增量能否支持原预测。"
    else:
        suggestion = f"按上年四季度金额测算可以达到原全年{subject}预测，建议核查四季度实际经营假设。"
    next_step = f"{assumptions}，若更新后的测算无法支持目标，再重审全年预测。"
    return suggestion, next_step


def review(company_code: str, year: int, metric: str, target_yuan: str) -> dict | None:
    if company_code not in peer_reports.COMPANY_NAMES or year not in (2025, 2026) or metric not in _Q3_LABEL:
        raise ValueError("目前支持贵州茅台和五粮液2025、2026年的营业收入和归母净利润预测复核。")
    try:
        target = Decimal(target_yuan)
    except (InvalidOperation, TypeError) as error:
        raise ValueError("全年预测目标金额必须是有效数字。") from error
    if not target.is_finite():
        raise ValueError("全年预测目标金额必须是有效数字。")

    report = next((report for report in interim_reports.list_reports(quarterly=True)
                   if report.company_code == company_code and report.year == year), None)
    if report is None:
        return None
    try:
        path = interim_reports.report_path(report.id, quarterly=True)
        stat = path.stat()
        page, actual, prior_ytd = _read_quarter_amounts(path, year, metric, stat.st_mtime_ns, stat.st_size)
    except (OSError, PdfReadError, NotImplementedError) as error:
        raise ValueError("三季报原件无法读取。") from error

    annual, quarters, annual_source, revision = _annual_amounts(company_code, year - 1, metric)
    if prior_ytd != sum(quarters[:3]):
        raise ValueError("三季报上年同期累计金额与上年年报披露分季度数据不一致，需先核对会计口径。")
    prior_q4 = annual - prior_ytd
    required = target - actual
    flat = actual + prior_q4
    rate = (required / prior_q4 - 1) * 100 if prior_q4 > 0 else None
    suggestion, next_step = _suggestion(metric, required, prior_q4)
    result = {
        "report_id": report.id,
        "actual_yuan": f"{actual:.2f}",
        "prior_ytd_yuan": f"{prior_ytd:.2f}",
        "prior_annual_yuan": f"{annual:.2f}",
        "prior_q4_yuan": f"{prior_q4:.2f}",
        "required_q4_yuan": f"{required:.2f}",
        "required_q4_yoy_pct": f"{rate:.2f}" if rate is not None else None,
        "flat_annual_yuan": f"{flat:.2f}",
        "flat_gap_yuan": f"{flat - target:.2f}",
        "latest_source": {
            "page": page,
            "report_url": f"/reports/followups/quarterly/{report.id}/pdf#page={page}",
            "public_source_url": f"{report.source_url}#page={page}",
        },
        "annual_source": dict(annual_source),
        "suggestion": suggestion,
        "next_step": next_step,
    }
    if revision is not None:
        result["annual_revision"] = dict(revision)
    return result


def preview(company_code: ForecastCompany, year: ForecastYear, metric: ForecastMetric,
            target_yuan: ForecastAmount) -> ForecastReviewResult:
    if metric == "revenue" and target_yuan.startswith("-"):
        raise ValueError("营业收入预测金额不能为负。")
    result = review(company_code, year, metric, target_yuan)
    if result is None:
        raise MissingQuarterlyReport("请在财报工具中补充这家公司对应年份的三季报。")
    return ForecastReviewResult.model_validate(result)
