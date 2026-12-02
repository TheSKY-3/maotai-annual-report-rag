import subprocess
import sys
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from src import api


client = TestClient(api.app)


def test_revenue_comparison_returns_exact_values_and_their_report_pages(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)
    monkeypatch.setenv("RAG_API_TOKEN", "private-ask-token")
    monkeypatch.setenv("RAG_RATE_LIMIT", "1")
    monkeypatch.setattr(api, "RATE_BUCKETS", {})
    response = client.get("/compare/revenue")

    assert response.status_code == 200
    payload = response.json()
    assert payload["years"] == [2024, 2025]
    assert [(row["company_code"], row["yoy_pct"]) for row in payload["rows"]] == [
        ("600519", "-1.21"), ("000858", "-54.55"),
    ]
    cells = [cell for row in payload["rows"] for cell in row["revenue"]]
    assert [(cell["amount_yuan"], cell["source_url"].rsplit("/", 1)[1]) for cell in cells] == [
        ("170899152276.34", "1222993920.PDF#page=5"),
        ("168838102514.79", "1225114741.PDF#page=6"),
        ("89175178322.70", "H2_AN202504251662335463_1.pdf#page=7"),
        ("40528509770.23", "H2_AN202604301821851584_1.pdf#page=7"),
    ]
    assert api.RATE_BUCKETS == {}


def test_revenue_source_serves_the_catalogued_local_report(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)
    monkeypatch.setenv("RAG_API_TOKEN", "private-ask-token")
    report = b"%PDF-1.7\n%%EOF\n"
    (tmp_path / "wuliangye_2025.pdf").write_bytes(report)

    comparison = client.get("/compare/revenue")
    assert comparison.status_code == 200
    payload = comparison.json()
    source_url = payload["rows"][1]["revenue"][1]["source_url"]
    assert source_url == "/compare/revenue/reports/000858-2025#page=7"
    response = client.get(source_url)
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.content == report
    assert client.get("/compare/revenue/reports/unknown").status_code == 404


def test_operating_cash_flow_uses_verified_amounts_and_distinct_evidence_pages(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)
    (tmp_path / "wuliangye_2025.pdf").touch()
    moutai, wuliangye = client.get("/compare/revenue").json()["rows"]
    assert [(row["company_code"], row.get("cash_flow_yoy_pct")) for row in (moutai, wuliangye)] == [
        ("600519", "-33.46"), ("000858", "-12.47"),
    ]
    cells = [cell for row in (moutai, wuliangye) for cell in row["operating_cash_flow"]]
    assert [(c["year"], c["amount_yuan"], c["page"], c["source_url"].rsplit("/", 1)[1]) for c in cells] == [
        (2024, "92463692168.43", 5, "1222993920.PDF#page=5"),
        (2025, "61522204989.35", 6, "1225114741.PDF#page=6"),
        (2024, "33939755192.78", 7, "H2_AN202504251662335463_1.pdf#page=7"),
        (2025, "29706259919.13", 7, "000858-2025#page=7"),
    ]
    explanation = moutai["cash_flow_note"]
    assert explanation["kind"] == "company_explanation"
    assert "同业存款" in explanation["text"]
    assert explanation["source_url"] == cells[1]["source_url"]
    figures = wuliangye["cash_flow_note"]
    assert figures["kind"] == "reported_figures"
    assert "10.00%" in figures["text"] and "8.82%" in figures["text"]
    assert (figures["year"], figures["page"], figures["source_url"]) == (
        2025, 17, "/compare/revenue/reports/000858-2025#page=17",
    )


def test_sales_receipts_show_cash_flow_statement_pages_and_year_on_year_changes(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)
    (tmp_path / "wuliangye_2025.pdf").touch()

    response = client.get("/compare/revenue")
    assert response.status_code == 200
    moutai, wuliangye = response.json()["rows"]
    assert [row.get("sales_receipts_yoy_pct") for row in (moutai, wuliangye)] == ["0.74", "-10.28"]

    cells = moutai["sales_receipts"] + wuliangye["sales_receipts"]
    assert [(c["year"], c["amount_yuan"], c["page"], c["source_url"]) for c in cells] == [
        (2024, "182645203339.89", 66, "https://static.cninfo.com.cn/finalpage/2025-04-03/1222993920.PDF#page=66"),
        (2025, "183990403487.80", 64, "https://static.cninfo.com.cn/finalpage/2026-04-17/1225114741.PDF#page=64"),
        (2024, "101868590728.87", 64, "https://pdf.dfcfw.com/pdf/H2_AN202504251662335463_1.pdf#page=64"),
        (2025, "91400295974.06", 59, "/compare/revenue/reports/000858-2025#page=59"),
    ]


