"""Evidence-driven investigation of changes in an annual report."""
from dataclasses import dataclass
from decimal import Decimal
import json
import re

from openai import APIError

import jieba

from src import peer_compare, peer_reports


ROUTE = "report_investigation"
MAX_ROUNDS = 6
_INTENT = re.compile(r"为什么|为何|为啥|原因|解释|归因|证据|驱动|拖累")
_FINANCE = re.compile(r"收入|营收|收款|回款|现金流|利润|合同负债|应收|成本|费用|资产|负债")
_OUT_OF_SCOPE = re.compile(r"季度|[一二三四1234]季|[Qq][1-4]|半年|\d+月|预测|预估|母公司|单体")

RESEARCH_PROMPT = """你在做上市公司年度财报追查。每轮只输出一个 JSON 对象，从本轮可选动作中选一个。
可选动作：
search_reports：{"action":"search_reports","query":"短关键词"}
read_report_page：{"action":"read_report_page","page":页码,"query":"关注的词"}
calculate_change：{"action":"calculate_change","metric":"营业收入"}，还可查销售收款、经营现金流净额。
finish：{"action":"finish","evidence":["E1","E2"]}，只选能回答问题且已打开的证据。
有初始数值时继续查变动的解释。先用年报术语搜，再从命中中选择相关页打开。看到原文再决定换词搜索、打开另一页或结束。避免重复同一动作。
比较现金收款和收入时，优先搜「部分业务 收入确认」，再按原文线索查经销模式确认收入的条件、合同负债或票据结算。只有直接披露才能确定原因及各项的金额。证据不足时，可以列出相关原文并结束。"""

_COMPANIES = {company["company_code"]: company for company in peer_reports.COMPARISON_DATA["companies"]}
_METRICS = {label: (field, pattern) for label, field, pattern in peer_compare.METRICS}
_ROW_LABELS = {"营业收入": "营业收入", "销售收款": "销售商品、提供劳务收到的现金",
               "经营现金流净额": "经营活动产生的现金流量净额"}
_RECEIPTS_RECONCILIATION = {"营业收入", "销售收款"}
_RECOGNITION_TOPICS = ("部分业务 收入确认", "经销模式 收入确认 具体政策")
_RECOGNITION_SENTENCE = re.compile(r"[^。\n]*(?:部分业务收入确认|签收后确认收入)[^。\n]*。")


def can_investigate(question: str, companies: set[str], selected_year: int | None) -> bool:
    if len(companies) != 1 or not (_INTENT.search(question) and _FINANCE.search(question)):
        return False
    if companies == {peer_reports.MOUTAI_CODE}:
        years = re.findall(r"(?<!\d)20\d{2}(?!\d)", question)
        year = selected_year or int(years[-1] if years else 2025)
        return str(year) in _COMPANIES[peer_reports.MOUTAI_CODE]["reports"]
    return True


def report_year(question: str, code: str, selected_year: int | None) -> int:
    reports = _COMPANIES[code]["reports"]
    years = sorted({int(year) for year in re.findall(r"(?<!\d)20\d{2}(?!\d)", question)})
    if _OUT_OF_SCOPE.search(question):
        raise ValueError("年报追查目前覆盖年度合并口径。")
    if selected_year is not None and years and selected_year != years[-1]:
        raise ValueError(f"问题和当前 {selected_year} 年筛选冲突。")
    if len(years) > 1 and years != [years[-1] - 1, years[-1]]:
        raise ValueError("请指定一个报告年份，追查可以参考该报告的上年比较数。")
    year = selected_year or (years[-1] if years else max(map(int, reports)))
    if str(year) not in reports or any(str(value) not in reports for value in years):
        raise ValueError(f"{_COMPANIES[code]['company_name']}的年报追查目前覆盖 {'、'.join(reports)} 年。")
    if not (peer_reports.REPORT_DIR / reports[str(year)]["filename"]).is_file():
        raise ValueError(f"缺少本地 {year} 年报 PDF，请先运行数据准备脚本。")
    return year


def _read(code: str, year: int, page: int) -> dict | None:
    report = _COMPANIES[code]["reports"][str(year)]
    text = peer_reports.read_pdf_page(report["filename"], page)
    if not text:
        return None
    return {"id": f"{code}-{year}-p{page}", "company_code": code, "year": year,
            "page": page, "score": 1.0, "text": text, "direct": True,
            "report_url": f"{report['url']}#page={page}"}


def _cite(hit: dict) -> str:
    return f"{peer_reports.COMPANY_NAMES[hit['company_code']]} {hit['year']}年报 P{hit['page']}"


