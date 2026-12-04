import asyncio
from types import SimpleNamespace

import pytest

from src import interim_reports, peer_reports


QUARTER = "https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF"


def _reader(pages):
    return SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda text=text: text)
                                 for text in pages])


@pytest.fixture
def evidence(monkeypatch, tmp_path):
    from src import forecast_evidence

    monkeypatch.setattr(interim_reports, "REPORT_DIR", tmp_path / "interim")
    monkeypatch.setattr(interim_reports, "_download", lambda url: b"%PDF-\n%%EOF")
    quarter = [
        "宜宾五粮液股份有限公司\n2026 年第三季度报告",
        "营业收入（元） 4,441,799,422.57 -37.68% 32,858,473,964.34 7.25%",
        "合并利润表\n项目 2026 年第三季度 2025 年第三季度\n单位：元\n营业收入 12.00 3.00",
        "2、合并年初到报告期末利润表\n单位：元\n项目 本期发生额 上期发生额\n"
        "一、营业总收入 35,000,000,000.00 31,000,000,000.00\n"
        "其中：营业收入 32,858,473,964.34 30,637,727,654.97",
        "五、净利润（净亏损以“－”号填列） 9,969,286,777.24 6,786,973,050.17\n"
        "1.归属于母公司股东的净利润\n（净亏损以“-”号填列） 9,710,647,471.03 6,474,551,792.18",
        "3、合并年初到报告期末现金流量表\n单位：元\n项目 本期发生额 上期发生额\n"
        "销售商品、提供劳务收到的现金 10.00 20.00\n经营活动产生的现金流量净额 5.00 10.00",
        "母公司利润表\n单位：元\n项目 本期发生额 上期发生额\n营业收入 999.00 9.00",
    ]
    annual = [
        "宜宾五粮液股份有限公司\n2025 年年度报告",
        *[""] * 5,
        "六、主要会计数据和财务指标\n2025 年 2024 年 本年比上年增减 2023 年\n"
        "营业收入（元） 40,528,509,770.23 89,175,178,322.70 -54.55% 83,272,067,317.19\n"
        "归属于上市公司股东的\n净利润（元） 8,954,257,202.51 31,853,172,533.98 -71.89% 30,210,585,269.30\n"
        "八、分季度主要财务指标\n单位：元\n第一季度 第二季度 第三季度 第四季度\n"
        "营业收入 17,085,765,657.95 6,424,206,390.70 7,127,755,606.32 9,890,782,115.26\n"
        "归属于上市公司股东的净\n利润 4,416,313,048.41 207,537,666.72 1,850,701,077.05 2,479,705,410.33",
        "公司对2025年业务模式进行梳理，基于谨慎性原则，调整2025年部分业务收入确认相关核算。",
    ]
    annual_pdf = tmp_path / "wuliangye_2025.pdf"
    annual_pdf.touch()
    monkeypatch.setattr(peer_reports, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(interim_reports, "PdfReader", lambda *args: _reader(quarter))
    monkeypatch.setattr(forecast_evidence, "PdfReader", lambda *args: _reader(annual))
    report = interim_reports.import_report(QUARTER, quarterly=True)
    return SimpleNamespace(quarter=quarter, annual=annual, annual_pdf=annual_pdf, report=report)


@pytest.mark.parametrize(("metric", "target", "expected", "page"), [
    ("revenue", "45583000000", {
        "actual_yuan": "32858473964.34", "prior_ytd_yuan": "30637727654.97",
        "prior_annual_yuan": "40528509770.23", "prior_q4_yuan": "9890782115.26",
        "required_q4_yuan": "12724526035.66", "required_q4_yoy_pct": "28.65",
        "flat_annual_yuan": "42749256079.60", "flat_gap_yuan": "-2833743920.40",
    }, 4),
    ("net_profit", "15104000000", {
        "actual_yuan": "9710647471.03", "prior_ytd_yuan": "6474551792.18",
        "prior_annual_yuan": "8954257202.51", "prior_q4_yuan": "2479705410.33",
        "required_q4_yuan": "5393352528.97", "required_q4_yoy_pct": "117.50",
        "flat_annual_yuan": "12190352881.36", "flat_gap_yuan": "-2913647118.64",
    }, 5),
])
def test_wuliangye_forecast_uses_consolidated_ytd_and_adjusted_annual_q4(evidence, metric, target, expected, page):
    from src.forecast_evidence import review

    result = review("000858", 2026, metric, target)
    assert {key: result[key] for key in expected} == expected
    assert result["report_id"] == evidence.report.id
    assert result["latest_source"]["page"] == page
    assert result["latest_source"]["public_source_url"] == f"{QUARTER}#page={page}"
    assert result["annual_source"]["page"] == 7
    assert result["annual_revision"]["page"] == 8
    assert "谨慎性原则" in result["annual_revision"]["text"]
    assert "核查" in result["suggestion"] or "核查" in result["next_step"]


def test_no_matching_q3_returns_none(evidence):
    from src.forecast_evidence import review

    assert review("600519", 2026, "revenue", "100.00") is None
    assert review("000858", 2025, "revenue", "100.00") is None


def test_mcp_returns_structured_forecast_review_with_report_sources(evidence, monkeypatch):
    from mcp.shared.memory import create_connected_server_and_client_session
    from src import mcp_server

    def unexpected():
        pytest.fail("Forecast review should use the PDF evidence without calling the model or retriever")

    monkeypatch.setattr(mcp_server, "_resolve", unexpected)
    monkeypatch.setattr(mcp_server, "_get_search", unexpected)

    async def run():
        async with create_connected_server_and_client_session(mcp_server.mcp) as session:
            await session.initialize()
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert "ask_annual_report" in tools
            tool = tools["review_earnings_forecast"]
            assert tool.annotations.readOnlyHint
            assert "required_q4_yuan" in tool.outputSchema["properties"]
            args = {"company_code": "000858", "year": 2026, "metric": "net_profit",
                    "target_yuan": "15104000000"}
            result = await session.call_tool(tool.name, args)
            assert not result.isError
            payload = result.structuredContent
            assert payload["required_q4_yuan"] == "5393352528.97"
            assert payload["required_q4_yoy_pct"] == "117.50"
            assert payload["latest_source"]["public_source_url"] == f"{QUARTER}#page=5"
            assert payload["annual_source"]["public_source_url"].endswith(".pdf#page=7")
            assert payload["annual_revision"]["page"] == 8

            missing = await session.call_tool(tool.name, {**args, "year": 2025})
            assert missing.isError and "三季报" in missing.content[0].text
            negative = await session.call_tool(tool.name, {**args, "metric": "revenue", "target_yuan": "-1"})
            assert negative.isError and "不能为负" in negative.content[0].text
            bad_unit = await session.call_tool(tool.name, {**args, "target_yuan": "151.04亿元"})
            assert bad_unit.isError

    asyncio.run(run())


def test_missing_annual_report_requires_evidence(evidence):
    from src.forecast_evidence import review

    evidence.annual_pdf.unlink()
    with pytest.raises(ValueError, match="年报"):
        review("000858", 2026, "revenue", "45583000000")


def test_mismatched_prior_comparative_period_requires_evidence(evidence):
    from src.forecast_evidence import review

    evidence.quarter[3] = evidence.quarter[3].replace("30,637,727,654.97", "30,000,000,000.00")
    with pytest.raises(ValueError, match="口径"):
        review("000858", 2026, "revenue", "45583000000")


def test_rejects_single_quarter_or_parent_company_amount(evidence):
    from src.forecast_evidence import review

    evidence.quarter[3] = evidence.quarter[3].replace("合并年初到报告期末利润表", "母公司利润表")
    with pytest.raises(ValueError, match="合并"):
        review("000858", 2026, "revenue", "45583000000")


@pytest.mark.parametrize(("annual", "q4"), [("6,474,551,792.18", "0.00"), ("5,474,551,792.18", "-1,000,000,000.00")])
def test_nonpositive_prior_q4_has_no_yoy_percentage(evidence, annual, q4):
    from src.forecast_evidence import review

    evidence.annual[6] = evidence.annual[6].replace("8,954,257,202.51", annual).replace("2,479,705,410.33", q4)
    result = review("000858", 2026, "net_profit", "15104000000")
    assert result["required_q4_yoy_pct"] is None


@pytest.mark.parametrize(("year", "actual", "prior", "annual", "q1", "q2", "q3", "q4"), [
    (2025, "64,626,746,712.18", "60,827,552,118.51", "86,228,146,421.62",
     "24,065,262,374.15", "17,630,348,609.22", "19,131,941,135.14", "25,400,594,303.11"),
    (2026, "64,467,425,981.95", "64,626,746,712.18", "82,320,067,101.68",
     "26,847,474,238.76", "18,555,488,059.34", "19,223,784,414.08", "17,693,320,389.50"),
])
def test_moutai_explicit_ytd_period_and_wrapped_profit_labels(monkeypatch, tmp_path, year, actual, prior,
                                                            annual, q1, q2, q3, q4):
    from src import forecast_evidence

    monkeypatch.setattr(interim_reports, "REPORT_DIR", tmp_path / "interim")
    monkeypatch.setattr(interim_reports, "_download", lambda url: b"%PDF-\n%%EOF")
    quarter = [
        f"贵州茅台酒股份有限公司\n{year} 年第三季度报告",
        f"合并利润表\n单位：元 币种：人民币 审计类型：未经审计\n"
        f"项目 {year} 年前三季度（1-9 月） {year - 1} 年前三季度（1-9 月）\n"
        f"1.归属于母公司股东的净利润（净\n亏损以“-”号填列） {actual} {prior}",
        f"合并现金流量表\n单位：元 币种：人民币 审计类型：未经审计\n"
        f"项目 {year} 年前三季度（1-9 月） {year - 1} 年前三季度（1-9 月）\n"
        "销售商品、提供劳务收到的现金 10.00 20.00\n经营活动产生的现金流量净额 5.00 10.00",
    ]
    annual_pages = [
        f"贵州茅台酒股份有限公司\n{year - 1} 年年度报告",
        *[""] * (year - 2022),
        f"七、近三年主要会计数据和财务指标\n归属于上市公司股东的净\n利润 {annual} 1.00 10.00 3.00",
        f"九、{year - 1} 年分季度主要财务数据\n单位：元 币种：人民币\n"
        "第一季度 第二季度 第三季度 第四季度\n"
        f"归属于上市公司股东\n的净利润 {q1} {q2} {q3} {q4}",
    ]
    (tmp_path / f"moutai_{year - 1}.pdf").touch()
    monkeypatch.setattr(peer_reports, "REPORT_DIR", tmp_path)
    monkeypatch.setattr(interim_reports, "PdfReader", lambda *args: _reader(quarter))
    monkeypatch.setattr(forecast_evidence, "PdfReader", lambda *args: _reader(annual_pages))
    interim_reports.import_report(f"https://static.cninfo.com.cn/finalpage/{year}-10-31/1225649896.PDF", quarterly=True)

    result = forecast_evidence.review("600519", year, "net_profit", "90000000000")
    assert result["actual_yuan"] == actual.replace(",", "")
    assert result["prior_annual_yuan"] == annual.replace(",", "")
    assert result["prior_q4_yuan"] == q4.replace(",", "")


def test_reuses_verified_amounts_until_source_file_changes(evidence, monkeypatch):
    from src import forecast_evidence

    reads = []

    def read_quarter(*args):
        reads.append("quarter")
        return _reader(evidence.quarter)

    def read_annual(*args):
        reads.append("annual")
        return _reader(evidence.annual)

    monkeypatch.setattr(interim_reports, "PdfReader", read_quarter)
    monkeypatch.setattr(forecast_evidence, "PdfReader", read_annual)
    result = forecast_evidence.review("000858", 2026, "revenue", "45583000000")
    second = forecast_evidence.review("000858", 2026, "revenue", "45000000000")
    assert second["actual_yuan"] == result["actual_yuan"]
    assert second["required_q4_yuan"] == "12141526035.66"
    assert reads == ["quarter", "annual"]

    evidence.quarter[3] = evidence.quarter[3].replace("32,858,473,964.34", "32,000,000,000.00")
    with interim_reports.report_path(evidence.report.id, quarterly=True).open("ab") as file:
        file.write(b"revised")
    refreshed = forecast_evidence.review("000858", 2026, "revenue", "45000000000")
    assert refreshed["actual_yuan"] == "32000000000.00"
    assert reads == ["quarter", "annual", "quarter"]

    evidence.annual[7] = ""
    evidence.annual_pdf.write_bytes(b"revised")
    with pytest.raises(ValueError, match="调整说明"):
        forecast_evidence.review("000858", 2026, "revenue", "45000000000")
