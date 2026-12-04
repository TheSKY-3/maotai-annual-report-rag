import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from src import api


PAYLOAD = {
    "company_code": "000858", "year": 2026,
    "report_id": "2026-10-28-1225630063-" + "a" * 64,
    "shares": "3881608005", "share_source": "公司三季报",
    "market_price": None, "market_date": None, "market_source": None,
    "target_profit_yuan": None, "target_revenue_yuan": None, "forecast_source": None,
    "scenarios": [
        {"name": name, "volume_pct": change, "price_pct": "0", "margin_pct": "25",
         "pe": "20", "rationale": "示例情景"}
        for name, change in [("bear", "-10"), ("base", "0"), ("bull", "10")]
    ],
}


def test_scenario_route_requires_company_and_year():
    with TestClient(api.app) as client:
        assert client.get("/reports/scenarios/baseline").status_code == 422


def test_scenario_baseline_route_uses_filing(monkeypatch):
    from src import scenario_analysis

    filing = {"company_code": "000858", "year": 2026, "report_id": PAYLOAD["report_id"]}
    monkeypatch.setattr(scenario_analysis, "baseline", lambda company, year: filing)
    with TestClient(api.app) as client:
        response = client.get("/reports/scenarios/baseline", params={"company_code": "000858", "year": 2026})
    assert response.status_code == 200
    assert response.json()["report_id"] == filing["report_id"]


def test_scenario_model_can_request_evidence_and_unknown_ids_are_removed(monkeypatch):
    from src import scenario_advice, scenario_analysis

    baseline = {"company_code": "000858", "company_name": "五粮液", "year": 2026,
                "report_id": PAYLOAD["report_id"], "sources": []}
    monkeypatch.setattr(scenario_analysis, "baseline", lambda *args: baseline)
    monkeypatch.setattr(scenario_analysis, "calculate", lambda req: {
        "baseline": baseline, "rows": [{"name": "base", "annual_profit_yuan": "12000000000.00"}],
        "inputs": req.model_dump(mode="json"), "notes": [], "range": {},
    })
    source = {"id": "E1", "label": "三季报", "page": 2,
              "report_url": "/reports/q3#page=2", "public_source_url": "https://example.com/a.pdf#page=2",
              "quote": "公司披露市场需求偏弱。"}
    monkeypatch.setattr(scenario_advice, "retrieve", lambda baseline, topics: [source] if topics == ["volume"] else [])
    sent = []
    responses = iter([
        {"topics": ["volume"]},
        {"summary": "核对销量假设", "assumption_checks": [
            {"claim": "检查终端销量", "evidence_ids": ["E1", "E999"]},
            {"claim": "核对渠道价格", "evidence_ids": ["E999"]}],
         "risks": ["季度价格和销量可能变动"], "next_steps": ["核对渠道数据"]},
    ])

    def create(**request):
        sent.append(request)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=json.dumps(next(responses), ensure_ascii=False))
        )])

    mock_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(api, "_resolve", lambda *args: (mock_client, "test"))
    with TestClient(api.app) as client:
        response = client.post("/reports/scenarios/advice", json={**PAYLOAD, "backend": "ollama"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["analysis"]["assumption_checks"][0]["evidence_ids"] == ["E1"]
    assert body["analysis"]["assumption_checks"][1]["evidence_ids"] == []
    assert body["analysis"]["assumption_checks"][1]["claim"].startswith("待核查")
    assert body["evidence"] == [source]
    assert "公司披露市场需求偏弱" in sent[1]["messages"][1]["content"]


def test_scenario_calculation_returns_conflict_if_filing_changes(monkeypatch):
    from src import scenario_analysis

    def updated(req):
        raise scenario_analysis.EvidenceChanged("财报已更新")

    monkeypatch.setattr(scenario_analysis, "calculate", updated)
    with TestClient(api.app) as client:
        response = client.post("/reports/scenarios/calculate", json=PAYLOAD)
    assert response.status_code == 409


def test_mimo_retries_invalid_structured_analysis_once(monkeypatch):
    from src import scenario_advice
    from src.config import MIMO_MODEL

    monkeypatch.setattr(scenario_advice, "retrieve", lambda *args: [])
    responses = iter([
        '{"topics":["volume"]}',
        '{"summary":"不完整"}',
        '{"summary":"前三季度利润下降","assumption_checks":[{"claim":"检查终端销量","evidence_ids":[]}],'
        '"risks":[],"next_steps":["核对渠道数据"]}',
    ])
    calls = []

    def create(**request):
        calls.append(request)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content=next(responses)),
        )])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    result = scenario_advice.generate(client, MIMO_MODEL, {
        "baseline": {"company_name": "五粮液", "year": 2026,
                     "actual_profit_yuan": "9710647471.03", "prior_ytd_profit_yuan": "6474551792.18"},
        "inputs": PAYLOAD, "rows": [], "notes": [],
    })
    assert "前三季度累计归母净利润同比增长" in result["analysis"]["summary"]
    assert "前三季度利润下降" not in result["analysis"]["summary"]
    context = json.loads(calls[-1]["messages"][1]["content"])
    assert context["已核实的前三季度累计"]["归母净利润"]["同比方向"] == "增长"
    assert len(calls) == 3
    assert calls[-1]["extra_body"] == {"thinking": {"type": "disabled"}}
