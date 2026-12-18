"""并发闸门与超时：假慢模型 + 本地慢 HTTP 服务，不打真实 LLM。"""
import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx
import pytest
from fastapi.testclient import TestClient
from openai import OpenAI

from src import api, ask, claims, concurrency, followups


def _client(create):
    return SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


def _drain_events(monkeypatch):
    for name in ("RAG_LLM_MAX_CONCURRENCY", "RAG_RETRIEVE_MAX_CONCURRENCY",
                 "RAG_GATE_WAIT_SECONDS", "RAG_LLM_TIMEOUT",
                 "RAG_LLM_MAX_RETRIES", "RAG_LLM_RETRY_BACKOFF",
                 "RAG_ASK_TIMEOUT"):
        monkeypatch.delenv(name, raising=False)


def test_config_defaults_and_env_overrides(monkeypatch):
    _drain_events(monkeypatch)
    assert concurrency.llm_max_concurrency() == 4
    assert concurrency.retrieve_max_concurrency() == 2
    assert concurrency.gate_wait_seconds() == 3.0
    assert concurrency.llm_timeout_seconds() == 60.0
    assert concurrency.llm_max_retries() == 1
    assert concurrency.ask_timeout_seconds() == 120.0

    monkeypatch.setenv("RAG_LLM_MAX_CONCURRENCY", "2")
    monkeypatch.setenv("RAG_RETRIEVE_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("RAG_GATE_WAIT_SECONDS", "0.25")
    monkeypatch.setenv("RAG_LLM_TIMEOUT", "12.5")
    monkeypatch.setenv("RAG_LLM_MAX_RETRIES", "0")
    monkeypatch.setenv("RAG_ASK_TIMEOUT", "30")
    assert concurrency.llm_max_concurrency() == 2
    assert concurrency.retrieve_max_concurrency() == 1
    assert concurrency.gate_wait_seconds() == 0.25
    assert concurrency.llm_timeout_seconds() == 12.5
    assert concurrency.llm_max_retries() == 0
    assert concurrency.ask_timeout_seconds() == 30.0

    monkeypatch.setenv("RAG_LLM_MAX_CONCURRENCY", "bad")
    monkeypatch.setenv("RAG_LLM_TIMEOUT", "bad")
    assert concurrency.llm_max_concurrency() == 4
    assert concurrency.llm_timeout_seconds() == 60.0


def test_llm_gate_limits_concurrency_and_rejects_when_saturated(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("RAG_GATE_WAIT_SECONDS", "0.05")
    active = 0
    peak = 0
    guard = threading.Lock()
    entered = threading.Event()
    release = threading.Event()

    def create(**kwargs):
        nonlocal active, peak
        with guard:
            active += 1
            peak = max(peak, active)
        entered.set()
        release.wait(timeout=2)
        with guard:
            active -= 1
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="ok", tool_calls=None))])

    client = _client(create)
    results = {}

    def worker():
        try:
            results["ok"] = concurrency.create_completion(
                client, model="m", messages=[], max_retries=0)
        except Exception as error:  # noqa: BLE001
            results["err"] = error

    thread = threading.Thread(target=worker)
    thread.start()
    assert entered.wait(1)
    try:
        with pytest.raises(concurrency.OverloadedError) as exc:
            concurrency.create_completion(
                client, model="m", messages=[], max_retries=0)
    finally:
        release.set()
        thread.join(timeout=2)
    assert peak == 1
    assert "ok" in results and "err" not in results
    assert exc.value.kind == "llm"
    assert exc.value.limit == 1
    assert "模型服务繁忙" in str(exc.value)
    assert "并发上限 1" in str(exc.value)
    assert "请稍后重试" in str(exc.value)


