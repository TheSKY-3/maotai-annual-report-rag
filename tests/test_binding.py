import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import ask, binding, claims


HITS_160 = [
    {"id": "2023-p044-c00", "year": 2023, "page": 44, "score": 0.9,
     "text": "A.公司在贵州银行的期末存款余额为2,409,693.12万元"},
    {"id": "2023-p051-c00", "year": 2023, "page": 51, "score": 0.8,
     "text": "中国贵州茅台酒厂（集团）有限责任公司 持股比例 54.07%"},
    {"id": "2023-p052-c00", "year": 2023, "page": 52, "score": 0.7,
     "text": "公司持有贵州银行股份有限公司12%的股份"},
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

    def create(self, **kwargs):
        item = self.payloads[0] if len(self.payloads) == 1 else self.payloads.pop(0)
        return item if isinstance(item, Resp) else Resp(item)


class Client:
    def __init__(self, payloads):
        self.completions = Completions(payloads)
        self.chat = type("C", (), {"completions": self.completions})()


class ToolCall:
    def __init__(self, name="search_reports", arguments=None):
        self.id = "t1"
        self.type = "function"
        self.function = type("F", (), {
            "name": name,
            "arguments": json.dumps(arguments or {"query": "营业总收入"})})()


def test_relative_period_without_anchor_asks_for_clarification():
    q = "最近三个会计年度累计现金分红金额是多少？"
    meta = ask.answer_auto(
        Client([]), lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应检索")),
        q, "m")
    assert meta["route"] == "binding_guard"
    assert meta["refused"] is True
    assert "没有指明截止年度" in meta["answer"]
    assert "最近三个会计年度" in meta["answer"]
    assert meta["sources"] == []


def test_stream_relative_period_guard_emits_done_without_model():
    q = "最近三个会计年度累计现金分红金额是多少？"
    events = list(ask.answer_auto_stream(
        Client([]), lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应检索")),
        q, "m"))
    assert [e["type"] for e in events] == ["delta", "done"]
    meta = events[-1]["meta"]
    assert meta["route"] == "binding_guard"
    assert meta["refused"] is True


def test_answer_core_also_guards_relative_period():
    q = "最近三个会计年度累计现金分红金额是多少？"
    text, hits = ask.answer_question(
        Client([]), lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应检索")),
        q, "m")
    assert "没有指明截止年度" in text
    assert hits == []


def test_explicit_year_or_unanchored_ordinary_question_is_not_blocked():
    assert binding.clarification(
        "截至2024年的最近三个会计年度累计现金分红金额是多少？") is None
    assert binding.clarification(
        "截至2024年的最近三个会计年度累计现金分红金额是多少？",
        selected_year=2024) is None
    assert binding.clarification(
        "酱香型系列酒制酒技改工程及配套设施项目的总投资调整后是多少？") is None


def test_explicit_years_exclude_calendar_dates():
    assert binding.explicit_years("截至2023年3月29日，公司总股本是多少？") == frozenset()
    assert binding.explicit_years(
        "截至2023年3月29日，2022年营业收入是多少？") == frozenset({2022})


def test_filter_hits_rejects_wrong_company_and_year():
    b = binding.detect("2024年营业总收入是多少？")
    hits = [
        {"year": 2024, "page": 8, "company_code": "600519"},
        {"year": 2023, "page": 8, "company_code": "600519"},
        {"year": 2024, "page": 7, "company_code": "000858"},
    ]
    kept, issues = binding.filter_hits(hits, b)
    assert [h["year"] for h in kept] == [2024]
    assert any("证据期间不匹配" in x and "2023" in x for x in issues)
    assert any("证据主体不匹配" in x and "五粮液" in x for x in issues)

    wy = binding.detect("2024年五粮液营业收入是多少？")
    kept_wy, issues_wy = binding.filter_hits(hits, wy)
    assert kept_wy == [hits[2]]
    assert any("证据主体不匹配" in x for x in issues_wy)


def test_holding_object_binding_rejects_bank_but_allows_explicit_and_self():
    q160 = "2023年末公司在贵州银行的存款余额多少？茅台集团持股比例多少？"
    assert binding.holding_object_issue(
        q160, "茅台集团持有贵州银行股份有限公司12%的股份")
    assert binding.holding_object_issue(
        q160, "茅台集团持有本公司54.07%的股份") is None
    assert binding.holding_object_issue(
        q160, "茅台集团持股比例为54.07%") is None
    assert binding.holding_object_issue(
        "茅台集团持有贵州银行多少股份？",
        "茅台集团持有贵州银行股份有限公司12%的股份") is None


def test_validate_rejects_wrong_year_company_and_parent_scope():
    evs = claims.build_evidence([
        {"year": 2023, "page": 8, "text": "营业总收入 100 元"},
        {"year": 2024, "page": 7, "company_code": "000858",
         "text": "营业总收入 200 元"},
    ])
    obj = {"claims": [
        {"text": "营业总收入 100 元", "evidence": ["E1"]},
        {"text": "营业总收入 200 元", "evidence": ["E2"]},
    ]}
    clean, violations, _ = claims.validate(
        obj, evs, question="2024年营业总收入是多少？",
        allowed_companies={"600519"}, allowed_years={2024})
    assert clean == []
    assert any("证据期间不匹配" in v for v in violations)
    assert any("证据主体不匹配" in v for v in violations)

    parent_ev = claims.build_evidence([
        {"year": 2024, "page": 68, "text": "母公司现金流量表\n经营活动 100 元"},
    ])
    parent_obj = {"claims": [
        {"text": "经营活动现金流量 100 元", "evidence": ["E1"]},
    ]}
    _, v_default, _ = claims.validate(
        parent_obj, parent_ev, question="2024年经营活动现金流量是多少？",
        allowed_companies={"600519"}, allowed_years={2024})
    assert any("母公司报表" in v for v in v_default)
    _, v_parent, _ = claims.validate(
        parent_obj, parent_ev, question="2024年母公司经营活动现金流量是多少？",
        allowed_companies={"600519"}, allowed_years={2024})
    assert not any("母公司报表" in v for v in v_parent)


def test_structured_generate_drops_holding_object_mismatch_claim(monkeypatch):
    monkeypatch.setattr(claims, "page_map", lambda: {})
    q160 = "2023年末公司在贵州银行的存款余额多少？茅台集团持股比例多少？"
    payload = json.dumps({
        "refused": False,
        "claims": [
            {"text": "2023年末贵州银行存款余额2,409,693.12万元",
             "evidence": ["E1"], "numbers": ["2,409,693.12"], "kind": "extract"},
            {"text": "茅台集团持有贵州银行股份有限公司12%的股份",
             "evidence": ["E3"], "numbers": ["12%"], "kind": "extract"},
        ],
        "calculation": None,
    }, ensure_ascii=False)
    client = Client([Msg(payload), Msg(payload)])

    ans = claims.generate(
        client, "m", q160, claims.build_evidence(HITS_160), pages={})

    assert ans.refused is False
    assert ans.calls == 2
    assert ans.degraded is True
    assert len(ans.claims) == 1
    assert "2,409,693.12" in ans.text
    assert "12%" not in ans.text
    assert any("持股比例" in v and "贵州银行" in v for v in ans.violations)


def test_agent_repairs_holding_object_mismatch(monkeypatch):
    monkeypatch.setattr(ask, "get_page_reader", lambda: (lambda y, p: HITS_160))
    monkeypatch.setattr(ask.structured_claims, "page_map", lambda: {})
    q160 = "2023年末公司在贵州银行的存款余额多少？茅台集团持股比例多少？"
    wrong = ("公司在贵州银行的存款余额为2,409,693.12万元，"
             "茅台集团持有贵州银行股份有限公司12%的股份。")
    right = ("公司在贵州银行的存款余额为2,409,693.12万元，"
             "茅台集团持有本公司54.07%的股份。")
    client = Client([
        Resp(Msg("", [ToolCall(arguments={"query": "贵州银行存款 茅台集团持股比例",
                                          "year": 2023})])),
        Resp(Msg(wrong)),
        Resp(Msg(right)),
    ])

    def search(q, top_k=5, **kw):
        return HITS_160[:top_k]

    meta = ask.answer_auto(client, search, q160, "m")
    assert meta["route"] == "agent"
    assert "54.07" in meta["answer"]
    assert "12%" not in meta["answer"]
    assert any("主体绑定" in v for v in meta["violations"])
    assert meta["degraded"] is False
    assert meta["refused"] is False


def test_agent_execute_filters_wrong_year_tool_hits(monkeypatch):
    monkeypatch.setattr(ask, "get_page_reader", lambda: (lambda y, p: []))
    wrong_year = [{"id": "2025-p008-c00", "year": 2025, "page": 8,
                   "score": 0.9, "text": "2025年营业总收入为100元"}]
    client = Client([
        Resp(Msg("", [ToolCall(arguments={"query": "营业总收入", "year": 2025})])),
        Resp(Msg("根据年报内容无法回答该问题。")),
    ])

    def search(q, top_k=5, **kw):
        return wrong_year[:top_k]

    events = list(ask._agent_run(
        client, search, lambda y, p: [], "2024年贵州茅台营业总收入是多少？",
        "m", None))
    final = events[-1]
    assert final["type"] == "final"
    assert final["hits"] == []
    assert any("证据期间不匹配" in v for v in final["binding_violations"])
