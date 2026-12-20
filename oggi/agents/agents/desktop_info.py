"""Read-only desktop panels. These queries must never become conversation turns."""
from ...plugins import skills
from ..tools import registry


def query(session, section, name=""):
    if section == "tools" and name in registry.names():
        return {"text": registry.describe(name)}
    if section == "skills":
        return {"text": skills.describe(name)} if name else {"items": sorted(skills.catalog())}
    if section == "mcp":
        from ...plugins.mcp_tools import servers
        return {"items": sorted(servers())}
    if section == "usage":
        return {"text": session.model_context.usage_text()}
    if section == "account":
        if session.mode == "codex":
            from ..llm.codex_cli import status
            return {"text": status()}
        if session.mode == "api":
            return {"text": f"API · {session.api.get('provider', 'openai')} · {session.model}"}
        from ..llm.chatgpt_auth import account
        return {"text": account()}
    raise ValueError("Unknown desktop information request.")
