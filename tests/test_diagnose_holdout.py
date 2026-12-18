from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts import diagnose_holdout as dh


def test_diagnose_cross_page_classifies_missing_pages():
    gold = {
        1: {"source": "2022年报 P6、P59"},
        2: {"source": "2022年报 P8、P19"},
        3: {"source": "2023年报 P9、P10"},
        4: {"source": "2024年报 P17、P18"},
    }
    answers = {"rows": [
        {"id": 1, "type": "cross_page", "route": "agent",
         "answer": "甲 [来源: 2022年报 P6] 乙 [来源: 2022年报 P59]",
         "clean_answer_correct": True, "cite_correct": True},
        {"id": 2, "type": "cross_page", "route": "agent",
         "answer": "甲 [来源: 2022年报 P19]",
         "clean_answer_correct": True, "cite_correct": True},
        {"id": 3, "type": "cross_page", "route": "agent",
         "answer": "甲 [来源: 2023年报 P10]",
         "clean_answer_correct": True, "cite_correct": True},
        {"id": 4, "type": "cross_page", "route": "agent",
         "answer": "无效", "clean_answer_correct": False,
         "cite_correct": False},
    ]}
    retrieval = {"rows": [
        {"id": 1, "type": "cross_page", "page_hit": True,
         "all_gold_hit": True, "got_pages": ["2022P6", "2022P59"]},
        {"id": 2, "type": "cross_page", "page_hit": True,
         "all_gold_hit": False, "got_pages": ["2022P7", "2022P19"]},
        {"id": 3, "type": "cross_page", "page_hit": True,
         "all_gold_hit": False, "got_pages": ["2023P10", "2023P14"]},
        {"id": 4, "type": "cross_page", "page_hit": False,
         "all_gold_hit": False, "got_pages": ["2024P33"]},
    ]}
    deep = {1: {}, 2: {"2022P8": 15}, 3: {"2023P9": 10},
            4: {"2024P18": 9}}

    out = dh.diagnose_cross_page(answers, retrieval, gold, deep)

    assert out["n"] == 4
    assert out["page_hit"] == 3
    assert out["all_gold_hit"] == 1
    assert out["answer_clean_true"] == 3
    assert out["answer_cite_true"] == 3
    assert out["missing_page_kinds"] == {
        "adjacent_p+1": 1, "rank_6_20": 2, "outside_top20": 1}
    assert out["clean_true_cite_coverage"] == {"all": 1, "partial": 2}
    by_id = {r["id"]: r for r in out["rows"]}
    assert by_id[2]["missing"] == [
        {"page": "2022P8", "kind": "adjacent_p+1"}]
    assert by_id[3]["missing"] == [
        {"page": "2023P9", "kind": "rank_6_20"}]
    assert by_id[4]["missing"] == [
        {"page": "2024P17", "kind": "outside_top20"},
        {"page": "2024P18", "kind": "rank_6_20"}]


def test_diagnose_citations_attributes_alternative_and_missing(tmp_path):
    (tmp_path / "2022").mkdir()
    (tmp_path / "2022" / "page_012.txt").write_text(
        "存货 38,824,374,236.24", encoding="utf-8")
    (tmp_path / "2022" / "page_086.txt").write_text(
        "存货 38,824,374,236.24", encoding="utf-8")
    (tmp_path / "2022" / "page_052.txt").write_text(
        "持有贵州银行 12% 的股份", encoding="utf-8")
    (tmp_path / "2022" / "page_099.txt").write_text(
        "本页没有答案数字", encoding="utf-8")

    gold = {
        1: {"source": "2022年报 P12"},
        2: {"source": "2022年报 P48、P49"},
        3: {"source": "2022年报 P25、P26"},
        4: {"source": "2022年报 P60"},
    }
    answers = {"rows": [
        {"id": 1, "type": "fact", "clean_answer_correct": True,
         "cite_correct": False, "clean_expected_numbers": ["38824374236.24"],
         "answer": "38,824,374,236.24 [来源: 2022年报 P86]"},
        {"id": 2, "type": "cross_page", "clean_answer_correct": True,
         "cite_correct": False, "clean_expected_numbers": ["840514", "12"],
         "answer": "840,514 股，12% [来源: 2022年报 P52]"},
        {"id": 3, "type": "cross_page", "clean_answer_correct": True,
         "cite_correct": False, "clean_expected_numbers": ["113.81", "383.94"],
         "answer": "113.81，383.94"},
        {"id": 4, "type": "fact", "clean_answer_correct": True,
         "cite_correct": False, "clean_expected_numbers": ["123.45"],
         "answer": "123.45 [来源: 2022年报 P99]"},
    ]}

    out = dh.diagnose_citations(answers, gold, tmp_path)

    assert out["n"] == 4
    assert out["kinds"] == {
        "alternative_page": 1, "partial_alternative": 1,
        "missing_citation": 1, "wrong_cited_page": 1}
    by_id = {r["id"]: r for r in out["rows"]}
    assert by_id[1]["kind"] == "alternative_page"
    assert by_id[2]["missing_numbers"] == ["840514"]
    assert by_id[3]["kind"] == "missing_citation"
    assert by_id[4]["kind"] == "wrong_cited_page"