def test_gate_releases_slot_after_exception(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("RAG_GATE_WAIT_SECONDS", "0.05")
    calls = []

    def create(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise ValueError("boom")
        return "ok"

    client = _client(create)
    with pytest.raises(ValueError):
        concurrency.create_completion(
            client, model="m", messages=[], max_retries=0)
    assert concurrency.create_completion(
        client, model="m", messages=[], max_retries=0) == "ok"


class _Transient(Exception):
    status_code = 503


class _Auth(Exception):
    status_code = 401


def test_create_completion_retries_transient_error_and_passes_timeout(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_TIMEOUT", "5")
    monkeypatch.setenv("RAG_LLM_MAX_RETRIES", "1")
    monkeypatch.setenv("RAG_LLM_RETRY_BACKOFF", "0")
    seen = []

    def create(**kwargs):
        seen.append(kwargs)
        if len(seen) == 1:
            raise _Transient("503")
        return "resp"

    client = _client(create)
    assert concurrency.create_completion(
        client, model="m", messages=[]) == "resp"
    assert len(seen) == 2
    assert all(0 < item["timeout"] <= 5 for item in seen)


def test_create_completion_does_not_retry_nontransient_error(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_MAX_RETRIES", "3")
    monkeypatch.setenv("RAG_LLM_RETRY_BACKOFF", "0")
    seen = []

    def create(**kwargs):
        seen.append(1)
        raise _Auth("401")

    client = _client(create)
    with pytest.raises(_Auth):
        concurrency.create_completion(client, model="m", messages=[])
    assert len(seen) == 1


def test_deadline_blocks_call_and_caps_per_call_timeout(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_TIMEOUT", "60")
    seen = []

    def create(**kwargs):
        seen.append(kwargs)
        return "ok"

    client = _client(create)
    with concurrency.deadline(seconds=0):
        with pytest.raises(concurrency.RequestTimeoutError) as exc:
            concurrency.create_completion(client, model="m", messages=[])
    assert "总时限" in str(exc.value)
    assert seen == []

    with concurrency.deadline(seconds=7.5):
        assert concurrency.create_completion(
            client, model="m", messages=[]) == "ok"
    assert 0 < seen[0]["timeout"] <= 7.5


def test_agent_call_stops_before_next_call_when_deadline_exhausted(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_RETRY_BACKOFF", "0")
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        time.sleep(0.08)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="答案", tool_calls=None))])

    client = _client(create)
    with concurrency.deadline(seconds=0.03):
        first = ask._agent_call(client, "m", [{"role": "user", "content": "hi"}])
        assert first.content == "答案"
        with pytest.raises(concurrency.RequestTimeoutError):
            ask._agent_call(client, "m", [{"role": "user", "content": "hi"}])
    assert len(calls) == 1


def test_real_http_timeout_raises_request_timeout_within_bound():
    class SlowHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("content-length", "0"))
            self.rfile.read(length)
            time.sleep(1.5)
            try:
                body = b'{"choices":[{"message":{"content":"late"}}]}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    http_client = httpx.Client(trust_env=False)
    client = OpenAI(
        base_url=f"http://127.0.0.1:{server.server_address[1]}/v1",
        api_key="test", timeout=0.2, max_retries=0, http_client=http_client)
    started = time.monotonic()
    try:
        with pytest.raises(concurrency.RequestTimeoutError) as exc:
            concurrency.create_completion(
                client, model="m",
                messages=[{"role": "user", "content": "hi"}],
                timeout=0.2, max_retries=0)
        assert time.monotonic() - started < 1.2
        assert "响应超时" in str(exc.value)
    finally:
        client.close()
        server.shutdown()
        server.server_close()


def test_make_client_and_resolve_apply_timeout_and_no_sdk_retries(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_TIMEOUT", "7.5")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.delenv("RAG_BASE_URL", raising=False)
    monkeypatch.delenv("MIMO_API_KEY", raising=False)
    monkeypatch.setattr(api, "_MIMO_KEY_FILE", Path("missing-mimo.key"))
    client = concurrency.make_client("http://127.0.0.1:1/v1", "test")
    try:
        assert client.timeout == 7.5
        assert client.max_retries == 0
    finally:
        client.close()
    resolved, _ = api._resolve(None, None, backend="cloud")
    try:
        assert resolved.timeout == 7.5
        assert resolved.max_retries == 0
    finally:
        resolved.close()


def test_llm_stream_holds_gate_until_stream_closed(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("RAG_GATE_WAIT_SECONDS", "0.05")
    first_chunk = threading.Event()
    continue_stream = threading.Event()

    class LazyStream:
        def __init__(self):
            self.closed = False
            self.sent = 0

        def __iter__(self):
            return self

        def __next__(self):
            if self.sent == 0:
                first_chunk.set()
                continue_stream.wait(timeout=2)
                self.sent = 1
                return "chunk1"
            if self.sent == 1:
                self.sent = 2
                return "chunk2"
            raise StopIteration

        def close(self):
            self.closed = True

    stream = LazyStream()
    client = _client(lambda **kwargs: stream)

    def consume():
        with concurrency.llm_stream(
                client, model="m", messages=[], stream=True,
                max_retries=0) as opened:
            for _ in opened:
                pass

    thread = threading.Thread(target=consume)
    thread.start()
    assert first_chunk.wait(1)
    try:
        with pytest.raises(concurrency.OverloadedError):
            with concurrency.slot("llm"):
                pass
    finally:
        continue_stream.set()
        thread.join(timeout=2)
    assert stream.closed is True
    with concurrency.slot("llm"):
        pass


def test_scoped_search_uses_retrieve_gate(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_RETRIEVE_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("RAG_GATE_WAIT_SECONDS", "0.05")
    entered = threading.Event()
    release = threading.Event()

    def search(query, **kwargs):
        entered.set()
        release.wait(timeout=2)
        return []

    wrapped = ask._scoped_search(search, "q")
    thread = threading.Thread(target=lambda: wrapped("q"))
    thread.start()
    assert entered.wait(1)
    try:
        with pytest.raises(concurrency.OverloadedError) as exc:
            wrapped("q")
        assert "检索服务繁忙" in str(exc.value)
        assert exc.value.kind == "retrieve"
    finally:
        release.set()
        thread.join(timeout=2)


def test_ask_claims_and_followups_share_the_llm_gate(monkeypatch):
    _drain_events(monkeypatch)
    monkeypatch.setenv("RAG_LLM_MAX_CONCURRENCY", "1")
    monkeypatch.setenv("RAG_GATE_WAIT_SECONDS", "0.02")
    called = []

    def create(**kwargs):
        called.append(1)
        return SimpleNamespace(choices=[SimpleNamespace(
            message=SimpleNamespace(content="答案"))])

    client = _client(create)
    with concurrency.slot("llm"):
        with pytest.raises(concurrency.OverloadedError):
            ask._complete(client, "m", "prompt")
        with pytest.raises(concurrency.OverloadedError):
            claims._call(client, "m", [], 900)
        assert followups.gen_followups(client, "m", "q", "a") == []
    assert called == []


def test_get_search_initializes_once_under_concurrency(monkeypatch):
    barrier = threading.Barrier(8)
    calls = []
    guard = threading.Lock()
    results = []
    results_lock = threading.Lock()

    def slow_get_search():
        with guard:
            calls.append(1)
        time.sleep(0.05)
        return lambda *args, **kwargs: []

    monkeypatch.setattr(api, "_search_fn", None)
    monkeypatch.setattr(api, "get_search", slow_get_search)

    def worker():
        barrier.wait(timeout=2)
        result = api._get_search()
        with results_lock:
            results.append(result)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=2)
    assert len(calls) == 1
    assert len(results) == 8
    assert all(result is results[0] for result in results)


@pytest.mark.parametrize("error,status,keyword", [
    (concurrency.OverloadedError("llm", 4, 3.0), 429, "模型服务繁忙"),
    (concurrency.RequestTimeoutError("请求超过 120 秒总时限，已中止"), 504, "总时限"),
])
def test_ask_maps_concurrency_errors_to_http_status(monkeypatch, error, status, keyword):
    lines = []

    def boom(*args, **kwargs):
        raise error

    monkeypatch.setattr(api, "_get_search", lambda: None)
    monkeypatch.setattr(api, "_resolve", lambda *a, **k: (object(), "m"))
    monkeypatch.setattr(api, "answer_auto", boom)
    monkeypatch.setattr(api._LOGGER, "info", lines.append)
    response = TestClient(api.app).post("/ask", json={"question": "2024年营收？"})
    assert response.status_code == status
    assert keyword in response.json()["detail"]
    if status == 429:
        assert int(response.headers["retry-after"]) >= 1
    log = json.loads(lines[0])
    assert log["status"] == status


@pytest.mark.parametrize("error,status", [
    (concurrency.OverloadedError("llm", 4, 3.0), 429),
    (concurrency.RequestTimeoutError("请求超过 120 秒总时限，已中止"), 504),
])
def test_stream_maps_concurrency_errors_to_sse_error_and_log(monkeypatch, error, status):
    lines = []

    def bad_stream(*args, **kwargs):
        raise error
        yield  # pragma: no cover

    monkeypatch.setattr(api, "_get_search", lambda: None)
    monkeypatch.setattr(api, "_resolve", lambda *a, **k: (object(), "m"))
    monkeypatch.setattr(api, "answer_auto_stream", bad_stream)
    monkeypatch.setattr(api._LOGGER, "info", lines.append)
    response = TestClient(api.app).post("/ask/stream", json={"question": "q"})
    assert response.status_code == 200
    assert "event: error" in response.text
    assert "模型服务繁忙" in response.text or "总时限" in response.text
    log = json.loads(lines[0])
    assert log["status"] == status


def test_stream_disconnect_closes_upstream_generator(monkeypatch):
    closed = {"value": False}

    def fake_stream(*args, **kwargs):
        try:
            yield {"type": "status", "label": "检索中"}
            yield {"type": "delta", "text": "答"}
        finally:
            closed["value"] = True

    monkeypatch.setattr(api, "_get_search", lambda: None)
    monkeypatch.setattr(api, "_resolve", lambda *a, **k: (object(), "m"))
    monkeypatch.setattr(api, "answer_auto_stream", fake_stream)
    monkeypatch.setattr(api._LOGGER, "info", lambda line: None)
    response = api.ask_stream(api.AskRequest(question="q"))

    async def consume_one():
        iterator = response.body_iterator
        first = await iterator.__anext__()
        assert "event: status" in first
        await iterator.aclose()

    asyncio.run(consume_one())
    assert closed["value"] is True
