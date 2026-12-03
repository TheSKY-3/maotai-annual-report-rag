"""Import official interim and third-quarter filings and read consolidated cash flow."""
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import lru_cache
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
_CONSOLIDATED = re.compile(r"(?:\d+[、.])?合并(年初到报告期末)?现金流量表")
_OTHER_STATEMENT = re.compile(
    r"(?:\d+[、.])?(?:合并|母公司)(?:年初到报告期末)?"
    r"(?:现金流量表|资产负债表|利润表|所有者权益变动表|股东权益变动表)"
)
_YUAN = re.compile(r"单位[:：]元(?:币种[:：]人民币)?(?:审计类型[:：](?:未)?经审计)?")
_LINE = "经营活动产生的现金流量净额"
_AMOUNT = r"([-−]?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{2})"
_CASH_ROW = re.compile(
    rf"[ \t]*{_LINE}(?:[（(]元[）)])?[ \t]+{_AMOUNT}[ \t]+{_AMOUNT}[ \t]*"
)
_SALES_ROW = re.compile(rf"[ \t]*销售商品、提供劳务收到的现金[ \t]+{_AMOUNT}[ \t]+{_AMOUNT}[ \t]*")
_SUMMARY_ROW = re.compile(
    rf"(?m)^[ \t]*{_LINE}(?:[（(]元[）)])?[ \t]+{_AMOUNT}[ \t]+{_AMOUNT}"
    r"(?:[ \t]+[-−+]?\d+(?:\.\d+)?[%％]?)?"
    r"(?:[ \t]*[（(]?注[ \t]*(\d+)[）)]?)?[ \t]*$"
)
_QUARTER_SUMMARY_ROW = re.compile(
    rf"(?m)^[ \t]*{_LINE}(?:[（(]元[）)])?[ \t]+[—–-][ \t]+[—–-][ \t]+{_AMOUNT}"
    r"[ \t]+([-−+]?\d+(?:\.\d+)?)%[ \t]*[（(]?注[ \t]*(\d+)[）)]?[ \t]*$"
)
_QUARTER_CHANGE_ROW = re.compile(rf"^{_LINE}([-−+]?\d+(?:\.\d+)?)[%％]?(.*)$")
_EXPLANATION_START = re.compile(
    rf"^{_LINE}(?:变动原因(?:说明)?[:：]|(?:同比)?(?:增加|增长|减少|下降|上升)"
    r"(?:的原因是|主要是|主要系|主要由于|主要为))"
)
_PARAGRAPH_START = re.compile(r"^(?:注\d+[:：]|[（(][一二三四五六七八九十]+[）)]|[一二三四五六七八九十\d]+[、.]|.{1,30}原因说明[:：])")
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
class CashLine:
    page: int
    current_yuan: str
    previous_yuan: str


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
    sales_cash: CashLine | None = None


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


def _amounts(row: re.Match) -> tuple[str, str]:
    current, previous = row.group(1, 2)
    return tuple(value.replace(",", "").replace("−", "-") for value in (current, previous))


def _cash_flow(reader: PdfReader, year: int, quarterly: bool) -> tuple[CashLine, CashLine | None]:
    period_text = r"(?:前三季度|1[-－—–至]9月)" if quarterly else r"(?:半年度|1[-－—–至]6月)"
    period = re.compile(rf"{year}年{period_text}.*{year - 1}年{period_text}")
    in_statement = has_yuan = has_period = False
    heading = None
    sales_cash = None
    recent = []
    for page_number, page in enumerate(reader.pages, 1):
        text = page.extract_text().replace("\xa0", " ")
        lines = text.splitlines()
        for line in lines:
            compact = _compact(line)
            if _OTHER_STATEMENT.fullmatch(compact):
                heading = _CONSOLIDATED.fullmatch(compact)
                in_statement = heading is not None and (quarterly or not heading[1])
                has_yuan = has_period = False
                sales_cash = None
                recent.clear()
            if not in_statement:
                continue
            has_yuan |= bool(_YUAN.fullmatch(compact))
            if not has_period:
                recent = (recent + [compact])[-5:]
                has_period = bool(period.search("".join(recent)))
            if quarterly and heading[1] and compact == "项目本期发生额上期发生额":
                has_period = True
            if has_yuan and has_period and (row := _SALES_ROW.fullmatch(line)):
                sales_cash = CashLine(page_number, *_amounts(row))
            if has_yuan and has_period and (row := _CASH_ROW.fullmatch(line)):
                return CashLine(page_number, *_amounts(row)), sales_cash
    raise ValueError("未能在合并现金流量表中核对本期和上年同期的经营现金流净额。")


