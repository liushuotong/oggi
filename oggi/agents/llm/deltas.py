"""Optional, provisional display of the text field of a dialogue action."""
import json
import re

from .context import plain_prose


_PREFIX = re.compile(
    r'^\s*(?:\x60{3}(?i:json)?\s*)?\{\s*"action"\s*:\s*'
    r'"(reply|ask|explain|decline|hold)"\s*,\s*"text"\s*:\s*"',
)


class AnswerStream:
    """Fail closed on unfamiliar ordering, plans, reads and other tool calls.

    Never pass through model JSON. Decode one JSON string, retaining partial
    escapes between chunks. The planner still validates the complete response.
    """
    def __init__(self, emit, actions):
        self.emit = emit
        self.actions = actions
        self.prefix = ""
        self.escape = ""
        self.high = ""
        self.started = False
        self.done = False

    def feed(self, chunk):
        if self.done or not chunk:
            return
        if not self.started:
            self.prefix += chunk
            match = _PREFIX.match(self.prefix)
            if not match:
                self.done = len(self.prefix) > 512
                return
            if match[1] not in self.actions:
                self.done = True
                return
            chunk = self.prefix[match.end():]
            self.prefix = ""
            self.started = True
        chars = []
        for char in chunk:
            if self.escape:
                self.escape += char
                if self.escape.startswith("\\u") and len(self.escape) < 6:
                    continue
                try:
                    char = json.loads('"' + self.escape + '"')
                except ValueError:
                    self.done = True
                    break
                self.escape = ""
            elif char == "\\":
                self.escape = char
                continue
            elif char == '"' or ord(char) < 32:
                self.done = True
                break
            if self.high:
                if not 0xdc00 <= ord(char) <= 0xdfff:
                    self.done = True
                    break
                char = chr(0x10000 + ((ord(self.high) - 0xd800) << 10) + ord(char) - 0xdc00)
                self.high = ""
            elif 0xd800 <= ord(char) <= 0xdbff:
                self.high = char
                continue
            elif 0xdc00 <= ord(char) <= 0xdfff:
                self.done = True
                break
            if char.isprintable() or char in "\n\t":
                chars.append(char)
        text = plain_prose("".join(chars))
        if text:
            self.emit(text)
