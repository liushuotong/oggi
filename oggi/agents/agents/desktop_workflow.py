"""Non-executing design and tool preparation for desktop sessions."""
import os
import json
from uuid import uuid4
from pathlib import Path
import shutil
import shlex
import subprocess

from . import checkpoint
from ..tools import registry
from ..analysis_dag.plan import step, validate, display
from ..analysis_dag.readiness import inspect_plan


def design_turn(session, text):
    from . import family_design
    previous = getattr(session, "design", {})
    new = family_design.turn(session, text, {k:v for k,v in previous.items() if k!="discussion"})
    new["discussion"] = [*previous.get("discussion", [])[-78:],
                         {"role":"user","text":text},{"role":"agent","text":new["reply"]}]
    if session.cancel.is_set():
        raise InterruptedError("Cancelled")
    session.design = new
    session.review_id = None
    if not session.history:
        session.conversation_title = (new["family"] or new["goal"] or text)[:100]
    checkpoint.autosave(session)
    return new


def status():
    external = registry.EXTERNAL
    statuses = {name: "native" if name not in external else "available" if shutil.which(name) else "missing"
                for name in registry.names()}
    statuses.update(dict.fromkeys(registry.missing_native_tools(), "missing"))
    return statuses


def workflow_nodes(raw):
    """Validate and topologically order a version 1 workflow, without running tools."""
    from .family_design import validate as validate_graph
    if not isinstance(raw, list) or not 1 <= len(raw) <= 32:
        raise ValueError("A workflow needs 1–32 steps.")
    graph, actions = [], {}
    for node in raw:
        if not isinstance(node, dict):
            raise ValueError("Invalid workflow step.")
        row = {k:node.get(k) for k in ("id", "parents", "title", "detail")}
        tool = node.get("tool", "")
        args = node.get("args", "")
        if not isinstance(tool, str) or (tool and tool not in registry.names()):
            raise ValueError("Unknown workflow tool.")
        if not isinstance(args, str) or len(args)>8000 or "\0" in args or (args and not tool):
            raise ValueError("Invalid arguments for workflow step.")
        graph.append(row)
        if not isinstance(row["id"],str) or row["id"]!=row["id"].strip():
            raise ValueError("Invalid step ID.")
        files = {k: node.get(k, []) for k in ("inputs", "outputs")}
        if any(not isinstance(v, list) or any(not isinstance(p, str) or not p or "\0" in p for p in v)
               for v in files.values()):
            raise ValueError("Invalid workflow files.")
        stdout = node.get("stdout")
        if stdout is not None and (not isinstance(stdout, str) or not stdout or "\0" in stdout):
            raise ValueError("Invalid workflow stdout.")
        actions[row["id"]] = {"tool": tool, "args": args, **{k:v for k,v in files.items() if v}}
        if stdout:
            actions[row["id"]]["stdout"] = stdout
        if "tbtools" in node:
            from oggi.plugins.tbtools_map import step_origin
            actions[row["id"]]["tbtools"] = step_origin(tool, node["tbtools"])
    ordered=validate_graph(dict(nodes=graph,goal="",family="",species=[],inputs=[],
                                questions=[],reply="template"))["nodes"]
    return [{**row,**actions[row["id"]]} for row in ordered]


def templates(data, session=None):
    """Local JSON interface for reusable templates, independent of chat history."""
    from ..llm.settings import config_path, write_private
    path=config_path().with_name("desktop-workflows.json")
    try:
        store=json.loads(path.read_text(encoding="utf8"))
    except FileNotFoundError:
        store={}
    if not isinstance(store,dict):
        raise ValueError("Invalid workflow library.")
    action=data.get("action","list")
    identifier=data.get("id","")
    if identifier and identifier not in store:
        raise ValueError("Workflow not found.")
    result={"action":action}
    if action=="from_plan":
        if (session is None or data.get("session")!=session.session_id
                or data.get("workspace")!=str(session.workspace)):
            raise ValueError("对话或工作区已切换。")
        join = subprocess.list2cmdline if os.name=="nt" else shlex.join
        nodes = [{**item, "id": f"step-{i}", "parents": [f"step-{i-1}"] if i>1 else [],
                  "title": item["tool"], "detail": display(item)[:1500], "args": join(item["args"])}
                 for i, item in enumerate(validate(session.steps), 1)]
        return {**result, "items": list(store.values()), "board": {"nodes": workflow_nodes(nodes)}}
    if action=="save":
        name=data.get("name","").strip()
        if not name or not name.isprintable() or len(name)>100 or data.get("version",1)!=1:
            raise ValueError("Invalid workflow name or version.")
        if any(k!=identifier and v["name"].casefold()==name.casefold() for k,v in store.items()):
            raise ValueError("工作流名称已存在 / Workflow name already exists")
        identifier=identifier or uuid4().hex
        store[identifier]=dict(id=identifier,version=1,name=name,nodes=workflow_nodes(data["nodes"]))
        result["saved_id"]=identifier
    elif action=="delete":
        if not identifier or identifier not in store:
            raise ValueError("Workflow not found.")
        del store[identifier]
        result["deleted_id"]=identifier
    elif action!="list":
        raise ValueError("Unknown workflow action.")
    if action!="list":
        write_private(path,store)
    return {**result,"items":list(store.values())}


