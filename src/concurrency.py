"""LLM 与检索的并发闸门、请求总时限与有限重试。

- 并发闸门：LLM 与检索各自独立上限（环境变量可调），超限短暂等待后
  抛 OverloadedError，由 API 映射为 429 或 SSE error。
- 超时：每次模型调用都有超时；可用 deadline() 给整次请求设总时限，
  后续调用与排队都受剩余时间约束。
- 重试：只对连接/超时/429/5xx 做有限退避重试；认证、参数错误不重试。
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Iterator

from openai import APIConnectionError, APITimeoutError

_LABELS = {"llm": "模型服务", "retrieve": "检索服务"}


class OverloadedError(RuntimeError):
    """并发闸门已满或等待超时。"""

    def __init__(self, kind: str, limit: int, waited: float):
        self.kind = kind
        self.limit = limit
        self.waited = waited
        self.retry_after = 1
        label = _LABELS.get(kind, kind)
        super().__init__(
            f"{label}繁忙（并发上限 {limit}，已等待 {waited:.1f}s），请稍后重试")


class RequestTimeoutError(RuntimeError):
    """单次模型调用或整次请求超过时限。"""


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = int(str(raw).strip())
    except ValueError:
        return default
    return max(minimum, value)


def _env_float(name: str, default: float, minimum: float = 0.0) -> float:
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        value = float(str(raw).strip())
    except ValueError:
        return default
    return max(minimum, value)


def llm_max_concurrency() -> int:
    return _env_int("RAG_LLM_MAX_CONCURRENCY", 4, minimum=1)


def retrieve_max_concurrency() -> int:
    return _env_int("RAG_RETRIEVE_MAX_CONCURRENCY", 2, minimum=1)


def gate_wait_seconds() -> float:
    return _env_float("RAG_GATE_WAIT_SECONDS", 3.0, minimum=0.0)


def llm_timeout_seconds() -> float:
    return _env_float("RAG_LLM_TIMEOUT", 60.0, minimum=0.001)


def llm_max_retries() -> int:
    return _env_int("RAG_LLM_MAX_RETRIES", 1, minimum=0)


def ask_timeout_seconds() -> float:
    return _env_float("RAG_ASK_TIMEOUT", 120.0, minimum=0.001)


def retry_backoff_seconds() -> float:
    return _env_float("RAG_LLM_RETRY_BACKOFF", 0.5, minimum=0.0)


@dataclass(frozen=True)
class Deadline:
    seconds: float
    expires_at: float

    def remaining(self) -> float:
        return max(0.0, self.expires_at - time.monotonic())

    @property
    def expired(self) -> bool:
        return self.remaining() <= 0

    def check(self) -> None:
        if self.expired:
            raise RequestTimeoutError(
                f"请求超过 {self.seconds:g} 秒总时限，已中止")


_CURRENT_DEADLINE: ContextVar[Deadline | None] = ContextVar(
    "rag_request_deadline", default=None)


def current_deadline() -> Deadline | None:
    return _CURRENT_DEADLINE.get()


@contextmanager
def deadline(seconds: float | None = None) -> Iterator[Deadline]:
    total = ask_timeout_seconds() if seconds is None else max(0.0, float(seconds))
    item = Deadline(total, time.monotonic() + total)
    token = _CURRENT_DEADLINE.set(item)
    try:
        yield item
    finally:
        _CURRENT_DEADLINE.reset(token)


class _Gate:
    def __init__(self, kind: str, limit: int, wait: float):
        self.kind = kind
        self.limit = limit
        self.wait = wait
        self._sem = threading.BoundedSemaphore(limit)


_gates: dict[tuple[str, int, float], _Gate] = {}
_gates_lock = threading.Lock()


def _gate_for(kind: str) -> _Gate:
    if kind == "llm":
        limit = llm_max_concurrency()
    elif kind == "retrieve":
        limit = retrieve_max_concurrency()
    else:
        raise ValueError(f"未知并发闸门类型: {kind}")
    wait = gate_wait_seconds()
    key = (kind, limit, wait)
    with _gates_lock:
        gate = _gates.get(key)
        if gate is None:
            gate = _Gate(kind, limit, wait)
            _gates[key] = gate
        return gate


@contextmanager
def slot(kind: str) -> Iterator[None]:
    gate = _gate_for(kind)
    current = current_deadline()
    wait = gate.wait
    if current is not None:
        remaining = current.remaining()
        if remaining <= 0:
            current.check()
        wait = min(wait, remaining)
    started = time.monotonic()
    acquired = gate._sem.acquire(timeout=wait)
    if not acquired:
        if current is not None:
            current.check()
        raise OverloadedError(kind, gate.limit, time.monotonic() - started)
    try:
        if current is not None:
            current.check()
        yield
    finally:
        gate._sem.release()


def is_transient(error: BaseException) -> bool:
    if isinstance(error, (APIConnectionError, TimeoutError, ConnectionError)):
        return True
    status = getattr(error, "status_code", None)
    return isinstance(status, int) and (
        status in (408, 409, 429) or 500 <= status <= 599)


def _effective_timeout(timeout: float | None) -> float:
    base = (llm_timeout_seconds() if timeout is None
            else max(0.001, float(timeout)))
    current = current_deadline()
    if current is None:
        return base
    remaining = current.remaining()
    if remaining <= 0:
        current.check()
    return min(base, remaining)


def _sleep_before_retry(attempt: int) -> None:
    delay = retry_backoff_seconds() * (2 ** attempt)
    current = current_deadline()
    if current is not None:
        remaining = current.remaining()
        if remaining <= 0:
            current.check()
        delay = min(delay, max(0.0, remaining - 0.005))
    if delay > 0:
        time.sleep(delay)
    if current is not None:
        current.check()


def _timeout_error(error: BaseException, call_timeout: float
                   ) -> RequestTimeoutError | None:
    if isinstance(error, (APITimeoutError, TimeoutError)):
        return RequestTimeoutError(
            f"模型服务响应超时（{call_timeout:g} 秒）")
    return None


def create_completion(client: Any, *, timeout: float | None = None,
                      max_retries: int | None = None, **kwargs: Any) -> Any:
    retries = (llm_max_retries() if max_retries is None
               else max(0, int(max_retries)))
    attempt = 0
    while True:
        call_timeout = _effective_timeout(timeout)
        try:
            with slot("llm"):
                current = current_deadline()
                if current is not None:
                    current.check()
                return client.chat.completions.create(
                    timeout=call_timeout, **kwargs)
        except Exception as error:  # noqa: BLE001
            if not is_transient(error) or attempt >= retries:
                timeout_error = _timeout_error(error, call_timeout)
                if timeout_error is not None:
                    raise timeout_error from error
                raise
            _sleep_before_retry(attempt)
            attempt += 1


@contextmanager
def llm_stream(client: Any, *, timeout: float | None = None,
               max_retries: int | None = None, **kwargs: Any
               ) -> Iterator[Any]:
    retries = (llm_max_retries() if max_retries is None
               else max(0, int(max_retries)))
    attempt = 0
    while True:
        call_timeout = _effective_timeout(timeout)
        holder = slot("llm")
        holder.__enter__()
        try:
            current = current_deadline()
            if current is not None:
                current.check()
            stream = client.chat.completions.create(
                timeout=call_timeout, **kwargs)
        except Exception as error:  # noqa: BLE001
            holder.__exit__(type(error), error, error.__traceback__)
            if not is_transient(error) or attempt >= retries:
                timeout_error = _timeout_error(error, call_timeout)
                if timeout_error is not None:
                    raise timeout_error from error
                raise
            _sleep_before_retry(attempt)
            attempt += 1
            continue
        try:
            yield stream
        finally:
            close = getattr(stream, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:  # noqa: BLE001
                    pass
            holder.__exit__(None, None, None)
        return


def make_client(base_url: str, api_key: str,
                *, timeout: float | None = None) -> Any:
    from openai import OpenAI
    effective = (llm_timeout_seconds() if timeout is None
                 else max(0.001, float(timeout)))
    return OpenAI(base_url=base_url, api_key=api_key,
                  timeout=effective, max_retries=0)
