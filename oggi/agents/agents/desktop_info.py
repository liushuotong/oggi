"""Read-only desktop panels. These queries must never become conversation turns."""
from ...plugins import skills
from ..tools import registry
from hashlib import sha256


def meter_key(session):
    endpoint = session.api.get("base_url", "") if session.mode == "api" else ""
    kind = session.api.get("provider", "openai") if session.mode == "api" else session.mode
    return sha256(repr((kind, endpoint, session.model)).encode()).hexdigest()[:32]


def query(session, section, name=""):
    if section == "research_models":
        from ..llm import antigravity
        return {"models":antigravity.models()}
    if section == "research":
        from ..research.desktop import library
        from ..research.cycle import history
        root=session.workspace
        return {**library(root),"cycles":history(root)}
    if section == "research_pipeline":
        from ..research import pipeline
        root=session.workspace
        out=pipeline.catalog_payload(root)
        if name:
            out["active_draft"]=pipeline.public_draft(pipeline.load_draft(root,name),root)
        return out
    if section == "installed":
        from oggi.desktop.extras import _installed
        return {"items":_installed()}
    if section == "context_summary":
        record=session.model_context.compaction or {}
        return {"session":session.session_id, "text":record.get("summary","")}
    if section == "trajectory":
        from ..llm import usage_log
        ctx=session.model_context
        activity=usage_log.session_activity(session.session_id)
        return {"session":session.session_id, "workspace":str(session.workspace),
                "records":session.trajectory_records(activity=activity),
                "usage":session.request_usage(totals=activity[0] if activity else None), "turns":session.trace_turn,
                "chars":ctx.history_chars(session.history), "threshold":ctx.trim_at}
    if section == "context":
        from . import instruction_files, planner
        from ..llm import actions as model_actions, usage_log
        from ...plugins.mcp_tools import servers
        ctx=session.model_context
        suggest=getattr(session,"suggestions_enabled",False) and session.mode!="codex"
        policy = session.permission_policy
        automatic = (not session.plan_mode and not session.steps and policy.options()["auto_execute"]
                     and policy.load()["mode"] == "open")
        prompt, actions, _ = planner.prompt_spec(session.workspace,
            plan_only=session.plan_mode and session.review_id is None, suggest=suggest,
            native=True, automatic=automatic)
        schema = (model_actions.native_schema_size(tuple(actions), suggest)
                  if session.mode == "api" and ctx.capabilities.get("tools", True) else 0)
        data=ctx.details(session.history, prompt=prompt, schema_bytes=schema)
        kind = session.api.get("provider","openai") if session.mode=="api" else session.mode
        data.update(session=session.session_id,workspace=str(session.workspace),model=session.model,
                    meter_key=meter_key(session),schema_tokens=(schema+2)//3)
        last=usage_log.last_input(session.session_id, session.model, kind)
        if last is not None:
            data["latest_input"]=last
        if session.mode=="api" and session.api.get("provider")=="pi:deepseek" and session.model in ("deepseek-flash","deepseek-v4-pro"):
            data["limit"]=1000000
        if session.mode=="chatgpt":
            window=session.chatgpt_catalog.get(session.model,{}).get("window")
            if type(window) is int and window>0:data["limit"]=window
        data["files"]=[f["path"] for f in instruction_files.describe(session.workspace)["files"] if not f["blocked"]]
        data["skills"]=sorted(skills.catalog())
        data["tools"]=registry.names()
        try:data["mcp"]=sorted(servers())
        except (ValueError,OSError):data["mcp"]=[]
        return data
    if section == "effort_levels":
        if name=="refresh" and session.mode=="chatgpt":
            session.chatgpt_models(refresh=True)
        _, levels, _ = session.effort_choices()
        fast=session.mode=="chatgpt" and session.chatgpt_catalog.get(session.model,{}).get("fast",False)
        return {"session":session.session_id, "mode":session.mode,
                "levels":list(levels), "current":session.effort, "fast_supported":fast,
                "fast":fast and session.model not in session.fast_disabled, "model":session.model}
    if section == "diagnostics":
        from .diagnostics import report
        return report(session.workspace)
    if section == "tools" and name in registry.names():
        return {"text": registry.describe(name), "name": name}
    if section == "tool_status":
        import importlib.util
        import shutil
        from ..tools.categories import catalog
        from . import environment
        mode = environment.current()["mode"]
        commands = set(environment.current()["commands"])
        missing = registry.missing_native_tools() if mode == "bundled" else set()
        availability = {}
        adapters = []
        legacy = environment.legacy_commands()
        for group in catalog(desktop=True):
            for tool in group["tools"]:
                name = tool["name"]
                if name in legacy:
                    adapters.append(tool)
                if tool.get("kind") == "preview":
                    availability[name] = True
                elif name in registry.EXTERNAL:
                    availability[name] = bool(shutil.which(name))
                elif mode == "conda":
                    availability[name] = name in commands
                elif name in missing:
                    availability[name] = False
                elif name == "figure":
                    availability[name] = importlib.util.find_spec("matplotlib") is not None
                else:
                    availability[name] = True
        return {"mode": mode, "available": availability, "adapters":adapters}
    if section == "skills":
        return {"text": skills.describe(name)} if name else {"items": sorted(skills.catalog())}
    if section == "mcp":
        from ...plugins.mcp_tools import servers
        return {"items": sorted(servers())}
    if section == "usage_stats":
        from ..llm.usage_log import report
        return report(session,name)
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
