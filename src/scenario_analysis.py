"""Evidence-backed deterministic annual earnings and P/E valuation scenarios."""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from functools import lru_cache
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator
from pypdf.errors import PdfReadError

from src import forecast_evidence, interim_reports, peer_reports


class EvidenceChanged(ValueError):
    """The selected third-quarter filing is no longer the current evidence."""


_NUMERIC = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_SHARES = re.compile(r"(?:股本|实收资本[（(]或股本[）)])")
_ANNUAL_SHARE_PAGES = {
    ("600519", 2024): 2, ("600519", 2025): 47,
    ("000858", 2024): 47, ("000858", 2025): 42,
}
_SCENARIO_LABELS = {"bear": "悲观", "base": "基准", "bull": "乐观"}


def _number(value: str) -> Decimal:
    try:
        result = Decimal(value)
    except (InvalidOperation, TypeError) as error:
        raise ValueError("请填写有效数字。") from error
    # Bound numeric precision and exponent to keep fixed-point output manageable.
    if (not _NUMERIC.fullmatch(value) or not result.is_finite()
            or len(result.as_tuple().digits) > 32 or abs(result.adjusted()) > 40):
        raise ValueError("请填写有效的有限数字（最多32位有效数字）。")
    return result


def _format(value: Decimal, places: int = 2) -> str:
    rounded = value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    return f"{rounded.copy_abs() if not rounded else rounded:.{places}f}"


class ScenarioAssumption(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: Literal["bear", "base", "bull"]
    volume_pct: str
    price_pct: str
    margin_pct: str
    pe: str
    rationale: str

    @model_validator(mode="after")
    def validate_assumptions(self):
        if _number(self.volume_pct) < -100 or _number(self.price_pct) < -100:
            raise ValueError("销量和价格的变动幅度不得低于 -100%。")
        if not -100 <= _number(self.margin_pct) <= 100:
            raise ValueError("归母净利率假设须在 -100% 至 100% 内。")
        if _number(self.pe) <= 0:
            raise ValueError("市盈率必须为正数。")
        if not self.rationale:
            raise ValueError("请填写情景假设依据。")
        return self


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    company_code: Literal["600519", "000858"]
    year: Literal[2025, 2026]
    report_id: str
    shares: str
    share_source: str
    market_price: str | None = None
    market_date: date | None = None
    market_source: str | None = None
    target_profit_yuan: str | None = None
    target_revenue_yuan: str | None = None
    forecast_source: str | None = None
    scenarios: list[ScenarioAssumption]

    @field_validator("market_date", mode="before")
    @classmethod
    def validate_date(cls, value):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value)):
            raise ValueError("市场价格日期请使用 YYYY-MM-DD 格式。")
        return value

    @model_validator(mode="after")
    def validate_inputs(self):
        shares = _number(self.shares)
        if shares <= 0 or shares != shares.to_integral_value():
            raise ValueError("总股数须为正整数，单位为股。")
        if not self.share_source or not self.report_id:
            raise ValueError("请提供总股数来源及三季报版本。")
        if len(self.scenarios) != 3 or {row.name for row in self.scenarios} != set(_SCENARIO_LABELS):
            raise ValueError("必须填写且仅填写悲观、基准、乐观三个情景。")
        if self.market_price is not None:
            if _number(self.market_price) <= 0:
                raise ValueError("市场价格须为正数，单位为元/股。")
            if self.market_date is None or not self.market_source:
                raise ValueError("请同时填写市场价格、日期和来源。")
        elif self.market_date is not None or self.market_source:
            raise ValueError("请同时填写市场价格、日期和来源。")
        if self.target_profit_yuan is not None:
            _number(self.target_profit_yuan)
        if self.target_revenue_yuan is not None and _number(self.target_revenue_yuan) < 0:
            raise ValueError("全年营收预测金额不得为负值。")
        has_target = self.target_profit_yuan is not None or self.target_revenue_yuan is not None
        if has_target != bool(self.forecast_source):
            raise ValueError("填写原全年预测目标时，请同时填写预测来源。")
        return self


