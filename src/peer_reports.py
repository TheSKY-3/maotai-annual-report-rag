"""五粮液年报原文检索。PDF 文本块按公司、年份和页码编号。"""
from dataclasses import asdict
from functools import lru_cache
import json
from pathlib import Path
import re

import jieba
from rank_bm25 import BM25Okapi

from src.chunking import chunk_fixed
from src.config import PROJECT
from src.hybrid import detect_page, detect_years
from src.report_scope import classify_page

MOUTAI_CODE = "600519"
WULIANGYE_CODE = "000858"
COMPANY_NAMES = {MOUTAI_CODE: "贵州茅台", WULIANGYE_CODE: "五粮液"}
COMPARISON_DATA = json.loads(Path(__file__).with_name("peer_revenue.json").read_text(encoding="utf-8"))
_WULIANGYE = next(row["reports"] for row in COMPARISON_DATA["companies"]
                 if row["company_code"] == WULIANGYE_CODE)
WULIANGYE_YEARS = tuple(map(int, _WULIANGYE))
REPORT_DIR = PROJECT / "data" / "raw_pdfs"

_NAMES = {
    MOUTAI_CODE: re.compile(r"茅台|(?<!\d)600519(?!\d)"),
    WULIANGYE_CODE: re.compile(r"五粮液|(?<!\d)000858(?!\d)"),
}
_HEADERS = re.compile(
    r"(?m)^\s*(?:\d+、\s*)?(?:(母公司|合并)"
    r"(?:资产负债表|利润表|现金流量表|所有者权益变动表|股东权益变动表)"
    r"|三、\s*公司基本情况)[ \t]*$"
)
_METRIC_ROW = {
    "营业收入": re.compile(r"(?m)^\s*营业收入[（(]元[）)]"),
    "经营现金流": re.compile(r"(?m)^\s*经营活动产生的现金流\s{2,}[\d,.-]+"),
}
_QUESTION_WORDS = re.compile(r"请问|是什么|是多少|有多少|多少|哪些|什么|如何|怎么|分别|的|[？?]")


def mentioned_companies(text: str) -> set[str]:
    return {code for code, pattern in _NAMES.items() if pattern.search(text)}


def citation_label(year: int, page: int, company_code: str = MOUTAI_CODE) -> str:
    prefix = "五粮液 " if company_code == WULIANGYE_CODE else ""
    return f"{prefix}{year}年报 P{page}"


def public_wuliangye_url(year: int, page: int) -> str:
    return f"{_WULIANGYE[str(year)]['url']}#page={page}"


@lru_cache(maxsize=32)
def _pdf_page(path: Path, page: int, mtime_ns: int, size: int) -> str:
    from pypdf import PdfReader

    with path.open("rb") as report:
        pages = PdfReader(report).pages
        return pages[page - 1].extract_text(extraction_mode="layout") if 1 <= page <= len(pages) else ""


def read_pdf_page(filename: str, page: int) -> str:
    path = REPORT_DIR / filename
    try:
        stat = path.stat()
        return _pdf_page(path, page, stat.st_mtime_ns, stat.st_size)
    except FileNotFoundError:
        return ""


def _tokens(text: str) -> list[str]:
    return [token for token in jieba.cut_for_search(text) if token.strip()]


@lru_cache(maxsize=4)
def _index(path: Path, year: int, mtime_ns: int, size: int):
    from pypdf import PdfReader

    chunks = []
    statement_level = None
    with path.open("rb") as file:
        for number, pdf_page in enumerate(PdfReader(file).pages, 1):
            text = pdf_page.extract_text(extraction_mode="layout")
            start = 0
            parts = []
            for header in _HEADERS.finditer(text):
                parts.append((text[start:header.start()], statement_level))
                start = header.start()
                statement_level = header.group(1)
            parts.append((text[start:], statement_level))
            for part, level in parts:
                scope = ({"level": level, "section": "报表"} if level else classify_page(part))
                for chunk in chunk_fixed([(number, part)], year, size=950, overlap=250):
                    chunks.append({
                        **asdict(chunk), "id": f"{WULIANGYE_CODE}-{chunk.id}-{len(chunks)}",
                        "company_code": WULIANGYE_CODE, "scope": scope,
                        "report_url": public_wuliangye_url(year, number),
                    })
    return chunks, BM25Okapi([_tokens(chunk["text"]) for chunk in chunks]) if chunks else None


def search_wuliangye(query: str, *, year: int, top_k: int = 5) -> list[dict]:
    path = REPORT_DIR / _WULIANGYE[str(year)]["filename"]
    try:
        stat = path.stat()
    except FileNotFoundError:
        return []
    chunks, ranker = _index(path, year, stat.st_mtime_ns, stat.st_size)
    if ranker is None:
        return []
    page = detect_page(query)
    if page is not None:
        return [dict(chunk, score=1.0, direct=True) for chunk in chunks if chunk["page"] == page][:top_k]

    # 公司和年份用于选库。查询词只留指标或正文描述。
    query = _NAMES[WULIANGYE_CODE].sub("", query)
    for mentioned_year in detect_years(query):
        query = re.sub(rf"{mentioned_year}\s*年(?:度报告|年度|报)?", "", query)
    query = query.strip()
    scores = ranker.get_scores(_tokens(_QUESTION_WORDS.sub(" ", query)))
    is_summary_query = not re.search(r"季度|分季度|分部|母公司|渠道|产品|业务|原因|为什么|对比|同比|增长|下降|增减|变化", query)
    metric = "经营现金流" if re.search(r"经营(?:活动产生的)?现金流", query) else "营业收入"
    boost_summary = is_summary_query and (metric == "经营现金流" or "营业收入" in query)

    def priority(i):
        chunk = chunks[i]
        headline = (boost_summary and "主要会计数据和财务指标" in chunk["text"]
                    and _METRIC_ROW[metric].search(chunk["text"]))
        return bool(headline), float(scores[i])

    indices = sorted(
        (i for i, chunk in enumerate(chunks)
         if scores[i] > 0 and ("母公司" in query or chunk["scope"]["level"] != "母公司")),
        key=priority, reverse=True,
    )
    return [dict(chunks[i], score=float(scores[i])) for i in indices[:top_k]]
