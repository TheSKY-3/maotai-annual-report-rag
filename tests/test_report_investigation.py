import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src import api, peer_reports


QUESTION = "五粮液2025年销售收款降得比营收少，年报有什么证据能解释这个差异？"


@pytest.mark.parametrize("path", ["/ask", "/ask/stream"])
def test_investigation_lets_model_search_and_open_a_result(path, monkeypatch):
    if not (peer_reports.REPORT_DIR / "wuliangye_2025.pdf").is_file():
        pytest.skip("需要本地五粮液年报")

    def complete(**kwargs):
        prompt = kwargs["messages"][-1]["content"]
        if "已打开 E2 第8页" in prompt:
            assert "调整 2025 年部分业务收入确认" in prompt
            action = {"action": "finish", "evidence": ["E1", "E2"]}
        elif "已打开 E1 第83页" in prompt:
            assert "签收后确认收入" in prompt
            action = {"action": "read_report_page", "page": 8, "query": "收入确认调整"}
        elif "第83页" in prompt:
            action = {"action": "read_report_page", "page": 83, "query": "签收后确认收入"}
        else:
            action = {"action": "search_reports", "query": "经销模式 收入确认 具体政策"}
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            content=json.dumps(action), tool_calls=None,
        ))])

    backend = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    monkeypatch.setattr(api, "_resolve", lambda *args: (backend, "test-model"))
    monkeypatch.setattr(api, "gen_followups", lambda *args: pytest.fail("不额外生成追问"))
    response = TestClient(api.app).post(path, json={"question": QUESTION})
    assert response.status_code == 200
    if path.endswith("stream"):
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        meta = next(event["meta"] for event in events if event["type"] == "done")
    else:
        meta = response.json()
    assert meta["route"] == "report_investigation" and not meta["refused"]
    assert all(n in meta["answer"] for n in ("10.28%", "54.55%", "签收后确认收入", "证据不足"))
    assert len(meta["steps"]) >= 2
    assert {s["tool"] for s in meta["steps"]} >= {"search_reports", "read_report_page"}
    assert {(s["company_code"], s["year"], s["page"]) for s in meta["sources"]} == {
        ("000858", 2025, 7), ("000858", 2025, 59), ("000858", 2025, 83), ("000858", 2025, 8),
    }


def test_investigation_rejects_unavailable_year_without_calling_model(monkeypatch):
    monkeypatch.setattr(api, "_resolve", lambda *args: (object(), "test-model"))
    result = TestClient(api.app).post("/ask", json={"question": QUESTION.replace("2025", "2023")}).json()
    assert result["refused"] and not result["sources"]
