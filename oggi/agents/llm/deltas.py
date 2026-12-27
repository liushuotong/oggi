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
    def __init__(self, emit, actions, *, allow_prose=False):
        self.emit = emit
        self.actions = actions
        self.allow_prose = allow_prose
        self.prose = False
        self.prefix = ""
        self.escape = ""
        self.high = ""
        self.started = False
        self.done = False

    def feed(self, chunk):
        if self.done or not chunk:
            return
        if self.prose:
            self.emit(plain_prose(chunk))
            return
        if not self.started:
            self.prefix += chunk
            # In native tool mode ordinary replies can be plain Markdown.
            # Keep potential JSON and fenced actions hidden until decoded.
            lead = self.prefix.lstrip()
            if self.allow_prose and lead and lead[0] not in "{[`":
                self.prose = True
                self.emit(plain_prose(self.prefix))
                self.prefix = ""
                return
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

def split_suggestions(text):
    """Recognize only a trailing suggestions block outside Markdown code."""
    if not isinstance(text,str) or "next_steps" not in text.lower():
        return text,[]
    lines=text.splitlines()
    marker=None
    fence=None
    for i,line in enumerate(lines):
        tick=re.match(r"^ {0,3}(`{3,}|~{3,})",line)
        if tick:
            if not fence:
                fence=tick[1]
            elif line.strip()==fence:
                fence=None
        if not fence and re.match(r'^\s*(?:\*\*)?next_steps\s*[:：]',line,re.I):
            marker=i
    if marker is None or not any(l.strip() for l in lines[:marker]):
        return text,[]
    tail=re.sub(r'^\s*(?:\*\*)?next_steps\s*[:：](?:\*\*)?', '',lines[marker],flags=re.I)
    values="\n".join([tail,*lines[marker+1:]]).strip()
    if values.startswith("["):
        try:
            suggestions=json.loads(values)
        except ValueError:
            return text,[]
        if not isinstance(suggestions,list) or not all(isinstance(x,str) for x in suggestions):
            return text,[]
    else:
        suggestions=[]
        for line in values.splitlines():
            if not line.strip():
                continue
            item=re.match(r"^\s*(?:[-*+•]|\d+[.)、])\s+(.+)$",line)
            if not item:
                return text,[]
            suggestions.append(item[1])
    if not 1<=len(suggestions)<=5:
        return text,[]
    return "\n".join(lines[:marker]).rstrip(),suggestions
