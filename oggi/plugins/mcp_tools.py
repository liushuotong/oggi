"""Connect reviewed workflow steps to user-configured MCP tools."""
import asyncio
from contextlib import AsyncExitStack
from datetime import timedelta
import json
import os
from .mcp_config import allowed_tool, http_headers, resolve_value, servers


async def exchange(name, tool=None, arguments=None, *, operation=None, workspace=None):
    from mcp import ClientSession, StdioServerParameters, stdio_client
    from mcp.client.streamable_http import streamablehttp_client
    from mcp.client.sse import sse_client
    spec = servers().get(name)
    if not spec:
        raise ValueError("Unknown MCP server. Use oggi mcp servers.")
    async with AsyncExitStack() as stack:
        if "command" in spec:
            env = {name: os.environ[name] for name in spec.get("env_vars", []) if name in os.environ}
            env.update({k: resolve_value(v, workspace) for k, v in spec.get("env", {}).items()})
            params = StdioServerParameters(command=resolve_value(spec["command"], workspace),
                                          args=[resolve_value(arg, workspace) for arg in spec.get("args", [])],
                                          env=env, cwd=resolve_value(spec["cwd"], workspace) if spec.get("cwd") else workspace)
            # A server can write progress and tracebacks directly to stderr while the TUI is drawing.
            transport = stdio_client(params, errlog=stack.enter_context(open(os.devnull, "w")))
        else:
            headers = http_headers(spec, workspace)
            url = resolve_value(spec["url"], workspace)
            if spec.get("type") == "sse":
                transport = sse_client(url, headers=headers)
            else:
                transport = streamablehttp_client(url, headers=headers)
        reader, writer, *_ = await stack.enter_async_context(transport)
        session = await stack.enter_async_context(ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=90)))
        peer = await session.initialize()
        operation = operation or ("call" if tool else "tools")
        family = {"tools": "tools", "call": "tools", "resources": "resources",
                  "templates": "resources", "read": "resources", "prompts": "prompts",
                  "prompt": "prompts"}[operation]
        if getattr(peer.capabilities, family, None) is None:
            if operation in {"tools", "resources", "templates", "prompts"}:
                return []
            raise ValueError(f"{name} does not advertise {family}.")
        if operation == "read":
            reply = await session.read_resource(tool)
            return reply.model_dump(mode="json", exclude_none=True)
        if operation == "prompt":
            reply = await session.get_prompt(tool, arguments=arguments or {})
            return reply.model_dump(mode="json", exclude_none=True)
        if operation == "call":
            if not allowed_tool(spec, tool):
                raise ValueError(f"Tool {tool} is disabled in the MCP configuration.")
            reply = await session.call_tool(tool, arguments or {})
            if reply.isError:
                raise ValueError("MCP tool failed: " + str(reply.content)[:1500])
            return reply.model_dump(mode="json", exclude_none=True)
        list_page, field = {"tools": (session.list_tools, "tools"),
                            "resources": (session.list_resources, "resources"),
                            "templates": (session.list_resource_templates, "resourceTemplates"),
                            "prompts": (session.list_prompts, "prompts")}[operation]
        items, cursor = [], None
        visited = set()
        while True:
            page = await list_page(cursor=cursor)
            items.extend(item.model_dump(mode="json", exclude_none=True) for item in getattr(page, field)
                         if operation != "tools" or allowed_tool(spec, item.name))
            cursor = page.nextCursor
            if not cursor:
                return items
            if cursor in visited:
                raise ValueError(f"{name} returned a repeated pagination cursor.")
            visited.add(cursor)


def invoke(name, tool=None, arguments=None, *, operation=None, cancel=None, workspace=None):
    async def request():
        task = asyncio.create_task(exchange(name, tool, arguments, operation=operation, workspace=workspace))
        try:
            async with asyncio.timeout(120):
                while cancel is not None and not task.done():
                    if cancel.is_set():
                        raise InterruptedError("Cancelled")
                    await asyncio.wait({task}, timeout=.1)
                return await task
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    try:
        return asyncio.run(request())
    except (ValueError, InterruptedError):
        raise
    except ImportError as exc:
        raise ValueError('Install the optional MCP client with pip install "oggi[mcp]".') from exc
    except TimeoutError as exc:
        raise ValueError(f"MCP request to {name} exceeded 120 seconds.") from exc
    except Exception as exc:
        # SDK transports often wrap their underlying error in an AnyIO task group.
        cause = exc
        while isinstance(cause, BaseExceptionGroup):
            cause = cause.exceptions[0]
        response = getattr(cause, "response", None)
        if response is not None and hasattr(response, "status_code"):
            detail = f"HTTP {response.status_code}"
        elif isinstance(cause, ValueError):
            detail = str(cause)
        else:
            detail = getattr(cause, "strerror", None) or type(cause).__name__
        raise ValueError(f"MCP request to {name} failed: {detail}") from exc


