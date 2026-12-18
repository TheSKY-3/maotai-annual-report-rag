"""命令行问答入口。

用法（项目根目录）:
  .venv/Scripts/python.exe -m src.ask "2024年茅台营业总收入是多少？"
  .venv/Scripts/python.exe -m src.ask            # 不带参数进入连续问答

生成模型走 Ollama 本地服务（需先 ollama serve 或确认托盘已启动）。

E6 拒答自动重试（CRAG-lite 式）：首轮明确拒答时，扩充检索到 RETRY_TOP_K
块、用允许拒答的宽松提示再问一次。大模型"惜答"（误拒答）是答案层最大
失分点（E4 云端误拒答 33.3%），重试给它一次反悔机会；无答案题因提示
仍允许拒答，安全底线不应被破坏。环境变量 RAG_REFUSAL_RETRY=0 可关闭。
"""
from __future__ import annotations

import json
import os
import re
import sys

from openai import APIError, BadRequestError, OpenAI
from openai.types.chat import ChatCompletionMessage, ChatCompletionMessageFunctionToolCall

from src import (binding, claims as structured_claims, concurrency, interim_reports, metric_tools,
                 numeric, output_guard, peer_cash_flow, peer_compare,
                 question_scope, report_investigation, report_scope, usage)
from src.config import GEN_MODEL, OLLAMA_BASE_URL, RETRY_TOP_K, TOP_K, YEARS, mimo_request_options
from src.hybrid import detect_years
from src.pipeline import get_page_reader, get_search
from src.peer_reports import (COMPANY_NAMES, MOUTAI_CODE, WULIANGYE_CODE, WULIANGYE_YEARS,
                              mentioned_companies, search_wuliangye)

PROMPT_TEMPLATE = """你是贵州茅台年报问答助手。请仅根据下面的年报片段回答问题。

要求：
1. 回答末尾标注出处，格式如：[来源: 2024年报 P8]。可以引用多个片段。
2. 如果片段中没有足够信息，只回答"根据年报内容无法回答该问题"，不要编造，也不要标注来源。
3. 数字必须与片段中完全一致，不要自行计算或换算。
4. 财务数据默认合并报表口径、优先正文经营情况披露：标注“母公司报表”的片段，除非问题明确问母公司，否则不用其数字；标注“报表附注”的片段与正文数字不一致时，优先正文。
5. 表格的“合计”“小计”“总计”行通常在表格末行，是各分项的汇总值；问到合计/总额/共计时，取该行数字作答，不要因分项已列出就拒答合计。
6. 折旧/摊销类问题须核对表格的资产类别表头：固定资产、使用权资产、投资性房地产、无形资产是不同资产，各自的“累计折旧/本期增加/计提”数字不可混用；问固定资产折旧取“固定资产”附注表的计提数，不得用“使用权资产”等其他资产表的折旧数。
7. 只使用问题指定主体与年份的片段；问“某集团/股东持股比例”但未指明标的时，默认指持有本公司（贵州茅台），不得用其持有银行等其他公司的比例作答。

--- 年报片段 ---
{context}
--- 片段结束 ---

问题：{question}

回答：/no_think"""

RETRY_PROMPT_TEMPLATE = """你是贵州茅台年报问答助手。请仅根据下面的年报片段回答问题。这次的片段比上一次更多，请逐块仔细核对。

要求：
1. 只要任一片段包含能回答问题的信息，就请作答；答案常出现在看似间接的表述中。
2. 回答末尾标注出处，格式如：[来源: 2024年报 P8]。可以引用多个片段。
3. 如果所有片段确实都与问题无关，请仍回答"根据年报内容无法回答该问题"，不要编造。
4. 数字必须与片段中完全一致，不要自行计算或换算。
5. 财务数据默认合并报表口径、优先正文经营情况披露：标注“母公司报表”的片段，除非问题明确问母公司，否则不用其数字；标注“报表附注”的片段与正文数字不一致时，优先正文。
6. 表格的“合计”“小计”“总计”行通常在表格末行，是各分项的汇总值；问到合计/总额/共计时，取该行数字作答，不要因分项已列出就拒答合计。
7. 折旧/摊销类问题须核对表格的资产类别表头：固定资产、使用权资产、投资性房地产、无形资产是不同资产，各自的“累计折旧/本期增加/计提”数字不可混用；问固定资产折旧取“固定资产”附注表的计提数，不得用“使用权资产”等其他资产表的折旧数。
8. 只使用问题指定主体与年份的片段；问“某集团/股东持股比例”但未指明标的时，默认指持有本公司（贵州茅台），不得用其持有银行等其他公司的比例作答。

--- 年报片段 ---
{context}
--- 片段结束 ---

问题：{question}

回答：/no_think"""

GROUNDING_PROMPT_TEMPLATE = """你是贵州茅台年报问答助手。你刚才的回答里，下面这些数字在所引用的年报片段中找不到——可能抄错了数字或计量单位（元/万元/亿元相差一万倍），也可能是由片段数字计算得出的：

{bad_nums}

请对照下面的年报片段核对，输出修正后的完整回答：
1. 若是抄写或单位错误，请改正——数字必须与片段中完全一致；
2. 若确由片段中的数字计算得出，请保留该数字并在其后注明"（计算得出）"；
3. 保持原有出处标注格式 [来源: 2024年报 P8]；其余内容尽量不要改动。

--- 年报片段 ---
{context}
--- 片段结束 ---

原回答：
{answer}

修正后的回答：/no_think"""

# 拒答判定不限于标准句式：模型常换说法（"未披露 X""无法据此列出"），
# 这些同样是拒答而非编造。仅匹配短语族，不会把给出数字的正常作答误判。
REFUSE_RE = re.compile(
    r"无法回答|无法据此|未能找到"
    r"|无法(从|根据|凭).{0,12}(找到|获取|确定|回答)"
    r"|未披露|没有披露|未提供|无法提供|无法确定|无法给出|无从得知")

# 多轮记忆：追问改写提示词。省调用启发式——已含年份且足够长的问题视为
# 独立完整（如追问按钮生成的"2023年末经销商有多少家"），直接检索。
FOLLOWUP_REWRITE_PROMPT = """你在财报问答系统里负责把用户的追问改写成独立完整的问题（补全省略的年份、主体、指标）。

对话历史（从早到近）：
{history}

用户当前问题：{question}

规则：
1. 若当前问题本身已完整，原样输出；
2. 若是追问（如"那净利润呢""2023年呢"），结合上文补全成完整问题；
3. 只输出改写后的问题本身，一行，不要任何解释。

/no_think"""

_YEAR_RE = re.compile(r"20\d{2}")


def rewrite_followup(client: OpenAI, model: str, history: list[dict],
                     question: str) -> str:
    """把依赖上文的追问改写成独立问题；无历史/已完整/失败时原样返回。

    history 为 [{"role": "user"|"assistant", "content": str}, ...]。
    """
    if not history:
        return question
    if _YEAR_RE.search(question) and len(question) >= 12:
        return question
    lines = []
    for h in history[-3:]:
        who = "用户" if h["role"] == "user" else "助手"
        lines.append(f"{who}: {h['content'][:160]}")
    messages = [{"role": "user",
                 "content": FOLLOWUP_REWRITE_PROMPT.format(
                     history="\n".join(lines), question=question)}]
    try:
        resp = concurrency.create_completion(
            client,
            model=model, messages=messages,
            temperature=0.0, max_tokens=900, **mimo_request_options(model))
        usage.record(resp)
        out = (resp.choices[0].message.content or "").strip()
        if not out:
            # 思考模式偶发未被 /no_think 关闭：配额被思考吃尽导致正文为空，
            # 翻倍配额重试一次（E5 语境句生成时已验证该现象）
            resp = concurrency.create_completion(
                client,
                model=model, messages=messages,
                temperature=0.0, max_tokens=1800, **mimo_request_options(model))
            usage.record(resp)
            out = (resp.choices[0].message.content or "").strip()
    except Exception:  # noqa: BLE001
        return question
    out = out.splitlines()[0].strip().strip("`\"'“” ") if out else ""
    if 4 <= len(out) <= 60 and not out.startswith("/"):
        return out
    return question


