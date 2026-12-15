from pathlib import Path
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import ask
from src.output_guard import invalid_output_reason


HITS = [
    {"id": "2024-p008-c00", "year": 2024, "page": 8, "score": 0.9,
     "context": "语境", "text": "语境\n2024年营业总收入为174,144,069,958.25元"},
]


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


class ToolCall:
    def __init__(self):
        self.id = "t1"
        self.type = "function"
        self.function = type("F", (), {
            "name": "search_reports",
            "arguments": json.dumps({"query": "2024年营业总收入"})})()


def test_detects_tool_call_leaks_but_not_less_than_symbol():
    leak = ("<tool_call><function=page_direct>"
            "<parameter=page>99</parameter><parameter=year>2024</parameter>"
            "</function></tool_call>")
    assert invalid_output_reason(leak) == "tool_call_text"
    assert invalid_output_reason("") == "empty"
    assert invalid_output_reason("   ") == "empty"
    assert invalid_output_reason('{"tool_calls": [{"name": "search_reports"}]}') == "tool_call_json"
    assert invalid_output_reason('{"year": 2024, "page": 99}') == "tool_call_json"
    assert invalid_output_reason("page_direct") == "tool_name"
    assert invalid_output_reason("毛利率小于 50%") is None
    assert invalid_output_reason("收入 A < B 不成立") is None
    assert invalid_output_reason("2024年营业总收入为174,144,069,958.25元") is None


def test_agent_repairs_tool_text_once(monkeypatch):
    monkeypatch.setattr(ask, "get_page_reader", lambda: (lambda y, p: HITS))
    monkeypatch.setattr(ask.structured_claims, "page_map", lambda: {})
    leak = "<tool_call><function=page_direct><parameter=page>99</parameter></function></tool_call>"
    client = Client([
        Resp(Msg("", [ToolCall()])),
        Resp(Msg(leak)),
        Resp(Msg("营业总收入 1741.44 亿元。")),
    ])
    meta = ask.answer_auto(
        client, lambda q, top_k=5, **kw: HITS[:top_k],
        "2024年和2023年营业总收入分别是多少？", "m")

    assert meta["route"] == "agent"
    assert meta["answer"] == "营业总收入 1741.44 亿元。 [来源: 2024年报 P8]"
    assert "<tool_call" not in meta["answer"]
    assert any("工具调用" in v for v in meta["violations"])
    assert meta["degraded"] is False
    assert meta["refused"] is False


def test_agent_degrades_when_repair_still_invalid(monkeypatch):
    monkeypatch.setattr(ask, "get_page_reader", lambda: (lambda y, p: HITS))
    monkeypatch.setattr(ask.structured_claims, "page_map", lambda: {})
    leak = "<tool_call><function=page_direct><parameter=page>99</parameter></function></tool_call>"
    client = Client([
        Resp(Msg("", [ToolCall()])),
        Resp(Msg(leak)),
        Resp(Msg(leak)),
    ])
    meta = ask.answer_auto(
        client, lambda q, top_k=5, **kw: HITS[:top_k],
        "2024年和2023年营业总收入分别是多少？", "m")

    assert meta["answer"].startswith("无法回答")
    assert "<tool_call" not in meta["answer"]
    assert meta["refused"] is True
    assert meta["degraded"] is True
    assert any("工具调用" in v for v in meta["violations"])
    assert any("降级" in v for v in meta["violations"])


def test_stream_agent_path_also_guards_tool_text(monkeypatch):
    monkeypatch.setattr(ask, "structured_enabled", lambda: False)
    monkeypatch.setattr(ask, "get_page_reader", lambda: (lambda y, p: HITS))
    monkeypatch.setattr(ask.structured_claims, "page_map", lambda: {})
    leak = "<tool_call><function=page_direct><parameter=page>99</parameter></function></tool_call>"
    client = Client([
        Resp(Msg("", [ToolCall()])),
        Resp(Msg(leak)),
        Resp(Msg("营业总收入 1741.44 亿元。")),
    ])
    events = list(ask.answer_auto_stream(
        client, lambda q, top_k=5, **kw: HITS[:top_k],
        "2024年和2023年营业总收入分别是多少？", "m"))

    done = events[-1]["meta"]
    assert done["route"] == "agent"
    assert "<tool_call" not in done["answer"]
    assert any("工具调用" in v for v in done["violations"])
    assert done["refused"] is False