def inspect_in_chat(words, cancel, workspace):
    if not words or words == ["servers"]:
        return "MCP servers: " + (", ".join(servers()) or "none configured")
    operation = words[0]
    if operation == "tool" and len(words) == 3:
        rows = invoke(words[1], operation="tools", cancel=cancel, workspace=workspace)
        tool = next((row for row in rows if row["name"] == words[2]), None)
        if tool is None:
            raise ValueError(f"{words[1]} does not advertise tool {words[2]}.")
        return bounded_preview(json.dumps(tool, ensure_ascii=False))
    if operation in {"tools", "resources", "templates", "prompts"} and len(words) == 2:
        rows = invoke(words[1], operation=operation, cancel=cancel, workspace=workspace)
        lines = [str(item.get("uri") or item.get("uriTemplate") or item["name"]) + "  " +
                 (item.get("description") or "") for item in rows]
        if operation == "prompts":
            for index, item in enumerate(rows):
                if args := item.get("arguments"):
                    lines[index] += "\n  " + json.dumps(args, ensure_ascii=False)
        return bounded_preview("\n".join(lines)) or f"No {operation} advertised by {words[1]}."
    if operation == "read" and len(words) == 3:
        response = invoke(words[1], words[2], operation="read", cancel=cancel, workspace=workspace)
        blocks = response["contents"]
    elif operation == "prompt" and len(words) >= 3:
        arguments = {}
        for pair in words[3:]:
            key, sep, value = pair.partition("=")
            if not key or not sep or key in arguments:
                raise ValueError("Supply each prompt argument once as NAME=VALUE.")
            arguments[key] = value
        response = invoke(words[1], words[2], arguments, operation="prompt", cancel=cancel, workspace=workspace)
        blocks = [message["content"] for message in response["messages"]]
    else:
        raise ValueError("Use /mcp tools|resources|templates|prompts SERVER, /mcp tool SERVER NAME, /mcp read SERVER URI, "
                         "or /mcp prompt SERVER NAME [KEY=VALUE ...].")
    texts = [block.get("text") or f"[{block.get('mimeType') or block.get('type') or 'binary'} content]"
             for block in blocks]
    text = "\n\n".join(texts)
    return f"MCP {words[1]} · {words[2]}\n" + bounded_preview(text)


def bounded_preview(text):
    return text if len(text) <= 16000 else text[:16000] + "\n[preview truncated]"


def add_parser(sp):
    parser = sp.add_parser("mcp", help="list configured MCP servers, inspect their tools or call one")
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("servers")
    commands.add_parser("serve", help="expose oggi discovery and workflow validation to an MCP client over stdio")
    for action in ("tools", "resources", "templates", "prompts"):
        commands.add_parser(action).add_argument("server")
    for action, parameter in (("call", "tool"), ("read", "uri"), ("prompt", "name")):
        command = commands.add_parser(action)
        command.add_argument("server")
        command.add_argument("target", metavar=parameter.upper())
        if action != "read":
            command.add_argument("--arguments", default="{}", help="JSON object of arguments")
    parser.set_defaults(func=run)
    return parser


def serve():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise ValueError('Install the MCP extra with pip install "oggi[mcp]".') from exc
    from .plant_sources import lookup
    from .skills import describe
    from oggi.agents.analysis_dag.plan import validate
    from oggi.agents.tools.registry import catalog
    app = FastMCP("oggi")
    app.tool(description="List registered comparative genomics tools.")(catalog)
    app.tool(description="List or read a gene-family analysis or plotting skill.")(describe)
    app.tool(description="Use literature for a topic or title, abstract or fulltext for a publication DOI (focus searches original passages, figures and tables), search for datasets by keywords, paper for linked deposits, or dataset for repository files.")(lookup)

    @app.resource("oggi://skills/catalog", mime_type="text/plain")
    def skill_catalog() -> str:
        """List available analysis and figure skills."""
        return describe()

    @app.resource("oggi://skills/{name}", mime_type="text/markdown")
    def skill_document(name: str) -> str:
        """Read the instructions for one skill listed in the catalog."""
        return describe(name)

    @app.prompt()
    def plan_figure(skill: str, input_file: str) -> str:
        """Plan a figure for a specified input file using a named plotting skill."""
        return (f"Use the following plotting instructions for the input file {input_file!r}. "
                "Inspect its columns and units before proposing a figure.\n\n" + describe(skill))

    @app.tool()
    def check_workflow(steps: list[dict]) -> list[dict]:
        """Validate the tools and arguments in a proposed workflow without running it."""
        return validate(steps)

    app.run(transport="stdio")


def run(args):
    if args.operation == "serve":
        return serve()
    if args.operation == "servers":
        data = list(servers())
    else:
        arguments = json.loads(getattr(args, "arguments", "{}"))
        if not isinstance(arguments, dict):
            raise ValueError("MCP arguments must be a JSON object.")
        if args.operation == "prompt" and not all(isinstance(v, str) for v in arguments.values()):
            raise ValueError("MCP prompt arguments must be strings.")
        data = invoke(args.server, getattr(args, "target", None), arguments, operation=args.operation)
    print(json.dumps(data, ensure_ascii=False, indent=2))