def build_context(hits: list[dict]) -> str:
    def source(h: dict) -> str:
        # 指标汇总这类合成片段可能由多页构成，用显式 source 覆盖单页标签。
        return str(h.get("source") or f"{h['year']}年报 P{h['page']}")
    parts = []
    for i, h in enumerate(hits):
        head = f"[片段{i + 1} | 来源: {source(h)}"
        # 单页检索片段才打口径标签；合成片段（显式 source、跨多页）跳过。
        if not h.get("source"):
            tag = report_scope.scope_tag(
                report_scope.page_scope(h["year"], h["page"]))
            if tag:
                head += f" | {tag}"
        parts.append(f"{head}]\n{h['text']}")
    return "\n\n".join(parts)


def _scoped_search(search_fn, question: str):
    """包装检索函数：默认合并口径，硬剔母公司报表证据块。

    在证据进入任何构建器（build_context / claims.build_evidence）之前过滤，
    故对直答、结构化、agent 各路径一致生效。问题明确问母公司时不过滤；
    页码直达走 page_fn，不经此包装，用户显式意图不受影响。
    """
    def wrapped(query, **kw):
        with concurrency.slot("retrieve"):
            hits = search_fn(query, **kw)
        return report_scope.filter_default_scope(hits, question)
    return wrapped


def _complete(client: OpenAI, model: str, prompt: str) -> str:
    resp = concurrency.create_completion(
        client,
        model=model,
        messages=[{"role": "user", "content": prompt}],
        temperature=0.1,
        max_tokens=900,
        **mimo_request_options(model),
    )
    usage.record(resp)
    text = resp.choices[0].message.content or ""
    if not text.strip():
        resp = concurrency.create_completion(
            client,
            model=model,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_tokens=1800,
            **mimo_request_options(model),
        )
        usage.record(resp)
        text = resp.choices[0].message.content or ""
    return text


def retry_enabled() -> bool:
    return os.environ.get("RAG_REFUSAL_RETRY", "1") != "0"


def grounding_enabled() -> bool:
    return os.environ.get("RAG_GROUNDING", "1") != "0"


def structured_enabled() -> bool:
    return os.environ.get("RAG_STRUCTURED", "1") != "0"


_ANNUAL_REVENUE = re.compile(
    r"(?:请问\s*)?(20\d{2})\s*年(?:度)?\s*(?:的\s*)?(?:营业收入|营收)"
    r"\s*(?:是\s*)?多少[？?。\s]*"
)


def _moutai_revenue_evidence(question: str, selected_year: int | None) -> list[dict]:
    """单年营收题用指标目录定位，再从该年报页读原始财务表行。"""
    query = re.sub(r"(?:贵州)?茅台(?:酒股份有限公司)?|(?<!\d)600519(?!\d)", "", question)
    match = _ANNUAL_REVENUE.fullmatch(query.strip())
    if not match:
        return []
    year = int(match[1])
    if selected_year is not None and year != selected_year:
        return []
    for hit in metric_tools.lookup_metric("营业收入", year):
        page = hit["page"]
        text = structured_claims.page_map().get(f"{year}年报 P{page}", "")
        row = re.search(r"(?m)^营业收入[^\S\n]+[\d,]+\.\d{2}[^\n]*", text)
        if row:
            heading = f"贵州茅台 {year} 年主要会计数据（单位：元，本年金额在第一列）"
            return [dict(hit, text=f"{heading}\n{row[0].strip()}", direct=True)]
    return []


def _scope_guard_meta(question: str, standalone: str | None = None) -> dict | None:
    text = question_scope.scope_refusal(question)
    if text is None:
        return None
    meta = _meta(question, standalone or question, text, [], "scope_guard")
    meta.update({"structured": False, "citations": [], "violations": [],
                 "degraded": False})
    return meta


def _binding_guard_meta(question: str, standalone: str | None = None,
                        selected_year: int | None = None) -> dict | None:
    text = binding.clarification(standalone or question, selected_year)
    if text is None:
        return None
    meta = _meta(question, standalone or question, text, [], "binding_guard")
    meta.update({"structured": False, "citations": [], "violations": [],
                 "degraded": False})
    return meta


def _structured_answer(client: OpenAI, search_fn, standalone: str,
                       model: str, skw: dict
                       ) -> tuple[structured_claims.StructuredAnswer, list[dict]]:
    """检索 + 结构化生成；拒答时扩检索重试一次（与 E6 语义对齐）。"""
    is_wuliangye = WULIANGYE_CODE in mentioned_companies(standalone)
    bnd = binding.detect(standalone, skw.get("year"))
    direct = [] if is_wuliangye else _moutai_revenue_evidence(standalone, skw.get("year"))
    hits = direct or search_fn(standalone, top_k=TOP_K, **skw)
    hits, _ = binding.filter_hits(hits, bnd)
    if not hits and is_wuliangye:
        return structured_claims.StructuredAnswer(
            refused=True, text="根据五粮液年报内容无法回答该问题。"), []
    if not direct:
        adjacent, _ = binding.filter_hits(
            structured_claims.adjacent_page_hits(hits), bnd)
        hits = hits + adjacent
    ev = structured_claims.build_evidence(hits)
    pages = structured_claims.page_map()
    ans = structured_claims.generate(client, model, standalone, ev, pages=pages)
    if ans.refused and retry_enabled():
        more = search_fn(standalone, top_k=RETRY_TOP_K, **skw)
        more, _ = binding.filter_hits(more, bnd)
        more_adj, _ = binding.filter_hits(
            structured_claims.adjacent_page_hits(more), bnd)
        more = more + more_adj
        ans2 = structured_claims.generate(
            client, model, standalone, structured_claims.build_evidence(more),
            pages=pages)
        if not ans2.refused:
            return ans2, more
        return ans, hits
    return ans, hits


def _structured_meta(question: str, standalone: str,
                     ans: structured_claims.StructuredAnswer,
                     hits: list[dict], route: str = "direct") -> dict:
    meta = _meta(question, standalone, ans.text, hits, route)
    meta.update({
        "refused": ans.refused,
        "structured": True,
        "claims": ans.claims,
        "citations": ans.citations,
        "violations": ans.violations,
        "degraded": ans.degraded,
        "calc_note": ans.calc_note,
        "calls": ans.calls,
        "usage": ans.usage,
    })
    return meta


def _agent_meta(question: str, standalone: str, text: str,
                hits: list[dict], steps: list[dict],
                guard: dict | None = None) -> dict:
    """agent 自由文本逐句归属证据：出处由程序渲染，找不到的数字记违规。"""
    attributed, cites, missing = structured_claims.attribute_text(
        text, hits, skip={str(y) for y in YEARS},
        pages=structured_claims.page_map())
    seen: list[str] = []
    for n in missing:
        if n not in seen:
            seen.append(n)
    guard = guard or {}
    violations = [f"数字在检索证据中找不到：{n}" for n in seen]
    violations.extend(guard.get("violations") or [])
    meta = _meta(question, standalone, attributed, hits, "agent", steps)
    meta.update({
        "structured": False,
        "citations": cites,
        "violations": violations,
        "degraded": bool(guard.get("degraded", False)),
    })
    return meta



