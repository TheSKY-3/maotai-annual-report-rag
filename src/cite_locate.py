"""轴4 坐标级引用：把答案里的数字定位到年报页面上的框。

页码与 PDF 页序号 1:1（scripts/extract_text.py）。定位用精确值匹配
（容差 0），避免 0.2% 接地容差把相邻单元格误框；百分数与表格裸数
仍按 src.numeric 的归一规则互认。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile

import pdfplumber
from pdfplumber.display import DEFAULT_FILL

from src import claims, numeric
from src.config import PROJECT

RAW_DIR = PROJECT / "data" / "raw_pdfs"
_ROW_TOL = 3.0
_EXACT = Decimal(0)
_NUM_TOKEN = re.compile(r"^[\d,，.\-]+$")


@dataclass(frozen=True)
class Located:
    bbox: tuple[float, float, float, float]   # x0, top, x1, bottom（PDF 坐标）
    row_text: str


def _match(target, n, declared: str | None) -> bool:
    if numeric.same_value(target, n, _EXACT):
        return True
    # 表头声明"单位：万元"而单元格裸数：答案带单位时按声明还原再比
    if declared and target.kind == "money" and n.kind == "plain" and not n.unit:
        return target.value == n.value * numeric.MONEY_UNITS[declared]
    return False


def _span_bbox(w: dict, chars: list[dict], start: int, end: int) -> tuple:
    """词内数字的字符跨度框；整词命中直接用词框。"""
    if start == 0 and end == len(w["text"]):
        return (w["x0"], w["top"], w["x1"], w["bottom"])
    wc = sorted((c for c in chars
                 if w["x0"] - .5 <= c["x0"] and c["x1"] <= w["x1"] + .5
                 and abs(c["top"] - w["top"]) < 1.5), key=lambda c: c["x0"])
    piece = w["text"][start:end]
    i = "".join(c["text"] for c in wc).find(piece)
    if i < 0:
        return (w["x0"], w["top"], w["x1"], w["bottom"])
    span = wc[i:i + len(piece)]
    return (min(c["x0"] for c in span), min(c["top"] for c in span),
            max(c["x1"] for c in span), max(c["bottom"] for c in span))


def locate_number(year: int, page: int, raw: str) -> list[Located]:
    """该页上所有等于 raw 的数字框，按页面自上而下排序。

    中文散文整句会被 pdfplumber 并成一个 word，故在词内按数字 token
    匹配并取字符跨度框；表格裸数按页头声明单位还原后匹配。
    """
    with pdfplumber.open(RAW_DIR / f"moutai_{year}.pdf") as pdf:
        return _locate_on_page(pdf.pages[page - 1], [raw], allow_text=True)


def _locate_on_page(page, numbers: list[str], *, allow_text: bool = False) -> list[Located]:
    words = page.extract_words()
    chars = page.chars
    declared = numeric.declared_unit(page.extract_text() or "")
    targets = [numeric.parse_token(raw) for raw in numbers]
    plain_text = [raw for raw, target in zip(numbers, targets) if target is None] if allow_text else []
    targets = [target for target in targets if target is not None]
    out: list[Located] = []
    for w in words:
        spans = [(n.start, n.end) for n in numeric.iter_numbers(w["text"])
                 if any(_match(target, n, declared) for target in targets)]
        if any(raw in w["text"] for raw in plain_text):
            spans = [(0, len(w["text"]))]
        for start, end in spans:
            row = sorted((x for x in words if abs(x["top"] - w["top"]) < _ROW_TOL),
                         key=lambda x: x["x0"])
            out.append(Located(_span_bbox(w, chars, start, end),
                               " ".join(x["text"] for x in row)))
    return out


def _label_tokens(row_text: str) -> list[str]:
    return [t for t in row_text.split() if not _NUM_TOKEN.fullmatch(t)]


def choose(matches: list[Located], evidence_text: str) -> Located | None:
    """同页多处出现时，选行首标签出现在被引片段里的那一行。

    无标签信号（续行、纯数字行）时返回 None，交由调用方决定整组高亮
    或记为歧义，不猜。
    """
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    best_score, best = 0, None
    for m in matches:
        score = sum(1 for t in _label_tokens(m.row_text) if t in evidence_text)
        if score > best_score:
            best_score, best = score, m
    return best


RESOLUTION = 150
_BAND_PAD = 12.0
_BOX_PAD = 2.0


def _draw_crop(page, boxes: list[tuple], *, fill=DEFAULT_FILL, band_pad=_BAND_PAD):
    im = page.to_image(resolution=RESOLUTION)
    for x0, top, x1, bottom in boxes:
        im.draw_rect((x0 - _BOX_PAD, top - _BOX_PAD,
                      x1 + _BOX_PAD, bottom + _BOX_PAD),
                     fill=fill, stroke="red", stroke_width=3)
    scale = RESOLUTION / 72
    band_top = max(0.0, min(box[1] for box in boxes) - band_pad)
    band_bottom = min(page.height, max(box[3] for box in boxes) + band_pad)
    return im.annotated.crop((0, int(band_top * scale),
                              int(page.width * scale), int(band_bottom * scale)))


def render_crop(year: int, page: int, boxes: list[tuple], out_path) -> Path:
    """整页宽的横带裁剪 + 红框：行首标签与数字同框，读者一眼复核。"""
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with pdfplumber.open(RAW_DIR / f"moutai_{year}.pdf") as pdf:
        _draw_crop(pdf.pages[page - 1], boxes).save(out_path)
    return out_path


_AMOUNT_PAIR = r"-?[\d,]+\.\d{2} -?[\d,]+\.\d{2}"
_CASH_FLOW_NET = "经营活动产生的现金流量净额"
_CASH_FLOW_ROWS = {
    ("600519-2025", 6): (
        rf"{_CASH_FLOW_NET} {_AMOUNT_PAIR} -33\.46",
        r"经营活动产生的现金流量净额减少主要是[^\n]*\n收集团公司成员单位存款减少及不可随时支取的同业存款增加。",
    ),
    ("600519-2025", 64): (
        rf"销售商品、提供劳务收到的现\n{_AMOUNT_PAIR}\n金",
        rf"客户存款和同业存放款项净\n{_AMOUNT_PAIR}\n增加额",
    ),
    ("600519-2025", 65): (
        rf"收到其他与经营活动有关的\n60\(1\) {_AMOUNT_PAIR}\n现金",
        rf"存放中央银行和同业款项净\n{_AMOUNT_PAIR}\n增加额",
        rf"经营活动产生的现金流\n{_AMOUNT_PAIR}\n量净额",
    ),
    ("000858-2025", 17): (
        rf"经营活动现金流入小计 {_AMOUNT_PAIR} -10\.00%",
        rf"经营活动现金流出小计 {_AMOUNT_PAIR} -8\.82%",
        rf"{_CASH_FLOW_NET} {_AMOUNT_PAIR} -12\.47%",
    ),
    ("000858-2025", 59): (
        rf"销售商品、提供劳务收到的现金 {_AMOUNT_PAIR}",
        rf"购买商品、接受劳务支付的现金 {_AMOUNT_PAIR}",
        rf"支付的各项税费 {_AMOUNT_PAIR}",
    ),
    ("000858-2025", 60): (rf"{_CASH_FLOW_NET} {_AMOUNT_PAIR}",),
}


def has_cash_flow_crop(report_id: str, page: int) -> bool:
    return (report_id, page) in _CASH_FLOW_ROWS


def cash_flow_crop(pdf_path: Path, report_id: str, page: int) -> bytes | None:
    """Frame the report rows cited by the cash-flow investigation."""
    rows = _CASH_FLOW_ROWS.get((report_id, page))
    if not rows or not pdf_path.is_file():
        return None
    try:
        return _cash_flow_png(pdf_path, page, pdf_path.stat().st_mtime_ns, rows)
    except FileNotFoundError:
        return None


@lru_cache(maxsize=12)
def _cash_flow_png(path: Path, page: int, mtime_ns: int, rows: tuple[str, ...]) -> bytes | None:
    with pdfplumber.open(path) as pdf:
        if page > len(pdf.pages):
            return None
        report_page = pdf.pages[page - 1]
        boxes = []
        for row in rows:
            matches = report_page.search(rf"(?m)^{row}", return_chars=False, return_groups=False)
            if len(matches) != 1:
                return None
            match = matches[0]
            boxes.append((match["x0"], match["top"], match["x1"], match["bottom"]))
        image = BytesIO()
        _draw_crop(report_page, boxes, fill=(0, 0, 0, 0), band_pad=20).save(image, format="PNG")
        return image.getvalue()


def _safe_name(raw: str) -> str:
    return re.sub(r"[^\w.\-]", "_", raw)


def verify_citations(answer: str, evidence_text: str, out_dir, stem: str) -> list[dict]:
    """答案里每个指标数字 → 坐标 + 高亮图 + 是否歧义。

    数字取第一个含它的出处页；同页多处且无行首标签信号时整组高亮并
    记 ambiguous，不假装唯一。
    """
    spec = claims.citation_spec(answer)
    entries: list[dict] = []
    for number in spec["numbers"]:
        entry = {"number": number, "located": False, "ambiguous": False,
                 "year": None, "page": None, "boxes": [], "crop": None}
        for year, page in spec["pages"]:
            matches = locate_number(year, page, number)
            if not matches:
                continue
            picked = choose(matches, evidence_text)
            boxes = [picked.bbox] if picked else [m.bbox for m in matches]
            crop = render_crop(
                year, page, boxes,
                Path(out_dir) / f"{stem}_{year}p{page}_{_safe_name(number)}.png")
            entry.update(located=True, year=year, page=page, boxes=boxes,
                         ambiguous=picked is None and len(matches) > 1,
                         crop=str(crop))
            break
        entries.append(entry)
    return entries


def page_crop(year: int, page: int, numbers: list[str], out_dir, *, pdf_path: Path | None = None) -> Path | None:
    """界面用：该页上所有被引数字的一张整行横带高亮图；无命中返回 None。"""
    pdf_path = pdf_path or RAW_DIR / f"moutai_{year}.pdf"
    if not pdf_path.is_file() or page < 1:
        return None
    stat = pdf_path.stat()
    cache_key = f"{pdf_path}:{stat.st_mtime_ns}:{stat.st_size}:" + "\n".join(numbers)
    digest = hashlib.sha1(cache_key.encode("utf-8")).hexdigest()[:12]
    out = Path(out_dir) / f"ui_{pdf_path.stem}_p{page}_{digest}.png"
    if out.exists():
        return out
    with pdfplumber.open(pdf_path) as pdf:
        if page > len(pdf.pages):
            return None
        report_page = pdf.pages[page - 1]
        boxes = [match.bbox for match in _locate_on_page(report_page, numbers)]
        if not boxes:
            return None
        out.parent.mkdir(parents=True, exist_ok=True)
        # Multiple expanded evidence cards can request the same crop at once.
        with NamedTemporaryFile(dir=out.parent, delete=False) as temporary:
            temp_path = Path(temporary.name)
        try:
            _draw_crop(report_page, boxes).save(temp_path, format="PNG")
            temp_path.replace(out)
        except PermissionError:
            if not out.is_file():
                raise
        finally:
            temp_path.unlink(missing_ok=True)
    return out


def crop_for_source(hit: dict, spec: dict, out_dir) -> Path | None:
    """界面出处面板：为已引用的茅台年报页渲染高亮。"""
    if hit.get("company_code", "600519") != "600519":
        return None
    if not spec["numbers"] or (hit["year"], hit["page"]) not in set(spec["pages"]):
        return None
    return page_crop(hit["year"], hit["page"], spec["numbers"], out_dir)
