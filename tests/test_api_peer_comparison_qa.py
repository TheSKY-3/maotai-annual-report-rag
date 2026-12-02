import json

import pytest
from fastapi.testclient import TestClient

from src import api


def answer(client, path, question, **options):
    response = client.post(path, json={"question": question, **options})
    assert response.status_code == 200, response.text
    if path == "/ask/stream":
        events = [json.loads(line[6:]) for line in response.text.splitlines()
                  if line.startswith("data: ")]
        return next(event["meta"] for event in events if "meta" in event)
    return response.json()


@pytest.mark.parametrize("path", ["/ask", "/ask/stream"])
def test_compare_two_companies_in_one_question_without_model(path, monkeypatch, tmp_path):
    monkeypatch.setenv("RAG_STRUCTURED", "0")
    monkeypatch.setattr(api, "_PEER_REPORT_DIR", tmp_path)

    def outside_comparison(*args, **kwargs):
        pytest.fail("标准指标对比不应启动向量检索或调用模型")

    monkeypatch.setattr(api, "_get_search", lambda: outside_comparison)
    monkeypatch.setattr(api, "gen_followups", outside_comparison)
    meta = answer(TestClient(api.app), path,
                  "对比茅台和五粮液2025年的营收和经营现金流，分别哪项降得更多？",
                  agent=True, history=[{"role": "user", "content": "刚打开项目"}])
    assert not meta["refused"]
    assert "贵州茅台的经营现金流净额降幅更大" in meta["answer"]
    assert "五粮液的营业收入降幅更大" in meta["answer"]
    assert len(meta["sources"]) == 4
    result = meta["comparison"]
    assert result["years"] == [2024, 2025]
    assert [(row["company_name"], row["metric"], row["yoy_pct"]) for row in result["rows"]] == [
        ("贵州茅台", "营业收入", "-1.21"), ("贵州茅台", "经营现金流净额", "-33.46"),
        ("五粮液", "营业收入", "-54.55"), ("五粮液", "经营现金流净额", "-12.47"),
    ]
    row = result["rows"][-1]
    assert row["cells"][1]["amount_yuan"] == "29706259919.13"
    assert row["cells"][1]["public_source_url"].endswith("H2_AN202604301821851584_1.pdf#page=7")
    assert "贵州茅台 2025年报 P6" in meta["citations"]
    assert "五粮液 2025年报 P7" in meta["citations"]
    assert meta["steps"] == [] and not meta["followups"]


def test_2024_sales_receipts_returns_only_that_year_and_each_source(monkeypatch):
    monkeypatch.setattr(api, "gen_followups", lambda *args: [])
    meta = answer(TestClient(api.app), "/ask", "2024年五粮液和贵州茅台销售收款分别是多少？")
    assert not meta["refused"]
    comparison = meta["comparison"]
    assert comparison["years"] == [2024]
    assert [row["yoy_pct"] for row in comparison["rows"]] == [None, None]
    assert [row["cells"][0]["amount_yuan"] for row in comparison["rows"]] == [
        "182645203339.89", "101868590728.87",
    ]
    assert {(s["company_code"], s["page"]) for s in meta["sources"]} == {("600519", 66), ("000858", 64)}


def test_annual_range_reads_both_years_with_a_shared_suffix():
    meta = answer(TestClient(api.app), "/ask", "对比茅台和五粮液2024、2025年的销售收款")
    assert meta["comparison"]["years"] == [2024, 2025]
    assert [row["yoy_pct"] for row in meta["comparison"]["rows"]] == ["0.74", "-10.28"]


@pytest.mark.parametrize(("question", "year", "expected"), [
    ("茅台和五粮液2024年营收同比多少？", None, "2023"),
    ("2023年五粮液和茅台的营收", None, "2024"),
    ("2023到2025年五粮液和茅台的营收", None, "2024"),
    ("对比五粮液和茅台2025年营收", 2024, "筛选"),
    ("茅台和五粮液2025年销售收款为何变化？", None, "原因"),
    ("2025年茅台和五粮液的营收和净利润分别多少？", None, "支持"),
    ("2025年一季度茅台和五粮液营收分别多少？", None, "年报"),
])
def test_compare_refuses_gaps_without_exporting(question, year, expected):
    meta = answer(TestClient(api.app), "/ask", question, year=year)
    assert meta["refused"] and expected in meta["answer"]
    assert meta.get("comparison") is None and not meta["sources"]
