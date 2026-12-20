import json
from io import BytesIO

import pytest

from oggi.agents.research import chat


def test_chat(monkeypatch):
    packet = {"stage": "scope"}
    env = {
        "OGGI_RESEARCH_MODEL": "local",
        "OGGI_RESEARCH_CHAT_URL": "http://localhost:9000/v1/chat/completions",
    }

    class Fake:
        def open(self, request, timeout):
            body = json.loads(request.data)
            assert body["model"] == "local"
            result = {"result": {"reason": "missing sources"}, "action": "stop"}
            return BytesIO(
                json.dumps(
                    {
                        "choices": [{"message": {"content": json.dumps(result)}}],
                        "usage": {"prompt_tokens": 23},
                    }
                ).encode()
            )

    monkeypatch.setattr(chat, "build_opener", lambda h: Fake())
    value = chat.respond(packet, env)
    assert value["action"] == "stop" and value["usage"] == {
        "model": "local",
        "input_tokens": 23,
        "provider": "chat",
    }
    with pytest.raises(ValueError):
        chat.respond({"stage": "validate"}, env)
    with pytest.raises(ValueError):
        chat.respond(packet, dict(env, OGGI_RESEARCH_CHAT_URL="http://example.org"))


@pytest.mark.parametrize("provider", ["responses", "messages"])
def test_other_protocols(provider, monkeypatch):
    env = {
        "OGGI_RESEARCH_MODEL": "m",
        "OGGI_RESEARCH_PROVIDER": provider,
        "OGGI_RESEARCH_CHAT_URL": "https://example.org",
    }
    text = json.dumps({"result": {"reason": "x"}, "action": "stop"})

    class Fake:
        def open(self, request, timeout):
            body = json.loads(request.data)
            if provider == "messages":
                assert "system" in body
                data = {
                    "content": [{"type": "text", "text": text}],
                    "usage": {"input_tokens": 1, "cache_read_input_tokens": 4, "output_tokens": 2},
                }
            else:
                assert body["store"] is False
                data = {
                    "output": [{"content": [{"type": "output_text", "text": text}]}],
                    "usage": {"input_tokens": 5, "output_tokens": 2},
                }
            return BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(chat, "build_opener", lambda _: Fake())
    assert chat.respond({"stage": "review"}, env)["usage"]["input_tokens"] == 5


def test_direct_api_uses_pinned_profile(monkeypatch, tmp_path):
    from oggi.agents.research import clients
    from pathlib import Path

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    saved = tmp_path / ".config/oggi/api-test.json"
    saved.parent.mkdir(parents=True)
    profile = dict(base_url="https://example.invalid", model="test-model", api_key="fixture")
    saved.write_text(json.dumps(profile))

    class Local:
        def open(self, request, timeout):
            assert request.full_url == "https://example.invalid/chat/completions"
            payload = json.loads(request.data)
            assert payload["thinking"] == {"type": "enabled"}
            assert payload["reasoning_effort"] == "max"
            assert b"fixture" not in request.data
            return BytesIO(b'{"choices":[{"message":{"content":"{}"}}],"usage":{"completion_tokens":4}}')

    monkeypatch.setattr(chat, "build_opener", lambda *args: Local())
    spec = {"client": "api", "profile": saved.name, "endpoint": profile["base_url"], "model": profile["model"], "thinking": "max"}
    _, usage = clients.invoke(spec, "Return JSON", {})
    assert usage["output_tokens"] == 4
    saved.write_text(json.dumps(dict(profile, base_url="https://other.invalid")))
    with pytest.raises(ValueError, match="Saved endpoint"):
        clients.invoke(spec, "Return JSON", {})


def test_reject_truncated_even_if_valid_json(monkeypatch):
    class Local:
        def open(self, request, timeout):
            return BytesIO(b'{"choices":[{"finish_reason":"length","message":{"content":"{\\"ok\\":true}"}}]}')
    monkeypatch.setattr(chat, "build_opener", lambda *args: Local())
    value, usage = chat.complete("JSON", "{}", {
        "OGGI_RESEARCH_MODEL": "local", "OGGI_RESEARCH_CHAT_URL": "http://localhost/test"})
    assert not value and usage["finish_reason"] == "output_limit"
