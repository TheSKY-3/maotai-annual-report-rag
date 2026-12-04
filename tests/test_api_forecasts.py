import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src import api


PLAN = {
    "company_code": "000858",
    "year": 2026,
    "metric": "net_profit",
    "target_yuan": "15104000000.00",
    "source": "东吴证券中报点评",
    "forecast_date": "2026-08-30",
    "assumptions": "第四季度需求改善",
}
REPORT_ID = "2026-10-28-1225630063-" + "a" * 64
ROOT = "/reports/forecasts"


def fake_review():
    return {
        "report_id": REPORT_ID,
        "actual_yuan": "9710647471.03",
        "prior_ytd_yuan": "6474551792.18",
        "prior_annual_yuan": "8954257202.51",
        "prior_q4_yuan": "2479705410.33",
        "required_q4_yuan": "5393352528.97",
        "required_q4_yoy_pct": "117.50",
        "flat_annual_yuan": "12190352881.36",
        "flat_gap_yuan": "-2913647118.64",
        "latest_source": {"page": 8, "report_url": "/q3#page=8", "public_source_url": "https://example.com/q3#page=8"},
        "annual_source": {"page": 7, "report_url": "/annual#page=7", "public_source_url": "https://example.com/annual#page=7"},
        "suggestion": "优先重审原预测",
        "next_step": "核查销量、价盘和费用假设",
    }


def test_forecast_list_exists_for_new_session():
    with TestClient(api.app) as client:
        response = client.get(ROOT)
        assert response.status_code == 200
        assert response.json() == []


@pytest.fixture
def setup(monkeypatch, tmp_path):
    from src import forecast_reviews
    monkeypatch.setattr(forecast_reviews, "DB_PATH", tmp_path / "forecasts.sqlite3")
    evidence = [fake_review()]
    monkeypatch.setattr(forecast_reviews.forecast_evidence, "review", lambda *args: evidence[0])
    return evidence


def test_preview_does_not_save_forecast(setup):
    with TestClient(api.app) as client:
        inputs = {field: PLAN[field] for field in ("company_code", "year", "metric", "target_yuan")}
        assert client.post(ROOT + "/preview", json=inputs).json() == fake_review()
        assert client.get(ROOT).json() == []
        setup[0] = None
        assert client.post(ROOT + "/preview", json=inputs).status_code == 404


def test_forecast_saved_isolated_restored_and_duplicate_is_idempotent(setup):
    with TestClient(api.app) as client, TestClient(api.app) as other:
        created = client.post(ROOT, json=PLAN)
        assert created.status_code == 201
        item = created.json()
        assert item["target_yuan"] == PLAN["target_yuan"]
        assert item["source"] == PLAN["source"]
        assert item["review"]["flat_gap_yuan"] == "-2913647118.64"
        assert client.post(ROOT, json=PLAN).json()["id"] == item["id"]
        assert client.get(ROOT).json() == [item]
        assert other.get(ROOT).json() == []
        denied = other.post(f"{ROOT}/{item['id']}/decision", json={
            "report_id": REPORT_ID, "action": "maintain", "reason": "核查",
        })
        assert denied.status_code == 404


def test_decisions_preserve_versions_and_reject_mismatched_report(setup):
    with TestClient(api.app) as client:
        item = client.post(ROOT, json=PLAN).json()
        path = f"{ROOT}/{item['id']}/decision"
        decision = {"report_id": REPORT_ID, "action": "revise",
                    "revised_yuan": "12475000000.00", "reason": "重估四季度利润"}
        first = client.post(path, json=decision)
        assert first.status_code == 200
        assert first.json()["decisions"][0]["revised_yuan"] == "12475000000.00"
        assert first.json()["decisions"][0]["review"]["actual_yuan"] == "9710647471.03"
        assert len(client.post(path, json=decision).json()["decisions"]) == 1
        setup[0] = {**fake_review(), "report_id": "2026-11-01-1225630063-" + "b" * 64}
        assert client.post(path, json=decision).status_code == 409
        assert len(client.get(ROOT).json()[0]["decisions"]) == 1
        new_decision = {**decision, "report_id": setup[0]["report_id"], "action": "maintain", "revised_yuan": None}
        second = client.post(path, json=new_decision).json()
        assert len(second["decisions"]) == 2
        assert second["decisions"][0]["report_id"] == setup[0]["report_id"]
        assert second["decisions"][1]["report_id"] == REPORT_ID


def test_missing_report_preserves_original_plan_and_cannot_save_decision(setup):
    setup[0] = None
    with TestClient(api.app) as client:
        item = client.post(ROOT, json=PLAN).json()
        assert item["review"] is None
        assert item["forecast_date"] == "2026-08-30"
        assert client.get(ROOT).json() == [item]
        assert client.post(f"{ROOT}/{item['id']}/decision", json={
            "report_id": REPORT_ID, "action": "maintain", "reason": "核查",
        }).status_code == 409


@pytest.mark.parametrize("changes", [
    {"target_yuan": "NaN"}, {"target_yuan": "1.001"}, {"metric": "revenue", "target_yuan": "-1"},
    {"forecast_date": "2026-02-30"}, {"source": "   "},
])
def test_invalid_plan_rejected(setup, changes):
    with TestClient(api.app) as client:
        assert client.post(ROOT, json={**PLAN, **changes}).status_code == 422
        assert client.get(ROOT).json() == []


def test_forecast_from_reporting_day_cannot_be_used_as_pre_filing_forecast(setup):
    with TestClient(api.app) as client:
        item = client.post(ROOT, json={**PLAN, "forecast_date": "2026-10-28"}).json()
        assert item["review"] is None
        assert "预测日期" in item["evidence_error"]
