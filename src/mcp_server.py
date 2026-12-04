"""白酒财报问答与盈利预测复核的 MCP 服务（stdio）。

年报问答和 API 共用检索管线。盈利预测复核与网页共用财报核对及计算，
使用本机已导入的财报，返回可直接交给其他工具的金额和出处字段。

本地实测（项目根目录）:
  .venv/Scripts/python.exe scripts/test_mcp_client.py

客户端配置示例（Claude Desktop 的 claude_desktop_config.json）:
  {
    "mcpServers": {
      "maotai-annual-report": {
        "command": "D:/eng_project/rag项目/.venv/Scripts/python.exe",
        "args": ["D:/eng_project/rag项目/src/mcp_server.py"]
      }
    }
  }

注意：MCP 客户端拉起 stdio 子进程时默认只传"安全"环境变量（会过滤
疑似密钥），DeepSeek Key 因此大概率传不进来——本 server 启动时从
项目 .env 兜底读取（值永不打印、不写入日志）。首次调用需加载检索
模型（数秒），之后进程内复用。
"""
from __future__ import annotations

import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

PROJECT = Path(__file__).resolve().parent.parent
# 客户端以脚本方式拉起本文件（sys.path[0] 是 src/），补上项目根才能 import src.*
sys.path.insert(0, str(PROJECT))

from src import forecast_evidence  # noqa: E402
from src.forecast_evidence import (  # noqa: E402
    ForecastAmount, ForecastCompany, ForecastMetric, ForecastReviewResult, ForecastYear,
)


def _load_dotenv() -> None:
    """从项目 .env 补齐缺失的环境变量（不覆盖已有；不打印任何值）。"""
    env_file = PROJECT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and v and k not in os.environ:
            os.environ[k] = v


_load_dotenv()

mcp = FastMCP("maotai-annual-report")

_search_fn = None


def _get_search():
    global _search_fn
    if _search_fn is None:
        from src.pipeline import get_page_reader, get_search

        # The sync tool runs on the server's main thread. Keep model startup
        # logs off the stdio protocol channel and initialize only for Q&A.
        with redirect_stdout(sys.stderr):
            get_page_reader()
        _search_fn = get_search()
    return _search_fn


def _resolve():
    """与 src/api.py 同一套后端解析：RAG_BASE_URL → DeepSeek Key → Ollama。"""
    from openai import OpenAI

    from src.config import (DEEPSEEK_BASE_URL, DEEPSEEK_MODEL, GEN_MODEL,
                            OLLAMA_BASE_URL)
    # 显式 120s 超时：网络悬挂时快速报错，不让调用方干等默认的 600s
    if os.environ.get("RAG_BASE_URL"):
        return (OpenAI(base_url=os.environ["RAG_BASE_URL"], timeout=120,
                       api_key=os.environ.get("RAG_API_KEY", "ollama")),
                os.environ.get("RAG_MODEL", GEN_MODEL))
    if os.environ.get("DEEPSEEK_API_KEY"):
        return (OpenAI(base_url=DEEPSEEK_BASE_URL, timeout=120,
                       api_key=os.environ["DEEPSEEK_API_KEY"]),
                os.environ.get("RAG_MODEL", DEEPSEEK_MODEL))
    return (OpenAI(base_url=OLLAMA_BASE_URL, timeout=120,
                   api_key="ollama"), GEN_MODEL)


@mcp.tool()
def ask_annual_report(question: str, year: int | None = None) -> str:
    """向贵州茅台 2022-2025 年报库提问，返回附原文页码出处的答案。

    Args:
        question: 问题；支持跨年对比（如"2025年比2022年净利润增长多少？"）
                  与多指标组合题，系统会自动拆解成多轮检索。
        year: 可选，限定只查某一年年报（2022-2025）。
    """
    from src.ask import answer_auto

    client, model = _resolve()
    meta = answer_auto(
        client, _get_search(), question, model,
        search_kwargs={"year": year} if year is not None else None)
    return meta["answer"]  # 答案自带 [来源: xxxx年报 Pn] 标注


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def review_earnings_forecast(company_code: ForecastCompany, year: ForecastYear,
                             metric: ForecastMetric, target_yuan: ForecastAmount) -> ForecastReviewResult:
    """用三季报和上一年年报复核一条全年盈利预测。返回四季度达标金额、同比及财报原页。

    company_code 为贵州茅台 600519 或五粮液 000858。year 为 2025 或 2026。
    metric 为营业收入 revenue 或归母净利润 net_profit。target_yuan 是以人民币元为单位的
    十进制字符串，例如 151.04 亿元传 "15104000000"。调用前需已导入对应三季报。
    """
    return forecast_evidence.preview(company_code, year, metric, target_yuan)


if __name__ == "__main__":
    mcp.run()
