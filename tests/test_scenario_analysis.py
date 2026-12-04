from decimal import Decimal
import pytest
from pydantic import ValidationError

from src import forecast_evidence, interim_reports, peer_reports
from test_forecast_evidence import evidence


def request_payload(report_id):
    return {
        "company_code": "000858",
        "year": 2026,
        "report_id": report_id,
        "shares": "3881608005",
        "share_source": "总股本公告",
        "market_price": "100",
        "market_date": "2026-10-30",
        "market_source": "收盘价记录",
        "target_profit_yuan": "15104000000",
        "target_revenue_yuan": "45583000000",
        "forecast_source": "原预测",
        "scenarios": [
            {"name": "bear", "volume_pct": "0", "price_pct": "0", "margin_pct": "-100", "pe": "15", "rationale": "低净利率"},
            {"name": "base", "volume_pct": "0", "price_pct": "0", "margin_pct": "25", "pe": "20", "rationale": "平销量价格"},
            {"name": "bull", "volume_pct": "10", "price_pct": "10", "margin_pct": "30", "pe": "25", "rationale": "量价回升"},
        ],
    }


def test_baseline_uses_verified_q3_and_prior_annual_both_metrics(evidence):
    from src.scenario_analysis import baseline

    result = baseline("000858", 2026)
    assert result["report_id"] == evidence.report.id
    assert result["actual_revenue_yuan"] == "32858473964.34"
    assert result["actual_profit_yuan"] == "9710647471.03"
    assert result["prior_q4_revenue_yuan"] == "9890782115.26"
    assert result["prior_q4_profit_yuan"] == "2479705410.33"
    assert result["prior_q4_margin_pct"] == "25.07"
    assert result["shares"] is None
    assert sorted(source["page"] for source in result["sources"]) == [4, 5, 7, 7]
    assert result["annual_revision"]["page"] == 8


def test_evidence_version_must_match(evidence, monkeypatch):
    from src.scenario_analysis import baseline, calculate, ScenarioRequest, EvidenceChanged

    with pytest.raises(EvidenceChanged):
        calculate(ScenarioRequest(**request_payload("stale")))
    original = forecast_evidence.review

    def mismatched(company_code, year, metric, target_yuan):
        data = original(company_code, year, metric, target_yuan)
        if metric == "net_profit":
            data["report_id"] = "another-version"
        return data

    monkeypatch.setattr(forecast_evidence, "review", mismatched)
    with pytest.raises(ValueError, match="版本"):
        baseline("000858", 2026)


def test_requires_matching_report(evidence):
    from src.scenario_analysis import baseline

    with pytest.raises(ValueError, match="三季报"):
        baseline("600519", 2026)


def test_shares_require_consolidated_yuan_capital_and_matching_annual_shares(evidence):
    from src.scenario_analysis import baseline

    evidence.quarter.extend([
        "1、合并资产负债表\n编制单位：宜宾五粮液股份有限公司 2026年09月30日 单位：元\n"
        "项目 期末余额 期初余额",
        "股本 3,881,608,005.00 3,881,608,005.00",
        "母公司资产负债表\n单位：元\n股本 999.00 999.00",
    ])
    evidence.annual.extend([""] * (41 - len(evidence.annual)))
    evidence.annual.append(
        "股份变动情况\n单位：股\n三、股份总数 3,881,608,005 100.00%   3,881,608,005 100.00%"
    )

    result = baseline("000858", 2026)
    assert result["shares"] == "3881608005"
    assert result["sources"][-1]["page"] == 42

    evidence.annual[41] = evidence.annual[41].replace(
        "3,881,608,005", "999", 2
    )
    evidence.annual_pdf.write_bytes(b"changed")
    result = baseline("000858", 2026)
    assert result["shares"] is None
    assert all("股本" not in source["label"] for source in result["sources"])


def test_scenario_uses_multiplicative_volume_price_and_unrounded_eps(evidence):
    from src.scenario_analysis import calculate, ScenarioRequest

    result = calculate(ScenarioRequest(**request_payload(evidence.report.id)))
    bear, base, bull = result["rows"]
    assert [row["name"] for row in result["rows"]] == ["bear", "base", "bull"]
    assert Decimal(base["q4_revenue_yuan"]) == Decimal("9890782115.26")
    assert Decimal(base["q4_profit_yuan"]) == Decimal("2472695528.82")
    assert Decimal(base["annual_profit_yuan"]) == Decimal("12183342999.85")
    assert Decimal(base["annual_revenue_yuan"]) == Decimal("42749256079.60")
    assert Decimal(base["valuation_yuan"]) == Decimal("62.77")
    assert Decimal(base["profit_gap_yuan"]) == Decimal("-2920657000.16")
    assert Decimal(base["revenue_gap_yuan"]) == Decimal("-2833743920.40")
    assert Decimal(bull["q4_revenue_yuan"]) == Decimal("11967846359.46")
    assert Decimal(bull["valuation_yuan"]) == Decimal("85.67")
    assert Decimal(bear["annual_profit_yuan"]) < 0
    assert bear["valuation_yuan"] is None
    assert bear["upside_pct"] is None
    assert result["range"] == {"low_yuan": "62.77", "high_yuan": "85.67"}


