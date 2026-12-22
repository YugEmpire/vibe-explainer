import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from vibex.errors import ProviderError
from vibex.providers import AnthropicProvider, ClaudeCliProvider, NoProvider, choose_provider

ANSWER = {"summary": "s", "intent": {"you_asked": "", "ai_understood": "", "ai_wrote": "", "mismatches": []},
          "files": [], "slop_explanations": [], "glossary": []}


def fake_run(stdout="", returncode=0, stderr=""):
    calls = []

    def runner(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, returncode, stdout=stdout, stderr=stderr)

    return runner, calls


def test_cli_structured_output():
    runner, calls = fake_run(json.dumps({"is_error": False, "structured_output": ANSWER,
                                         "modelUsage": {"claude-opus-5-5": {}}}))
    res = ClaudeCliProvider(runner=runner).complete("hello")
    assert res.data == ANSWER and res.model == "claude-opus-5-5"
    cmd, kwargs = calls[0]
    assert "-p" in cmd and "--json-schema" in cmd and "--no-session-persistence" in cmd
    assert kwargs["env"]["VIBEX_NESTED"] == "1"  # our own hooks stay quiet in the child
    assert kwargs["input"] == "hello"


def test_cli_result_text_fallback():
    runner, _ = fake_run(json.dumps({"is_error": False, "result": json.dumps(ANSWER)}))
    assert ClaudeCliProvider(runner=runner).complete("x").data == ANSWER


@pytest.mark.parametrize("stdout,code", [
    (json.dumps({"is_error": True, "result": "Not logged in"}), 0),
    ("not json", 0),
    ("", 1),
])
def test_cli_errors_are_friendly(stdout, code):
    runner, _ = fake_run(stdout, code, "boom")
    with pytest.raises(ProviderError):
        ClaudeCliProvider(runner=runner).complete("x")


def test_choose_provider(monkeypatch):
    monkeypatch.setenv("VIBEX_PROVIDER", "none")
    assert isinstance(choose_provider(), NoProvider)
    monkeypatch.setenv("VIBEX_PROVIDER", "bogus")
    with pytest.raises(ProviderError):
        choose_provider()


# ---- Anthropic SDK against a local fake server (checks the real request the SDK sends)

def _sse(text: str) -> bytes:
    events = [
        ("message_start", {"type": "message_start", "message": {
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": [], "stop_reason": None, "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 1}}}),
        ("content_block_start", {"type": "content_block_start", "index": 0,
                                 "content_block": {"type": "text", "text": ""}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                 "delta": {"type": "text_delta", "text": text}}),
        ("content_block_stop", {"type": "content_block_stop", "index": 0}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn", "stop_sequence": None},
                           "usage": {"output_tokens": 5}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    return b"".join(f"event: {e}\ndata: {json.dumps(d)}\n\n".encode() for e, d in events)


@pytest.fixture
def fake_api():
    state = {"requests": [], "reject_fallbacks": False}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            state["requests"].append({"path": self.path, "headers": dict(self.headers), "body": body})
            if state["reject_fallbacks"] and "fallbacks" in body:
                payload = json.dumps({"type": "error", "error": {
                    "type": "invalid_request_error", "message": "fallbacks: not supported"}}).encode()
                self.send_response(400)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            data = _sse(json.dumps(ANSWER))
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state["url"] = f"http://127.0.0.1:{server.server_port}"
    yield state
    server.shutdown()


def _client(url):
    anthropic = pytest.importorskip("anthropic")
    return anthropic.Anthropic(api_key="test-key", base_url=url, max_retries=0)


def test_anthropic_request_shape(fake_api):
    res = AnthropicProvider(client=_client(fake_api["url"])).complete("explain this")
    assert res.data == ANSWER
    req = fake_api["requests"][0]
    body = req["body"]
    assert body["model"] == "claude-opus-5-5"
    assert body["stream"] is True
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["output_config"]["effort"] == "medium"
    assert body["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req["headers"].get("anthropic-beta", "")
    assert "thinking" not in body and "temperature" not in body


def test_anthropic_retries_without_fallbacks_when_rejected(fake_api):
    fake_api["reject_fallbacks"] = True
    res = AnthropicProvider(client=_client(fake_api["url"])).complete("explain this")
    assert res.data == ANSWER
    assert "fallbacks" not in fake_api["requests"][-1]["body"]


def test_anthropic_auth_error_is_friendly():
    anthropic = pytest.importorskip("anthropic")
    client = anthropic.Anthropic(api_key="x", base_url="http://127.0.0.1:9", max_retries=0)
    with pytest.raises(ProviderError) as exc:
        AnthropicProvider(client=client).complete("x")
    assert "internet" in str(exc.value) or "reach" in str(exc.value)