def ungrounded_numbers(answer: str, context: str) -> list[str]:
    """回答中在语境里找不到的数字，按出现顺序去重，保留单位写法。

    抽数复用 claims.citation_spec（剥出处标注、列举序号、年份），比对复用
    numeric.find_number（按 token 比 + 单位归一 + 表头「单位：X」还原）。

    原实现用子串包含判"原文有没有这串字符"，于是 10.51 被 110.51 满足、
    34.92 被 1,234.92 满足——模型自算的百分比假接地，既不触发修正重试
    也不标「计算得出」，读者当成原文引用。单位换算原先靠枚举字符串形态
    （×1e4/×1e8）精确匹配，四舍五入过的亿元数凑不上就误报，容差比对一并修好。
    """
    spec = structured_claims.citation_spec(answer)
    return [n for n in spec["numbers"]
            if not numeric.find_number(n, [context])]


def _grounding_fix(client: OpenAI, model: str, text: str,
                   hits: list[dict]) -> str:
    """E8 数字接地校验：答案里有语境中找不到的数字时，对照原文修正一次。

    直通管线与 agent 路径共用（RAG_GROUNDING=0 关）。
    """
    if grounding_enabled() and text:
        bad = ungrounded_numbers(text, build_context(hits))
        if bad:
            fixed = _complete(
                client, model,
                GROUNDING_PROMPT_TEMPLATE.format(
                    bad_nums="\n".join(f"- {n}" for n in bad),
                    context=build_context(hits), answer=text))
            if fixed:
                # 模型有时把提示词尾部的"修正后的回答："标签原样带回，剥掉
                return re.sub(r"^\s*修正后的回答[:：]\s*", "", fixed)
    return text


def _answer_core(client: OpenAI, search_fn, question: str, model: str,
                 search_kwargs: dict | None = None,
                 history: list[dict] | None = None,
                 standalone: str | None = None
                 ) -> tuple[str, list[dict], str]:
    """检索+生成一问；返回 (答案, 实际使用的片段, 改写后的独立问题)。

    search_kwargs 传给检索函数的附加参数（如 {"year": 2024}），重试时保持一致。
    多轮：history 非空时先把追问改写成独立问题再检索（多轮记忆）；
    传入 standalone（answer_auto 已改写）则跳过，避免重复改写调用。
    E6：首轮命中拒答语义时，扩检索宽松重问一次（RAG_REFUSAL_RETRY=0 关）。
    E8：见 _grounding_fix（RAG_GROUNDING=0 关）。
    """
    skw = search_kwargs or {}
    refusal = question_scope.scope_refusal(question)
    if refusal:
        return refusal, [], question
    standalone = standalone or rewrite_followup(
        client, model, history or [], question)
    refusal = question_scope.scope_refusal(standalone)
    if refusal:
        return refusal, [], standalone
    guard = binding.clarification(standalone, skw.get("year"))
    if guard:
        return guard, [], standalone
    bnd = binding.detect(standalone, skw.get("year"))
    search_fn = _scoped_search(search_fn, standalone)
    scoped_fn = search_fn

    def search_fn(query, **kw):
        kept, _ = binding.filter_hits(scoped_fn(query, **kw), bnd)
        return kept

    hits = search_fn(standalone, top_k=TOP_K, **skw)
    text = _complete(client, model,
                     PROMPT_TEMPLATE.format(context=build_context(hits),
                                            question=standalone))
    if retry_enabled() and REFUSE_RE.search(text):
        more = search_fn(standalone, top_k=RETRY_TOP_K, **skw)
        retry_text = _complete(client, model,
                               RETRY_PROMPT_TEMPLATE.format(
                                   context=build_context(more),
                                   question=standalone))
        if retry_text:
            # 仍拒答则保留首轮片段（拒答本就不该带出处），答上了则换用扩充片段
            return (_grounding_fix(
                        client, model, retry_text,
                        hits if REFUSE_RE.search(retry_text) else more),
                    more if not REFUSE_RE.search(retry_text) else hits,
                    standalone)
    return _grounding_fix(client, model, text, hits), hits, standalone


def answer_question(client: OpenAI, search_fn, question: str, model: str,
                    search_kwargs: dict | None = None,
                    history: list[dict] | None = None
                    ) -> tuple[str, list[dict]]:
    """检索+生成一问；返回 (答案文本, 实际使用的检索片段)。

    history 传 [{"role", "content"}, ...] 即启用多轮记忆：追问会被改写成
    独立问题（如"那净利润呢"→"2024年茅台归母净利润是多少"）再检索。
    """
    text, hits, _ = _answer_core(client, search_fn, question, model,
                                 search_kwargs, history)
    return text, hits


def _meta(question: str, standalone: str, text: str, hits: list[dict],
          route: str = "direct", steps: list[dict] | None = None) -> dict:
    """统一的答案元信息（API/界面/评测共用）。

    hits 为全文片段（界面渲染原文用）；sources 是截断版（API 响应用）。
    """
    return {
        "question": question,
        "standalone_question": standalone,
        "answer": text,
        "refused": bool(REFUSE_RE.search(text)),
        "sources": [
            {"year": h["year"], "page": h["page"],
             "score": round(float(h["score"]), 4),
             "snippet": h["text"][:200],
             "direct": bool(h.get("direct")),
             "company_code": h.get("company_code", MOUTAI_CODE),
             "report_url": h.get("report_url")}
            for h in hits
        ],
        "hits": hits,
        "route": route,
        "steps": steps or [],
    }


def answer_with_meta(client: OpenAI, search_fn, question: str, model: str,
                     search_kwargs: dict | None = None,
                     history: list[dict] | None = None) -> dict:
    """同 answer_question，但返回 API 友好的完整元信息（含拒答判定与出处）。"""
    text, hits, standalone = _answer_core(client, search_fn, question, model,
                                          search_kwargs, history)
    return _meta(question, standalone, text, hits)


# ---------------------------------------------------------------------------
# Agentic RAG：跨年对比 / 页码直达题路由到 Function Calling 工具循环。
# agent 循环成本 3-10 倍、延迟 2-5 倍（NVIDIA《Traditional RAG vs Agentic
# RAG》、arXiv 2601.07711），故只在路由命中时启用，简单题保留直通管线。
# ---------------------------------------------------------------------------

AGENT_MAX_ROUNDS = 4

AGENT_SYSTEM_PROMPT = """你是贵州茅台年报问答助手，可以通过工具查询 2022–2025 年报。

工作方式：
1. 标准财务/运营指标（营收、净利润、ROE、EPS、销量、经销商、员工等）先用 lookup_metric 按年份查；跨年比较用 compare_metric，它们直接返回指标值和年报页；
2. 其它单一年份的问题用 search_reports 检索；
3. 跨年份比较非标准指标（“A年和B年分别是多少”“增长了多少”）必须用 compare_years，确保每个年份的证据都拿到；
4. 用户给出页码（如 P6、第6页）时用 page_direct 直读该页；
5. 最多 4 轮工具调用，证据足够后立即停止调用并作答。
6. 用户要求画图时，跨年金额调用 plot_metric，传指标、年份和图形类型。界面会绘图，正文只需给出简短结论和出处。禁止用字符、代码块或图形代码代替图表。

作答要求：
1. 只依据工具返回的片段作答，回答末尾标注出处，格式如：[来源: 2024年报 P8]。可以引用多个片段。
2. 数字必须与片段中完全一致，不要换算；若由片段数字计算得出（如相减求增长额），写出算式并在结果后注明“（计算得出）”，例如“46,412.95 + 36,919.81 = 83,332.76 吨（计算得出）”。
3. 若工具返回的片段都不足以回答，只回答“根据年报内容无法回答该问题”，不要编造，也不要标注来源。
4. 财务数据默认合并报表口径、优先正文经营情况披露：标注“母公司报表”的片段，除非问题明确问母公司，否则不用其数字；标注“报表附注”的片段与正文数字不一致时，优先正文。
5. 表格的“合计”“小计”“总计”行通常在表格末行，是各分项的汇总值；问到合计/总额/共计时，取该行数字作答，不要因分项已列出就拒答合计。
6. 折旧/摊销类问题须核对表格的资产类别表头：固定资产、使用权资产、投资性房地产、无形资产是不同资产，各自的“累计折旧/本期增加/计提”数字不可混用；问固定资产折旧取“固定资产”附注表的计提数，不得用“使用权资产”等其他资产表的折旧数。
7. 只使用问题指定主体与年份的片段；问“某集团/股东持股比例”但未指明标的时，默认指持有本公司（贵州茅台），不得用其持有银行等其他公司的比例作答。"""


