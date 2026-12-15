"""Agent 最终输出守卫：拦截工具调用协议文本/纯工具 JSON/空正文。"""
from __future__ import annotations

import json
import re

_TOOL_TAG_RE = re.compile(
    r"<\s*/?\s*(?:tool_call|function\s*=|parameter\b|function\b)", re.I)
_TOOL_NAME_RE = re.compile(
    r"^(?:search_reports|page_direct|compare_years|lookup_metric|"
    r"compare_metric|plot_metric)(?:\s*[({]|\s*$)", re.I)
_TOOL_ARG_KEYS = {"query", "year", "years", "page", "metric", "chart_type"}

_LABELS = {
    "empty": "空正文",
    "tool_call_text": "工具调用文本",
    "tool_call_json": "工具调用 JSON",
    "tool_name": "纯工具名输出",
}


def _strip_fence(text: str) -> str:
    body = text.strip()
    if body.startswith("```"):
        body = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", body)
        body = re.sub(r"\s*```$", "", body)
    return body.strip()


def invalid_output_reason(text: str | None) -> str | None:
    """返回非法输出原因码；合法自然语言返回 None。"""
    if not text or not text.strip():
        return "empty"
    body = _strip_fence(text)
    if not body:
        return "empty"
    if _TOOL_TAG_RE.search(body):
        return "tool_call_text"
    if _TOOL_NAME_RE.match(body):
        return "tool_name"
    if body[0] in "[{":
        try:
            obj = json.loads(body)
        except Exception:  # noqa: BLE001
            obj = None
        if isinstance(obj, dict):
            keys = set(obj)
            if "tool_calls" in keys:
                return "tool_call_json"
            if keys and keys <= {"name", "arguments", "function", "tool",
                                 "parameters", "id", "type"}:
                if "name" in keys or "function" in keys or "arguments" in keys:
                    return "tool_call_json"
            if keys and keys <= _TOOL_ARG_KEYS and keys & {"query", "page", "metric"}:
                return "tool_call_json"
        elif isinstance(obj, list):
            if any(isinstance(x, dict) and "tool_calls" in x for x in obj):
                return "tool_call_json"
    return None


def reason_label(reason: str) -> str:
    return _LABELS.get(reason, reason)