def test_market_and_target_optional(evidence):
    from src.scenario_analysis import calculate, ScenarioRequest

    payload = request_payload(evidence.report.id)
    for field in ("market_price", "market_date", "market_source", "target_profit_yuan", "target_revenue_yuan", "forecast_source"):
        payload[field] = None
    result = calculate(ScenarioRequest(**payload))
    assert result["rows"][1]["valuation_yuan"] is not None
    assert result["rows"][1]["upside_pct"] is None
    assert result["rows"][1]["profit_gap_yuan"] is None
    assert result["rows"][1]["revenue_gap_yuan"] is None


@pytest.mark.parametrize(("price", "position"), [("50", "以下"), ("70", "以内"), ("100", "以上")])
def test_decision_notes_compare_forecasts_and_market_range(evidence, price, position):
    from src.scenario_analysis import calculate, ScenarioRequest

    payload = request_payload(evidence.report.id)
    payload["target_profit_yuan"] = "12500000000"
    payload["target_revenue_yuan"] = "42749256079.60"
    payload["market_price"] = price
    notes = calculate(ScenarioRequest(**payload))["notes"]
    assert any("归母净利润" in note and "乐观" in note and "悲观、基准" in note and "低于" in note
               for note in notes)
    assert any("营业收入" in note and "三个情景均达到" in note for note in notes)
    assert any("市场参考价" in note and position in note and "用户假设" in note for note in notes)


def test_decision_notes_warn_about_inverted_scenarios(evidence):
    from src.scenario_analysis import calculate, ScenarioRequest

    payload = request_payload(evidence.report.id)
    payload["scenarios"][0]["volume_pct"] = "100"
    payload["scenarios"][0]["margin_pct"] = "50"
    payload["scenarios"][0]["pe"] = "100"
    notes = calculate(ScenarioRequest(**payload))["notes"]
    assert any("核查" in note and "顺序" in note and "估值" in note and "净利润" in note for note in notes)


@pytest.mark.parametrize(("field", "value"), [
    ("shares", "0"), ("shares", "NaN"), ("shares", "Infinity"), ("shares", "1.5"),
    ("share_source", ""), ("market_price", "-1"), ("market_date", "2026-02-30"),
    ("market_date", None), ("market_source", None), ("target_revenue_yuan", "-1"),
    ("forecast_source", None), ("scenarios", []),
])
def test_invalid_request_inputs(evidence, field, value):
    from src.scenario_analysis import ScenarioRequest

    payload = request_payload(evidence.report.id)
    payload[field] = value
    with pytest.raises(ValidationError):
        ScenarioRequest(**payload)


@pytest.mark.parametrize(("field", "value"), [
    ("name", "base"), ("volume_pct", "-100.01"), ("price_pct", "-100.01"),
    ("pe", "0"), ("margin_pct", "101"), ("margin_pct", "NaN"), ("rationale", ""),
])
def test_invalid_or_duplicate_scenarios(evidence, field, value):
    from src.scenario_analysis import ScenarioRequest

    payload = request_payload(evidence.report.id)
    payload["scenarios"][0][field] = value
    with pytest.raises(ValidationError):
        ScenarioRequest(**payload)


def test_zero_sales_and_all_losses_have_no_estimates(evidence, monkeypatch):
    from src.scenario_analysis import calculate, ScenarioRequest

    payload = request_payload(evidence.report.id)
    original = forecast_evidence.review

    def no_profit(company_code, year, metric, target_yuan):
        data = original(company_code, year, metric, target_yuan)
        if metric == "net_profit":
            data["actual_yuan"] = "0.00"
        return data

    monkeypatch.setattr(forecast_evidence, "review", no_profit)
    for scenario in payload["scenarios"]:
        scenario["margin_pct"] = "-1"
    payload["scenarios"][0]["volume_pct"] = "-100"
    result = calculate(ScenarioRequest(**payload))
    assert result["rows"][0]["annual_profit_yuan"] == "0.00"
    assert result["range"] == {"low_yuan": None, "high_yuan": None}


@pytest.mark.parametrize(("company", "actual_revenue", "actual_profit", "q4_revenue", "q4_profit", "shares", "share_page"), [
    ("000858", "32858473964.34", "9710647471.03", "9890782115.26", "2479705410.33", "3881608005", 6),
    ("600519", "130970743649.04", "64467425981.95", "40384394858.93", "17693320389.50", "1250081601", 7),
])
def test_local_official_2026_reports(company, actual_revenue, actual_profit, q4_revenue, q4_profit, shares, share_page):
    from src.scenario_analysis import baseline

    matching = [report for report in interim_reports.list_reports(quarterly=True)
                if report.company_code == company and report.year == 2026]
    if not matching or not (peer_reports.REPORT_DIR / forecast_evidence._annual_report(company, 2025)["filename"]).exists():
        pytest.skip("需要本地原件")
    result = baseline(company, 2026)
    assert result["actual_revenue_yuan"] == actual_revenue
    assert result["actual_profit_yuan"] == actual_profit
    assert result["prior_q4_revenue_yuan"] == q4_revenue
    assert result["prior_q4_profit_yuan"] == q4_profit
    assert result["shares"] == shares
    assert any(source["page"] == share_page and "股本" in source["label"] for source in result["sources"])
