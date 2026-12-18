"""留出集只读诊断：跨页检索覆盖 + 引用页码归因。

不调用 LLM、不改冻结金标、不调整检索参数。
用法:
  .venv/Scripts/python.exe -X utf8 scripts/diagnose_holdout.py
  .venv/Scripts/python.exe -X utf8 scripts/diagnose_holdout.py --deep
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
if str(PROJECT) not in sys.path:
    sys.path.insert(0, str(PROJECT))

from src.evalcore import parse_sources  # noqa: E402

DEFAULT_ANSWERS = "results/mimo_v26_flash_20261204_holdout_answers.json"
DEFAULT_RETRIEVAL = "results/mimo_v26_flash_20261204_holdout_retrieval.json"
DEFAULT_GOLD = "data/gold/holdout.jsonl"
DEFAULT_EXTRACTED = "data/extracted"


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in
            path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _pages_from_labels(labels: list[str]) -> set[tuple[int, int]]:
    out: set[tuple[int, int]] = set()
    for label in labels or []:
        m = re.fullmatch(r"(\d{4})P(\d+)", str(label).strip())
        if m:
            out.add((int(m.group(1)), int(m.group(2))))
    return out


def _norm(text: str) -> str:
    return re.sub(r"[\s,，]", "", text or "")


def _page_text(extracted_dir: Path, year: int, page: int) -> str:
    path = extracted_dir / str(year) / f"page_{int(page):03d}.txt"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")


def deep_cross_page_ranks(questions: list[dict], top_k: int = 20
                          ) -> dict[int, dict[str, int]]:
    """只读跑一次 top20，确认缺失页是 top5 截断还是更深排序。"""
    from src.pipeline import get_search

    search = get_search()
    ranks: dict[int, dict[str, int]] = {}
    for q in questions:
        if q.get("type") != "cross_page":
            continue
        found: dict[str, int] = {}
        for idx, hit in enumerate(search(q["question"], top_k=top_k), start=1):
            key = f"{int(hit['year'])}P{int(hit['page'])}"
            found.setdefault(key, idx)
        ranks[q["id"]] = found
    return ranks


def _missing_kind(year: int, page: int, top5: set[tuple[int, int]],
                  deep_ranks: dict[int, dict[str, int]] | None,
                  qid: int) -> str:
    if (year, page - 1) in top5:
        return "adjacent_p+1"
    if deep_ranks is not None:
        rank = (deep_ranks.get(qid) or {}).get(f"{year}P{page}")
        if rank is None:
            return "outside_top20"
        return "rank_6_20" if rank > 5 else "in_top5"
    return "outside_top5"


def diagnose_cross_page(answers_doc: dict, retrieval_doc: dict,
                        gold: dict[int, dict],
                        deep_ranks: dict[int, dict[str, int]] | None = None
                        ) -> dict:
    answers = {r["id"]: r for r in answers_doc["rows"]}
    rows = []
    missing_kinds: Counter[str] = Counter()
    coverage: Counter[str] = Counter()
    clean_true = cite_true = page_hit = all_hit = 0

    for ret in retrieval_doc["rows"]:
        if ret.get("type") != "cross_page":
            continue
        qid = ret["id"]
        ans = answers.get(qid, {})
        gold_pages = set(parse_sources(gold[qid]["source"]))
        top5 = _pages_from_labels(ret.get("got_pages") or [])
        missing = sorted(gold_pages - top5)
        kinds = []
        for year, page in missing:
            kind = _missing_kind(year, page, top5, deep_ranks, qid)
            kinds.append({"page": f"{year}P{page}", "kind": kind})
            missing_kinds[kind] += 1

        cited = set(parse_sources(ans.get("answer", "")))
        hit_gold = len(gold_pages & cited)
        if hit_gold == len(gold_pages):
            cite_coverage = "all"
        elif hit_gold:
            cite_coverage = "partial"
        else:
            cite_coverage = "none"
        if ans.get("clean_answer_correct"):
            coverage[cite_coverage] += 1

        page_hit += int(bool(ret.get("page_hit")))
        all_hit += int(bool(ret.get("all_gold_hit")))
        clean_true += int(bool(ans.get("clean_answer_correct")))
        cite_true += int(bool(ans.get("cite_correct")))
        rows.append({
            "id": qid,
            "gold_pages": sorted(gold_pages),
            "top5": sorted(top5),
            "missing": kinds,
            "route": ans.get("route"),
            "clean_answer_correct": bool(ans.get("clean_answer_correct")),
            "cite_correct": bool(ans.get("cite_correct")),
            "cite_coverage": cite_coverage,
        })

    return {
        "n": len(rows),
        "page_hit": page_hit,
        "all_gold_hit": all_hit,
        "answer_clean_true": clean_true,
        "answer_cite_true": cite_true,
        "missing_page_kinds": dict(missing_kinds),
        "clean_true_cite_coverage": dict(coverage),
        "rows": rows,
    }


def _cites_with_text(answers_doc: dict, gold: dict[int, dict]) -> list[dict]:
    rows = []
    for ans in answers_doc["rows"]:
        if ans.get("type") == "no_answer":
            continue
        if not ans.get("clean_answer_correct") or ans.get("cite_correct"):
            continue
        rows.append(ans)
    return rows


def diagnose_citations(answers_doc: dict, gold: dict[int, dict],
                       extracted_dir: Path) -> dict:
    rows = []
    counts: Counter[str] = Counter()
    for ans in _cites_with_text(answers_doc, gold):
        qid = ans["id"]
        expected = [str(n) for n in (ans.get("clean_expected_numbers") or [])]
        gold_pages = set(parse_sources(gold[qid]["source"]))
        cited = sorted(set(parse_sources(ans.get("answer", ""))))
        if not cited:
            kind = "missing_citation"
            covered: list[str] = []
            missing_expected = list(expected)
        else:
            covered_set: set[str] = set()
            for year, page in cited:
                text = _norm(_page_text(extracted_dir, int(year), int(page)))
                for num in expected:
                    if _norm(num) and _norm(num) in text:
                        covered_set.add(num)
            covered = [n for n in expected if n in covered_set]
            missing_expected = [n for n in expected if n not in covered_set]
            if expected and not missing_expected:
                kind = "alternative_page"
            elif covered_set:
                kind = "partial_alternative"
            else:
                kind = "wrong_cited_page"
        counts[kind] += 1
        rows.append({
            "id": qid,
            "type": ans.get("type"),
            "gold_pages": sorted(gold_pages),
            "cited_pages": cited,
            "expected_numbers": expected,
            "covered_numbers": covered,
            "missing_numbers": missing_expected,
            "kind": kind,
        })
    return {"n": len(rows), "kinds": dict(counts), "rows": rows}


def main(argv=None) -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--answers", default=DEFAULT_ANSWERS)
    parser.add_argument("--retrieval", default=DEFAULT_RETRIEVAL)
    parser.add_argument("--gold", default=DEFAULT_GOLD)
    parser.add_argument("--extracted", default=DEFAULT_EXTRACTED)
    parser.add_argument("--deep", action="store_true",
                        help="额外只读跑 top20 排名（加载嵌入模型，较慢）")
    args = parser.parse_args(argv)

    answers = load_json(PROJECT / args.answers)
    retrieval = load_json(PROJECT / args.retrieval)
    gold_rows = load_jsonl(PROJECT / args.gold)
    gold = {q["id"]: q for q in gold_rows}
    deep = deep_cross_page_ranks(gold_rows) if args.deep else None

    cross = diagnose_cross_page(answers, retrieval, gold, deep)
    cite = diagnose_citations(answers, gold, PROJECT / args.extracted)

    print("=== P1-2 跨页检索诊断 ===")
    print(f"n={cross['n']} page_hit={cross['page_hit']} "
          f"all_gold_hit={cross['all_gold_hit']} "
          f"({cross['all_gold_hit'] / cross['n']:.2%})")
    print(f"答案层: clean_true={cross['answer_clean_true']}/{cross['n']} "
          f"cite_true={cross['answer_cite_true']}/{cross['n']}")
    print(f"缺失页分类: {cross['missing_page_kinds']}")
    print(f"clean_true 引用覆盖: {cross['clean_true_cite_coverage']}")
    for row in cross["rows"]:
        if row["missing"]:
            print(f"  id {row['id']}: missing={row['missing']} "
                  f"clean={row['clean_answer_correct']} "
                  f"cite={row['cite_correct']} route={row['route']}")

    print("\n=== P1-3 引用不一致诊断 ===")
    print(f"clean_true & cite_false n={cite['n']} kinds={cite['kinds']}")
    for row in cite["rows"]:
        print(f"  id {row['id']} {row['type']} {row['kind']} "
              f"gold={row['gold_pages']} cited={row['cited_pages']} "
              f"missing_nums={row['missing_numbers']}")


if __name__ == "__main__":
    main()