def _share_capital(reader, year: int) -> tuple[int, Decimal, Decimal] | None:
    """Find the two explicitly dated columns of the consolidated balance sheet."""
    amount_row = forecast_evidence._amount_row(_SHARES.pattern, 2)
    date_pattern = re.compile(rf"{year}年0?9月30日")
    previous_date = f"{year - 1}年12月31日"
    in_statement = has_yuan = has_dates = has_current = False
    for page_number, page in enumerate(reader.pages, 1):
        for line in page.extract_text().replace("\xa0", " ").splitlines():
            compact = interim_reports._compact(line)
            if heading := forecast_evidence._HEADING.fullmatch(compact):
                in_statement = heading[1] == "合并" and heading[3] == "资产负债表"
                has_yuan = has_dates = has_current = False
            if not in_statement:
                continue
            has_yuan |= bool(re.search(r"单位[:：]元(?:$|币种[:：]人民币)", compact))
            has_current |= bool(date_pattern.search(compact))
            has_dates |= (bool(date_pattern.search(compact)) and previous_date in compact
                          or has_current and compact == "项目期末余额期初余额")
            if has_yuan and has_dates and (row := amount_row.fullmatch(line)):
                return page_number, *map(forecast_evidence._decimal, row.groups())
    return None


@lru_cache(maxsize=32)
def _read_share_capital(path: Path, year: int, mtime_ns: int, size: int):
    with path.open("rb") as file:
        return _share_capital(interim_reports.PdfReader(file), year)


@lru_cache(maxsize=16)
def _read_prior_annual_shares(path: Path, company: str, year: int, mtime_ns: int, size: int):
    """Verify the annual share count in shares, independently of the yuan-denominated balance."""
    page_number = _ANNUAL_SHARE_PAGES[(company, year)]
    with path.open("rb") as file:
        reader = forecast_evidence.PdfReader(file)
        text = reader.pages[page_number - 1].extract_text()
    if (company, year) == ("600519", 2024):
        if match := re.search(r"公司总股本\s*([\d,]+)\s*股", text):
            return page_number, Decimal(match[1].replace(",", ""))
    elif "单位：股" in interim_reports._compact(text) and "股份变动" in text:
        if match := re.search(r"(?m)^三、股份总数[ \t]+.*?[ \t]+([\d,]+)[ \t]+100(?:\.00)?%?[ \t]*$", text):
            return page_number, Decimal(match[1].replace(",", ""))
    return None


def _share_evidence(company_code: str, year: int, report_id: str) -> tuple[str | None, list[dict]]:
    """Infer the current share count from the report when the one-yuan par value is verified."""
    report = interim_reports.find_report(report_id, quarterly=True)
    if report is None:
        return None, []
    try:
        path = interim_reports.report_path(report_id, quarterly=True)
        stat = path.stat()
        capital = _read_share_capital(path, year, stat.st_mtime_ns, stat.st_size)
        annual = forecast_evidence._annual_report(company_code, year - 1)
        annual_path = peer_reports.REPORT_DIR / annual["filename"]
        annual_stat = annual_path.stat()
        share_count = _read_prior_annual_shares(annual_path, company_code, year - 1,
                                                annual_stat.st_mtime_ns, annual_stat.st_size)
    except (OSError, ValueError, IndexError, PdfReadError, NotImplementedError):
        return None, []
    if capital is None or share_count is None:
        return None, []
    page, current, previous = capital
    annual_page, previous_shares = share_count
    # Same prior-year closing capital in yuan and share count in shares establish a par value of 1 yuan.
    if previous != previous_shares or previous <= 0 or current <= 0 or current != current.to_integral_value():
        return None, []
    return str(current.to_integral_value()), [
        {
            "id": "q3-shares",
            "label": "三季报合并资产负债表期末股本（按每股面值1元换算总股数）",
            "page": page,
            "report_url": f"/reports/followups/quarterly/{report.id}/pdf#page={page}",
            "public_source_url": f"{report.source_url}#page={page}",
        },
        {
            "id": "annual-shares",
            "label": "上年年报股份总数（核对三季报上年末股本及每股面值）",
            "page": annual_page,
            "report_url": f"/compare/revenue/reports/{company_code}-{year - 1}#page={annual_page}",
            "public_source_url": f"{annual['url']}#page={annual_page}",
        },
    ]


