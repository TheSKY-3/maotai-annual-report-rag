import json
import os
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from src import api, interim_reports


HALF = "https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF"
QUARTER = "https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF"
OTHER_COMPANY = "https://static.cninfo.com.cn/finalpage/2026-10-31/1225649896.PDF"
ROOT = "/reports/followups"


@pytest.fixture
def client(monkeypatch, tmp_path):
    from src import cash_flow_followups

    monkeypatch.setattr(cash_flow_followups, "DB_PATH", tmp_path / "followups.db")
    monkeypatch.setattr(interim_reports, "REPORT_DIR", tmp_path / "interim")
    monkeypatch.delenv("RAG_API_TOKEN", raising=False)
    monkeypatch.setattr(interim_reports, "_download", lambda url: b"%PDF-" + url.encode() + b"\n%%EOF")

    def reader(content):
        raw = content.read()
        quarter = b"1225531252" not in raw
        company = "贵州茅台酒股份有限公司" if b"1225649896" in raw else "宜宾五粮液股份有限公司"
        title = "第三季度报告" if quarter else "半年度报告"
        prior = "200.00" if quarter else "100.00"
        current = "160.00" if quarter else "40.00"
        if b"REVISED" in raw:
            current = "150.00"
        heading = "3、合并年初到报告期末现金流量表" if quarter else "5、合并现金流量表"
        columns = "项目 本期发生额 上期发生额" if quarter else "项目 2026 年半年度 2025 年半年度"
        if company.startswith("贵州茅台"):
            heading = "合并现金流量表"
            columns = "项目 2026 年前三季度\n（1-9 月）\n2025 年前三季度"
        note = (
            "项目名称 变动比例（%） 主要原因\n经营活动产生的现金流\n量净额 -75.00\n"
            "主要是同业存款到期收回。"
            if company.startswith("贵州茅台") else
            "经营活动产生的现金流量净额（元） — — 5.00 -75.00%（注3）\n注 3：主要系收款政策调整。"
        )
        pages = [
            f"{company}\n2026 年{title}",
            note,
            f"{heading}\n单位：元\n{columns}\n销售商品、提供劳务收到的现金 {current} {prior}",
            "经营活动产生的现金流量净额 5.00 20.00",
            "母公司现金流量表\n销售商品、提供劳务收到的现金 999.00 99.00",
        ]
        return SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda page=page: page) for page in pages])

    monkeypatch.setattr(interim_reports, "PdfReader", reader)
    return TestClient(api.app)


def create(client):
    base = client.post("/reports/interim", json={"url": HALF}).json()
    request = {"report_id": base["id"], "metric": "sales_cash", "question": "  回款能否改善？  "}
    response = client.post(ROOT, json=request)
    assert response.status_code == 201, response.text
    return response.json(), request


def test_followup_waits_for_matching_quarter_and_keeps_a_citable_decision(client, monkeypatch):
    assert client.get(ROOT).json() == []
    item, create_request = create(client)
    assert item["status"] == "awaiting_report"
    assert item["question"] == "回款能否改善？"
    assert item["baseline"]["yoy_pct"] == "-60.00"
    assert item["baseline"]["public_source_url"] == HALF + "#page=3"
    assert client.post(ROOT, json=create_request).json()["id"] == item["id"]
    decision_url = f"{ROOT}/{item['id']}/decision"
    decision = {"report_id": "invalid", "action": "review_forecast", "reason": "回款仍低于去年同期"}
    assert client.put(decision_url, json=decision).status_code == 409
    assert client.post(f"{ROOT}/quarterly", json={"url": OTHER_COMPANY}).status_code == 200
    assert client.get(ROOT).json()[0]["status"] == "awaiting_report"

    report = client.post(f"{ROOT}/quarterly", json={"url": QUARTER})
    assert report.status_code == 200, report.text
    ready = client.get(ROOT).json()[0]
    assert ready["status"] == "awaiting_decision"
    assert ready["latest"]["current_yuan"] == "160.00"
    assert ready["latest"]["yoy_pct"] == "-20.00"
    assert ready["latest"]["public_source_url"] == QUARTER + "#page=3"
    assert ready["disclosure"]["public_source_url"] == QUARTER + "#page=2"
    assert ready["disclosure"]["text"] == "主要系收款政策调整。"
    pdf_path = ready["latest"]["report_url"].split("#")[0]
    assert client.get(pdf_path).headers["content-type"] == "application/pdf"
    assert len(client.get("/reports/interim").json()) == 1

    decision["report_id"] = report.json()["id"]
    result = client.put(decision_url, json=decision)
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "reviewed"
    assert result.json()["decisions"][0]["action"] == "review_forecast"
    assert client.put(decision_url, json=decision).json() == result.json()
    assert client.get(ROOT).json() == [result.json()]

    other = TestClient(api.app)
    assert other.get(ROOT).json() == []
    assert other.put(decision_url, json=decision).status_code == 404

    monkeypatch.setattr(interim_reports, "_download",
                        lambda url: b"%PDF-REVISED-" + url.encode() + b"\n%%EOF")
    revised = client.post(f"{ROOT}/quarterly", json={"url": QUARTER}).json()
    refreshed = client.get(ROOT).json()[0]
    assert refreshed["status"] == "awaiting_decision"
    assert refreshed["latest"]["report_id"] == revised["id"]
    assert refreshed["latest"]["yoy_pct"] == "-25.00"
    assert refreshed["decisions"][0]["report_id"] == report.json()["id"]
    assert refreshed["decisions"][0]["evidence_url"] == ready["latest"]["report_url"]
    assert client.get(pdf_path).content.startswith(b"%PDF-https://")
    assert client.put(decision_url, json=decision).status_code == 409


