"""P1 会话 API：匿名 session cookie、会话 CRUD、/ask 落库、session 归属。

生成端按 test_api_followups 同款 mock；存储用内存 SQLite，每测试隔离。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

from src import api, usage
from src.conversations import SqliteConversationStore

ANSWER = "1741.44 亿元 [来源: 2024年报 P5]"
QUESTION = "2024年营业总收入？"


def _meta():
    return {
        "question": QUESTION,
        "standalone_question": QUESTION,
        "answer": ANSWER,
        "refused": False,
        "sources": [{"year": 2024, "page": 5, "score": 0.9, "snippet": "..."}],
        "route": "direct", "steps": [], "structured": True,
        "citations": ["2024年报 P5"], "violations": [], "degraded": False,
    }


@pytest.fixture(autouse=True)
def _wire(monkeypatch):
    monkeypatch.setattr(api, "_store", SqliteConversationStore(":memory:"))

    def fake_answer(*a, **k):
        usage.record(prompt_tokens=7, completion_tokens=3)
        return _meta()

    def fake_stream(*a, **k):
        usage.record(prompt_tokens=7, completion_tokens=3)
        yield {"type": "status", "label": "检索中"}
        yield {"type": "delta", "text": ANSWER}
        yield {"type": "done", "meta": _meta()}

    monkeypatch.setattr(api, "_get_search", lambda: None)
    monkeypatch.setattr(api, "_resolve",
                        lambda key, model, backend=None: (object(), "deepseek-flash"))
    monkeypatch.setattr(api, "answer_auto", fake_answer)
    monkeypatch.setattr(api, "answer_auto_stream", fake_stream)
    monkeypatch.setattr(api, "gen_followups", lambda *a, **k: [])
    monkeypatch.setattr(api._LOGGER, "info", lambda line: None)
    yield


@pytest.mark.parametrize("path", ["/ask", "/ask/stream", "history"])
def test_moutai_cross_year_comparison_includes_chart_data(path, monkeypatch):
    question = "对比贵州茅台2024年和2025年的营业总收入，画成柱状图。"
    meta = {
        **_meta(), "question": question, "standalone_question": question, "route": "agent",
        "answer": "2024 年 174,144,069,958.25 元，2025 年 172,054,171,890.91 元。",
        "steps": [{"tool": "compare_metric" if path == "history" else "plot_metric",
                   "args": {"metric": "营业总收入", "years": [2024, 2025], "chart_type": "bar"}, "n_hits": 3}],
        "sources": [
            {"year": 2024, "page": 63, "score": 1.0, "snippet": "2024年营业总收入：174,144,069,958.25 元"},
            {"year": 2025, "page": 61, "score": 1.0, "snippet": "2025年营业总收入：172,054,171,890.91 元"},
        ],
    }

    def stream(*args, **kwargs):
        yield {"type": "done", "meta": meta}

    monkeypatch.setattr(api, "answer_auto", lambda *args, **kwargs: meta)
    monkeypatch.setattr(api, "answer_auto_stream", stream)
    client = TestClient(api.app)
    cid = client.post("/conversations", json={"title": "跨年对比"}).json()["id"]
    if path == "history":
        api._get_store().append_exchange(cid, question, meta["answer"], meta)
        answer = client.get(f"/conversations/{cid}").json()["messages"][-1]["meta"]
    else:
        response = client.post(path, json={"question": question})
        assert response.status_code == 200
        answer = response.json() if path == "/ask" else next(
            event["meta"] for line in response.text.splitlines() if line.startswith("data: ")
            if "meta" in (event := json.loads(line[6:]))
        )

    chart = answer["chart_comparison"]
    assert chart["years"] == [2024, 2025]
    assert chart["rows"][0]["metric"] == "营业总收入"
    assert chart["rows"][0]["cells"] == [
        {"year": 2024, "page": 63, "amount_yuan": "174144069958.25",
         "public_source_url": "https://static.cninfo.com.cn/finalpage/2025-04-03/1222993920.PDF#page=63"},
        {"year": 2025, "page": 61, "amount_yuan": "172054171890.91",
         "public_source_url": "https://static.cninfo.com.cn/finalpage/2026-04-17/1225114741.PDF#page=61"},
    ]


def test_list_issues_cookie_and_empty():
    c = TestClient(api.app)
    r = c.get("/conversations")
    assert r.status_code == 200
    assert r.json()["conversations"] == []
    assert "maotai_session" in r.cookies


@pytest.mark.parametrize("path", ["/ask", "/ask/stream", "history"])
def test_explicit_annual_line_chart_recovers_both_report_pages(path, monkeypatch):
    question = "把贵州茅台 2024 到 2025 年的营业总收入画成折线图"

    def unexpected(*args, **kwargs):
        pytest.fail("标准财报出图不需要检索或生成模型")

    monkeypatch.setattr(api, "_get_search", unexpected)
    monkeypatch.setattr(api, "_resolve", unexpected)
    monkeypatch.setattr(api, "gen_followups", unexpected)
    client = TestClient(api.app)
    if path == "history":
        cid = client.post("/conversations", json={"title": question}).json()["id"]
        old_answer = "两年的营业总收入。 [来源: 2025年报 P61]"
        old = {**_meta(), "question": question, "standalone_question": question, "answer": old_answer}
        old["sources"] = [{"year": 2025, "page": 61, "score": 1, "snippet": "跨年列"}]
        api._get_store().append_exchange(cid, question, old_answer, old)
        answer = client.get(f"/conversations/{cid}").json()["messages"][-1]["meta"]
        assert answer["answer"] == old_answer
    else:
        response = client.post(path, json={"question": question})
        assert response.status_code == 200
        if path == "/ask":
            answer = response.json()
        else:
            events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
            answer = next(event["meta"] for event in events if event["type"] == "done")
    assert answer["chart_comparison"]["chart_type"] == "line"
    assert answer["chart_comparison"]["years"] == [2024, 2025]
    assert [(source["year"], source["page"]) for source in answer["sources"]] == [(2024, 63), (2025, 61)]


def test_research_exchange_saved_as_a_pair_and_scoped_to_owner():
    owner, other = TestClient(api.app), TestClient(api.app)
    cid = owner.post("/conversations", json={"title": "情景估值"}).json()["id"]
    path = f"/conversations/{cid}/research"
    body = {"question": "测算五粮液 2026 年估值", "answer": "用哪组假设？",
            "research": {"kind": "prompt", "task": {"tool": "scenario", "company": "000858", "year": 2026}}}
    assert other.post(path, json=body).status_code == 404
    assert owner.post(path, json=body).status_code == 200
    messages = owner.get(f"/conversations/{cid}").json()["messages"]
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", body["question"]), ("assistant", body["answer"])]
    assert messages[1]["meta"] == {"research": body["research"]}


def test_create_list_get_delete():
    c = TestClient(api.app)
    cid = c.post("/conversations", json={"title": "t"}).json()["id"]
    items = c.get("/conversations").json()["conversations"]
    assert [i["id"] for i in items] == [cid]
    assert items[0]["title"] == "t"
    assert c.get(f"/conversations/{cid}").json()["messages"] == []
    c.delete(f"/conversations/{cid}")
    assert c.get("/conversations").json()["conversations"] == []


def test_session_isolation():
    c1 = TestClient(api.app)
    c2 = TestClient(api.app)
    cid = c1.post("/conversations", json={"title": "a"}).json()["id"]
    assert c2.get("/conversations").json()["conversations"] == []
    assert c2.get(f"/conversations/{cid}").status_code == 404
    assert c2.delete(f"/conversations/{cid}").status_code == 404


def test_ask_persists_exchange():
    c = TestClient(api.app)
    cid = c.post("/conversations", json={}).json()["id"]
    r = c.post("/ask", json={"question": QUESTION, "conversation_id": cid})
    assert r.status_code == 200
    msgs = c.get(f"/conversations/{cid}").json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[0]["content"] == QUESTION
    assert msgs[1]["content"] == ANSWER
    assert msgs[1]["meta"]["citations"] == ["2024年报 P5"]


def test_ask_without_conversation_id_does_not_persist():
    c = TestClient(api.app)
    c.post("/ask", json={"question": QUESTION})
    assert c.get("/conversations").json()["conversations"] == []


def test_ask_stream_persists_exchange():
    c = TestClient(api.app)
    cid = c.post("/conversations", json={}).json()["id"]
    r = c.post("/ask/stream", json={"question": QUESTION, "conversation_id": cid})
    assert r.status_code == 200
    msgs = c.get(f"/conversations/{cid}").json()["messages"]
    assert [m["role"] for m in msgs] == ["user", "assistant"]
    assert msgs[1]["content"] == ANSWER


def test_ask_rejects_foreign_conversation():
    c1 = TestClient(api.app)
    c2 = TestClient(api.app)
    cid = c1.post("/conversations", json={}).json()["id"]
    r = c2.post("/ask", json={"question": QUESTION, "conversation_id": cid})
    assert r.status_code == 404


def test_rename():
    c = TestClient(api.app)
    cid = c.post("/conversations", json={"title": "old"}).json()["id"]
    c.patch(f"/conversations/{cid}", json={"title": "new"})
    assert c.get("/conversations").json()["conversations"][0]["title"] == "new"