def _read_pdf(content: bytes, quarterly: bool) -> tuple[str, int, CashLine, CashLine | None]:
    if len(content) > _MAX_BYTES or not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
        raise ValueError("请提供可打开且不超过 32 MB 的 PDF 文件。")
    try:
        reader = PdfReader(BytesIO(content))
        if not reader.pages:
            raise ValueError("PDF 内没有可读取的页面。")
        cover = _compact(reader.pages[0].extract_text())
        title = "第三季度报告" if quarterly else "半年度报告"
        period = re.search(rf"(20\d{{2}})年{title}(?:全文)?$", cover, re.MULTILINE)
        company = next((code for code, name in _COVER_NAMES.items() if name in cover), None)
        if not company or not period or f"{title}摘要" in cover:
            raise ValueError(f"请粘贴贵州茅台或五粮液的{title}中文版完整版链接。")
        year = int(period[1])
        net_cash, sales_cash = _cash_flow(reader, year, quarterly)
        if quarterly and sales_cash is None:
            raise ValueError("未能在三季报的合并现金流量表中核对销售收款。")
        return company, year, net_cash, sales_cash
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


def _directory(quarterly: bool) -> Path:
    return REPORT_DIR / "q3" if quarterly else REPORT_DIR


def report_path(report_id: str, *, quarterly: bool = False) -> Path:
    return _directory(quarterly) / f"{report_id}.pdf"


def _quarterly_current_version(filing: str) -> str | None:
    try:
        return (_directory(True) / f"{filing}.latest").read_text(encoding="ascii")
    except FileNotFoundError:
        return None


def find_report(report_id: str, *, quarterly: bool = False) -> InterimReport | None:
    if not _ID.fullmatch(report_id) or not report_path(report_id, quarterly=quarterly).is_file():
        return None
    try:
        metadata = json.loads((_directory(quarterly) / f"{report_id}.json").read_text(encoding="utf-8"))
        if metadata.get("sales_cash") is not None:
            metadata["sales_cash"] = CashLine(**metadata["sales_cash"])
        return InterimReport(**metadata)
    except FileNotFoundError:
        return None


def list_reports(*, quarterly: bool = False) -> list[InterimReport]:
    reports = []
    current_versions = {}
    for path in _directory(quarterly).glob("*.json"):
        if report := find_report(path.stem, quarterly=quarterly):
            filing = report.id.rsplit("-", 1)[0]
            if quarterly and filing not in current_versions:
                current_versions[filing] = _quarterly_current_version(filing)
            is_current = report.id == current_versions.get(filing)
            # Use the old import order for PDFs saved before current versions were recorded.
            version = path.stat().st_mtime_ns if quarterly else 0
            reports.append(((report.year, filing, is_current, version, report.id), report))
    return [report for _, report in sorted(reports, key=lambda entry: entry[0], reverse=True)]


def import_report(url: str, *, quarterly: bool = False) -> InterimReport:
    match = _OFFICIAL_URL.fullmatch(url.strip())
    if not match:
        raise ValueError("请粘贴巨潮资讯的 PDF 直链，地址以 https://static.cninfo.com.cn/finalpage/ 开头。")
    source_url = f"https://static.cninfo.com.cn/finalpage/{match[1]}.PDF"
    filing = match[1].replace("/", "-")
    directory = _directory(quarterly)
    if not quarterly:
        for path in directory.glob(f"{filing}-*.json"):
            if existing := find_report(path.stem):
                return existing

    content = _download(source_url)
    company, year, net, sales = _read_pdf(content, quarterly)
    report_id = f"{filing}-{sha256(content).hexdigest()}"
    report = InterimReport(report_id, company, COMPANY_NAMES[company], year, source_url,
                           net.page, net.current_yuan, net.previous_yuan, sales)
    directory.mkdir(parents=True, exist_ok=True)
    pdf = report_path(report_id, quarterly=quarterly)
    if not pdf.exists():
        _write_atomic(pdf, content)
    metadata = json.dumps(asdict(report), ensure_ascii=False).encode("utf-8")
    _write_atomic(directory / f"{report_id}.json", metadata)
    if quarterly:
        _write_atomic(directory / f"{filing}.latest", report_id.encode("ascii"))
    return report


def sales_cash(report: InterimReport) -> CashLine | None:
    if report.sales_cash is not None:
        return report.sales_cash
    # 中报旧索引只有净额，按需从原件补读销售收款。
    with report_path(report.id).open("rb") as file:
        _, sales = _cash_flow(PdfReader(file), report.year, quarterly=False)
        return sales


def is_interim_question(question: str) -> bool:
    return bool(_PERIOD.search(question))


def _disclosed_sentence(lines: list[str], start: int, prefix_end: int = 0) -> str | None:
    sentence = lines[start][prefix_end:]
    for line in lines[start + 1:start + 4]:
        if "。" in sentence or _PARAGRAPH_START.match(line):
            break
        sentence += line
    body, period, _ = sentence.partition("。")
    if period and 0 < len(body) <= 360:
        return body + period
    return None