def _excerpt(text: str, query: str, *, lines: int = 4) -> str:
    rows = [re.sub(r"\s+", " ", row.strip()) for row in text.splitlines() if row.strip()]
    if not rows:
        return ""
    terms = [term for term in re.findall(r"[\u4e00-\u9fff]{2,}", query)]
    tokens = {token for term in terms for token in jieba.cut_for_search(term) if len(token) >= 2}
    best = max(range(len(rows)), key=lambda i: sum(len(token) for token in tokens if token in rows[i]))
    return "\n".join(rows[max(0, best - 1):max(0, best - 1) + lines])[:430]


def _calculate_change(code: str, year: int, metric: str) -> tuple[str, dict] | None:
    reports = _COMPANIES[code]["reports"]
    if metric not in _METRICS or str(year - 1) not in reports:
        return None
    field = _METRICS[metric][0]
    current, page = peer_compare.report_amount(reports[str(year)], field)
    prior, _ = peer_compare.report_amount(reports[str(year - 1)], field)
    hit = _read(code, year, page)
    if not hit:
        return None
    label = _ROW_LABELS[metric][:12]
    row = _excerpt(hit["text"], label)
    current_text, prior_text = (f"{Decimal(amount):,.2f}" for amount in (current, prior))
    compact = re.sub(r"\s+", "", row)
    if current_text + prior_text not in compact or not Decimal(prior):
        return None
    hit["text"] = row
    change = Decimal(current) - Decimal(prior)
    percent = peer_compare.yoy_percent(prior, current)
    text = (f"{metric}由 {Decimal(prior) / 100_000_000:,.2f} 亿元变为 "
            f"{Decimal(current) / 100_000_000:,.2f} 亿元，"
            f"同比 {percent:+.2f}%，差额 {change / 100_000_000:+,.2f} 亿元（计算得出）。")
    return text, hit


def _find_pages(search, query: str, include_recognition_topics: bool) -> dict[int, tuple[str, str]]:
    found = {}
    if include_recognition_topics and not re.search(r"合同负债|票据|结算|应收", query):
        # Keywords are expanded from the two accounting concepts, independent of company or page numbers.
        for topic in _RECOGNITION_TOPICS:
            keywords = ("收入确认", "调整") if topic.startswith("部分业务") else ("确认收入", "经销模式")
            for hit in search(topic):
                if all(keyword in hit["text"] for keyword in keywords):
                    found.setdefault(hit["page"], (_excerpt(hit["text"], topic, lines=3), topic))
                    break
        if found:
            return found
    for hit in search(query):
        found.setdefault(hit["page"], (_excerpt(hit["text"], query, lines=2), query))
        if len(found) >= 4:
            break
    return found


def _chosen_evidence(ids, excerpts: dict) -> list[str]:
    if isinstance(ids, str):
        ids = [ids]
    if not isinstance(ids, list):
        return []
    selected = {}
    for value in ids:
        if not isinstance(value, str):
            continue
        if value in excerpts:
            selected[value] = None
            continue
        # A small model can return the exact excerpt in place of its identifier.
        compact = re.sub(r"\s+", "", value.replace("\\n", "\n"))
        for key, (text, _) in excerpts.items():
            if len(text) >= 16 and re.sub(r"\s+", "", text) in compact:
                selected[key] = None
    return list(selected)[:3]


@dataclass
class Investigation:
    text: str
    hits: list[dict]
    steps: list[dict]
    refused: bool
    degraded: bool = False


