"""Import full interim reports and query their consolidated operating cash flow."""
from dataclasses import asdict, dataclass
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from src.peer_compare import METRICS, asks_cash_flow_cause
from src.peer_reports import COMPANY_NAMES, REPORT_DIR as ANNUAL_REPORT_DIR, mentioned_companies


ROUTE = "interim_cash_flow"
REPORT_DIR = ANNUAL_REPORT_DIR / "interim"
_OFFICIAL_URL = re.compile(
    r"https://static\.cninfo\.com\.cn/finalpage/(\d{4}-\d{2}-\d{2}/\d{8,16})\.(?i:pdf)"
)
_ID = re.compile(r"\d{4}-\d{2}-\d{2}-\d{8,16}-[a-f0-9]{64}")
_MAX_BYTES = 32 * 1024 * 1024
_COVER_NAMES = {"600519": "贵州茅台酒股份有限公司", "000858": "宜宾五粮液股份有限公司"}
_CONSOLIDATED = re.compile(r"(?m)^(?:\d+[、.])?合并现金流量表$")
_OTHER_STATEMENT = re.compile(r"(?m)^(?:\d+[、.])?(?:合并|母公司)(?:现金流量表|资产负债表|利润表|所有者权益变动表)$")
_YUAN = re.compile(r"(?m)^单位[:：]元(?:币种[:：]人民币)?$")
_LINE = "经营活动产生的现金流量净额"
_AMOUNT = r"([-−]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})"
_CASH_ROW = re.compile(rf"(?m)^[ \t]*{_LINE}(?:[（(]元[）)])?[ \t]+{_AMOUNT}[ \t]+{_AMOUNT}[ \t]*$")
_PERIOD = re.compile(r"半年度|半年报|中报|上半年|(?<!\d)1\s*[-－—–~～至到]\s*6\s*月|H1", re.IGNORECASE)
_CONFLICT = re.compile(
    r"年报|年度报告|全年|下半年|单季|季度|[一二三四1234]季|Q[1-4]|H2|"
    r"母公司|单体|归母|预测|预估|重述|追溯|调整前|调整后|环比|上期|下期|同期环比|现金流入|现金流出|"
    r"净利|利润|营收|营业收入|分红|投资现金流|筹资现金流|销售(?:收款|回款)|(?:今年|去年|前年|明年)",
    re.IGNORECASE,
)
_YEAR = re.compile(r"(?<!\d)20\d{2}(?!\d)")
_BOTH = re.compile(r"两家|二者|两家公司|两者|这两|对比|比较")
_CHANGE_AMOUNT = re.compile(r"多或少多少|(?:多|少|增加|减少)(?:了)?多少(?![个百分点%])|差额|变动额|变化额")


class DownloadError(ValueError):
    pass


@dataclass(frozen=True)
class InterimReport:
    id: str
    company_code: str
    company_name: str
    year: int
    source_url: str
    page: int
    current_yuan: str
    previous_yuan: str


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _download(url: str) -> bytes:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with build_opener(_NoRedirects()).open(request, timeout=20) as response:
            return response.read(_MAX_BYTES + 1)
    except (OSError, URLError) as error:
        raise DownloadError("下载失败，请检查巨潮资讯 PDF 链接是否可直接打开。") from error


def _compact(text: str) -> str:
    return re.sub(r"[^\S\n]+", "", text)


def _cash_flow(reader: PdfReader, year: int) -> tuple[int, str, str]:
    period = re.compile(rf"{year}年(?:半年度|1[-－—–至]6月).*{year - 1}年(?:半年度|1[-－—–至]6月)")
    in_statement = has_yuan = has_period = False
    for page_number, page in enumerate(reader.pages, 1):
        text = page.extract_text().replace("\xa0", " ")
        lines = text.splitlines()
        for line in lines:
            compact = _compact(line)
            if _OTHER_STATEMENT.fullmatch(compact):
                in_statement = bool(_CONSOLIDATED.fullmatch(compact))
                has_yuan = has_period = False
            if not in_statement:
                continue
            has_yuan |= bool(_YUAN.fullmatch(compact))
            has_period |= bool(period.search(compact))
            if has_yuan and has_period and (row := _CASH_ROW.fullmatch(line)):
                current, previous = (value.replace(",", "").replace("−", "-") for value in row.groups())
                return page_number, current, previous
    raise ValueError("未能在合并现金流量表中核对本期和上年同期的经营现金流净额。")


def _read_pdf(content: bytes) -> tuple[str, int, int, str, str]:
    if len(content) > _MAX_BYTES or not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
        raise ValueError("请提供可打开且不超过 32 MB 的 PDF 文件。")
    try:
        reader = PdfReader(BytesIO(content))
        if not reader.pages:
            raise ValueError("PDF 内没有可读取的页面。")
        cover = _compact(reader.pages[0].extract_text())
        period = re.search(r"(20\d{2})年半年度报告(?:全文)?$", cover, re.MULTILINE)
        company = next((code for code, name in _COVER_NAMES.items() if name in cover), None)
        if not company or not period or "半年度报告摘要" in cover:
            raise ValueError("请粘贴贵州茅台或五粮液的半年度报告完整版链接。")
        year = int(period[1])
        return company, year, *_cash_flow(reader, year)
    except (PdfReadError, NotImplementedError) as error:
        raise ValueError("PDF 内容无法读取。") from error


def _write_atomic(path: Path, content: bytes) -> None:
    pending = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as file:
            pending = Path(file.name)
            file.write(content)
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def report_path(report_id: str) -> Path:
    return REPORT_DIR / f"{report_id}.pdf"


