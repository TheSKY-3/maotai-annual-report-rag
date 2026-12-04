"""通过 stdio 调用年报问答或复核五粮液盈利预测。

用法（项目根目录）:
  .venv/Scripts/python.exe scripts/test_mcp_client.py ["自定义问题"]
  .venv/Scripts/python.exe scripts/test_mcp_client.py --forecast

等价于任意 MCP 客户端（Claude Desktop 等）接入后的调用路径：
stdio 拉起 src/mcp_server.py -> initialize -> list_tools -> call_tool。
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

PROJECT = Path(__file__).resolve().parent.parent
SERVER = PROJECT / "src" / "mcp_server.py"


async def main() -> None:
    parser = argparse.ArgumentParser(description="通过 stdio 实测财报 MCP 服务")
    parser.add_argument("question", nargs="?", default="2025年营业总收入比2022年增长了多少？")
    parser.add_argument("--forecast", action="store_true", help="复核五粮液 2026 年归母净利润预测")
    args = parser.parse_args()
    params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            print("tools:", [t.name for t in tools.tools])
            if args.forecast:
                result = await session.call_tool("review_earnings_forecast", {
                    "company_code": "000858", "year": 2026, "metric": "net_profit",
                    "target_yuan": "15104000000",
                })
            else:
                result = await session.call_tool("ask_annual_report", {"question": args.question})
            if result.isError:
                raise SystemExit(result.content[0].text)
            if args.forecast:
                print(json.dumps(result.structuredContent, ensure_ascii=False, indent=2))
                return
            answer = result.content[0].text
            # Windows 控制台默认 GBK 会把 UTF-8 显示成乱码：落盘 UTF-8 文件
            # 供核对（MCP 协议本身按 UTF-8 传输，真实客户端不受控制台影响）
            out = PROJECT / "results" / "mcp_test_answer.txt"
            out.write_text(f"Q: {args.question}\n\n{answer}\n",
                           encoding="utf-8")
            print(f"answer written -> {out} ({len(answer)} chars)")


if __name__ == "__main__":
    asyncio.run(main())