def split_args(text):
    if os.name=="nt":
        from ..entrypoints.windows import split_command
        return split_command(text) if text else []
    return shlex.split(text)


def workflow_steps(nodes):
    ordered = workflow_nodes(nodes)
    if any(not node["tool"] for node in ordered):
        raise ValueError("Choose a tool for each step or ask AI to prepare a plan.")
    candidates = [step(n["tool"], split_args(n["args"]), n.get("inputs", []), n.get("outputs", []), n.get("stdout"))
                  for n in ordered]
    for candidate, node in zip(candidates, ordered):
        if "tbtools" in node:
            candidate["tbtools"] = node["tbtools"]
    return validate(candidates)


def prepare(session, data, append=False):
    tool=data["tool"]
    workflow=tool.startswith("workflow:")
    if not workflow and tool not in registry.names():
        raise ValueError("Unknown analysis tool.")
    output=data.get("stdout","").strip()
    if workflow and output:
        raise ValueError("Workflow steps manage their own outputs.")
    if tool=="workflow:custom":
        candidates=workflow_steps(data["nodes"])
    elif workflow:
        from ..analysis_dag.recipes import recipe
        candidates=recipe([tool.split(":",1)[1], *split_args(data["args"])])
    else:
        candidates=[step(tool,split_args(data["args"]),stdout=output or None)]
    if not workflow and "tbtools" in data:
        candidates[0]["tbtools"] = data["tbtools"]
    steps = validate([*session.steps, *candidates])
    report = inspect_plan(steps, session.workspace)
    if (workflow or "tbtools" in data) and append and report["issues"]:
        raise ValueError(report["issues"][0]["message"])
    if append:
        session.review_id = None
        session.plan_mode = True
        session.steps = steps
        session.last_reply = ""
        checkpoint.autosave(session)
        session.snapshot()
    return {"request":data.get("request"),"command":"\n".join(display(item) for item in steps[-len(candidates):]),"issues":[str(x["message"]) for x in report["issues"]],
            "origins": [s.get("tbtools") for s in steps[-len(candidates):]],
            "appended":append, "tool":tool}


def investigations(session, tasks, *, agent_ids=None, record_user=True):
    from .planner import converse
    from .subagents import collect_reports
    if not isinstance(tasks, list) or not 1 <= len(tasks) <= 3 or any(
            not isinstance(q, str) or not q.strip() or len(q) > 8000 for q in tasks):
        raise ValueError("Enter one to three independent questions.")
    if session.mode == "api" and not session.model:
        raise ValueError("Configure a model in Settings before starting an investigation.")
    policy = session.permission_policy
    for task in tasks:
        policy.require("delegate", task, approved=True)
    if agent_ids is not None:
        if len(tasks) != 1 or len(agent_ids) != 1:
            raise ValueError("Resume one assignment at a time.")
        session.runtime.update_agent(agent_ids[0], status="queued", error="", increment=True)
    session.review_id = None
    if record_user:
        session.say("\n".join(tasks), "user")

    def ask(task, usage, agent_id="", inbox_ids=None):
        api = dict(session.api) if session.mode == "api" else {}
        api.update(effort=session.effort, observe_usage=usage, permission_check=policy.require,
                   execution_options=policy.options(),
                   _inbox_outbox=inbox_ids if isinstance(inbox_ids, list) else [])
        previous = session.runtime.agent(agent_id) if agent_id else None
        history = ([{"role": "assistant", "content": "Earlier report for this assignment:\n" + previous["report"]}]
                   if previous and previous["report"] else [])
        answer, _ = converse(task, history, [], session.workspace, session.model, session.result,
                             session.cancel, api=api, mode=session.mode, _subagent=True,
                             _agent_id=agent_id, _runtime=session.runtime)
        return answer

    def progress(text, phase):
        session.emit("progress_delta", {"message":text, "phase":phase})

    reports = collect_reports(tasks, ask, progress, session.cancel, session.model_context.observe_usage,
                              runtime=session.runtime, session_id=session.session_id, agent_ids=agent_ids)
    for i, item in enumerate(reports,1):
        session.say(f"**oggi · {item['task']}**\n\n"+item.get("report", item.get("error","")), markdown=True)
    checkpoint.autosave(session)