def test_quarter_disclosure_can_reference_matching_change_table(client):
    other_quarter = client.post(f"{ROOT}/quarterly", json={"url": OTHER_COMPANY})
    assert other_quarter.status_code == 200
    report = interim_reports.find_report(other_quarter.json()["id"], quarterly=True)
    assert interim_reports.find_disclosure(report, quarterly=True) == (2, "主要是同业存款到期收回。")


def test_followup_validates_question_decision_and_report_kind(client):
    item, request = create(client)
    assert client.post(ROOT, json={**request, "question": "   "}).status_code == 422
    assert client.post(ROOT, json={**request, "report_id": "missing"}).status_code == 404
    assert client.post(f"{ROOT}/quarterly", json={"url": HALF}).status_code == 422
    assert client.post("/reports/interim", json={"url": QUARTER}).status_code == 422
    report = client.post(f"{ROOT}/quarterly", json={"url": QUARTER}).json()
    result = client.put(f"{ROOT}/{item['id']}/decision", json={
        "report_id": report["id"], "action": "close", "reason": "   ",
    })
    assert result.status_code == 422


def test_review_advice_uses_verified_evidence_and_leaves_decision_for_user(client, monkeypatch):
    item, _ = create(client)
    path = f"{ROOT}/{item['id']}/advice"
    requests = []

    def complete(**kwargs):
        requests.append(kwargs)
        text = json.dumps({
            "action": "monitor",
            "reason": "累计销售收款仍低于上年同期。",
            "next_step": "用年报和三季报核对四季度单季回款。",
            "reassess_when": "四季度单季回款同比再度回落时，重审回款假设。",
        }, ensure_ascii=False)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    completions = SimpleNamespace(create=complete)
    model_client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    monkeypatch.setattr(api, "_resolve", lambda key, model, backend: (model_client, "test-model"))
    assert client.post(path, json={"report_id": "missing", "backend": "ollama"}).status_code == 409
    quarter = client.post(f"{ROOT}/quarterly", json={"url": QUARTER}).json()
    request = {"report_id": quarter["id"], "backend": "ollama"}
    with TestClient(api.app) as other:
        assert other.post(path, json=request).status_code == 404
    assert requests == []

    result = client.post(path, json=request)
    assert result.status_code == 200, result.text
    advice = result.json()
    assert advice["action"] == "monitor" and advice["report_id"] == quarter["id"]
    assert [entry["public_source_url"] for entry in advice["evidence"]] == [
        HALF + "#page=3", QUARTER + "#page=3", QUARTER + "#page=2",
    ]
    assert advice["quarter_delta"]["current_yuan"] == "120.00"
    assert advice["quarter_delta"]["yoy_pct"] == "20.00"
    assert client.get(ROOT).json()[0]["decisions"] == []
    assert len(requests) == 1
    model_data = json.loads(requests[0]["messages"][-1]["content"])
    assert model_data["question"] == "回款能否改善？"
    assert model_data["evidence"]["interim"]["current_yuan"] == "40.00"
    assert model_data["evidence"]["q3"]["previous_yuan"] == "200.00"
    assert model_data["evidence"]["disclosure"]["metric"] == "经营现金流净额"
    assert model_data["trend_summary"] == "上半年累计同比下降，前三季度累计同比下降，根据两期累计差额推算的第三季度单季同比增长。"


def test_review_advice_rejects_unsupported_output_and_missing_cloud_key(client, monkeypatch):
    item, _ = create(client)
    quarter = client.post(f"{ROOT}/quarterly", json={"url": QUARTER}).json()
    path = f"{ROOT}/{item['id']}/advice"
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    request = {"report_id": quarter["id"], "backend": "cloud"}
    assert client.post(path, json=request).status_code == 422

    result = {
        "action": "close", "reason": "回款恢复", "next_step": "核对年报",
        "reassess_when": "单季回款回落", "source_url": "https://example.com/invented",
    }
    def complete(**kwargs):
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(result)))])

    model_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    monkeypatch.setattr(api, "_resolve", lambda key, model, backend: (model_client, "test-model"))
    assert client.post(path, json={**request, "backend": "ollama"}).status_code == 502
    assert client.get(ROOT).json()[0]["decisions"] == []


def test_review_advice_discards_a_draft_if_the_filing_changes_during_generation(client, monkeypatch):
    from src import review_advice

    item, _ = create(client)
    quarter = client.post(f"{ROOT}/quarterly", json={"url": QUARTER}).json()
    monkeypatch.setattr(api, "_resolve", lambda *args: (None, "test-model"))

    def generate(*args):
        monkeypatch.setattr(interim_reports, "_download",
                            lambda url: b"%PDF-REVISED-" + url.encode() + b"\n%%EOF")
        revised = interim_reports.import_report(QUARTER, quarterly=True)
        for report_id in (quarter["id"], revised.id):
            metadata = interim_reports.report_path(report_id, quarterly=True).with_suffix(".json")
            os.utime(metadata, ns=(1_800_000_000_000_000_000,) * 2)
        return {"report_id": quarter["id"]}

    monkeypatch.setattr(review_advice, "generate", generate)
    path = f"{ROOT}/{item['id']}/advice"
    assert client.post(path, json={"report_id": quarter["id"], "backend": "ollama"}).status_code == 409
    record = client.get(ROOT).json()[0]
    assert record["latest"]["report_id"] != quarter["id"]
    assert record["decisions"] == []
