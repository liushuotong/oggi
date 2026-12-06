"""Session-local DeepSeek message history and provider-reported cache usage."""
import json
from dataclasses import dataclass


@dataclass
class ToolReply:
    call: dict
    reasoning_content: str | None = None

    @property
    def arguments(self):
        return self.call["function"]["arguments"]

    def record(self, messages, result):
        assistant = {"role": "assistant", "content": None, "tool_calls": [self.call]}
        if self.reasoning_content is not None:
            assistant["reasoning_content"] = self.reasoning_content
        messages.extend([assistant,
                         {"role": "tool", "tool_call_id": self.call["id"], "content": result}])


class ModelContext:
    def __init__(self, progress=None, usage_changed=None):
        self.usage_changed = usage_changed
        self.progress = progress
        self.identity = None
        self.turns = []
        self.pending = []
        self.hit = self.miss = self.measured = 0

    def begin(self, identity, system, history, user):
        # Keep full call/result pairs together when dropping old turns.
        if identity != self.identity:
            self.turns.clear()
            self.pending.clear()
            self.identity = identity
        while self.turns and sum(size for size, _ in self.turns) > 160_000:
            self.turns.pop(0)
        prior = [msg for _, turn in self.turns for msg in turn]
        if prior:
            visible = self.pending[:-1] if self.pending and self.pending[-1]["role"] == "user" else self.pending
            if visible:
                state = json.loads(user["content"])
                state["recent_terminal_messages"] = visible
                user = {"role": "user", "content": json.dumps(state, ensure_ascii=False)}
        else:
            prior = history[-12:]
        self.pending.clear()
        messages = [system, *prior, user]
        return messages, len(messages) - 1 if self.turns else 1

    def remember(self, messages, start):
        turn = messages[start:].copy()
        self.turns.append((sum(len(json.dumps(m, ensure_ascii=False)) for m in turn), turn))

    def usage(self):
        return {"hit": self.hit, "miss": self.miss, "requests": self.measured}

    def observe_usage(self, hit, miss):
        if type(hit) is int and type(miss) is int and min(hit, miss) >= 0:
            self.hit += hit
            self.miss += miss
            self.measured += 1
            if self.usage_changed:
                self.usage_changed(self.usage())

    def usage_text(self):
        if not self.measured:
            return "No input cache usage reported in this session."
        return (f"Session · {self.measured} requests · {self.hit} cache-hit input tokens · "
                f"{self.miss} cache-miss input tokens")