def baseline(company_code: str, year: int) -> dict:
    revenue = forecast_evidence.review(company_code, year, "revenue", "0")
    profit = forecast_evidence.review(company_code, year, "net_profit", "0")
    if revenue is None or profit is None:
        raise ValueError("请先导入对应公司及年份的三季报。")
    report_id = revenue["report_id"]
    if report_id != profit["report_id"]:
        raise EvidenceChanged("三季报证据版本已更新，请刷新后重新计算。")
    prior_revenue = Decimal(revenue["prior_q4_yuan"])
    if prior_revenue <= 0:
        raise ValueError("上年四季度营业收入须为正数，才能建立量价测算基线。")
    prior_profit = Decimal(profit["prior_q4_yuan"])
    shares, share_sources = _share_evidence(company_code, year, report_id)
    sources = [
        {"id": "q3-revenue", "label": "三季报合并累计营业收入", **revenue["latest_source"]},
        {"id": "q3-profit", "label": "三季报合并累计归母净利润", **profit["latest_source"]},
        {"id": "annual-revenue", "label": "上年年报四季度营业收入", **revenue["annual_source"]},
        {"id": "annual-profit", "label": "上年年报四季度归母净利润", **profit["annual_source"]},
        *share_sources,
    ]
    result = {
        "company_code": company_code,
        "company_name": peer_reports.COMPANY_NAMES[company_code],
        "year": year,
        "report_id": report_id,
        "actual_revenue_yuan": revenue["actual_yuan"],
        "actual_profit_yuan": profit["actual_yuan"],
        "prior_ytd_revenue_yuan": revenue["prior_ytd_yuan"],
        "prior_ytd_profit_yuan": profit["prior_ytd_yuan"],
        "prior_q4_revenue_yuan": revenue["prior_q4_yuan"],
        "prior_q4_profit_yuan": profit["prior_q4_yuan"],
        "prior_q4_margin_pct": _format(prior_profit / prior_revenue * 100),
        "shares": shares,
        "sources": sources,
    }
    if revision := revenue.get("annual_revision"):
        result["annual_revision"] = revision
    return result


def _target_note(label: str, values: list[Decimal], target: Decimal) -> str:
    reached, below = [], []
    for name, value in zip(_SCENARIO_LABELS.values(), values):
        (reached if value >= target else below).append(name)
    if not reached:
        return f"全年{label}的三个情景均低于原预测。"
    if not below:
        return f"全年{label}的三个情景均达到原预测。"
    return (f"全年{label}方面，{'、'.join(reached)}情景达到原预测，"
            f"{'、'.join(below)}情景低于原预测。")


def _market_note(price: Decimal, valuations: list[Decimal]) -> str:
    if not valuations:
        return "按用户假设，三个情景均无法使用市盈率估值，市场参考价暂无可比估值区间。"
    if price < min(valuations):
        position = "以下"
    elif price > max(valuations):
        position = "以上"
    else:
        position = "以内"
    return f"市场参考价处于用户假设下可估情景估值区间{position}。"


