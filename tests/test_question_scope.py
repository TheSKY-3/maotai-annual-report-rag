from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import ask
from src.question_scope import detect_out_of_scope
from src.usage import collect


class Msg:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls


class Choice:
    def __init__(self, message):
        self.message = message


class Usage:
    prompt_tokens = 10
    completion_tokens = 5


class Resp:
    def __init__(self, message):
        self.choices = [Choice(message)]
        self.usage = Usage()


class Completions:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    def create(self, **kwargs):
        self.calls += 1
        item = self.payloads[0] if len(self.payloads) == 1 else self.payloads.pop(0)
        return item if isinstance(item, Resp) else Resp(item)


class Client:
    def __init__(self, payloads):
        self.completions = Completions(payloads)
        self.chat = type("C", (), {"completions": self.completions})()


def good_payload():
    import json
    return json.dumps({
        "refused": False,
        "claims": [{"text": "营业总收入 1741.44 亿元", "evidence": ["E1"],
                    "numbers": ["1741.44亿元"], "kind": "extract"}],
        "calculation": None,
    }, ensure_ascii=False)


HITS = [{"id": "h1", "year": 2024, "page": 8, "score": 0.9,
         "text": "2024年营业总收入为174,144,069,958.25元"}]


def test_detects_out_of_scope_companies():
    assert "泸州老窖" in detect_out_of_scope("泸州老窖2023年的净利润是多少？")
    assert "山西汾酒" in detect_out_of_scope("山西汾酒2025年营业总收入多少？")
    assert "洋河股份" in detect_out_of_scope("洋河股份2022年的营业收入是多少？")
    assert detect_out_of_scope("000568 2023年净利润是多少？")


def test_does_not_flag_in_scope_or_related_entities():
    for question in [
        "贵州茅台持有贵州银行股份吗？",
        "2023年末公司在贵州银行的存款余额多少？茅台集团持股比例多少？",
        "茅台集团持有贵州茅台比例是多少？",
        "对比贵州茅台和五粮液2025年营业总收入",
        "五粮液2024年的净利润是多少？",
        "茅台2024年营业总收入是多少？",
    ]:
        assert detect_out_of_scope(question) == set(), question


def test_answer_auto_refuses_without_llm_for_out_of_scope():
    calls = {"client": 0, "search": 0}

    def client_factory():
        calls["client"] += 1
        return Client([Msg(good_payload())])

    def search(*args, **kwargs):
        calls["search"] += 1
        return HITS

    # answer_auto 的 client 参数在守卫命中时不应被使用
    fake = Client([Msg(good_payload())])
    meta = ask.answer_auto(fake, search, "泸州老窖2023年的净利润是多少？", "m")

    assert meta["refused"] is True
    assert meta["route"] == "scope_guard"
    assert "泸州老窖" in meta["answer"]
    assert "无法回答" in meta["answer"]
    assert "仅" in meta["answer"]
    assert meta["sources"] == []
    assert fake.completions.calls == 0
    assert calls["search"] == 0
    assert calls["client"] == 0


def test_answer_auto_stream_refuses_without_llm_for_out_of_scope():
    fake = Client([Msg(good_payload())])

    def search(*args, **kwargs):
        raise AssertionError("scope guard should not search")

    events = list(ask.answer_auto_stream(
        fake, search, "山西汾酒2025年营业总收入多少？", "m"))

    assert events[-1]["type"] == "done"
    meta = events[-1]["meta"]
    assert meta["refused"] is True
    assert meta["route"] == "scope_guard"
    assert "山西汾酒" in meta["answer"]
    assert fake.completions.calls == 0
    assert not [e for e in events if e["type"] == "delta" and "<tool_call" in e["text"]]


def test_related_entity_question_reaches_normal_pipeline(monkeypatch):
    import json
    monkeypatch.setattr(ask, "get_page_reader", lambda: (lambda y, p: HITS))
    monkeypatch.setattr(ask.structured_claims, "page_map", lambda: {})
    fake = Client([Msg(good_payload())])
    with collect() as bucket:
        meta = ask.answer_auto(
            fake, lambda q, top_k=5, **kw: HITS,
            "贵州茅台持有贵州银行股份吗？", "m")
    assert meta["refused"] is False
    assert meta["route"] == "direct"
    assert bucket["calls"] >= 1