def investigate(call, search, question: str, code: str, year: int):
    """Yield the actual tool actions, then return an answer assembled from checked pages."""
    calculations = {}
    for metric, (_, pattern) in _METRICS.items():
        if re.search(pattern, question):
            result = _calculate_change(code, year, metric)
            if result:
                calculations[metric] = result

    excerpts = {}
    history = []
    candidates = {}
    opened = set()
    steps = []
    choices = []
    attempted = set()
    degraded = False
    for _ in range(MAX_ROUNDS):
        reconcile_receipts = _RECEIPTS_RECONCILIATION <= calculations.keys()
        unread = [page for page in candidates if page not in opened]
        unread_recognition = [page for page in unread if candidates[page] in _RECOGNITION_TOPICS]
        if unread and (not excerpts or (steps and steps[-1]["tool"] == "search_reports")):
            available = f"只选 read_report_page，page 从 {unread} 里选，query 写想核对的词。"
        elif reconcile_receipts and unread_recognition:
            available = (f"另一条同样相关的收入确认披露已经检索到。请选 read_report_page，"
                         f"page 从 {unread_recognition} 里选，查完再判断。")
        elif excerpts:
            available = (f"已打开 {list(excerpts)}。finish 示例：{{\"action\":\"finish\",\"evidence\":{json.dumps(list(excerpts))}}}。"
                         f"若仍需证据，可以 read_report_page 打开候选页 {unread}，或用不同关键词 search_reports。")
        else:
            available = "先选 search_reports，query 填要检索的财报术语。"
            if reconcile_receipts:
                available += "金额已核对，可以先查「部分业务 收入确认」，或选择更贴合问题的会计术语。"
        prompt = (f"公司：{peer_reports.COMPANY_NAMES[code]}，年报年份：{year}。\n问题：{question}\n"
                  + "\n".join(text for text, _ in calculations.values())
                  + "\n已执行的动作及结果\n" + "\n".join(history[-4:])
                  + f"\n本轮动作：{available}")
        try:
            action = json.loads(call(RESEARCH_PROMPT, prompt) or "{}")
        except (APIError, json.JSONDecodeError):
            degraded = True
            break
        if not isinstance(action, dict):
            degraded = True
            break
        name = action.get("action")
        if name == "finish":
            if reconcile_receipts and unread_recognition:
                history.append("检索结果中还有未打开的收入确认披露，请先核对原文。")
                continue
            choices = _chosen_evidence(action.get("evidence"), excerpts)
            if choices or excerpts:
                break
            history.append("请先搜索并打开相关原文页，再结束。")
            continue

        query = str(action.get("query") or "").strip()[:120]
        page = action.get("page")
        metric = str(action.get("metric") or "").strip()
        args = {"year": year, "company_code": code}
        result = "没有取到可用证据。"
        hits = 0
        if name == "search_reports" and query:
            args["query"] = query
            if (name, query) not in attempted:
                found = _find_pages(search, query, reconcile_receipts and not candidates)
                for number, (_, focus) in found.items():
                    candidates.setdefault(number, focus)
                result = "\n".join(f"第{number}页 {excerpt}" for number, (excerpt, _) in found.items()) or result
                hits = len(found)
            else:
                result = "此关键词已经检索过。请打开相关候选页，或改查新的会计术语。"
            attempted.add((name, query))
        elif name == "read_report_page" and type(page) is int and page in candidates:
            args.update(page=page, query=query)
            if (name, page, query) not in attempted:
                hit = _read(code, year, page)
                if hit:
                    key = f"E{len(excerpts) + 1}"
                    focus = query or candidates[page]
                    excerpt = _excerpt(hit["text"], focus)
                    if candidates[page] in _RECOGNITION_TOPICS:
                        policy = _excerpt(hit["text"], candidates[page])
                        phrase = _RECOGNITION_SENTENCE.search(policy)
                        excerpt = phrase[0] if phrase else policy
                    excerpts[key] = (excerpt, dict(hit, text=excerpt))
                    opened.add(page)
                    result = f"已打开 {key} 第{page}页\n{excerpt}"
                    hits = 1
            attempted.add((name, page, query))
        elif name == "calculate_change" and metric in _METRICS:
            args["metric"] = metric
            calc = calculations.get(metric) or _calculate_change(code, year, metric)
            if calc:
                calculations[metric] = calc
                result = calc[0]
                hits = 1
        else:
            history.append("动作格式无效。请选 search_reports、read_report_page、calculate_change 或 finish。")
            continue
        history.append(f"{name} {json.dumps(args, ensure_ascii=False)}\n{result}")
        step = {"tool": name, "args": args, "n_hits": hits}
        steps.append(step)
        yield step

    if not choices and excerpts:
        choices = list(excerpts)[-2:]
        degraded = True
    if _RECEIPTS_RECONCILIATION <= calculations.keys():
        verified = [key for key, (text, hit) in excerpts.items()
                    if candidates.get(hit["page"]) in _RECOGNITION_TOPICS and _RECOGNITION_SENTENCE.search(text)]
        choices = list(dict.fromkeys([*verified, *choices]))[:3]
    selected = [excerpts[key] for key in choices]
    facts = [*calculations.values(), *selected]
    sources = {hit["id"]: hit for _, hit in facts}
    lines = [f"{text} [来源: {_cite(hit)}]" for text, hit in calculations.values()]
    if selected:
        lines.append("年报相关披露")
        lines.extend(f"「{text}」 [来源: {_cite(hit)}]" for text, hit in selected)
    if _RECEIPTS_RECONCILIATION <= calculations.keys():
        lines.append("已核对两项指标的变化。所查证据不足以量化两项降幅差异由各因素贡献多少。")
    elif not selected:
        lines.append("所查证据不足以确认这一变化的原因。")
    return Investigation("\n\n".join(lines), list(sources.values()), steps,
                         refused=not facts, degraded=degraded or not selected)
