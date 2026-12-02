import json
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src import api, peer_reports


QUESTION = "茅台和五粮液2025年的经营现金流都降了，各自是哪些项目拉低的？公司怎么解释？"


@pytest.mark.parametrize("path", ["/ask", "/ask/stream"])
def test_agent_reads_two_companies_and_cites_checked_cash_flow(path, monkeypatch):
    if not all((peer_reports.REPORT_DIR / f"{company}_2025.pdf").is_file()
               for company in ("moutai", "wuliangye")):
        pytest.skip("需要本地 2025 年报 PDF")
    choices = iter(["600519", "000858"])
    turns = []

    def complete(**kwargs):
        turns.append("\n".join(message["content"] for message in kwargs["messages"]))
        msg = SimpleNamespace(content=json.dumps({"company_code": next(choices)}), tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    model = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=complete)))
    monkeypatch.setattr(api, "_resolve", lambda *args: (model, "test-model"))
    monkeypatch.setattr(api, "gen_followups", lambda *args: pytest.fail("不额外调用追问模型"))
    test = TestClient(api.app)
    response = test.post(path, json={"question": QUESTION})
    assert response.status_code == 200, response.text
    if path.endswith("stream"):
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
        assert any(event["type"] == "status" and "read_report_page" in event["label"] for event in events)
        meta = next(event["meta"] for event in events if "meta" in event)
    else:
        meta = response.json()
    assert not meta["refused"] and not meta["degraded"]
    assert len(turns) == 2 and "采购付款" in turns[0] and "同业存款" in turns[1]
    assert [step["args"]["company_code"] for step in meta["steps"] if step["tool"] == "read_report_page"] == ["600519", "000858"]
    assert all(term in meta["answer"] for term in ("309.41", "42.33", "104.68", "55.14", "同业存款", "本节未单列"))
    assert "分红" not in meta["answer"]
    pages = {(source["company_code"], source["page"]) for source in meta["sources"]}
    assert pages == {("600519", 6), ("600519", 64), ("600519", 65), ("000858", 17), ("000858", 59), ("000858", 60)}
    for source in meta["sources"]:
        assert source["report_url"].endswith(f"{source['company_code']}-2025#page={source['page']}")
        assert source["highlight_url"] == f"/cite_crop/cash-flow/{source['company_code']}-2025/{source['page']}"

    if path == "/ask":
        for source in meta["sources"]:
            crop = test.get(source["highlight_url"])
            assert crop.status_code == 200 and crop.headers["content-type"] == "image/png"
            image = Image.open(BytesIO(crop.content)).convert("RGB")
            assert any(r > 230 and g < 50 and b < 50 for r, g, b in image.get_flattened_data())


def test_agent_refuses_year_outside_investigation_coverage():
    response = TestClient(api.app).post("/ask", json={"question": QUESTION.replace("2025", "2024")})
    assert response.status_code == 200
    result = response.json()
    assert result["refused"] and "2025" in result["answer"] and not result["sources"]


def test_mismatched_model_choice_is_replaced_by_verified_page_reads(monkeypatch):
    if not all((peer_reports.REPORT_DIR / f"{name}_2025.pdf").is_file() for name in ("moutai", "wuliangye")):
        pytest.skip("需要本地 2025 年报 PDF")
    msg = SimpleNamespace(content='{"company_code":"000568","page":17}', tool_calls=None)
    result = SimpleNamespace(choices=[SimpleNamespace(message=msg)])
    model = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kwargs: result)))
    monkeypatch.setattr(api, "_resolve", lambda *args: (model, "test-model"))
    response = TestClient(api.app).post("/ask", json={"question": QUESTION})
    assert response.status_code == 200
    meta = response.json()
    recovered = [step for step in meta["steps"] if step["tool"] == "verify_disclosure"]
    assert {step["args"]["company_code"] for step in recovered} == {"600519", "000858"}
    assert not meta["refused"] and not meta["degraded"]
    assert len(meta["citations"]) == 6
