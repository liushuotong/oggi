"""Canonical lowercase naming for oggi agents and subagent roles."""
import re

AGENT_NAME = "oggi"
NAME_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}")
ROLE_RE = re.compile(r"[a-z][a-z0-9_-]{0,31}")


def normalize_agent_name(value="oggi"):
    text = str(value or AGENT_NAME).strip().lower()
    if not NAME_RE.fullmatch(text):
        raise ValueError("Agent 名称须以小写字母开头，只含小写字母、数字、- 或 _")
    return text


def normalize_role(value, default="general"):
    text = str(value or default).strip().lower().replace(" ", "-")
    text = re.sub(r"[^a-z0-9_-]+", "-", text).strip("-_")
    if not text or not text[0].isalpha():
        text = default
    return text[:32] if ROLE_RE.fullmatch(text[:32]) else default


def agent_tag(role_title=""):
    return f"{AGENT_NAME} · {role_title}" if role_title else AGENT_NAME
