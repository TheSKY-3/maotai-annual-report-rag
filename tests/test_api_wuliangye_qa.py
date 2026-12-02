import json
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src import api, ask, claims, peer_reports


@pytest.mark.parametrize(("question", "page", "answer", "marker"), [
    ("2024年五粮液的营业收入是多少？", 7, "89,175,178,322.70元", "89,175,178,322.70"),
    ("2025年五粮液的经营活动产生的现金流量净额是多少？", 7, "29,706,259,919.13元", "29,706,259,919.13"),
    ("五粮液2025年报里直销模式包括哪些销售方式？", 10, "团购销售、专卖店和线上销售。", "天猫、京东"),
])
def test_ask_retrieves_wuliangye_pdf_evidence(monkeypatch, question, page, answer, marker):
    year = 2024 if "2024" in question else 2025
    if not (peer_reports.REPORT_DIR / f"wuliangye_{year}.pdf").is_file():
        pytest.skip("未下载五粮液原始 PDF")
    def respond(**request):
        prompt = request["messages"][-1]["content"]
        evidence = re.split(r"(?m)^\[(E\d+)\] ", prompt)
        assert all(text.startswith("五粮液") for text in evidence[2::2])
        eid = next(
            eid for eid, text in zip(evidence[1::2], evidence[2::2], strict=True)
            if text.startswith(f"五粮液 {year}年报 P{page}\n") and marker in text
        )
        assert "茅台" not in prompt
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
            "refused": False, "claims": [{"text": answer, "evidence": [eid]}],
        })))])

    model = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=respond)))
    monkeypatch.setattr(api, "_resolve", lambda *args: (model, "test-model"))
    monkeypatch.setattr(api, "gen_followups", lambda *args: [])
    def moutai_search(*args, **kwargs):
        pytest.fail("五粮液问题不应调用茅台检索")

    monkeypatch.setattr(api, "_get_search", lambda: moutai_search)
    response = TestClient(api.app).post("/ask", json={"question": question, "agent": True})
    assert response.status_code == 200, response.text
    meta = response.json()
    assert not meta["refused"] and not meta["degraded"]
    assert answer in meta["answer"]
    assert meta["citations"] == [f"五粮液 {year}年报 P{page}"]
    assert {(s["company_code"], s["page"]) for s in meta["sources"] if s["page"] == page} == {("000858", page)}
    assert all(s["company_code"] == "000858" for s in meta["sources"])
    url = next(s["report_url"] for s in meta["sources"] if s["page"] == page)
    assert url.endswith(f"#page={page}")
    assert TestClient(api.app).get(url, headers={"Range": "bytes=0-4"}).content == b"%PDF-"


def test_same_year_and_page_does_not_validate_another_company_number():
    evidence = claims.build_evidence([
        {"company_code": "000858", "year": 2025, "page": 7, "text": "营业收入40,528,509,770.23元"},
        {"company_code": "600519", "year": 2025, "page": 7, "text": "营业收入168,838,102,514.79元"},
    ])
    assert len(evidence) == 2 and evidence[0].citation != evidence[1].citation
    obj = {"claims": [{"text": "168,838,102,514.79元", "evidence": ["E1"]}]}
    _, errors, _ = claims.validate(obj, evidence, pages={"2025年报 P7": evidence[1].text})
    assert errors


def test_stream_refuses_unavailable_wuliangye_year_without_searching_moutai(monkeypatch):
    monkeypatch.setenv("RAG_STRUCTURED", "0")
    monkeypatch.setattr(api, "_resolve", lambda *args: (object(), "test-model"))
    def moutai_search(*args, **kwargs):
        pytest.fail("缺少年报时不可改查茅台")

    monkeypatch.setattr(api, "_get_search", lambda: moutai_search)
    response = TestClient(api.app).post("/ask/stream", json={"question": "五粮液2023年营业收入是多少？"})
    assert response.status_code == 200
    messages = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    meta = next(message["meta"] for message in messages if "meta" in message)
    assert meta["refused"] and "2023" in meta["answer"] and meta["sources"] == []


def test_moutai_question_keeps_original_search(monkeypatch):
    evidence = {"id": "2025-p006-c00", "year": 2025, "page": 6, "score": 1,
                "text": "营业收入168,838,102,514.79元"}
    monkeypatch.setattr(claims, "page_map", lambda: {})
    calls = []

    def search(query, **kwargs):
        calls.append(query)
        return [evidence]

    result = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
        "claims": [{"text": "168,838,102,514.79元", "evidence": ["E1"]}],
    })))])
    model = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **_: result)))
    question = "2025年茅台营业收入是多少？"
    meta = ask.answer_auto(model, search, question, "test-model")
    assert calls == [question] and meta["citations"] == ["2025年报 P6"]
    assert meta["sources"][0]["company_code"] == "600519"


def test_moutai_annual_operating_revenue_retrieves_the_report_row(monkeypatch):
    def respond(**request):
        prompt = request["messages"][-1]["content"]
        assert "[E1] 2025年报 P6" in prompt
        assert "营业收入 168,838,102,514.79 170,899,152,276.34" in prompt
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({
            "claims": [{"text": "2025年营业收入为168,838,102,514.79元", "evidence": ["E1"]}],
        })))])

    model = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=respond)))
    monkeypatch.setattr(api, "_resolve", lambda *args: (model, "test-model"))
    monkeypatch.setattr(api, "gen_followups", lambda *args: [])
    monkeypatch.setattr(api, "_get_search", lambda: lambda *args, **kwargs: [])
    response = TestClient(api.app).post("/ask", json={"question": "2025年贵州茅台的营业收入是多少？"})
    assert response.status_code == 200, response.text
    result = response.json()
    assert "168,838,102,514.79元" in result["answer"]
    assert result["citations"] == ["2025年报 P6"]
