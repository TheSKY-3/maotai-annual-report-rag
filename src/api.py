"""茅台财报 RAG 问答 API（FastAPI）。

启动（项目根目录）:
  uvicorn src.api:app --host 0.0.0.0 --port 8000
  # 或 python -m uvicorn src.api:app --port 8000

接口文档（Swagger UI）: http://localhost:8000/docs

模型选择（与界面同一套检索管线）:
  1. 请求里带 api_key → 用云端 DeepSeek；
  2. 默认顺序为自定义兼容端点、小米 MiMo Flash、DeepSeek、本机 Ollama。

可观测性:
  GET  /ready  索引与模型配置探测（缺文件/退基线时给出原因）
  POST /ask    响应含 usage/cost_cny/latency_ms/request_id；
               每次请求输出一条 JSON 日志（event=ask）。
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from dataclasses import asdict
from datetime import date, datetime, timezone
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from openai import APIConnectionError, APIError, APITimeoutError, AuthenticationError, OpenAI
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from src import (
    cash_flow_followups, cite_locate, concurrency, cost, forecast_evidence, forecast_reviews, interim_reports, metric_tools,
    numeric, peer_cash_flow, peer_compare, report_investigation, review_advice, scenario_advice, scenario_analysis, usage,
)
from src.config import (DEEPSEEK_BASE_URL, DEEPSEEK_MODEL, GEN_MODEL,
                        MIMO_BASE_URL, MIMO_MODEL, OLLAMA_BASE_URL, PROJECT, YEARS)
from src.forecast_evidence import ForecastAmount, ForecastCompany, ForecastMetric, ForecastReviewResult, ForecastYear
from src.pipeline import get_search, index_status
from src.ask import answer_auto, answer_auto_stream, answer_moutai_chart
from src.followups import gen_followups
from src.conversations import SqliteConversationStore
from src.peer_reports import COMPARISON_DATA, COMPANY_NAMES, MOUTAI_CODE

app = FastAPI(
    title="财报 RAG API",
    version="1.0.0",
    description="支持贵州茅台 2022–2025 年报和五粮液 2024–2025 年报问答，附原文出处。",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_search_fn = None
_search_lock = threading.Lock()
_MIMO_KEY_FILE = PROJECT / "data" / "db" / "mimo_api.key"
ModelBackend = Literal["cloud", "ollama", "mimo"]

_PEER_REPORT_DIR = PROJECT / "data" / "raw_pdfs"
_PEER_REVENUE = COMPARISON_DATA
_WITHOUT_FOLLOWUPS = {peer_compare.ROUTE, peer_cash_flow.ROUTE, report_investigation.ROUTE, interim_reports.ROUTE, "metric_chart"}
_PEER_REPORTS = {
    f"{company['company_code']}-{year}": report
    for company in _PEER_REVENUE["companies"]
    for year, report in company["reports"].items()
}
_MOUTAI_REPORT_URLS = {
    2022: "https://static.cninfo.com.cn/finalpage/2023-03-31/1216281757.PDF",
    2023: "https://static.cninfo.com.cn/finalpage/2024-04-03/1219506510.PDF",
    **{year: _PEER_REPORTS[f"{MOUTAI_CODE}-{year}"]["url"] for year in COMPARISON_DATA["years"]},
}

# 单条 JSON 日志；用独立 handler 避免 uvicorn 的前缀破坏 JSON 行。
_LOGGER = logging.getLogger("rag.api")
if not _LOGGER.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _LOGGER.addHandler(_handler)
_LOGGER.setLevel(logging.INFO)
_LOGGER.propagate = False


def _get_search():
    """惰性加载检索器（BGE + 索引，首次约几秒，之后复用）。"""
    global _search_fn
    if _search_fn is None:
        with _search_lock:
            if _search_fn is None:
                _search_fn = get_search()
    return _search_fn


def _mimo_key() -> str:
    configured = os.environ.get("MIMO_API_KEY", "").strip()
    if configured:
        return configured
    try:
        return _MIMO_KEY_FILE.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return ""


def _default_backend() -> tuple[str, str, bool]:
    """返回 (backend, model, key_configured)，不泄露 Key 本身。"""
    if os.environ.get("RAG_BASE_URL"):
        return ("custom", os.environ.get("RAG_MODEL", GEN_MODEL),
                bool(os.environ.get("RAG_API_KEY")))
    if _mimo_key():
        return ("mimo", MIMO_MODEL, True)
    if os.environ.get("DEEPSEEK_API_KEY"):
        return ("cloud", os.environ.get("RAG_MODEL", DEEPSEEK_MODEL), True)
    return ("ollama", os.environ.get("RAG_MODEL", GEN_MODEL), False)


def _request_usage(bucket: dict | None) -> dict:
    return usage.copy(bucket)


def _cost(bucket: dict, model: str) -> tuple[float | None, bool | None]:
    if model == MIMO_MODEL:
        return None, None
    peak = cost.is_peak()
    return (cost.estimate_cny(bucket["prompt_tokens"],
                              bucket["completion_tokens"], peak=peak),
            peak)


def _log_ask(*, request_id: str, status: int | str, started: float,
             model: str, meta: dict | None = None,
             bucket: dict | None = None, error: str | None = None,
             year: int | None = None, agent: bool = False,
             question_chars: int = 0) -> None:
    """输出一条 JSON 请求日志；任何分支都只调用一次。"""
    u = _request_usage(bucket)
    cost_cny, peak = _cost(u, model)
    payload = {
        "event": "ask",
        "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "request_id": request_id,
        "status": status,
        "model": model,
        "year": year,
        "agent_requested": agent,
        "question_chars": question_chars,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "prompt_tokens": u["prompt_tokens"],
        "completion_tokens": u["completion_tokens"],
        "calls": u["calls"],
        "cost_cny": cost_cny,
        "cost_peak": peak,
    }
    if meta is not None:
        payload.update({
            "route": meta.get("route"),
            "structured": bool(meta.get("structured")),
            "refused": bool(meta.get("refused")),
            "degraded": bool(meta.get("degraded")),
            "sources": len(meta.get("sources") or []),
            "citations": len(meta.get("citations") or []),
            "violations": len(meta.get("violations") or []),
            "steps": len(meta.get("steps") or []),
        })
    if error:
        payload["error"] = error
    _LOGGER.info(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=200,
                          description="问题，如：2024年末国内经销商有多少家？")
    year: int | None = Field(default=None, description=f"限定年报年份 {YEARS}")
    history: list[Message] = Field(
        default=[], max_length=20,
        description="最近几轮对话（user/assistant 交替）；追问会自动补全")
    api_key: str | None = Field(
        default=None, description="自带 DeepSeek API Key（可选）")
    model: str | None = Field(default=None, description="覆盖模型名（可选）")
    agent: bool = Field(
        default=False,
        description="强制走 Agent 工具循环（默认自动路由：仅跨年对比/"
                    "页码直达题启用）")
    backend: ModelBackend | None = Field(
        default=None,
        description="显式选择生成后端：mimo=小米 MiMo Flash，cloud=云端 DeepSeek，ollama=本地；"
                    "缺省按环境变量自动决定")
    conversation_id: str | None = Field(
        default=None, description="所属会话 id（带则把本轮问答落库；P1 持久化）")


class Source(BaseModel):
    year: int
    page: int
    score: float
    snippet: str
    direct: bool = Field(default=False, description="页码直达命中（不经精排）")
    company_code: str = MOUTAI_CODE
    report_url: str | None = None
    highlight_url: str | None = None
    report_type: Literal["interim"] | None = None
    public_source_url: str | None = None


class Step(BaseModel):
    tool: str
    args: dict
    n_hits: int


class ComparisonCell(BaseModel):
    year: int
    page: int
    amount_yuan: str
    public_source_url: str


class ComparisonRow(BaseModel):
    company_code: str
    company_name: str
    report_id: str | None = None
    metric: str
    cells: list[ComparisonCell]
    yoy_pct: str | None


class ComparisonDisclosure(BaseModel):
    company_code: str
    page: int
    text: str
    report_url: str
    public_source_url: str


class PeerComparison(BaseModel):
    years: list[int]
    rows: list[ComparisonRow]
    conclusion: str
    period: Literal["interim"] | None = None
    chart_type: Literal["bar", "line"] | None = None
    disclosures: list[ComparisonDisclosure] | None = None


class AskResponse(BaseModel):
    question: str
    standalone_question: str = Field(
        description="多轮改写后的独立问题（多轮记忆生效时与 question 不同）")
    answer: str
    refused: bool = Field(description="是否为拒答（年报中确无该信息）")
    sources: list[Source]
    model: str
    route: str = Field(default="direct",
                       description="回答路径：direct=直通检索，agent=工具调用循环，peer_comparison=同业指标对比")
    comparison: PeerComparison | None = None
    chart_comparison: PeerComparison | None = None
    steps: list[Step] = Field(
        default=[], description="agent 路径的工具调用轨迹")
    structured: bool = Field(
        default=False, description="是否走结构化答案（claims+证据 id）")
    citations: list[str] = Field(
        default=[], description="程序渲染并校验过的出处")
    violations: list[str] = Field(
        default=[], description="未通过的校验项（引用越界/数字不在所引页）")
    degraded: bool = Field(
        default=False, description="部分内容未通过自动核对")
    request_id: str = Field(default="", description="请求 id，与 JSON 日志对应")
    usage: dict = Field(
        default_factory=dict, description="本次请求 token 用量")
    cost_cny: float | None = Field(default=0.0, description="本次请求估算成本（元），未估算时为空")
    latency_ms: int = Field(default=0, description="本次请求耗时（毫秒）")
    followups: list[str] = Field(
        default=[], description="追问建议（拒答或生成失败时为空）")


def _resolve(api_key: str | None, model: str | None,
             backend: str | None = None) -> tuple[OpenAI, str]:
    if backend == "mimo":
        key = _mimo_key()
        if not key:
            raise HTTPException(422, "请在服务端配置 MIMO_API_KEY 或 data/db/mimo_api.key。")
        return concurrency.make_client(MIMO_BASE_URL, key), MIMO_MODEL
    if backend == "ollama":  # 界面显式选本地：无视云端 Key
        return (concurrency.make_client(OLLAMA_BASE_URL, "ollama"),
                model or GEN_MODEL)
    if backend == "cloud":  # 显式选云端：与 Streamlit 侧边栏同语义
        key = api_key or os.environ.get("DEEPSEEK_API_KEY", "") or "missing"
        return (concurrency.make_client(DEEPSEEK_BASE_URL, key),
                model or os.environ.get("RAG_MODEL", DEEPSEEK_MODEL))
    env_key = os.environ.get("DEEPSEEK_API_KEY", "")
    env_base = os.environ.get("RAG_BASE_URL", "")
    if api_key:  # 请求自带 Key：强制云端 DeepSeek
        return (concurrency.make_client(DEEPSEEK_BASE_URL, api_key),
                model or os.environ.get("RAG_MODEL", DEEPSEEK_MODEL))
    if env_base:
        return (concurrency.make_client(
            env_base, os.environ.get("RAG_API_KEY", "ollama")),
                model or os.environ.get("RAG_MODEL", GEN_MODEL))
    if key := _mimo_key():
        return concurrency.make_client(MIMO_BASE_URL, key), MIMO_MODEL
    if env_key:
        return (concurrency.make_client(DEEPSEEK_BASE_URL, env_key),
                model or os.environ.get("RAG_MODEL", DEEPSEEK_MODEL))
    return concurrency.make_client(OLLAMA_BASE_URL, "ollama"), model or GEN_MODEL


# 阶段3 公网预备护栏：未设环境变量时完全开放（本地开发行为不变）。
# 限流为单进程内存桶；多 worker 部署需换共享存储（Redis 等），此处不做。
RATE_BUCKETS: dict[str, list[float]] = {}


@app.exception_handler(concurrency.OverloadedError)
async def _overloaded_handler(request: Request,
                             exc: concurrency.OverloadedError) -> JSONResponse:
    return JSONResponse(
        status_code=429, content={"detail": str(exc)},
        headers={"Retry-After": str(exc.retry_after)})


@app.exception_handler(concurrency.RequestTimeoutError)
async def _timeout_handler(request: Request,
                           exc: concurrency.RequestTimeoutError) -> JSONResponse:
    return JSONResponse(status_code=504, content={"detail": str(exc)})


def _guard(request: Request) -> None:
    token = os.environ.get("RAG_API_TOKEN")
    if token and request.headers.get("authorization") != f"Bearer {token}":
        raise HTTPException(401, "缺少或错误的 Bearer token")
    limit = os.environ.get("RAG_RATE_LIMIT")
    if not limit:
        return
    now = time.monotonic()
    ip = request.client.host if request.client else "?"
    bucket = [t for t in RATE_BUCKETS.get(ip, []) if now - t < 60]
    if len(bucket) >= int(limit):
        raise HTTPException(
            429, "请求过频",
            headers={"Retry-After": str(int(60 - (now - bucket[0])) + 1)})
    bucket.append(now)
    RATE_BUCKETS[ip] = bucket


# P1 会话持久化：单用户/同浏览器/匿名会话号 cookie；存储接口化，P3 换 Redis。
SESSION_COOKIE = "maotai_session"
FOLLOWUP_SESSION_COOKIE = "maotai_followup_session"
FORECAST_SESSION_COOKIE = "maotai_forecast_session"
_SESSION_MAX_AGE = 31536000  # 1 年
_STORE_PATH = PROJECT / "data" / "conversations.db"
_store = None


def _get_store() -> SqliteConversationStore:
    global _store
    if _store is None:
        _STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
        _store = SqliteConversationStore(_STORE_PATH)
    return _store


def _read_or_create_session(request: Request, response: Response, cookie: str, path: str) -> str:
    sid = request.cookies.get(cookie)
    if not sid:
        sid = uuid.uuid4().hex
        response.set_cookie(cookie, sid, max_age=_SESSION_MAX_AGE, httponly=True, samesite="lax", path=path)
    return sid


def get_session(request: Request, response: Response) -> str:
    """读匿名会话号 cookie；没有则发一个（P1 无登录，P2 换 user_id）。"""
    return _read_or_create_session(request, response, SESSION_COOKIE, "/")


def get_followup_session(request: Request, response: Response) -> str:
    return _read_or_create_session(request, response, FOLLOWUP_SESSION_COOKIE, "/reports/followups")


def get_forecast_session(request: Request, response: Response) -> str:
    return _read_or_create_session(request, response, FORECAST_SESSION_COOKIE, "/reports/forecasts")


def _owned(conversation_id: str, sid: str) -> None:
    if _get_store().owner(conversation_id) != sid:
        raise HTTPException(404, "会话不存在")


def _persist_exchange(conversation_id: str | None, question: str,
                      answer: str, meta: dict, model: str) -> None:
    if not conversation_id:
        return
    store = _get_store()
    store.append(conversation_id, "user", question, {})
    store.append(conversation_id, "assistant", answer, {**meta, "model": model})


class ConversationCreate(BaseModel):
    title: str = Field(default="", max_length=200)


class ConversationRename(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ResearchExchange(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    answer: str = Field(min_length=1, max_length=4000)
    research: dict


@app.post("/conversations/{cid}/research")
def save_research_exchange(cid: str, req: ResearchExchange,
                           sid: str = Depends(get_session), _=Depends(_guard)) -> dict:
    _owned(cid, sid)
    if req.research.get("kind") not in ("prompt", "forecast", "scenario"):
        raise HTTPException(422, "未知的分析卡片。")
    if len(json.dumps(req.research, ensure_ascii=False)) > 50000:
        raise HTTPException(422, "分析卡片超出保存大小。")
    _get_store().append_exchange(cid, req.question, req.answer, {"research": req.research})
    return {"ok": True}


@app.get("/conversations")
def list_conversations(sid: str = Depends(get_session)) -> dict:
    return {"conversations": [asdict(c) for c in _get_store().list(sid)]}


@app.post("/conversations")
def create_conversation(body: ConversationCreate,
                        sid: str = Depends(get_session)) -> dict:
    return {"id": _get_store().create(sid, body.title)}


@app.get("/conversations/{cid}")
def get_conversation(cid: str, sid: str = Depends(get_session)) -> dict:
    _owned(cid, sid)
    messages = [asdict(m) for m in _get_store().get(cid)]
    for message in messages:
        meta = message["meta"]
        if meta.get("route") == peer_cash_flow.ROUTE:
            _link_report_sources(meta)
        _attach_metric_chart(meta)
        if meta.get("route") == "direct" and not (meta.get("refused") or meta.get("chart_comparison")):
            _restore_requested_chart(meta)
    return {"messages": messages}


@app.delete("/conversations/{cid}")
def delete_conversation(cid: str, sid: str = Depends(get_session)) -> dict:
    _owned(cid, sid)
    _get_store().delete(cid)
    return {"ok": True}


@app.patch("/conversations/{cid}")
def rename_conversation(cid: str, body: ConversationRename,
                        sid: str = Depends(get_session)) -> dict:
    _owned(cid, sid)
    _get_store().rename(cid, body.title)
    return {"ok": True}


_SPA_DIR = PROJECT / "web" / "dist"


@app.get("/")
def root():
    # 路由按注册顺序匹配：根路径须在此显式服务 SPA，末尾 mount 只接 assets
    if _SPA_DIR.is_dir():
        return FileResponse(_SPA_DIR / "index.html")
    return {"service": "茅台财报 RAG API", "docs": "/docs", "ask": "POST /ask"}


@app.get("/health")
def health() -> dict:
    info = index_status()
    backend, model, key_configured = _default_backend()
    return {"status": "ok", "years": YEARS, "model": model,
            "backend": backend, "api_key_configured": key_configured,
            "index": info["index"]["kind"], "index_status": info["status"],
            "retriever_loaded": info["loaded"]}


@app.get("/ready")
def ready() -> JSONResponse:
    """就绪探测：索引文件/年份覆盖/模型配置；不可用返回 503 并带原因。"""
    info = index_status()
    backend, model, key_configured = _default_backend()
    info.update({"model": model, "backend": backend,
                 "api_key_configured": key_configured,
                 "mimo_api_key_configured": key_configured if backend == "mimo" else bool(_mimo_key())})
    status_code = 200 if info["status"] in ("ready", "degraded") else 503
    return JSONResponse(info, status_code=status_code)


def _yoy_pct(cells: list[dict]) -> str:
    previous, current = (cell["amount_yuan"] for cell in cells)
    return f"{peer_compare.yoy_percent(previous, current):.2f}"


# 这两个接口只提供已公开披露的数据，与模型问答使用不同的访问额度。
@app.get("/compare/revenue")
def compare_revenue() -> dict:
    """对比两年营收、经营现金流净额和销售收款，并链接年报原文。"""
    years = _PEER_REVENUE["years"]
    rows = []
    for company in _PEER_REVENUE["companies"]:
        code = company["company_code"]
        revenue, cash_flow, sales_receipts = [], [], []
        breakdown = None
        for year in years:
            report_id = f"{code}-{year}"
            report = _PEER_REPORTS[report_id]
            source_url = report["url"]
            if (_PEER_REPORT_DIR / report["filename"]).is_file():
                source_url = app.url_path_for("peer_revenue_report", report_id=report_id)
            # 营收和经营现金流净额取自主要会计数据表。
            source = {"year": year, "page": report["page"],
                      "source_url": f"{source_url}#page={report['page']}",
                      "public_source_url": f"{report['url']}#page={report['page']}"}
            revenue.append({**source, "amount_yuan": peer_compare.report_amount(report, "amount_yuan")[0]})
            cash_flow.append({**source, "amount_yuan": peer_compare.report_amount(report, "operating_cash_flow_yuan")[0]})
            receipts, page = peer_compare.report_amount(report, "sales_receipts")
            sales_receipts.append({"amount_yuan": receipts, "page": page, "year": year,
                                   "source_url": f"{source_url}#page={page}",
                                   "public_source_url": f"{report['url']}#page={page}"})
            if year == years[-1]:
                note = report["cash_flow_note"]
                cash_flow_note = {**note, "year": year, "source_url": f"{source_url}#page={note['page']}"}
                if "cash_flow_lines" in report:
                    breakdown = peer_compare.cash_flow_breakdown(report["cash_flow_lines"], sales_receipts, cash_flow)
        rows.append({"company_code": code, "company_name": company["company_name"],
                     "revenue": revenue, "yoy_pct": _yoy_pct(revenue),
                     "operating_cash_flow": cash_flow, "cash_flow_yoy_pct": _yoy_pct(cash_flow),
                     "sales_receipts": sales_receipts, "sales_receipts_yoy_pct": _yoy_pct(sales_receipts),
                     "cash_flow_note": cash_flow_note, "cash_flow_breakdown": breakdown})
    return {"years": years, "rows": rows}


@app.get("/compare/revenue/reports/{report_id}", response_class=FileResponse)
def peer_revenue_report(report_id: str) -> FileResponse:
    report = _PEER_REPORTS.get(report_id)
    if report is None:
        raise HTTPException(404, "未找到对应的年报")
    path = _PEER_REPORT_DIR / report["filename"]
    if not path.is_file():
        raise HTTPException(404, "本地年报文件不存在")
    return FileResponse(path, media_type="application/pdf")


def _link_report_sources(meta: dict) -> None:
    for source in meta.get("sources", []):
        if source.get("report_type") == "interim":
            continue
        report_id = f"{source.get('company_code', MOUTAI_CODE)}-{source['year']}"
        report = _PEER_REPORTS.get(report_id)
        if report is not None and (_PEER_REPORT_DIR / report["filename"]).is_file():
            path = app.url_path_for("peer_revenue_report", report_id=report_id)
            source["report_url"] = f"{path}#page={source['page']}"
            if meta.get("route") == peer_cash_flow.ROUTE and cite_locate.has_cash_flow_crop(report_id, source["page"]):
                source["highlight_url"] = str(app.url_path_for(
                    "cash_flow_citation_crop", report_id=report_id, page=source["page"],
                ))
        elif report is not None:
            source["report_url"] = f"{report['url']}#page={source['page']}"
            source.pop("highlight_url", None)


def _attach_metric_chart(meta: dict) -> None:
    if meta.get("route") not in ("agent", "metric_chart") or meta.get("refused") or meta.get("chart_comparison"):
        return

    sources = {(source["year"], source["page"], source.get("snippet"))
               for source in meta.get("sources", []) if source.get("company_code", MOUTAI_CODE) == MOUTAI_CODE}
    rows = {}
    chart_type = "line" if "折线图" in meta.get("standalone_question", "") else "bar"
    for step in meta.get("steps", []):
        if step["tool"] not in ("compare_metric", "plot_metric") or step["n_hits"] < 2:
            continue
        args = step["args"]
        resolved = metric_tools.resolve_metric(args.get("metric", ""))
        if not resolved or resolved[1].get("unit") != "元":
            continue
        key, definition = resolved
        requested = {str(year) for year in (args.get("years") or [])}
        cells = []
        # Match the original tool evidence, including the metric and value, when reopening old answers.
        for hit in metric_tools.lookup_metric(key):
            year, page = hit["year"], hit["page"]
            if requested and str(year) not in requested:
                continue
            url = _MOUTAI_REPORT_URLS.get(year)
            if not url or (year, page, hit["text"]) not in sources:
                continue
            amount = numeric.parse_token(f"{definition['values'][str(year)]['value']} 元")
            if amount:
                cells.append({"year": year, "page": page, "amount_yuan": format(amount.value, "f"),
                              "public_source_url": f"{url}#page={page}"})
        if len(cells) >= 2:
            rows[key] = {"company_code": MOUTAI_CODE, "company_name": COMPANY_NAMES[MOUTAI_CODE],
                         "metric": definition["label"], "cells": cells, "yoy_pct": None}
            if step["tool"] == "plot_metric" and args.get("chart_type") in ("bar", "line"):
                chart_type = args["chart_type"]

    if rows:
        meta["chart_comparison"] = {
            "years": sorted({cell["year"] for row in rows.values() for cell in row["cells"]}),
            "rows": list(rows.values()), "conclusion": "", "chart_type": chart_type,
        }


def _restore_requested_chart(meta: dict) -> None:
    chart = answer_moutai_chart(meta.get("standalone_question") or meta.get("question", ""))
    if not chart or not chart["steps"]:
        return
    _link_report_sources(chart)
    _attach_metric_chart(chart)
    if "chart_comparison" not in chart:
        return
    meta["chart_comparison"] = chart["chart_comparison"]
    chart_pages = {(source["year"], source["page"]) for source in chart["sources"]}
    other_sources = [source for source in meta.get("sources", [])
                     if source.get("company_code", MOUTAI_CODE) != MOUTAI_CODE
                     or (source["year"], source["page"]) not in chart_pages]
    meta["sources"] = chart["sources"] + other_sources


@app.get("/cite_crop/cash-flow/{report_id}/{page}", response_class=Response)
def cash_flow_citation_crop(report_id: str, page: int, _=Depends(_guard)) -> Response:
    report = _PEER_REPORTS.get(report_id)
    if report is None:
        raise HTTPException(404, "未找到对应的年报")
    png = cite_locate.cash_flow_crop(_PEER_REPORT_DIR / report["filename"], report_id, page)
    if png is None:
        raise HTTPException(404, "未定位到该页的现金流证据")
    return Response(png, media_type="image/png")


@app.get("/cite_crop")
def cite_crop(year: int, page: int, numbers: str | None = None,
              number: Annotated[list[str] | None, Query()] = None,
              company_code: Literal["600519", "000858"] = MOUTAI_CODE,
              _=Depends(_guard)):
    """轴4 坐标高亮图：该页上被引数字的整行横带 PNG，供前端出处面板展示。"""
    if year not in YEARS:
        raise HTTPException(400, f"year 仅支持 {YEARS}")
    if not 1 <= page <= 600:
        raise HTTPException(400, "page 超出范围")
    nums = [n.strip() for n in (number if number is not None else (numbers or "").split(",")) if n.strip()]
    if not nums or len(nums) > 40 or any(len(n) > 64 for n in nums):
        raise HTTPException(400, "请提供 1–40 个待核对的数字。")
    if company_code == MOUTAI_CODE:
        path = cite_locate.page_crop(year, page, nums, PROJECT / "docs" / "citations" / "ui")
    else:
        report = _PEER_REPORTS.get(f"{company_code}-{year}")
        if report is None:
            raise HTTPException(404, "未找到对应的年报")
        path = cite_locate.page_crop(year, page, nums, PROJECT / "docs" / "citations" / "ui",
                                     pdf_path=_PEER_REPORT_DIR / report["filename"])
    if path is None:
        raise HTTPException(404, "该页未找到被引数字")
    return FileResponse(path, media_type="image/png")


class InterimImportRequest(BaseModel):
    url: str = Field(min_length=1, max_length=2048)


@app.get("/reports/interim", response_model=list[interim_reports.InterimReport])
def imported_interim_reports(_=Depends(_guard)):
    return interim_reports.list_reports()


@app.post("/reports/interim", response_model=interim_reports.InterimReport)
def import_interim_report(req: InterimImportRequest, _=Depends(_guard)):
    try:
        return interim_reports.import_report(req.url)
    except interim_reports.DownloadError as error:
        raise HTTPException(502, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/reports/interim/{report_id}/pdf", response_class=FileResponse)
def interim_report_pdf(report_id: str) -> FileResponse:
    if interim_reports.find_report(report_id) is None:
        raise HTTPException(404, "未找到对应的中报")
    return FileResponse(interim_reports.report_path(report_id), media_type="application/pdf")


class FollowupRequest(BaseModel):
    report_id: str = Field(min_length=1, max_length=120)
    metric: Literal["sales_cash", "operating_cash_flow"]
    question: str = Field(max_length=240, pattern=r"\S")


class FollowupDecisionRequest(BaseModel):
    report_id: str = Field(min_length=1, max_length=120)
    action: Literal["review_forecast", "monitor", "close"]
    reason: str = Field(max_length=500, pattern=r"\S")


class FollowupAdviceRequest(BaseModel):
    report_id: str = Field(min_length=1, max_length=120)
    backend: ModelBackend | None = None
    api_key: str | None = Field(default=None, max_length=512, repr=False)


@app.get("/reports/followups")
def list_cash_flow_followups(request: Request, _=Depends(_guard)):
    sid = request.cookies.get(FOLLOWUP_SESSION_COOKIE)
    return cash_flow_followups.list_items(sid) if sid else []


@app.post("/reports/followups", status_code=201)
def add_cash_flow_followup(req: FollowupRequest, sid: str = Depends(get_followup_session), _=Depends(_guard)):
    try:
        return cash_flow_followups.create_item(sid, req.report_id, req.metric, req.question.strip())
    except cash_flow_followups.NotFound as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/reports/followups/quarterly", response_model=interim_reports.InterimReport)
def import_quarterly_report(req: InterimImportRequest, _=Depends(_guard)):
    try:
        return interim_reports.import_report(req.url, quarterly=True)
    except interim_reports.DownloadError as error:
        raise HTTPException(502, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/reports/followups/quarterly/{report_id}/pdf", response_class=FileResponse)
def quarterly_report_pdf(report_id: str) -> FileResponse:
    if interim_reports.find_report(report_id, quarterly=True) is None:
        raise HTTPException(404, "未找到对应的三季报")
    return FileResponse(interim_reports.report_path(report_id, quarterly=True), media_type="application/pdf")


@app.post("/reports/followups/{item_id}/advice")
def draft_cash_flow_advice(item_id: str, req: FollowupAdviceRequest,
                           sid: str = Depends(get_followup_session), _=Depends(_guard)):
    try:
        item = cash_flow_followups.item_for_review(sid, item_id, req.report_id)
        key = req.api_key.strip() if req.api_key else None
        if req.backend == "cloud" and not (key or os.environ.get("DEEPSEEK_API_KEY")):
            raise HTTPException(422, "请在侧栏填写 DeepSeek API Key，或选择本地 Ollama。")
        client, model = _resolve(key, None, req.backend)
        with concurrency.deadline():
            draft = review_advice.generate(client, model, item)
        cash_flow_followups.item_for_review(sid, item_id, req.report_id)
        return draft
    except cash_flow_followups.NotFound as error:
        raise HTTPException(404, str(error)) from error
    except cash_flow_followups.EvidenceChanged as error:
        raise HTTPException(409, str(error)) from error
    except AuthenticationError as error:
        raise HTTPException(502, "模型服务未通过认证，请检查 API Key。") from error
    except APIConnectionError as error:
        raise HTTPException(502, "模型服务暂时连不上，请检查所选服务是否已启动。") from error
    except APIError as error:
        raise HTTPException(502, "模型服务暂时无法生成复核建议，请稍后重试。") from error
    except ValueError as error:
        raise HTTPException(502, "模型未给出可核对的复核建议，请重试。") from error


@app.put("/reports/followups/{item_id}/decision")
def save_cash_flow_decision(item_id: str, req: FollowupDecisionRequest,
                            sid: str = Depends(get_followup_session), _=Depends(_guard)):
    try:
        return cash_flow_followups.record_decision(sid, item_id, req.report_id, req.action, req.reason.strip())
    except cash_flow_followups.NotFound as error:
        raise HTTPException(404, str(error)) from error
    except cash_flow_followups.EvidenceChanged as error:
        raise HTTPException(409, str(error)) from error


class ForecastPreviewRequest(BaseModel):
    company_code: ForecastCompany
    year: ForecastYear
    metric: ForecastMetric
    target_yuan: ForecastAmount


@app.post("/reports/forecasts/preview", response_model_exclude_unset=True)
def preview_forecast(req: ForecastPreviewRequest, _=Depends(_guard)) -> ForecastReviewResult:
    try:
        return forecast_evidence.preview(req.company_code, req.year, req.metric, req.target_yuan)
    except forecast_evidence.MissingQuarterlyReport as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


class ForecastRequest(ForecastPreviewRequest):
    source: str = Field(max_length=500, pattern=r"\S")
    forecast_date: date
    assumptions: str = Field(default="", max_length=1000)


class ForecastDecisionRequest(BaseModel):
    report_id: str = Field(min_length=1, max_length=120)
    action: Literal["maintain", "revise", "investigate"]
    revised_yuan: ForecastAmount | None = None
    reason: str = Field(max_length=500, pattern=r"\S")


@app.get("/reports/forecasts")
def list_forecasts(request: Request, _=Depends(_guard)):
    sid = request.cookies.get(FORECAST_SESSION_COOKIE)
    return forecast_reviews.list_items(sid) if sid else []


@app.post("/reports/forecasts", status_code=201)
def add_forecast(req: ForecastRequest, sid: str = Depends(get_forecast_session), _=Depends(_guard)):
    try:
        return forecast_reviews.create_item(sid, **req.model_dump())
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/reports/forecasts/{item_id}/decision")
def save_forecast_decision(item_id: str, req: ForecastDecisionRequest,
                           sid: str = Depends(get_forecast_session), _=Depends(_guard)):
    try:
        return forecast_reviews.record_decision(sid, item_id, **req.model_dump())
    except forecast_reviews.NotFound as error:
        raise HTTPException(404, str(error)) from error
    except forecast_reviews.EvidenceChanged as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.get("/reports/scenarios/baseline")
def scenario_baseline(company_code: Literal["600519", "000858"], year: int,
                      _=Depends(_guard)):
    try:
        return scenario_analysis.baseline(company_code, year)
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


@app.post("/reports/scenarios/calculate")
def calculate_scenarios(req: scenario_analysis.ScenarioRequest, _=Depends(_guard)):
    try:
        return scenario_analysis.calculate(req)
    except scenario_analysis.EvidenceChanged as error:
        raise HTTPException(409, str(error)) from error
    except ValueError as error:
        raise HTTPException(422, str(error)) from error


class ScenarioAdviceRequest(scenario_analysis.ScenarioRequest):
    backend: ModelBackend | None = None
    api_key: str | None = Field(default=None, max_length=512, repr=False)


@app.post("/reports/scenarios/advice")
def analyze_scenarios(req: ScenarioAdviceRequest, _=Depends(_guard)):
    calculation_request = scenario_analysis.ScenarioRequest.model_validate(
        req.model_dump(mode="json", exclude={"backend", "api_key"}))
    calculation = calculate_scenarios(calculation_request)
    key = req.api_key.strip() if req.api_key else None
    if req.backend == "cloud" and not (key or os.environ.get("DEEPSEEK_API_KEY")):
        raise HTTPException(422, "请填写 DeepSeek API Key，或选择本地 Ollama。")
    try:
        client, model = _resolve(key, None, req.backend)
        with concurrency.deadline():
            result = scenario_advice.generate(client, model, calculation)
    except AuthenticationError as error:
        raise HTTPException(502, "模型服务未通过认证，请检查 API Key。") from error
    except APIConnectionError as error:
        raise HTTPException(502, "模型服务暂时连不上，请检查所选服务是否已启动。") from error
    except (APIError, OSError, ValueError) as error:
        raise HTTPException(502, "暂时无法生成可核对的情景分析，请稍后重试。") from error
    try:
        current = scenario_analysis.baseline(req.company_code, req.year)
    except ValueError as error:
        raise HTTPException(409, "财报证据已更新，请重新计算后生成分析。") from error
    if current != calculation["baseline"]:
        raise HTTPException(409, "财报证据已更新，请重新计算后生成分析。")
    return result


@app.post("/ask", response_model=AskResponse)
def ask(req: AskRequest, _=Depends(_guard),
        sid: str = Depends(get_session)) -> AskResponse:
    interim = interim_reports.is_interim_question(req.question)
    if not interim and req.year is not None and req.year not in YEARS:
        raise HTTPException(400, f"year 仅支持 {YEARS}")
    if req.conversation_id:
        _owned(req.conversation_id, sid)
    chart = answer_moutai_chart(req.question, req.year)
    client, model = (None, "财报计算") if interim or chart else _resolve(req.api_key, req.model, req.backend)
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()
    bucket = None
    fus: list[str] = []
    try:
        with usage.collect() as bucket, concurrency.deadline():
            meta = chart or answer_auto(
                client, None if interim else _get_search(), req.question, model,
                search_kwargs={"year": req.year} if req.year is not None else None,
                history=[m.model_dump() for m in req.history],
                force_agent=req.agent,
            )
            _link_report_sources(meta)
            _attach_metric_chart(meta)
            # 追问建议也算这次请求的开销，必须在 collect 块内生成
            if not meta.get("refused") and meta.get("route") not in _WITHOUT_FOLLOWUPS:
                fus = gen_followups(client, model, req.question, meta["answer"])
    except concurrency.OverloadedError as e:
        _log_ask(request_id=request_id, status=429, started=started,
                 model=model, bucket=bucket, error=str(e),
                 year=req.year, agent=req.agent,
                 question_chars=len(req.question))
        raise HTTPException(
            429, str(e), headers={"Retry-After": str(e.retry_after)}) from e
    except (concurrency.RequestTimeoutError, APITimeoutError) as e:
        message = (str(e) if isinstance(e, concurrency.RequestTimeoutError)
                   else "模型服务响应超时，请稍后重试")
        _log_ask(request_id=request_id, status=504, started=started,
                 model=model, bucket=bucket, error=message,
                 year=req.year, agent=req.agent,
                 question_chars=len(req.question))
        raise HTTPException(504, message) from e
    except Exception as e:  # noqa: BLE001
        _log_ask(request_id=request_id, status=502, started=started,
                 model=model, bucket=bucket, error=str(e),
                 year=req.year, agent=req.agent,
                 question_chars=len(req.question))
        raise HTTPException(502, f"生成失败：{e}") from e

    u = _request_usage(bucket)
    cost_cny, _ = _cost(u, model)
    data = dict(meta)
    data.update({
        "request_id": request_id,
        "usage": u,
        "cost_cny": cost_cny,
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "followups": fus,
    })
    _log_ask(request_id=request_id, status=200, started=started,
             model=model, meta=data, bucket=bucket,
             year=req.year, agent=req.agent,
             question_chars=len(req.question))
    _persist_exchange(req.conversation_id, req.question, data["answer"], data, model)
    return AskResponse(model=model, **data)


@app.post("/ask/stream")
def ask_stream(req: AskRequest, request: Request = None,
               _=Depends(_guard)) -> StreamingResponse:
    """SSE 流式问答（/ask 的流式版，参数完全相同）。

    事件流（text/event-stream，每事件两行 event:/data:）：
      status  阶段进展 {"label": "检索到 5 个片段，开始生成…"}
      delta   答案增量 {"text": "…"}（直通路径逐 token）
      replace 用完整文本替换已流出内容（拒答重试/数字接地修正时）
      done    结束 {"meta": {…与 /ask 响应同构…}}
      error   出错 {"message": "…"}
    """
    interim = interim_reports.is_interim_question(req.question)
    if not interim and req.year is not None and req.year not in YEARS:
        raise HTTPException(400, f"year 仅支持 {YEARS}")
    sid = request.cookies.get(SESSION_COOKIE) if request is not None else None
    set_cookie = None
    if not sid:
        sid = uuid.uuid4().hex
        set_cookie = (f"{SESSION_COOKIE}={sid}; Max-Age={_SESSION_MAX_AGE}; "
                      f"HttpOnly; SameSite=Lax; Path=/")
    if req.conversation_id:
        _owned(req.conversation_id, sid)
    chart = answer_moutai_chart(req.question, req.year)
    client, model = (None, "财报计算") if interim or chart else _resolve(req.api_key, req.model, req.backend)
    request_id = uuid.uuid4().hex[:12]
    started = time.perf_counter()

    def _next_event(it):
        """取下一个事件；StopIteration 不能跨线程边界，转成 None。"""
        try:
            return next(it)
        except StopIteration:
            return None

    async def sse():
        # 必须是 async 生成器：usage.collect() 的 ContextVar 要在事件循环
        # 的 Context 里设置，随后每次 next() 在线程池执行时会复制该
        # Context。若用同步生成器，每个 next() 都从异步 Context 复制，
        # 生成器里设置的桶在 yield 后就丢了，usage 会恒为 0。
        bucket = None
        logged = False
        it = None
        try:
            with usage.collect() as bucket, concurrency.deadline():
                if chart:
                    it = iter(({"type": "delta", "text": chart["answer"]}, {"type": "done", "meta": chart}))
                else:
                    it = answer_auto_stream(
                        client, None if interim else _get_search(), req.question, model,
                        search_kwargs={"year": req.year}
                        if req.year is not None else None,
                        history=[m.model_dump() for m in req.history],
                        force_agent=req.agent)
                while True:
                    ev = await run_in_threadpool(_next_event, it)
                    if ev is None:
                        break
                    if ev.get("type") == "done":
                        meta = dict(ev.get("meta") or {})
                        _link_report_sources(meta)
                        _attach_metric_chart(meta)
                        fus = []
                        if not meta.get("refused") and meta.get("route") not in _WITHOUT_FOLLOWUPS:
                            # 走线程池不堵事件循环；context 被复制，用量仍记进本桶
                            fus = await run_in_threadpool(
                                gen_followups, client, model, req.question,
                                meta["answer"])
                        meta["followups"] = fus
                        u = _request_usage(bucket)
                        cost_cny, _ = _cost(u, model)
                        meta.update({
                            "request_id": request_id,
                            "model": model,
                            "usage": u,
                            "cost_cny": cost_cny,
                            "latency_ms": int(
                                (time.perf_counter() - started) * 1000),
                        })
                        ev = {**ev, "meta": meta}
                        await run_in_threadpool(
                            _persist_exchange, req.conversation_id,
                            req.question, meta["answer"], meta, model)
                        _log_ask(request_id=request_id, status=200,
                                 started=started, model=model, meta=meta,
                                 bucket=bucket, year=req.year,
                                 agent=req.agent,
                                 question_chars=len(req.question))
                        logged = True
                    yield (f"event: {ev['type']}\n"
                           f"data: {json.dumps(ev, ensure_ascii=False)}\n\n")
        except (concurrency.OverloadedError, concurrency.RequestTimeoutError,
                APITimeoutError) as e:
            if isinstance(e, concurrency.OverloadedError):
                status, message = 429, str(e)
            elif isinstance(e, concurrency.RequestTimeoutError):
                status, message = 504, str(e)
            else:
                status, message = 504, "模型服务响应超时，请稍后重试"
            if not logged:
                _log_ask(request_id=request_id, status=status,
                         started=started, model=model, bucket=bucket,
                         error=message, year=req.year, agent=req.agent,
                         question_chars=len(req.question))
                logged = True
            yield (f"event: error\n"
                   f"data: {json.dumps({'message': message}, ensure_ascii=False)}\n\n")
        except Exception as e:  # noqa: BLE001
            if not logged:
                _log_ask(request_id=request_id, status="error",
                         started=started, model=model, bucket=bucket,
                         error=str(e), year=req.year, agent=req.agent,
                         question_chars=len(req.question))
                logged = True
            yield (f"event: error\n"
                   f"data: {json.dumps({'message': str(e)}, ensure_ascii=False)}\n\n")
        finally:
            # 客户端在 done 前断开时生成器被关闭，except 接不到 GeneratorExit，
            # 用 finally 补一条 aborted 日志，保证“一请求一日志”。
            if it is not None:
                close = getattr(it, "close", None)
                if callable(close):
                    try:
                        close()
                    except Exception:  # noqa: BLE001
                        pass
            if not logged:
                _log_ask(request_id=request_id, status="aborted",
                         started=started, model=model, bucket=bucket,
                         error="client disconnected", year=req.year,
                         agent=req.agent, question_chars=len(req.question))

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
               "X-Request-ID": request_id}
    if set_cookie:
        headers["Set-Cookie"] = set_cookie
    return StreamingResponse(sse(), media_type="text/event-stream", headers=headers)


# 阶段2：单端口交付——前端静态资源挂在所有 API 路由之后（根路径见 root()）。
# 未构建（web/dist 不存在）时保持原 JSON 根响应，开发期不受影响。
if _SPA_DIR.is_dir():
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=_SPA_DIR, html=True), name="spa")