def _tool_schema(name: str, description: str, properties: dict,
                 required: list[str]) -> dict:
    return {"type": "function",
            "function": {"name": name, "description": description,
                         "parameters": {"type": "object",
                                        "properties": properties,
                                        "required": required}}}

_AGENT_YEARS = {"type": "integer", "enum": YEARS, "description": "年报年份"}

AGENT_TOOLS = [
    _tool_schema(
        "search_reports",
        "在茅台 2022-2025 年报中检索最相关的原文片段。query 用中文指标关键词"
        "（如“直销渠道收入”），需要限定年份时传 year。",
        {"query": {"type": "string", "description": "检索关键词或短句"},
         "year": {**_AGENT_YEARS, "description": "限定年报年份，可选"}},
        ["query"]),
    _tool_schema(
        "page_direct",
        "直接读取某一年年报某页的完整内容。用户明确给出页码"
        "（P6、第6页）或需要通读某页时使用。",
        {"year": _AGENT_YEARS,
         "page": {"type": "integer", "description": "页码"}},
        ["year", "page"]),
    _tool_schema(
        "compare_years",
        "跨年对比专用：把同一指标在多个年份分别检索后合并返回，保证每个年份"
        "的证据都在场。非标准指标、或检索召回不稳时使用。",
        {"query": {"type": "string",
                   "description": "指标关键词，如“经营活动产生的现金流量净额”"},
         "years": {"type": "array",
                   "items": {"type": "integer", "enum": YEARS},
                   "description": "要对比的年份列表"}},
        ["query", "years"]),
    _tool_schema(
        "lookup_metric",
        "查询标准财务/运营指标在某一年的值及年报页。支持营收、净利润、扣非"
        "净利润、经营现金流、净资产、总资产、股本、EPS、ROE、茅台酒/系列酒"
        "收入与销量、直销/批发收入、经销商、员工等。year 省略时返回全部年份。",
        {"metric": {"type": "string",
                    "description": "标准指标名，如“营业总收入”“扣非净利润”"},
         "year": {**_AGENT_YEARS, "description": "限定年份，可选"}},
        ["metric"]),
    _tool_schema(
        "compare_metric",
        "跨年比较标准指标：返回各年值并给出增减额和增幅（均标注“计算得出”）。"
        "metric 同上；years 省略时比较全部年份。",
        {"metric": {"type": "string",
                    "description": "标准指标名，如“营业总收入”“归母净利润”"},
         "years": {"type": "array",
                   "items": {"type": "integer", "enum": YEARS},
                   "description": "要对比的年份列表，可选"}},
        ["metric"]),
    _tool_schema(
        "plot_metric",
        "用财报原始数值绘制贵州茅台的金额指标跨年对比图，返回数值和财报出处。"
        "柱状图用 bar，折线图用 line；未指定图形时，比较金额用 bar，查看趋势用 line。",
        {"metric": {"type": "string", "description": "以元为单位的标准指标，如营业总收入"},
         "years": {"type": "array", "items": _AGENT_YEARS, "minItems": 2,
                   "description": "要绘图的财报年份列表"},
         "chart_type": {"type": "string", "enum": ["bar", "line"]}},
        ["metric", "years", "chart_type"]),
]


def _valid_year(y) -> int | None:
    """模型给的工具参数先校验再信（官方明示 arguments 可能幻觉）。"""
    try:
        y = int(y)
    except (TypeError, ValueError):
        return None
    return y if y in YEARS else None


def _exec_tool(name: str, args: dict, search_fn, page_fn,
               locked_year: int | None) -> list[dict]:
    """执行工具调用并返回片段列表。

    locked_year 是用户/API 显式限定的年份（search_kwargs），优先于模型
    给的 year 参数——用户锁了范围，agent 不许越界。
    """
    if name == "search_reports":
        query = str(args.get("query") or "").strip()
        if not query:
            return []
        year = locked_year if locked_year is not None \
            else _valid_year(args.get("year"))
        return search_fn(query, top_k=TOP_K, year=year)
    if name == "page_direct":
        year = locked_year if locked_year is not None \
            else _valid_year(args.get("year"))
        try:
            page = int(args.get("page"))
        except (TypeError, ValueError):
            return []
        if year is None or not 1 <= page <= 999:
            return []
        return page_fn(year, page)
    if name == "compare_years":
        query = str(args.get("query") or "").strip()
        if not query:
            return []
        years = [locked_year] if locked_year is not None else []
        if not years:
            for y in args.get("years") or []:
                y = _valid_year(y)
                if y is not None and y not in years:
                    years.append(y)
        if not years:  # 模型没给年份：从问题里兜底识别
            years = [y for y in detect_years(query) if y in YEARS]
        merged: list[dict] = []
        for y in years:
            merged.extend(search_fn(query, top_k=TOP_K, year=y))
        return merged
    if name == "lookup_metric":
        metric = str(args.get("metric") or "").strip()
        if not metric:
            return []
        year = locked_year if locked_year is not None \
            else _valid_year(args.get("year"))
        return metric_tools.lookup_metric(metric, year)
    if name in ("compare_metric", "plot_metric"):
        metric = str(args.get("metric") or "").strip()
        if not metric:
            return []
        years = [locked_year] if locked_year is not None else []
        if not years:
            for y in args.get("years") or []:
                y = _valid_year(y)
                if y is not None and y not in years:
                    years.append(y)
        if name == "plot_metric":
            resolved = metric_tools.resolve_metric(metric)
            if (args.get("chart_type") not in ("bar", "line") or len(years) < 2
                    or not resolved or resolved[1].get("unit") != "元"):
                return []
        hits = metric_tools.compare_metric(metric, years or None)
        return [] if name == "plot_metric" and len(hits) < 3 else hits
    return []


# 对比意图词：配合年份出现才算跨年题（“增长了多少家经销商”是单年事实题）
_COMPARE_RE = re.compile(
    r"增长|下降|增加|减少|变化|相比|对比|比较|涨幅|跌幅|增幅|降幅|同比|环比"
    r"|多多少|少多少|高多少|低多少")
# 无需显式两个年份的跨年指代（“同比增长”隐含与上年比）
_CROSS_YEAR_RE = re.compile(r"同比|环比|比去年|比上年|上一年度?|去年同期")
_PAGE_REF_RE = re.compile(r"[PpＰ]\s*\d{1,3}|第\s*\d{1,3}\s*页")
_CHART_REQUEST_RE = re.compile(r"画图|作图|出图|柱状图|折线图")
_CHART_YEAR_RE = re.compile(r"(?<!\d)20\d{2}(?!\d)")
_CHART_RANGE_RE = re.compile(r"(20\d{2})\s*(?:年\s*)?(?:到|至|[-–—~～])\s*(20\d{2})")
_CHART_OTHER_SCOPE_RE = re.compile(r"季度|[Qq][1-4]|半年|中报|月度|\d+月|母公司|单体|重述|预测|估值|原因|为什么|为何")
# 多指标组合题（“A是多少？B是多少？”“分别是多少”）：一次检索的 top-5
# 装不下两个指标的片段（E8 基线 cross_page 型 answer_correct 仅 0.2 的根因），
# 需要分指标多轮检索
_MULTI_METRIC_RE = re.compile(r"分别是|各是|各占|又是多少")