def test_comparison_provides_shareable_amount_sources_even_with_local_reports(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)
    (tmp_path / "moutai_2025.pdf").touch()

    response = client.get("/compare/revenue")
    assert response.status_code == 200
    moutai, wuliangye = response.json()["rows"]
    for row, report_ids, pages in [
        (moutai, ("1222993920.PDF", "1225114741.PDF"), [(5, 6), (5, 6), (66, 64)]),
        (wuliangye, ("H2_AN202504251662335463_1.pdf", "H2_AN202604301821851584_1.pdf"), [(7, 7), (7, 7), (64, 59)]),
    ]:
        for metric, expected_pages in zip(("revenue", "operating_cash_flow", "sales_receipts"), pages, strict=True):
            for cell, report_id, page in zip(row[metric], report_ids, expected_pages, strict=True):
                public_url = cell.get("public_source_url", "")
                assert public_url.startswith("https://")
                assert public_url.rsplit("/", 1)[1] == f"{report_id}#page={page}"

    assert moutai["sales_receipts"][1]["source_url"] == "/compare/revenue/reports/600519-2025#page=64"


def test_cash_flow_breakdown_reconciles_and_cites_each_report_line(monkeypatch, tmp_path):
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)
    (tmp_path / "moutai_2025.pdf").touch()

    response = client.get("/compare/revenue")
    assert response.status_code == 200
    rows = response.json()["rows"]
    expectations = [
        (
            "600519", "-30941487179.08", "-148895554.76",
            [
                ("存放中央银行和同业款项净增加额", "-17432511513.01", 65),
                ("客户存款和同业存放款项净增加额", "-16159477748.97", 64),
                ("收到其他与经营活动有关的现金", "1454197489.75", 65),
                ("销售商品、提供劳务收到的现金", "1345200147.91", 64),
            ],
            "/compare/revenue/reports/600519-2025",
        ),
        (
            "000858", "-4233495273.65", "721188533.73",
            [
                ("销售商品、提供劳务收到的现金", "-10468294754.81", 59),
                ("支付的各项税费", "3618000655.08", 59),
                ("购买商品、接受劳务支付的现金", "1895610292.35", 59),
            ],
            "https://pdf.dfcfw.com/pdf/H2_AN202604301821851584_1.pdf",
        ),
    ]

    for row, (code, total, other, items, report_url) in zip(rows, expectations, strict=True):
        assert row["company_code"] == code
        breakdown = row["cash_flow_breakdown"]
        assert (breakdown["total_yuan"], breakdown["other_yuan"]) == (total, other)
        assert [(item["label"], item["impact_yuan"], item["source_url"]) for item in breakdown["items"]] == [
            (label, impact, f"{report_url}#page={page}") for label, impact, page in items
        ]
        assert sum(Decimal(item["impact_yuan"]) for item in breakdown["items"]) + Decimal(other) == Decimal(total)


def test_cash_flow_breakdown_is_withheld_when_a_statement_line_does_not_reconcile(monkeypatch):
    report = api._PEER_REPORTS["600519-2025"]
    first_line = report.get("cash_flow_lines", [{}])[0]
    monkeypatch.setitem(first_line, "current_yuan", "0.00")

    response = client.get("/compare/revenue")
    assert response.status_code == 200
    moutai, wuliangye = response.json()["rows"]
    assert moutai.get("cash_flow_breakdown") is None
    assert moutai["cash_flow_yoy_pct"] == "-33.46"
    assert wuliangye["cash_flow_breakdown"]["total_yuan"] == "-4233495273.65"


def test_api_starts_with_a_data_volume_without_the_revenue_catalog(tmp_path):
    (tmp_path / "data").mkdir()
    result = subprocess.run(
        [sys.executable, "-c", """
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from src import config
config.PROJECT = Path(sys.argv[1])
from src.api import app
assert TestClient(app).get('/compare/revenue').status_code == 200
""", str(tmp_path)],
        cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=15,
    )
    assert result.returncode == 0, result.stderr
