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


def import_servers(source):
    """Add explicit local JSON definitions without running or overwriting servers."""
    from oggi.agents.llm.settings import config_path, write_private
    from oggi.agents.agents.instructions import _PRIVATE
    from urllib.parse import urlsplit
    path = Path(os.environ.get("OGGI_MCP_CONFIG") or config_path().with_name("mcp.json")).expanduser()
    if path.suffix.lower() != ".json" or path.is_symlink():
        raise ValueError("当前配置不是普通 JSON 文件，请使用原配置工具管理。")
    src = Path(source).expanduser()
    if src.suffix.lower()!=".json" or not src.is_file() or src.stat().st_size>1048576:
        raise ValueError("请选择不超过 1 MB 的 MCP JSON 配置。")
    try:
        data=json.loads(src.read_text(encoding="utf-8-sig"))
        saved=json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
    except ValueError:
        raise ValueError("无法解析 JSON，原配置未改动。") from None
    if not isinstance(saved,dict) or not isinstance(data,dict):
        raise ValueError("需要 mcpServers 或 servers 字段。")
    entries=data.get("mcpServers",data.get("servers"))
    target=saved.setdefault("mcpServers" if "mcpServers" in saved or "servers" not in saved else "servers",{})
    if not isinstance(target,dict) or not isinstance(entries,dict) or not entries:
        raise ValueError("未找到 MCP 服务。")
    for name,spec in entries.items():
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}",name) or not isinstance(spec,dict) or name in target:
            raise ValueError("服务名称无效或重复，未覆盖已有配置。")
        if spec.get("env") or spec.get("headers") or spec.get("http_headers") or _PRIVATE.search(json.dumps(spec)):
            raise ValueError("请移除内联凭据，改为引用本机环境变量。")
        url=spec.get("url") or spec.get("httpUrl")
        if url:
            link=urlsplit(url)
            if link.username or link.password or link.query or not link.hostname or (
                    link.scheme!="https" and not (link.scheme=="http" and link.hostname in ("localhost","127.0.0.1","::1"))):
                raise ValueError("请使用无凭据的 HTTPS 地址或本机地址。")
        elif not isinstance(spec.get("command"),str) or not spec["command"].strip():
            raise ValueError("请提供服务命令或地址。")
    target.update(entries)
    write_private(path,saved)
    return sorted(entries)