def needs_agent(question: str) -> bool:
    """零成本路由：跨年对比 / 页码直达 / 多指标组合题走 agent，其余直通。"""
    if _CHART_REQUEST_RE.search(question):
        return True
    years = {y for y in detect_years(question) if y in YEARS}
    if len(years) >= 2:
        return True
    if _COMPARE_RE.search(question) and (years
                                         or _CROSS_YEAR_RE.search(question)):
        return True
    if _PAGE_REF_RE.search(question):
        return True
    if question.count("？") + question.count("?") >= 2:
        return True
    return bool(_MULTI_METRIC_RE.search(question))


def _agent_call(client: OpenAI, model: str, messages, *, max_tokens=900, temperature=0.1, **kw):
    """agent 单轮调用。思考模式必须显式关闭：与 tools 同用时不回传
    reasoning_content 会直接 400（官方文档），也顺带避开思考吃配额
    导致正文为空的老坑；空正文翻倍配额重试一次（项目红线口径）。"""
    resp = concurrency.create_completion(
        client,
        model=model, messages=messages, temperature=temperature,
        max_tokens=max_tokens, extra_body={"thinking": {"type": "disabled"}}, **kw)
    usage.record(resp)
    msg = resp.choices[0].message
    if not (msg.content or "").strip() and not msg.tool_calls:
        resp = concurrency.create_completion(
            client,
            model=model, messages=messages, temperature=temperature,
            max_tokens=max_tokens * 2,
            extra_body={"thinking": {"type": "disabled"}}, **kw)
        usage.record(resp)
        msg = resp.choices[0].message
    return msg


def _tool_rounds(call, messages, tools, execute, context):
    """Execute model tool calls and yield the evidence and trace for each call."""
    for _ in range(AGENT_MAX_ROUNDS):
        msg = call(messages, tools=tools)
        if not msg.tool_calls:
            return msg.content or ""
        messages.append({
            "role": "assistant", "content": msg.content or "",
            "tool_calls": [{"id": tc.id, "type": "function",
                            "function": {"name": tc.function.name,
                                         "arguments": tc.function.arguments}}
                           for tc in msg.tool_calls]})
        for tc in msg.tool_calls:
            name = tc.function.name
            try:
                args = json.loads(tc.function.arguments or "{}")
                if not isinstance(args, dict):
                    args = {}
            except json.JSONDecodeError:
                args = {}
            err = ""
            try:
                hits = execute(name, args)
            except Exception as e:  # noqa: BLE001
                hits, err = [], str(e)
            content = context(hits)
            if not content:
                content = f"工具执行失败：{err}" if err else "（未检索到相关片段）"
            messages.append({"role": "tool", "tool_call_id": tc.id,
                             "content": content})
            yield {"tool": name, "args": args, "n_hits": len(hits)}, hits
    return ""


OUTPUT_REPAIR_PROMPT = """你是贵州茅台年报问答助手。你刚才的输出不是面向用户的自然语言答案（可能是空正文或工具调用协议文本）。

请只依据下面的年报片段，直接输出最终中文答案：
1. 不要输出 <tool_call>、<function=...>、<parameter=...> 等工具调用语法或 JSON；
2. 回答末尾标注出处，格式如：[来源: 2024年报 P8]；
3. 数字必须与片段完全一致；若片段不足，只回答“根据年报内容无法回答该问题”。

--- 年报片段 ---
{context}
--- 片段结束 ---

问题：{question}

最终回答：/no_think"""


def _repair_invalid_output(client: OpenAI, model: str, standalone: str,
                           hits: list[dict]) -> str:
    fixed = _complete(
        client, model,
        OUTPUT_REPAIR_PROMPT.format(
            context=build_context(hits) or "（无可用片段）",
            question=standalone))
    fixed = re.sub(r"^\s*修正后的回答[:：]\s*", "", fixed).strip()
    if not fixed or output_guard.invalid_output_reason(fixed) is not None:
        return ""
    return fixed


BINDING_REPAIR_PROMPT = """你是贵州茅台年报问答助手。你刚才的回答主体或对象绑定有误：{issue}

请只依据下面的年报片段修正回答：
1. 只使用问题指定主体与年份的片段；
2. 问“某集团/股东持股比例”但未指明标的时，默认指持有本公司（贵州茅台），不要用其持有银行等其他公司的比例代替；
3. 若片段中确实没有对应数据，只回答“根据年报内容无法回答该问题”；
4. 保持出处标注格式 [来源: 2024年报 P8]。

--- 年报片段 ---
{context}
--- 片段结束 ---

问题：{question}

修正后的回答：/no_think"""


def _repair_binding(client: OpenAI, model: str, standalone: str,
                    hits: list[dict], issue: str) -> str:
    fixed = _complete(
        client, model,
        BINDING_REPAIR_PROMPT.format(
            issue=issue, context=build_context(hits) or "（无可用片段）",
            question=standalone))
    fixed = re.sub(r"^\s*修正后的回答[:：]\s*", "", fixed).strip()
    if not fixed or output_guard.invalid_output_reason(fixed) is not None:
        return ""
    if binding.holding_object_issue(standalone, fixed):
        return ""
    return fixed


def _finalize_agent_output(client: OpenAI, model: str, text: str,
                           standalone: str, hits: list[dict]
                           ) -> tuple[str, dict]:
    """Agent 最终输出守卫 + 主体/期间绑定 + 数字接地校验。"""
    guard = {"violations": [], "degraded": False}
    reason = output_guard.invalid_output_reason(text)
    if reason:
        guard["violations"].append(
            f"输出守卫：检测到{output_guard.reason_label(reason)}")
        repaired = _repair_invalid_output(client, model, standalone, hits)
        if repaired:
            text = repaired
        else:
            text = "无法回答：模型返回了无效的工具调用文本，请重试。"
            guard["degraded"] = True
            guard["violations"].append(
                "输出守卫：重试后仍为无效输出，已降级为拒答")
    conflict = binding.holding_object_issue(standalone, text)
    if conflict:
        guard["violations"].append(f"主体绑定：{conflict}")
        repaired = _repair_binding(client, model, standalone, hits, conflict)
        if repaired:
            text = repaired
        else:
            text = f"无法回答：{conflict}。"
            guard["degraded"] = True
            guard["violations"].append("主体绑定：重试后仍不匹配，已降级为拒答")
    text = _grounding_fix(client, model, text, hits)
    return text, guard


def _agent_run(client: OpenAI, search_fn, page_fn, standalone: str,
               model: str, locked_year: int | None):
    """共享 Agent 工具循环：逐条 yield step，最后 yield final 事件。"""
    bnd = binding.detect(standalone, locked_year)
    binding_violations: list[str] = []

    def call(messages, **kwargs):
        return _agent_call(client, model, messages, **kwargs)

    def execute(name, args):
        hits = _exec_tool(name, args, search_fn, page_fn, locked_year)
        kept, issues = binding.filter_hits(hits, bnd)
        for issue in issues:
            if issue not in binding_violations:
                binding_violations.append(issue)
        return kept

    messages = [{"role": "system", "content": AGENT_SYSTEM_PROMPT},
                {"role": "user", "content": standalone}]
    steps: list[dict] = []
    pool: dict[str, dict] = {}
    rounds = _tool_rounds(call, messages, AGENT_TOOLS, execute, build_context)
    final_text = ""
    while True:
        try:
            step, hits = next(rounds)
        except StopIteration as end:
            final_text = end.value
            break
        steps.append(step)
        for hit in hits:
            pool.setdefault(hit["id"], hit)
        yield {"type": "step", "step": step, "hits": hits}

    if not final_text:  # 轮次用尽仍在调工具：撤掉 tools 强制收口作答
        final_text = call(messages).content or ""
    yield {"type": "final", "text": final_text,
           "hits": list(pool.values())[:12], "steps": steps,
           "binding_violations": binding_violations}


