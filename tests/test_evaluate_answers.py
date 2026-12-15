import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import evaluate_answers as ea


def test_clean_gold_numbers_strip_citations():
    gold = "营业总收入1,275.54亿元（同比增长16.53%）[来源: 2022年报 P7、P58]"
    nums = ea.clean_gold_numbers(gold)
    assert nums == ["1275.54", "16.53"]


def test_score_row_emits_new_holdout_fields():
    q = {"id": 1, "type": "fact", "question": "茅台2022年营业总收入多少？",
         "gold_answer": "1,275.54亿元（同比增长16.53%）[来源: 2022年报 P7]",
         "source": "2022年报 P7"}
    meta = {"route": "direct", "standalone_question": q["question"],
            "hits": [{"id": "h1"}], "violations": ["v1"], "degraded": True}
    row = ea.score_row(
        q,
        "2022年营业总收入1,275.54亿元，同比增长16.53% [来源: 2022年报 P7]",
        meta, latency_seconds=1.2345)

    assert row["clean_expected_numbers"] == ["1275.54", "16.53"]
    assert row["clean_answer_correct"] is True
    assert row["answer_correct"] is True
    assert row["cite_correct"] is True
    assert row["latency_seconds"] == 1.234
    assert row["violations"] == ["v1"]
    assert row["degraded"] is True
    assert row["route"] == "direct"
    assert row["hit_ids"] == ["h1"]


def test_score_row_no_answer_has_refusal_fields():
    q = {"id": 2, "type": "no_answer", "question": "不存在的数据？",
         "gold_answer": "年报中无此信息", "source": ""}
    row = ea.score_row(q, "根据年报内容无法回答该问题", None, latency_seconds=0.5)
    assert row["refusal_correct"] is True
    assert row["refused"] is True
    assert row["latency_seconds"] == 0.5
    assert row["violations"] == []
    assert row["degraded"] is False


def test_build_summary_has_new_and_legacy_schema():
    rows = [
        {"id": 1, "type": "fact", "answer_correct": True,
         "clean_answer_correct": True, "cite_correct": True,
         "false_refusal": False, "refusal_correct": False,
         "route": "direct", "latency_seconds": 1.0, "violations": [],
         "degraded": False},
        {"id": 2, "type": "cross_year", "answer_correct": False,
         "clean_answer_correct": True, "cite_correct": False,
         "false_refusal": False, "refusal_correct": False,
         "route": "agent", "latency_seconds": 3.0, "violations": ["x"],
         "degraded": True},
        {"id": 3, "type": "no_answer", "refused": True,
         "refusal_correct": True, "route": "direct",
         "latency_seconds": 2.0, "violations": [], "degraded": False},
    ]
    summary = ea.build_summary(
        rows, model="mimo", base_url="https://example/v1", router=True,
        gold_file=Path("data/gold/holdout.jsonl"),
        holdout_sha256="abc", gold_sha256="def", git_commit="123",
        generated_at="2026-12-15T00:00:00+00:00", usage_total={
            "prompt_tokens": 10, "completion_tokens": 5, "calls": 2})

    assert summary["with_answer"]["n"] == 2
    assert summary["with_answer"]["answer_correct"] == 1
    assert summary["with_answer"]["clean_answer_correct"] == 2
    assert summary["with_answer"]["cite_correct"] == 1
    assert summary["with_answer"]["clean_cite_both"] == 1
    assert summary["no_answer"]["n"] == 1
    assert summary["no_answer"]["refusal_correct"] == 1
    assert summary["routes"] == {"direct": 2, "agent": 1}
    assert summary["by_type"]["fact"]["n"] == 1
    assert summary["latency_seconds"]["p50"] == 2.0
    assert summary["latency_seconds"]["p95"] == 3.0
    assert summary["model"] == "mimo"
    assert summary["base_url"] == "https://example/v1"
    assert summary["router"] is True
    assert summary["holdout_sha256"] == "abc"
    assert summary["git_commit"] == "123"
    assert summary["generated_at"] == "2026-12-15T00:00:00+00:00"
    assert summary["usage"] == {"prompt_tokens": 10, "completion_tokens": 5, "calls": 2}
    assert summary["有答案题"]["n"] == 2
    assert summary["数字复核"]["去除出处后数字全部命中"] == 2


def test_main_writes_new_fields_and_metadata(tmp_path, monkeypatch):
    gold = tmp_path / "holdout.jsonl"
    gold.write_text(
        json.dumps({"id": 1, "type": "fact", "question": "茅台2022年营业总收入多少？",
                    "gold_answer": "1,275.54亿元 [来源: 2022年报 P7]",
                    "source": "2022年报 P7"}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    out_dir = tmp_path / "results"
    out_dir.mkdir()

    monkeypatch.setattr(ea, "RESULTS_DIR", out_dir)
    monkeypatch.setattr(ea, "GOLD_FILE", gold)
    monkeypatch.setattr(ea, "get_search", lambda: (lambda q, top_k=5, **kw: []))

    class FakeCompletions:
        def create(self, **kwargs):
            raise AssertionError("unexpected LLM call")

    class FakeClient:
        def __init__(self, **kwargs):
            self.chat = type("C", (), {"completions": FakeCompletions()})()

    def fake_answer_auto(client, search_fn, question, model, *args, **kwargs):
        return {"answer": "2022年营业总收入1275.54亿元 [来源: 2022年报 P7]",
                "hits": [], "route": "direct",
                "standalone_question": question,
                "violations": [], "degraded": False}

    monkeypatch.setattr(ea, "OpenAI", FakeClient, raising=False)
    monkeypatch.setattr(ea, "answer_auto", fake_answer_auto)
    monkeypatch.setattr(ea, "git_commit", lambda: "abc123")
    monkeypatch.setattr(ea, "sha256_file", lambda p: hashlib.sha256(
        Path(p).read_bytes()).hexdigest())

    monkeypatch.setattr(sys, "argv", [
        "evaluate_answers.py", "--name", "unit", "--router",
        "--gold", str(gold),
    ])
    ea.main()

    saved = json.loads((out_dir / "unit_answers.json").read_text(encoding="utf-8"))
    row = saved["rows"][0]
    assert row["clean_answer_correct"] is True
    assert row["latency_seconds"] >= 0
    assert "violations" in row and "degraded" in row
    summary = saved["summary"]
    assert summary["base_url"]
    assert summary["router"] is True
    assert summary["gold_file"] == str(gold)
    assert summary["holdout_sha256"] == hashlib.sha256(gold.read_bytes()).hexdigest()
    assert summary["git_commit"] == "abc123"
    assert summary["generated_at"]
    assert summary["with_answer"]["clean_answer_correct"] == 1