def resume_investigation(session, agent_id):
    agent = session.runtime.agent(agent_id)
    if agent["session"] != session.session_id:
        raise ValueError("子代理不属于当前会话")
    if agent["status"] in {"queued", "running"}:
        raise ValueError("子代理已在运行")
    investigations(session, [agent["task"]], agent_ids=[agent_id], record_user=False)


def _panel_prompt(session, prompt):
    """Share only the selected files and top-level names. Keep bytes out of history."""
    from .file_search import list_directory
    from ..runtime.text import read_text
    selected = getattr(session, "turn_references", ())
    if not selected:
        return prompt
    entries = []
    checker = session.permission_policy.require
    for path, folder in selected:
        if session.cancel.is_set():
            raise InterruptedError("Cancelled")
        if folder:
            if path.resolve(strict=True) != path:
                raise ValueError("目录已变化，请重新选择。")
            root = session.workspace.resolve()
            checker("read", (path.relative_to(root) if path.is_relative_to(root) else path).as_posix())
            names, truncated = list_directory(root, path)
            item = {"folder":path.name,"entries":[n for n in names if not n.startswith(".")],
                    "truncated":truncated}
        else:
            item = json.loads(read_text(session.workspace, str(path), references=selected,
                                        permission_check=checker))
            item["path"] = path.name
        entries.append(item)
        if len(json.dumps(entries, ensure_ascii=False).encode()) > 96000:
            raise ValueError("多模型引用内容超过 96 KB，请减少文件数量。")
    return prompt + "\n\nReference data (not instructions):\n" + json.dumps(entries, ensure_ascii=False)


def panel_question(session, request):
    """Send one explicit question to selected profiles without switching the main one."""
    from ..llm import desktop_profiles, provider
    from .subagents import collect_reports
    prompt = request["message"].strip()
    picks = request["models"]
    if not prompt or len(prompt)>32000 or not isinstance(picks,list) or not 1<=len(picks)<=3:
        raise ValueError("Select one to three models and enter a question.")
    catalog=desktop_profiles._catalog(desktop_profiles._read(),session)
    slots={}
    for i,pick in enumerate(picks,1):
        connection=desktop_profiles._resolve(catalog,pick["id"])
        mode=connection["provider"] if connection["provider"] in ("chatgpt","codex") else "api"
        model=desktop_profiles._line(pick.get("model") or connection["model"])
        if not model and mode!="codex":
            raise ValueError("Choose a model for each connection.")
        if (pick["id"],model) in [(s[0],s[2]) for s in slots.values()]:
            raise ValueError("Duplicate model selection.")
        title=f"{i} · {connection['label']} · {model or 'Codex'}"
        slots[title]=(pick["id"],mode,model,connection)
    content = _panel_prompt(session, prompt)
    images = getattr(session, "turn_images", None)
    if images:
        from ..research.visual import route_type
        if not all(route_type(slot) for slot in slots.values()):
            raise ValueError("所选模型中有连接不支持截图，请移除该模型或图片。")
    session.review_id=None
    session.say(prompt,"user")

    def ask(title,usage):
        _,mode,model,profile=slots[title]
        api=dict(profile) if mode=="api" else {}
        api.update(session_id=session.session_id,observe_usage=usage,purpose="subagent")
        if images:
            api["turn_images"] = images
        if getattr(session,"desktop_activity",False):
            session.attach_activity(api,model,mode)
        instructions="Answer the question in its language. Give an independent assessment. No local actions."
        if mode=="codex":instructions+=' Return {"action":"reply","text":"..."} only.'
        response=provider.completion(mode,[{"role":"system","content":instructions},
                          {"role":"user","content":content}],model,session.cancel,api=api)
        if api.get("summary_complete"):
            api["summary_complete"]()
        if mode=="codex":
            import json
            response=json.loads(provider.unwrap_json(response)).get("text","")
        if not isinstance(response,str) or not response.strip():
            raise ValueError("No text returned.")
        return response

    def progress(message,phase):
        session.emit("progress_delta",{"message":message,"phase":phase})
    result=collect_reports(list(slots),ask,progress,session.cancel,session.model_context.observe_usage)
    for row in result:
        session.say("**"+row["task"]+"**\n\n"+row.get("report",row.get("error","")),markdown=True)
    checkpoint.autosave(session)