def _agent_loop(client: OpenAI, search_fn, page_fn, standalone: str,
                model: str, locked_year: int | None
                ) -> tuple[str, list[dict], list[dict], dict]:
    """工具调用循环；返回 (答案, 证据片段池, 工具调用轨迹, 守卫记录)。"""
    final = None
    for event in _agent_run(client, search_fn, page_fn, standalone, model,
                            locked_year):
        if event["type"] == "final":
            final = event
    text, guard = _finalize_agent_output(
        client, model, final["text"], standalone, final["hits"])
    guard["violations"] = list(final.get("binding_violations") or []) + guard["violations"]
    return text, final["hits"], final["steps"], guard


def _report_question(client, model: str, history: list[dict], question: str) -> tuple[str, set[str]]:
    companies = mentioned_companies(question)
    if len(companies) > 1:
        return question, companies
    standalone = rewrite_followup(client, model, history, question)
    if companies and companies != mentioned_companies(standalone):
        return question, companies
    if not companies and history:
        for message in reversed(history):
            if message["role"] == "user":
                companies = mentioned_companies(message["content"])
                break
    companies = companies or mentioned_companies(standalone)
    if companies == {WULIANGYE_CODE} and WULIANGYE_CODE not in mentioned_companies(standalone):
        standalone = f"五粮液 {standalone}"
    if companies == {MOUTAI_CODE} and WULIANGYE_CODE in mentioned_companies(standalone):
        standalone = question
    return standalone, companies