def find_report(report_id: str) -> InterimReport | None:
    if not _ID.fullmatch(report_id) or not report_path(report_id).is_file():
        return None
    try:
        return InterimReport(**json.loads((REPORT_DIR / f"{report_id}.json").read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None


def list_reports() -> list[InterimReport]:
    reports = [report for path in REPORT_DIR.glob("*.json") if (report := find_report(path.stem))]
    return sorted(reports, key=lambda report: (report.year, report.id), reverse=True)


def import_report(url: str) -> InterimReport:
    match = _OFFICIAL_URL.fullmatch(url.strip())
    if not match:
        raise ValueError("请粘贴巨潮资讯的 PDF 直链，地址以 https://static.cninfo.com.cn/finalpage/ 开头。")
    source_url = f"https://static.cninfo.com.cn/finalpage/{match[1]}.PDF"
    filing = match[1].replace("/", "-")
    for path in REPORT_DIR.glob(f"{filing}-*.json"):
        if existing := find_report(path.stem):
            return existing

    content = _download(source_url)
    company, year, page, current, previous = _read_pdf(content)
    report_id = f"{filing}-{sha256(content).hexdigest()}"
    report = InterimReport(report_id, company, COMPANY_NAMES[company], year, source_url, page, current, previous)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    if not report_path(report_id).exists():
        _write_atomic(report_path(report_id), content)
    metadata = json.dumps(asdict(report), ensure_ascii=False).encode("utf-8")
    _write_atomic(REPORT_DIR / f"{report_id}.json", metadata)
    return report


def is_interim_question(question: str) -> bool:
    return bool(_PERIOD.search(question))


def _comparison_line(report: InterimReport, rate: Decimal | None, show_change: bool) -> str:
    current, previous = Decimal(report.current_yuan), Decimal(report.previous_yuan)
    change = current - previous
    direction = "增加" if change > 0 else "减少" if change < 0 else "持平"
    if show_change:
        comparison = f"同比{direction} {abs(change) / 100_000_000:,.2f} 亿元" if change else "同比持平"
    elif rate is not None:
        comparison = f"同比{direction} {abs(rate):.2f}%" if change else "同比持平"
        if previous < 0:
            comparison += "（按上年同期绝对值计算）"
    else:
        comparison = f"同比{direction}（上年同期为零）"
    if previous > 0 > current:
        comparison += "，由正转负"
    elif previous < 0 < current:
        comparison += "，由负转正"
    return (
        f"{report.company_name} {comparison}，从 {previous / 100_000_000:,.2f} 亿元"
        f"变为 {current / 100_000_000:,.2f} 亿元。"
        f" [来源: {report.company_name} {report.year}年中报 P{report.page}]"
    )


def answer(question: str, annual_filter: int | None) -> tuple[str, list[dict], dict]:
    if _CONFLICT.search(_PERIOD.sub("", question)) or asks_cash_flow_cause(question):
        raise ValueError("中报问答目前支持上半年合并经营现金流净额及同比，请写明一个中报年份。")
    if not re.search(METRICS[1][2], question):
        raise ValueError("中报问答目前支持经营现金流净额及同比。")

    years = {int(year) for year in _YEAR.findall(question)}
    if len(years) > 1 or (annual_filter is not None and years != {annual_filter}):
        raise ValueError("请确认问题和年份筛选一致，并指定一个中报年份。")

    companies = mentioned_companies(question)
    if not companies and _BOTH.search(question):
        companies = set(COMPANY_NAMES)
    if not companies:
        raise ValueError("请写明贵州茅台、五粮液，或指明对比两家。")

    reports = [report for report in list_reports() if report.company_code in companies]
    year = next(iter(years), reports[0].year if reports else None)
    if year is None:
        raise ValueError("请先导入对应公司的中报。")
    selected = {report.company_code: report for report in reversed(reports) if report.year == year}
    missing = [name for code, name in COMPANY_NAMES.items() if code in companies - selected.keys()]
    if missing:
        raise ValueError(f"请先导入{'、'.join(missing)}的 {year} 年中报。")

    selected_reports = [selected[code] for code in COMPANY_NAMES if code in selected]
    lines = [f"对比 {year} 年上半年与 {year - 1} 年上半年，指标为合并经营现金流净额。"]
    hits = []
    rows = []
    show_change = bool(_CHANGE_AMOUNT.search(question))
    for report in selected_reports:
        current, previous = Decimal(report.current_yuan), Decimal(report.previous_yuan)
        rate = (current - previous) * 100 / abs(previous) if previous else None
        public_url = f"{report.source_url}#page={report.page}"
        lines.append(_comparison_line(report, rate, show_change))
        rows.append({
            "company_code": report.company_code,
            "company_name": report.company_name,
            "metric": "合并经营现金流净额",
            "yoy_pct": f"{rate:.2f}" if rate is not None else None,
            "cells": [
                {"year": period, "amount_yuan": amount, "page": report.page, "public_source_url": public_url}
                for period, amount in [(year - 1, report.previous_yuan), (year, report.current_yuan)]
            ],
        })
        hits.append({
            "id": report.id,
            "year": year,
            "page": report.page,
            "score": 1,
            "direct": True,
            "company_code": report.company_code,
            "report_type": "interim",
            "report_url": f"/reports/interim/{report.id}/pdf#page={report.page}",
            "public_source_url": public_url,
            "text": (f"合并现金流量表 · {_LINE}（元）\n"
                     f"{year} 年上半年 {Decimal(report.current_yuan):,.2f}\n"
                     f"{year - 1} 年上半年 {Decimal(report.previous_yuan):,.2f}"),
        })
    return "\n".join(lines), hits, {
        "period": "interim", "years": [year - 1, year], "rows": rows, "conclusion": "",
    }
