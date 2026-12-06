"""Session-local DeepSeek message history and provider-reported cache usage."""
import json
from dataclasses import dataclass


@dataclass
class ToolReply:
    call: dict
    usage: dict

    @property
    def arguments(self):
        return self.call["function"]["arguments"]

    def record(self, messages, result):
        messages.extend([{"role": "assistant", "content": None, "tool_calls": [self.call]},
                         {"role": "tool", "tool_call_id": self.call["id"], "content": result}])


class ModelContext:
    def __init__(self, progress=None):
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

    def observe_usage(self, data):
        hit = data.get("prompt_cache_hit_tokens")
        miss = data.get("prompt_cache_miss_tokens")
        if isinstance(hit, int) and isinstance(miss, int):
            self.hit += hit
            self.miss += miss
            self.measured += 1

    def usage_text(self):
        if not self.measured:
            return "No DeepSeek cache usage reported in this session."
        return (f"DeepSeek · {self.measured} requests · {self.hit} cache-hit input tokens · "
                f"{self.miss} cache-miss input tokens")
