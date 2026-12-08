"""Read a selected MCP client configuration without copying its credentials."""
import json
import os
from pathlib import Path
import re
import tomllib


def servers():
    from oggi.agents.llm.settings import config_path
    path = Path(os.environ.get("OGGI_MCP_CONFIG") or config_path().with_name("mcp.json")).expanduser()
    if not path.is_file():
        if os.environ.get("OGGI_MCP_CONFIG"):
            raise ValueError(f"MCP configuration file not found: {path}")
        return {}
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".toml":
        data = tomllib.loads(text)
        entries = data.get("mcp_servers")
    else:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            try:
                import json5
            except ImportError as exc:
                raise ValueError("JSON with comments needs the oggi[mcp] extra.") from exc
            data = json5.loads(text)
        entries = data.get("mcpServers", data.get("servers")) if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        raise ValueError("Expected mcpServers, servers or a TOML mcp_servers table.")
    result = {}
    for name, spec in entries.items():
        if not isinstance(spec, dict):
            raise ValueError(f"Invalid MCP server configuration: {name}")
        if spec.get("disabled") or spec.get("enabled") is False:
            continue
        entry = dict(spec)
        if spec.get("httpUrl"):
            entry.update(url=spec["httpUrl"], type="http")
        elif spec.get("url") and "type" not in spec and path.name == "settings.json" and "mcpServers" in data:
            entry["type"] = "sse"
        result[name] = entry
    return result


def resolve_value(value, workspace=None):
    # VS Code environment variables use a colon. Keep host-owned input prompts out
    # of remote headers unless they have been explicitly configured for this client.
    def subst(match):
        key = next(part for part in match.groups() if part is not None)
        if key.startswith("env:"):
            key = key[4:]
        if key == "workspaceFolder":
            return str(workspace or Path.cwd())
        if key not in os.environ:
            raise ValueError(f"MCP configuration needs a value for {key}.")
        return os.environ[key]
    pattern = r"\$\{([^}]+)\}|\$([A-Za-z_][A-Za-z_0-9]*)"
    if os.name == "nt":
        pattern += r"|%([A-Za-z_][A-Za-z_0-9]*)%"
    return re.sub(pattern, subst, value)


def allowed_tool(spec, name):
    for field in ("includeTools", "enabled_tools"):
        if field in spec and name not in spec[field]:
            return False
    return name not in spec.get("excludeTools", ()) and name not in spec.get("disabled_tools", ())


def http_headers(spec, workspace=None):
    headers = {k: resolve_value(v, workspace) for k, v in {**spec.get("http_headers", {}), **spec.get("headers", {})}.items()}
    for key, variable in spec.get("env_http_headers", {}).items():
        headers[key] = os.environ[variable]
    if variable := spec.get("bearer_token_env_var"):
        headers["Authorization"] = "Bearer " + os.environ[variable]
    return headers