def _quarter_change_explanation(text: str, rate: Decimal) -> str | None:
    compact = _compact(text).replace("现金流\n量净额", "现金流量净额")
    header = re.search(r"(?m)^项目名称变动比例[（(]%[）)]主要原因$", compact)
    if not header:
        return None
    lines = compact[header.end():].splitlines()
    for index, line in enumerate(lines):
        if _PARAGRAPH_START.match(line):
            break
        row = _QUARTER_CHANGE_ROW.fullmatch(line)
        if row and Decimal(row[1].replace("−", "-")) == round(rate, 2):
            return _disclosed_sentence(lines, index, row.start(2))
    return None


def _disclosure_on_page(text: str, report: InterimReport, quarterly: bool = False) -> str | None:
    # The summary row must match both consolidated amounts before we quote its explanation.
    text = text.replace("\xa0", " ")
    figures = report.current_yuan, report.previous_yuan
    if quarterly:
        current, previous = map(Decimal, figures)
        if not previous:
            return None
        rate = (current - previous) * 100 / abs(previous)
        row = next((row for row in _QUARTER_SUMMARY_ROW.finditer(text)
                    if Decimal(row[1].replace(",", "").replace("−", "-")) == current
                    and Decimal(row[2].replace("−", "-")) == round(rate, 2)), None)
        if row is None:
            return _quarter_change_explanation(text, rate)
    else:
        row = next((row for row in _SUMMARY_ROW.finditer(text) if _amounts(row) == figures), None)
    if row is None:
        return None

    note = row.group(3)
    note_prefix = re.compile(rf"^注{note}[:：]") if note else None
    lines = [line for line in _compact(text).splitlines() if line]
    for index, line in enumerate(lines):
        if note_prefix and (match := note_prefix.match(line)):
            if sentence := _disclosed_sentence(lines, index, match.end()):
                return sentence
        if _EXPLANATION_START.match(line):
            if sentence := _disclosed_sentence(lines, index):
                return sentence
    return None


@lru_cache(maxsize=32)
def _read_disclosure(path: Path, report: InterimReport, quarterly: bool) -> tuple[int, str] | None:
    try:
        with path.open("rb") as file:
            # Search the report overview and management discussion before the cash-flow statement.
            for page_number, page in enumerate(PdfReader(file).pages[:report.page - 1], 1):
                if quote := _disclosure_on_page(page.extract_text(), report, quarterly):
                    return page_number, quote
    except (OSError, PdfReadError, NotImplementedError):
        return None
    return None


def find_disclosure(report: InterimReport, *, quarterly: bool = False) -> tuple[int, str] | None:
    return _read_disclosure(report_path(report.id, quarterly=quarterly), report, quarterly)


def _evidence(report: InterimReport, page: int, text: str) -> dict:
    return {
        "id": f"{report.id}-p{page}",
        "year": report.year,
        "page": page,
        "score": 1,
        "direct": True,
        "company_code": report.company_code,
        "report_type": "interim",
        "report_url": f"/reports/interim/{report.id}/pdf#page={page}",
        "public_source_url": f"{report.source_url}#page={page}",
        "text": text,
    }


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
    if _CONFLICT.search(_PERIOD.sub("", question)):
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
    explain = asks_cash_flow_cause(question)
    disclosures = []
    for report in selected_reports:
        current, previous = Decimal(report.current_yuan), Decimal(report.previous_yuan)
        rate = (current - previous) * 100 / abs(previous) if previous else None
        public_url = f"{report.source_url}#page={report.page}"
        lines.append(_comparison_line(report, rate, show_change))
        rows.append({
            "company_code": report.company_code,
            "company_name": report.company_name,
            "report_id": report.id,
            "metric": "合并经营现金流净额",
            "yoy_pct": f"{rate:.2f}" if rate is not None else None,
            "cells": [
                {"year": period, "amount_yuan": amount, "page": report.page, "public_source_url": public_url}
                for period, amount in [(year - 1, report.previous_yuan), (year, report.current_yuan)]
            ],
        })
        hits.append(_evidence(
            report, report.page, f"合并现金流量表 · {_LINE}（元）\n"
            f"{year} 年上半年 {current:,.2f}\n{year - 1} 年上半年 {previous:,.2f}",
        ))
        if not explain:
            continue
        found = find_disclosure(report)
        if found is None:
            lines.append(f"{report.company_name}中报中暂未定位到可核对的说明。")
            continue
        page, quote = found
        source = _evidence(report, page, quote)
        hits.append(source)
        disclosures.append({field: source[field] for field in (
            "company_code", "page", "text", "report_url", "public_source_url",
        )})
        lines.append(f"{report.company_name}中报披露「{quote}」 [来源: {report.company_name} {year}年中报 P{page}]")

    comparison = {
        "period": "interim", "years": [year - 1, year], "rows": rows, "conclusion": "",
    }
    if explain:
        comparison["disclosures"] = disclosures
    return "\n".join(lines), hits, comparison