def _answer_wuliangye(client, question: str, standalone: str, model: str,
                      selected_year: int | None) -> dict:
    requested = detect_years(standalone)
    if selected_year is not None and requested and requested != [selected_year]:
        return _meta(question, standalone,
                     f"无法回答：当前筛选为 {selected_year} 年，请调整年份筛选后再提问。", [])
    years = [selected_year] if selected_year is not None else requested
    years = years or [max(WULIANGYE_YEARS)]
    missing = [str(year) for year in years if year not in WULIANGYE_YEARS]
    if missing:
        return _meta(question, standalone,
                     f"无法回答：当前五粮液年报库缺少 {'、'.join(missing)} 年报告。", [])

    def search(query, top_k=TOP_K):
        # 每个请求年份各取证据，避免会计表的比较列挤掉另一份年报。
        with concurrency.slot("retrieve"):
            results = [search_wuliangye(query, year=year, top_k=top_k // len(years))
                       for year in years]
        return [hit for hits in results for hit in hits] if all(results) else []

    ans, hits = _structured_answer(client, search, standalone, model, {})
    return _structured_meta(question, standalone, ans, hits)


def _peer_cash_flow_events(client, question: str, standalone: str, model: str, selected_year: int | None):
    route = peer_cash_flow.ROUTE
    try:
        peer_cash_flow.validate_question(standalone, selected_year)
    except ValueError as error:
        text = f"无法回答：{error}"
        yield {"type": "delta", "text": text}
        yield {"type": "done", "meta": _meta(question, standalone, text, [], route)}
        return

    yield {"type": "status", "label": "核对两家公司的合并现金流量表…"}
    statements = peer_cash_flow.statements()
    if len(statements) != 2:
        text = "无法回答：两家公司的合并现金流量表尚未核对齐。请检查本地年报 PDF。"
        yield {"type": "delta", "text": text}
        yield {"type": "done", "meta": _meta(question, standalone, text, [], route)}
        return

    first_step = {"tool": "read_cash_flow_statements", "args": {"year": peer_cash_flow.YEAR},
                  "n_hits": sum(len(hits) for _, _, hits in statements)}
    steps = [first_step]
    remaining = {entry["company_code"]: entry for entry in peer_cash_flow.disclosure_requests()}
    notes = {}
    options = "\n".join(f"{code} {entry['year']}年报第{entry['page']}页"
                        for code, entry in remaining.items())
    figures = "\n".join(text for _, text, _ in statements)
    messages = [
        {"role": "system", "content": "你是年报研究助手。根据已核对的现金流变动，选择下一家要查经营披露的公司。每轮只返回包含六位股票代码 company_code 的 JSON。"},
        {"role": "user", "content": f"{standalone}\n已核对的现金流变动\n{figures}\n待查的经营披露页\n{options}"},
    ]

    def call(messages, **kwargs):
        pending = '、'.join(remaining)
        prompt = messages[:2] + [
            {"role": "user", "content": f"上轮工具原文\n{message['content']}"}
            for message in messages[2:] if message["role"] == "tool"
        ] + [{"role": "user", "content": f"待查代码 {pending}。返回 {{\"company_code\": \"六位代码\"}}。"}]
        response = _agent_call(client, model, prompt, max_tokens=80, timeout=12,
                               response_format={"type": "json_object"})
        try:
            choice = json.loads(response.content or "{}")
        except json.JSONDecodeError:
            choice = None
        code = choice.get("company_code") if isinstance(choice, dict) else None
        if not isinstance(code, str) or code not in remaining:
            return ChatCompletionMessage(role="assistant", content="")
        tool_call = ChatCompletionMessageFunctionToolCall(
            id=f"disclosure-{code}", type="function",
            function={"name": "read_report_page", "arguments": json.dumps(remaining[code])},
        )
        return ChatCompletionMessage(role="assistant", tool_calls=[tool_call])

    def execute(name, args):
        code = args.get("company_code")
        if name != "read_report_page" or not isinstance(code, str) or remaining.get(code) != args:
            return []
        hit = peer_cash_flow.read_report_page(**args)
        return [hit] if hit else []

    try:
        for step, hits in _tool_rounds(call, messages, [], execute, peer_cash_flow.tool_context):
            steps.append(step)
            yield {"type": "status", "label": f"{step['tool']} 核对年报披露，取回 {len(hits)} 页"}
            for hit in hits:
                code = hit["company_code"]
                notes[code] = hit
                remaining.pop(code, None)
            if not remaining:
                break
    except APIError:
        pass

    if remaining:
        yield {"type": "status", "label": "程序补查尚未取到的年报披露页…"}
    for code, args in remaining.items():
        hit = peer_cash_flow.read_report_page(**args)
        if hit:
            notes[code] = hit
        steps.append({"tool": "verify_disclosure", "args": args, "n_hits": int(hit is not None)})

    sections, sources = [], []
    verified_notes = 0
    for code, figures, hits in statements:
        sources.extend(hits)
        note = peer_cash_flow.disclosure(notes[code]) if code in notes else ""
        if note:
            sources.append(notes[code])
            verified_notes += 1
        sections.append(f"{figures}\n{note or '这家公司的经营披露页待核对。'}")
    text = "以下金额按合并现金流量表计算。\n\n" + "\n\n".join(sections)
    meta = _meta(question, standalone, text, sources, route, steps)
    meta.update(citations=[hit["source"] for hit in sources], degraded=verified_notes != len(statements))
    yield {"type": "delta", "text": text}
    yield {"type": "done", "meta": meta}


def _answer_peer_comparison(question: str, standalone: str, selected_year: int | None) -> dict:
    try:
        text, hits, comparison = peer_compare.compare_question(standalone, selected_year)
    except ValueError as error:
        return _meta(question, standalone, f"无法回答：{error}", [], peer_compare.ROUTE)

    meta = _meta(question, standalone, text, hits, peer_compare.ROUTE)
    meta["comparison"] = comparison
    names = {company["company_code"]: company["company_name"]
             for company in peer_compare.COMPARISON_DATA["companies"]}
    meta["citations"] = [f"{names[hit['company_code']]} {hit['year']}年报 P{hit['page']}" for hit in hits]
    return meta


def _investigation_events(client, search_fn, question, standalone, model, code, selected_year):
    route = report_investigation.ROUTE
    try:
        year = report_investigation.report_year(standalone, code, selected_year)
    except ValueError as error:
        text = f"无法回答：{error}"
        yield {"type": "delta", "text": text}
        yield {"type": "done", "meta": _meta(question, standalone, text, [], route)}
        return

    yield {"type": "status", "label": "正在核对报告年份和可计算的指标…"}

    def search(query):
        if code == WULIANGYE_CODE:
            with concurrency.slot("retrieve"):
                return search_wuliangye(query, year=year, top_k=10)
        return _scoped_search(search_fn, standalone)(query, year=year, top_k=10)

    def call(system, prompt):
        messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        return _agent_call(client, model, messages, max_tokens=120, timeout=15, temperature=0,
                           response_format={"type": "json_object"}).content

    rounds = report_investigation.investigate(call, search, standalone, code, year)
    while True:
        try:
            step = next(rounds)
        except StopIteration as end:
            outcome = end.value
            break
        label = {"search_reports": "检索年报", "read_report_page": "打开原文", "calculate_change": "计算同比"}[step["tool"]]
        subject = step["args"].get("page", step["args"].get("query", step["args"].get("metric")))
        yield {"type": "status", "label": f"{label} · {subject} · {step['n_hits']} 处结果"}

    meta = _meta(question, standalone, outcome.text, outcome.hits, route, outcome.steps)
    meta.update(refused=outcome.refused, degraded=outcome.degraded,
                citations=[f"{COMPANY_NAMES[code]} {year}年报 P{hit['page']}" for hit in outcome.hits])
    yield {"type": "delta", "text": outcome.text}
    yield {"type": "done", "meta": meta}


def _answer_interim(question: str, selected_year: int | None) -> dict:
    try:
        text, hits, comparison = interim_reports.answer(question, selected_year)
    except ValueError as error:
        return _meta(question, question, f"无法回答：{error}", [], interim_reports.ROUTE)

    meta = _meta(question, question, text, hits, interim_reports.ROUTE)
    meta["comparison"] = comparison
    for source, hit in zip(meta["sources"], hits):
        source.update(report_type=hit["report_type"], public_source_url=hit["public_source_url"])
    meta["citations"] = [f"{COMPANY_NAMES[hit['company_code']]} {hit['year']}年中报 P{hit['page']}" for hit in hits]
    return meta


def answer_moutai_chart(question: str, selected_year: int | None = None) -> dict | None:
    """Run the same chart tool directly when the company, amount and years are explicit."""
    if (not _CHART_REQUEST_RE.search(question) or _CHART_OTHER_SCOPE_RE.search(question)
            or mentioned_companies(question) != {MOUTAI_CODE}):
        return None
    resolved = metric_tools.resolve_metric(question)
    if not resolved or resolved[1].get("unit") != "元":
        return None
    key, definition = resolved
    years = sorted(set(map(int, _CHART_YEAR_RE.findall(question))))
    if len(years) < 2 or any(year not in YEARS for year in years):
        return None
    date_range = _CHART_RANGE_RE.search(question)
    if len(years) == 2 and date_range:
        years = list(range(years[0], years[-1] + 1))
    if len(years) > 2 and "同比" in question:
        return None

    route = "metric_chart"
    if selected_year is not None:
        return _meta(question, question, f"当前筛选为 {selected_year} 年。请将年报检索范围切换为全部年份，再绘制跨年图。",
                     [], route)
    chart_type = "line" if "折线图" in question else "bar"
    args = {"metric": key, "years": years, "chart_type": chart_type}
    hits = _exec_tool("plot_metric", args, None, None, None)
    if len(hits) != len(years) + 1:
        return _meta(question, question, f"无法回答：所选年份的{definition['label']}数据不齐。", [], route)
    *points, summary = hits
    sources = [f"{hit['year']}年报 P{hit['page']}" for hit in points]
    text = f"{summary['text']} [来源: {'；'.join(sources)}]"
    step = {"tool": "plot_metric", "args": {**args, "metric": definition["label"]}, "n_hits": len(points)}
    meta = _meta(question, question, text, points, route, [step])
    meta["citations"] = sources
    return meta


def answer_auto(client: OpenAI, search_fn, question: str, model: str,
                search_kwargs: dict | None = None,
                history: list[dict] | None = None,
                force_agent: bool = False,
                *,
                resolved_question: tuple[str, set[str]] | None = None) -> dict:
    """路由入口：跨年对比/页码直达题走 agent 工具循环，其余走直通管线。

    answer_question / answer_with_meta 的行为不变（评测与旧调用兼容）；
    API、界面与 --router 评测走本入口。追问先改写成独立问题再路由
    （“那2023年呢”改写后才看得出年份）。
    """
    skw = search_kwargs or {}
    if question_scope.scope_refusal(question):
        return _scope_guard_meta(question)
    if interim_reports.is_interim_question(question):
        return _answer_interim(question, skw.get("year"))
    standalone, companies = resolved_question or _report_question(client, model, history or [], question)
    if question_scope.scope_refusal(standalone):
        return _scope_guard_meta(question, standalone)
    guard_meta = _binding_guard_meta(question, standalone, skw.get("year"))
    if guard_meta:
        return guard_meta
    if report_investigation.can_investigate(standalone, companies, skw.get("year")):
        return next(event["meta"] for event in _investigation_events(
            client, search_fn, question, standalone, model, next(iter(companies)), skw.get("year"),
        ) if event["type"] == "done")
    if companies == {WULIANGYE_CODE}:
        return _answer_wuliangye(client, question, standalone, model, skw.get("year"))
    if len(companies) > 1:
        if peer_compare.asks_cash_flow_cause(standalone):
            return next(event["meta"] for event in _peer_cash_flow_events(
                client, question, standalone, model, skw.get("year")) if event["type"] == "done")
        return _answer_peer_comparison(question, standalone, skw.get("year"))

    search_fn = _scoped_search(search_fn, standalone)
    if force_agent or needs_agent(standalone):
        locked_year = skw.get("year")
        page_fn = get_page_reader()
        text, hits, steps, guard = _agent_loop(client, search_fn, page_fn,
                                               standalone, model, locked_year)
        return _agent_meta(question, standalone, text, hits, steps, guard)
    if structured_enabled():
        ans, hits = _structured_answer(client, search_fn, standalone, model, skw)
        return _structured_meta(question, standalone, ans, hits)
    text, hits, standalone = _answer_core(client, search_fn, question, model,
                                          search_kwargs, history,
                                          standalone=standalone)
    return _meta(question, standalone, text, hits)


def answer_auto_stream(client: OpenAI, search_fn, question: str, model: str,
                       search_kwargs: dict | None = None,
                       history: list[dict] | None = None,
                       force_agent: bool = False):
    """answer_auto 的流式版：逐个产出事件字典，最后 yield done（含完整 meta）。

    事件类型：
      {"type": "status", "label": str}  阶段进展（检索中/工具调用/重试/校验）
      {"type": "delta",  "text": str}   答案增量（直通路径逐 token）
      {"type": "replace", "text": str}  用完整文本替换已流出内容
                                        （E6 拒答重试 / E8 接地修正时）
      {"type": "done",   "meta": dict}  结束；meta 与 answer_auto 返回值同构

    直通路径真实逐 token 流式；E6/E8 语义与 _answer_core 逐条对应。
    agent 路径按工具轮次推送 status、最终答案整段返回——工具循环行为与
    评测过的 _agent_loop 完全一致，不为流式改动它（改了就得重新评测）。
    """
    if question_scope.scope_refusal(question):
        meta = _scope_guard_meta(question)
        yield {"type": "delta", "text": meta["answer"]}
        yield {"type": "done", "meta": meta}
        return
    if interim_reports.is_interim_question(question):
        yield {"type": "status", "label": "查询中报合并现金流量表…"}
        meta = _answer_interim(question, (search_kwargs or {}).get("year"))
        yield {"type": "delta", "text": meta["answer"]}
        yield {"type": "done", "meta": meta}
        return
    resolved = _report_question(client, model, history or [], question)
    standalone, companies = resolved
    if question_scope.scope_refusal(standalone):
        meta = _scope_guard_meta(question, standalone)
        yield {"type": "delta", "text": meta["answer"]}
        yield {"type": "done", "meta": meta}
        return
    guard_meta = _binding_guard_meta(
        question, standalone, (search_kwargs or {}).get("year"))
    if guard_meta:
        yield {"type": "delta", "text": guard_meta["answer"]}
        yield {"type": "done", "meta": guard_meta}
        return
    if report_investigation.can_investigate(standalone, companies, (search_kwargs or {}).get("year")):
        yield from _investigation_events(client, search_fn, question, standalone, model,
                                         next(iter(companies)), (search_kwargs or {}).get("year"))
        return
    if len(companies) > 1 and peer_compare.asks_cash_flow_cause(standalone):
        yield from _peer_cash_flow_events(client, question, standalone, model, (search_kwargs or {}).get("year"))
        return
    if structured_enabled() or WULIANGYE_CODE in resolved[1]:
        label = "查询两家公司的年报指标…" if len(resolved[1]) > 1 else "检索并核对证据中…"
        yield {"type": "status", "label": label}
        meta = answer_auto(client, search_fn, question, model, search_kwargs,
                           history, force_agent, resolved_question=resolved)
        yield {"type": "status",
               "label": f"已核对 {len(meta.get('citations') or [])} 处出处"}
        yield {"type": "delta", "text": meta["answer"]}
        yield {"type": "done", "meta": meta}
        return

    def emit(t, **kw):
        return dict(type=t, **kw)

    def _stream_call(prompt, max_tokens=None):
        """流式生成一次；边收边 yield delta 事件，yield from 取回全文。"""
        collected = []
        kwargs = dict(model=model,
                      messages=[{"role": "user", "content": prompt}],
                      temperature=0.1, stream=True,
                      stream_options={"include_usage": True},
                      **mimo_request_options(model))
        if max_tokens:
            kwargs["max_tokens"] = max_tokens

        def _iter_chunks(stream_kwargs):
            with concurrency.llm_stream(client, **stream_kwargs) as stream:
                for chunk in stream:
                    u = getattr(chunk, "usage", None)
                    if u is not None:
                        usage.record(
                            prompt_tokens=int(getattr(u, "prompt_tokens", 0) or 0),
                            completion_tokens=int(
                                getattr(u, "completion_tokens", 0) or 0))
                    if chunk.choices:
                        d = chunk.choices[0].delta.content
                        if d:
                            yield d

        try:
            for d in _iter_chunks(kwargs):
                collected.append(d)
                yield emit("delta", text=d)
        except BadRequestError:
            # 兼容不支持 stream_options 的 OpenAI 兼容端点：去掉后重试一次。
            if "stream_options" not in kwargs:
                raise
            kwargs.pop("stream_options")
            for d in _iter_chunks(kwargs):
                collected.append(d)
                yield emit("delta", text=d)
        return "".join(collected)

    standalone, _ = resolved
    search_fn = _scoped_search(search_fn, standalone)

    # ---- agent 路径：与 answer_auto 共用同一工具循环与输出守卫 ----
    if force_agent or needs_agent(standalone):
        yield emit("status", label="Agent 已拆解问题，开始工具调用…")
        locked_year = (search_kwargs or {}).get("year")
        page_fn = get_page_reader()
        final = None
        for event in _agent_run(client, search_fn, page_fn, standalone,
                                model, locked_year):
            if event["type"] == "step":
                step = event["step"]
                arg_str = "、".join(f"{k}: {v}" for k, v in step["args"].items())
                yield emit("status", label=f"调用 {step['tool']}（{arg_str}），"
                                           f"取回 {step['n_hits']} 个片段")
            else:
                final = event
        raw_text = final["text"]
        capped = final["hits"]
        steps = final["steps"]
        yield emit("status", label="输出与数字接地校验…")
        text, guard = _finalize_agent_output(
            client, model, raw_text, standalone, capped)
        guard["violations"] = (
            list(final.get("binding_violations") or []) + guard["violations"])
        if text != raw_text:
            yield emit("replace", text=text)
        yield emit("done", meta=_agent_meta(
            question, standalone, text, capped, steps, guard))
        return

    # ---- 直通路径：逐 token 流式（E6/E8 语义与 _answer_core 一致）----
    skw = search_kwargs or {}
    bnd = binding.detect(standalone, skw.get("year"))
    yield emit("status", label="检索年报…")
    hits = search_fn(standalone, top_k=TOP_K, **skw)
    hits, _ = binding.filter_hits(hits, bnd)
    yield emit("status", label=f"检索到 {len(hits)} 个片段，开始生成…")
    prompt = PROMPT_TEMPLATE.format(context=build_context(hits),
                                    question=standalone)
    text = yield from _stream_call(prompt)
    if not text:
        text = yield from _stream_call(prompt, max_tokens=1800)

    hits_used = hits
    if retry_enabled() and REFUSE_RE.search(text):
        yield emit("status", label="首轮疑似拒答，扩充检索重问一次…")
        more = search_fn(standalone, top_k=RETRY_TOP_K, **skw)
        more, _ = binding.filter_hits(more, bnd)
        retry_prompt = RETRY_PROMPT_TEMPLATE.format(
            context=build_context(more), question=standalone)
        retry_text = yield from _stream_call(retry_prompt)
        if retry_text and not REFUSE_RE.search(retry_text):
            hits_used = more
            text = retry_text
            yield emit("replace", text=retry_text)

    yield emit("status", label="数字接地校验…")
    fixed = _grounding_fix(client, model, text, hits_used)
    if fixed != text:
        yield emit("replace", text=fixed)
        text = fixed
    yield emit("done", meta=_meta(question, standalone, text,
                                  hits_used, "direct"))


def main() -> None:
    model = os.environ.get("RAG_MODEL", GEN_MODEL)
    base_url = os.environ.get("RAG_BASE_URL", OLLAMA_BASE_URL)
    client = concurrency.make_client(base_url, "ollama")
    search_fn = get_search()

    questions = sys.argv[1:] or None
    if questions:
        for q in questions:
            print(f"\n问题: {q}")
            text, hits = answer_question(client, search_fn, q, model)
            print(f"回答: {text}")
            print("检索依据:", ", ".join(f"{h['year']}P{h['page']}({h['score']:.2f})" for h in hits))
        return

    print(f"进入连续问答模式（模型: {model}，输入 q 退出）")
    while True:
        try:
            q = input("\n问题> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not q or q.lower() == "q":
            break
        text, hits = answer_question(client, search_fn, q, model)
        print(f"回答: {text}")
        print("检索依据:", ", ".join(f"{h['year']}P{h['page']}({h['score']:.2f})" for h in hits))


if __name__ == "__main__":
    main()
