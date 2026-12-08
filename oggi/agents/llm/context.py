"""Session-local model message history and provider-reported cache usage."""
import json
from dataclasses import dataclass


@dataclass
class ToolReply:
    calls: list[dict]
    reasoning_content: str | None = None
    content: str | None = None
    replay: dict | list | None = None

    def record(self, messages, result):
        self.record_results(messages, [result])

    def record_results(self, messages, results):
        pairs = list(zip(self.calls, results, strict=True))
        assistant = {"role": "assistant", "content": self.content, "tool_calls": self.calls}
        if self.reasoning_content is not None:
            assistant["reasoning_content"] = self.reasoning_content
        if self.replay is not None:
            assistant["_replay"] = self.replay
        messages.append(assistant)
        messages.extend({"role": "tool", "tool_call_id": call["id"], "content": result}
                        for call, result in pairs)


class ModelContext:
    def __init__(self, progress=None, usage_changed=None, thinking_changed=None, stage_changed=None):
        self.stage_changed = stage_changed
        self.thinking_changed = thinking_changed
        self.usage_changed = usage_changed
        self.progress = progress
        self.identity = None
        self.capabilities = {}
        self.turns = []
        self.pending = []
        self.hit = self.miss = self.measured = 0
        self.last_usage = None
        self.committed_state = {}
        self.next_state = {}

    def begin(self, identity, system, history, user):
        # Keep full call/result pairs together when dropping old turns.
        if identity != self.identity:
            self.turns.clear()
            self.capabilities.clear()
            self.committed_state = {}
            self.pending.clear()
            self.identity = identity
        sizes = sum(size for size, _ in self.turns)
        if sizes > 160_000:
            self.committed_state = {}
            # Leave room for follow-ups before changing the cached prefix again.
            while self.turns and sizes > 120_000:
                size, _ = self.turns.pop(0)
                sizes -= size
        prior = [msg for _, turn in self.turns for msg in turn]
        state = json.loads(user["content"])
        self.next_state = {k: v for k, v in state.items() if k != "request"}
        if prior:
            # Keep execution consent explicit even when its value is unchanged.
            state = {k: v for k, v in state.items() if k in ("request", "review_id", "dialogue")
                     or k not in self.committed_state or v != self.committed_state[k]}
            visible = self.pending[:-1] if self.pending and self.pending[-1]["role"] == "user" else self.pending
            if visible:
                state["recent_terminal_messages"] = visible
        else:
            prior = history[-12:]
            if prior and prior[0]["role"] == "assistant":
                prior = [{"role": "user", "content": "Earlier terminal output:\n" + prior[0]["content"]}, *prior[1:]]
        user = {"role": "user", "content": json.dumps(state, ensure_ascii=False, separators=(",", ":"))}
        messages = [system, *prior, user]
        return messages, len(messages) - 1 if self.turns else 1

    def remember(self, messages, start):
        self.committed_state = self.next_state
        self.pending.clear()
        turn = messages[start:].copy()
        self.turns.append((sum(len(json.dumps(m, ensure_ascii=False)) for m in turn), turn))

    def has_delivered_text(self, text):
        if not self.turns:
            return False
        turn = self.turns[-1][1]
        if turn and turn[-1]["role"] == "assistant":
            if turn[-1]["content"] == text:
                return True
            try:
                return json.loads(turn[-1]["content"]).get("text") == text
            except (ValueError, AttributeError, TypeError):
                return False
        if len(turn) < 2 or turn[-1]["role"] != "tool":
            return False
        for call in turn[-2].get("tool_calls", []):
            if call["id"] == turn[-1]["tool_call_id"]:
                try:
                    return json.loads(call["function"]["arguments"]).get("text") == text
                except ValueError:
                    # Fenced JSON may have been repaired for display, but keep the original wire history.
                    return False
        return False

    def model_activity(self, note):
        # Provider-supplied display text stays out of saved terminal messages.
        if self.thinking_changed and isinstance(note, str):
            text = "".join(c for c in note if c.isprintable() or c in "\n\t")
            if text:
                self.thinking_changed(text)
        elif self.progress and isinstance(note, str):
            for line in note.splitlines():
                clean = " ".join("".join(c for c in line if c.isprintable() or c.isspace()).split())
                if clean:
                    self.progress("Model · " + clean)

    def usage(self):
        return {"hit": self.hit, "miss": self.miss, "requests": self.measured}

    def observe_usage(self, hit, miss):
        self.last_usage = None
        if type(hit) is int and type(miss) is int and min(hit, miss) >= 0:
            self.last_usage = (hit, miss)
            self.hit += hit
            self.miss += miss
            self.measured += 1
            if self.usage_changed:
                self.usage_changed(self.usage())

    def usage_text(self):
        if not self.measured:
            return "No input cache usage reported in this session."
        latest = "Latest request · cache usage unavailable"
        if self.last_usage is not None:
            hit, miss = self.last_usage
            total = hit + miss
            pct = f" ({hit / total:.0%})" if total else ""
            latest = f"Latest request · {hit}/{total} cached input tokens{pct}"
        return (latest + "\n"
                f"Session · {self.measured} requests · {self.hit} cache-hit input tokens · "
                f"{self.miss} cache-miss input tokens")
