"""答案层评测：对黄金集逐题跑完整 RAG（检索+生成），打分。

指标（确定性，可复现）：
  答对率        有答案题：回答文本包含 gold_answer 中的关键数字/短语
  数字复核      剥掉出处标注后的 gold 数字全部命中（clean_answer_correct）
  引用正确率    回答中引用的出处与 gold source 页码一致
  拒答正确率    无答案题：模型是否明确表示"无法回答"（不编造）
  拒答误伤率    有答案题：模型错误拒答的比例

用法:
  RAG_BASE_URL=http://localhost:11434/v1 RAG_MODEL=qwen3:4b \
      .venv/Scripts/python.exe scripts/evaluate_answers.py --name baseline
输出: results/{name}_answers.json

留出集冻结评测：
  .venv/Scripts/python.exe -X utf8 scripts/evaluate_answers.py \
      --router --gold data/gold/holdout.jsonl --name holdout_unit
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from openai import OpenAI

PROJECT = Path(__file__).resolve().parent.parent
for p in (PROJECT, PROJECT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from build_holdout import clean_answer  # noqa: E402
from src.ask import REFUSE_RE, answer_auto, answer_question  # noqa: E402
from src.config import GOLD_FILE, OLLAMA_BASE_URL, RESULTS_DIR  # noqa: E402
from src.evalcore import parse_sources  # noqa: E402
from src.pipeline import get_search  # noqa: E402
from src import usage  # noqa: E402


def gold_numbers(text: str) -> list[str]:
    """提取 gold_answer 中的数字串（去千分位逗号后比较）。"""
    out = []
    for m in re.findall(r"[0-9][0-9,，]*(?:\.[0-9]+)?", text):
        out.append(m.replace(",", "").replace("，", ""))
    return [n for n in out if len(n) >= 2]  # 忽略个位数噪声


def clean_gold_numbers(text: str) -> list[str]:
    """先剥掉出处标注再抽 gold 数字，避免把页码/引文杂质当答案数字。"""
    return gold_numbers(clean_answer(text))


def cited_pages(answer: str) -> set[tuple[int, int]]:
    r"""回答里引用到的 (年,页)。

    解析统一走 evalcore.parse_sources：同一年份段内的多个页码共用该年份，
    旧正则 r"(\d{4})年报\s*P(\d+)" 会把 "[来源: 2024年报 P9、P16]" 的 P16 丢掉。
    """
    return set(parse_sources(answer))


def gold_pages_of(source: str) -> set[tuple[int, int]]:
    """gold 出处里的 (年,页)；与 evalcore 解析口径保持一致。"""
    return set(parse_sources(source))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def git_commit() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=PROJECT, capture_output=True,
            text=True, timeout=5, check=False)
    except Exception:  # noqa: BLE001
        return None
    commit = (out.stdout or "").strip()
    return commit or None


def score_row(q: dict, text: str, meta: dict | None,
              latency_seconds: float) -> dict:
    """对单题生成一条评测行；字段与最新留出集结果 schema 对齐。"""
    refused = bool(REFUSE_RE.search(text))
    row = {"id": q["id"], "type": q["type"], "question": q["question"],
           "answer": text, "refused": refused}
    if meta is not None:
        hits = meta.get("hits") or []
        row["route"] = meta.get("route")
        row["standalone_question"] = meta.get("standalone_question")
        row["hit_ids"] = [h["id"] for h in hits]
        row["violations"] = list(meta.get("violations") or [])
        row["degraded"] = bool(meta.get("degraded"))
    else:
        row["violations"] = []
        row["degraded"] = False
    row["latency_seconds"] = round(float(latency_seconds), 3)

    if q["type"] == "no_answer":
        row["refusal_correct"] = refused
    else:
        gnums = gold_numbers(q["gold_answer"])
        clean_nums = clean_gold_numbers(q["gold_answer"])
        answer_flat = text.replace(",", "").replace("，", "")
        hit_nums = [n for n in gnums if n in answer_flat]
        row["num_hit"] = len(hit_nums)
        row["num_total"] = len(gnums)
        row["answer_correct"] = bool(gnums) and len(hit_nums) == len(gnums)
        row["clean_answer_correct"] = (
            bool(clean_nums) and all(n in answer_flat for n in clean_nums))
        row["clean_expected_numbers"] = clean_nums
        row["cite_correct"] = bool(cited_pages(text) & gold_pages_of(q["source"]))
        row["false_refusal"] = refused
    return row


def _counts(rs: list[dict]) -> dict:
    n = len(rs)
    errors = sum(
        bool(r.get("error")) or str(r.get("answer", "")).startswith("__ERROR__")
        for r in rs)
    out = {
        "n": n,
        "errors": errors,
        "answer_correct": sum(bool(r.get("answer_correct")) for r in rs),
        "clean_answer_correct": sum(
            bool(r.get("clean_answer_correct")) for r in rs),
        "cite_correct": sum(bool(r.get("cite_correct")) for r in rs),
        "false_refusal": sum(bool(r.get("false_refusal")) for r in rs),
        "refusal_correct": sum(bool(r.get("refusal_correct")) for r in rs),
        "clean_cite_both": sum(
            bool(r.get("clean_answer_correct")) and bool(r.get("cite_correct"))
            for r in rs if r.get("type") != "no_answer"),
    }
    return out


def _percentile(vals: list[float], pct: float) -> float | None:
    if not vals:
        return None
    ordered = sorted(vals)
    idx = max(0, min(len(ordered) - 1, int((pct / 100) * len(ordered) + 0.999999) - 1))
    return round(ordered[idx], 3)


def build_summary(rows: list[dict], *, model: str, base_url: str, router: bool,
                  gold_file: Path, holdout_sha256: str | None,
                  gold_sha256: str, git_commit: str | None,
                  generated_at: str, usage_total: dict | None = None) -> dict:
    has = [r for r in rows if r.get("type") != "no_answer"]
    na = [r for r in rows if r.get("type") == "no_answer"]
    by_type = defaultdict(list)
    has_by_type = defaultdict(list)
    for r in rows:
        by_type[r.get("type", "unknown")].append(r)
        if r.get("type") != "no_answer":
            has_by_type[r.get("type", "unknown")].append(r)

    # 旧中文口径：保留给已有看板/脚本读取，不改变原字段含义。
    def old_agg(rs):
        n = len(rs)
        if n == 0:
            return {"n": 0}
        out = {"n": n}
        if rs[0].get("type") == "no_answer":
            out["refusal_correct率"] = round(
                sum(bool(r.get("refusal_correct")) for r in rs) / n, 4)
        else:
            out["answer_correct率"] = round(
                sum(bool(r.get("answer_correct")) for r in rs) / n, 4)
            out["cite_correct率"] = round(
                sum(bool(r.get("cite_correct")) for r in rs) / n, 4)
            out["false_refusal率"] = round(
                sum(bool(r.get("false_refusal")) for r in rs) / n, 4)
        return out

    routes = Counter(r.get("route") for r in rows if r.get("route"))
    route_counts = {"direct": routes.get("direct", 0),
                    "agent": routes.get("agent", 0)}
    for route, count in routes.items():
        if route not in route_counts:
            route_counts[route] = count

    latencies = [float(r["latency_seconds"]) for r in rows
                 if r.get("latency_seconds") is not None]
    summary = {
        "model": model,
        "base_url": base_url,
        "router": bool(router),
        "gold_file": str(gold_file),
        "gold_sha256": gold_sha256,
        "holdout_sha256": holdout_sha256,
        "git_commit": git_commit,
        "generated_at": generated_at,
        "with_answer": _counts(has),
        "no_answer": _counts(na),
        "routes": route_counts,
        "by_type": {t: _counts(rs) for t, rs in sorted(by_type.items())},
        "latency_seconds": {
            "n": len(latencies),
            "mean": round(sum(latencies) / len(latencies), 3) if latencies else None,
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
        },
        "usage": dict(usage_total or {"prompt_tokens": 0,
                                      "completion_tokens": 0, "calls": 0}),
        "有答案题": old_agg(has),
        "无答案题": old_agg(na),
        **{t: old_agg(rs) for t, rs in sorted(has_by_type.items())},
        "数字复核": {
            "n": len(has),
            "去除出处后数字全部命中": sum(
                bool(r.get("clean_answer_correct")) for r in has),
            "数字全部命中且引用命中至少一页": sum(
                bool(r.get("clean_answer_correct")) and bool(r.get("cite_correct"))
                for r in has),
            "API 错误": sum(
                bool(r.get("error")) or str(r.get("answer", "")).startswith("__ERROR__")
                for r in rows),
        },
    }
    if router:
        n_agent = route_counts["agent"]
        summary["路由"] = {"agent题数": n_agent,
                          "direct题数": len(rows) - n_agent}
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", default="baseline")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 题（调试用）")
    parser.add_argument("--router", action="store_true",
                        help="走 answer_auto 路由（跨年/跨页题进 agent 工具循环）")
    parser.add_argument("--gold", default=None,
                        help="题目文件路径（默认 config.GOLD_FILE；留出集传 data/gold/holdout.jsonl）")
    args = parser.parse_args()

    model = os.environ.get("RAG_MODEL", "qwen3:4b")
    base_url = os.environ.get("RAG_BASE_URL", OLLAMA_BASE_URL)
    client = OpenAI(base_url=base_url,
                    api_key=os.environ.get("RAG_API_KEY", "ollama"))
    search_fn = get_search()

    gold_file = Path(args.gold) if args.gold else GOLD_FILE
    questions = [json.loads(l) for l in
                 open(gold_file, encoding="utf-8") if l.strip()]
    if args.limit:
        questions = questions[: args.limit]

    rows = []
    for q in questions:
        meta = None
        error_text = None
        start = time.perf_counter()
        with usage.collect() as bucket:
            try:
                if args.router:
                    meta = answer_auto(client, search_fn, q["question"], model)
                    text, hits = meta["answer"], meta["hits"]
                else:
                    text, hits = answer_question(client, search_fn,
                                                 q["question"], model)
            except Exception as e:  # noqa: BLE001
                text, hits = f"__ERROR__: {e}", []
                error_text = str(e)
        latency = time.perf_counter() - start
        row = score_row(q, text, meta, latency)
        if error_text is not None:
            row["error"] = error_text
        row["usage"] = usage.copy(bucket)
        rows.append(row)
        print(f"[{q['id']:02d} {q['type']:10s}] "
              + ("拒答" if row["refused"] else "答"), flush=True)

    usage_total = {"prompt_tokens": sum(r["usage"]["prompt_tokens"] for r in rows),
                   "completion_tokens": sum(
                       r["usage"]["completion_tokens"] for r in rows),
                   "calls": sum(r["usage"]["calls"] for r in rows)}
    gold_digest = sha256_file(gold_file)
    holdout_digest = (gold_digest if gold_file.name == "holdout.jsonl"
                      else None)
    summary = build_summary(
        rows, model=model, base_url=base_url, router=args.router,
        gold_file=gold_file, holdout_sha256=holdout_digest,
        gold_sha256=gold_digest, git_commit=git_commit(),
        generated_at=datetime.now(timezone.utc).isoformat(),
        usage_total=usage_total)

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{args.name}_answers.json"
    out.write_text(json.dumps({"summary": summary, "rows": rows},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n答案评测 -> {out}")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