def calculate(req: ScenarioRequest) -> dict:
    evidence = baseline(req.company_code, req.year)
    if req.report_id != evidence["report_id"]:
        raise EvidenceChanged("三季报证据版本已更新，请刷新后重新计算。")
    actual_revenue = Decimal(evidence["actual_revenue_yuan"])
    actual_profit = Decimal(evidence["actual_profit_yuan"])
    prior_q4_revenue = Decimal(evidence["prior_q4_revenue_yuan"])
    shares = Decimal(req.shares)
    market_price = Decimal(req.market_price) if req.market_price is not None else None
    target_revenue = Decimal(req.target_revenue_yuan) if req.target_revenue_yuan is not None else None
    target_profit = Decimal(req.target_profit_yuan) if req.target_profit_yuan is not None else None
    by_name = {scenario.name: scenario for scenario in req.scenarios}
    rows, valuations, annual_revenues, annual_profits = [], [], [], []
    with localcontext() as context:
        context.prec = 220
        for name in _SCENARIO_LABELS:
            scenario = by_name[name]
            q4_revenue = (prior_q4_revenue * (1 + Decimal(scenario.volume_pct) / 100)
                          * (1 + Decimal(scenario.price_pct) / 100))
            q4_profit = q4_revenue * Decimal(scenario.margin_pct) / 100
            annual_revenue = actual_revenue + q4_revenue
            annual_profit = actual_profit + q4_profit
            annual_revenues.append(annual_revenue)
            annual_profits.append(annual_profit)
            eps = annual_profit / shares
            valuation = eps * Decimal(scenario.pe) if annual_profit > 0 else None
            if valuation is not None:
                valuations.append(valuation)
            upside = (valuation / market_price - 1) * 100 if valuation is not None and market_price is not None else None
            rows.append({
                "name": name,
                "q4_revenue_yuan": _format(q4_revenue),
                "q4_profit_yuan": _format(q4_profit),
                "annual_revenue_yuan": _format(annual_revenue),
                "annual_profit_yuan": _format(annual_profit),
                "eps_yuan": _format(eps, 4),
                "valuation_yuan": _format(valuation) if valuation is not None else None,
                "upside_pct": _format(upside) if upside is not None else None,
                "profit_gap_yuan": _format(annual_profit - target_profit) if target_profit is not None else None,
                "revenue_gap_yuan": _format(annual_revenue - target_revenue) if target_revenue is not None else None,
            })
        value_range = {
            "low_yuan": _format(min(valuations)) if valuations else None,
            "high_yuan": _format(max(valuations)) if valuations else None,
        }
    decision_notes = []
    if target_revenue is not None:
        decision_notes.append(_target_note("营业收入", annual_revenues, target_revenue))
    if target_profit is not None:
        decision_notes.append(_target_note("归母净利润", annual_profits, target_profit))
    if market_price is not None:
        decision_notes.append(_market_note(market_price, valuations))
    inverted = [
        label for label, values in [
            ("营业收入", annual_revenues), ("归母净利润", annual_profits), ("可估情景估值", valuations),
        ] if values != sorted(values)
    ]
    if inverted:
        decision_notes.append(
            f"{'、'.join(inverted)}未按悲观、基准、乐观的情景顺序递增，请核查各情景的量价、净利率和市盈率组合。"
        )
    return {
        "baseline": evidence,
        "inputs": req.model_dump(mode="json"),
        "rows": rows,
        "notes": [
            "固定业务结构情景示例：四季度营业收入 = 上年四季度营业收入 × (1+销量变动%) × (1+价格变动%)。",
            "四季度归母净利润 = 四季度营业收入 × 情景归母净利率，全年金额为三季报累计实际金额加四季度测算金额。",
            "情景 EPS = 全年归母净利润 ÷ 用户填写的总股数，采用固定股数法，实际披露的 EPS 可能采用加权平均股数。",
            "PE 估值 = 未舍入的情景 EPS × 情景市盈率。涨跌幅 = (未舍入估值 ÷ 用户填写的市场价格 − 1) × 100%。",
            "全年归母净利润为零或负数的情景不适用 PE 估值，估值区间取可估情景的最低至最高值。",
            "全年预测差额 = 情景全年金额 − 用户填写的原全年预测目标。市场价格、日期和预测目标均由用户提供。",
            *decision_notes,
        ],
        "range": value_range,
    }
