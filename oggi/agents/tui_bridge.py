"""Exchange JSONL commands and events with the Rust terminal."""
import argparse
from collections import deque
import json
import os
from pathlib import Path
import sys
import threading
import time

from .agents import checkpoint, chat_input
from .agents.conversation import Session, command_candidates
from .llm import model_selection, settings

def main():
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup-config", required=True)
    config = json.loads(parser.parse_args().startup_config)
    os.environ["OGGI_AGENT_SESSION"] = "1"
    workspace = Path(config["workspace"]).resolve(strict=True)
    lock = threading.Lock()
    owner = threading.local()
    next_turn = 0

    def emit(event, payload):
        if getattr(owner, "turn_id", None) is not None:
            payload = {"turn_id": owner.turn_id, **payload}
        with lock:
            print(json.dumps({"event_type": event, "payload": payload}, ensure_ascii=False), flush=True)

    def session_event(event, payload):
        # Research form validation runs on the worker before the first progress event.
        if event in ("research_progress","progress_delta","research_plan_draft") and getattr(owner, "research_input", None):
            acknowledge(owner.research_input)
            owner.research_input = None
        if getattr(owner, "settings", False) and event == "transcript_delta":
            if payload["item"]["role"] != "user":
                emit("settings_notice", {"text": payload["item"]["text"]})
            return
        if event == "transcript_delta" and payload["item"]["role"] == "user" and not payload.get("restored"):
            if config.get("desktop") and "history_index" in payload:
                index = payload["history_index"]
                attachments = getattr(session, "next_references", None)
                if attachments:
                    session.input_references[str(index)] = attachments
                    session.next_references = None
                emit("desktop_anchor", {"index":index,"attachments":attachments or {},
                                        "image_count":len((attachments or {}).get("images", []))})
            return  # The admitted input is already visible.
        emit(event, payload)

    session = Session(workspace, session_event, mode=config.get("provider"))
    try:
        session.runtime.recover_agents()
        # A second desktop worker may share a project with a live goal review.
        if not config.get("secondary"):
            session.runtime.recover_goals()
    except Exception as exc:
        session.runtime_recovery_error = str(exc)
    pending = deque()
    turns = threading.Condition()
    worker = None
    active_input = None
    discoveries = {}

    desktop = None
    last_recovery = [0.0]

    def profiles(kind=None, data=None):
        nonlocal desktop
        from .llm.desktop_profiles import DesktopProfiles, ProfileError
        try:
            if desktop is None:
                desktop = DesktopProfiles(session, emit)
            if kind is None:
                desktop.restore()
            elif kind == "desktop_profile_preview":
                threading.Thread(target=desktop.preview,args=(data,),daemon=True).start()
            elif kind == "desktop_profile_models":
                key = ("desktop", data["id"])
                if key not in discoveries or not discoveries[key].is_alive():
                    discoveries[key] = threading.Thread(target=desktop.discover, args=(data["id"],), daemon=True)
                    discoveries[key].start()
            elif worker is not None and (kind != "desktop_profiles" or not desktop.restored):
                raise ProfileError("Wait for the current turn to finish.")
            else:
                desktop.handle(kind, data)
        except ProfileError as exc:
            emit("api_error", {"message": str(exc)})
        except Exception:
            emit("api_error", {"message": "Could not read or update desktop profiles."})

    from .agents import link
    from .agents.chat_titles import AutoTitles
    titles = AutoTitles(emit)
    gui = bool(config.get("desktop"))
    session.desktop_activity = gui
    if gui and "computer_use" in config:
        from .tools.computer_use import DesktopConnection
        session.computer_use = DesktopConnection(emit, config["computer_use"] is True)
    if gui:
        from ..plugins import skills, skill_actions
        session.model_compaction=True
        from .research import cycle
        profiles()

    def poll_link():
        packet = link.poll(session,gui)
        if "open" in packet:
            target = packet["open"]
            try:
                checkpoint.switch(session, Path(target["path"]), target["id"])
                link.publish(session,gui)
            except (ValueError,OSError,RuntimeError) as exc:
                emit("desktop_error" if gui else "error", {"message":str(exc)})
        if packet["events"]:
            emit("desktop_link_events",{"events":packet["events"]})

    if config.get("link"):
        link.request_desktop(session)
        poll_link()


    from ..plugins.genome_library import serve
    genomes = serve(emit)

    info_lock = threading.Lock()
    info_pending = {}
    info_running = set()

    def desktop_info(key):
        from .agents.desktop_info import query
        try:
            while True:
                with info_lock:
                    data = info_pending.pop(key, None)
                    if data is None:
                        info_running.discard(key)
                        return
                try:
                    result = query(session, data["section"], data.get("name", ""))
                except (Exception, SystemExit) as exc:
                    result = {"error": str(exc)}
                emit("desktop_info", {"request": data["request"], **result})
        except Exception:
            with info_lock:
                info_running.discard(key)

    def enqueue_info(data):
        key = data["section"]
        with info_lock:
            info_pending[key] = data
            if key in info_running:
                return
            info_running.add(key)
        threading.Thread(target=desktop_info, args=(key,), daemon=True).start()

    def list_models(provider, refresh):
        try:
            if provider == "chatgpt":
                catalog = session.chatgpt_models(refresh=True)
                emit("model_choices", {"provider": provider, "models": list(catalog),
                                       "labels": {slug: info["label"] for slug, info in catalog.items()}})
                return
            models = model_selection.list_models(provider, refresh)
            emit("model_choices", {"provider": provider, "models": models})
        except (ValueError, RuntimeError, OSError) as exc:
            emit("model_choices", {"provider": provider, "error": str(exc)})

    def design_turn(message):
        nonlocal worker
        from .agents.desktop_workflow import design_turn as update
        try:
            link.before_turn(session)
            session.cancel.oggi_session_id=session.session_id
            emit("desktop_design", update(session, message))
            titles.update(session,design=True)
        except InterruptedError:
            pass
        except (Exception, SystemExit) as exc:
            emit("desktop_error", {"message": str(exc)})
        finally:
            with turns:
                link.publish(session,gui)
                worker = None
                emit("desktop_design_done", {})
                emit("chats_open", checkpoint.choices(session.workspace, session.session_id))

    def acknowledge(data, accepted=True, error=None):
        # The renderer retains the draft until this exact submission is admitted.
        if gui and data.get("input_id"):
            emit("desktop_input_status", {"id":data["input_id"], "accepted":accepted})
        if error:
            emit("desktop_error", {"message":error})

    def queue_update(*, preview=False):
        items = [x.public() if gui else {"id":x.id, "priority":x.priority} for x in pending]
        emit("queued_input_update", {"count":len(items), "items":items, "session":session.session_id,
                                     "preview":preview})
        turns.notify_all()

    def steer_pending():
        with turns:
            return bool(pending and pending[0].steer and pending[0].editing is None)

    def drain_steers():
        extra = []
        with turns:
            while pending and pending[0].steer and pending[0].editing is None and not session.cancel.is_set():
                item = pending.popleft()
                extra.append(item.message)
                emit("transcript_delta", {"item":{"role":"user","text":item.message}, "steer":True})
                session.say(item.message, "user")
            if extra:
                queue_update()
        return extra

    def handle(message, turn_id, assignments=None, references=(), images=()):
        nonlocal worker,active_input
        allow_run = True
        while True:
            owner.turn_id = turn_id
            session.turn_references = ()
            session.turn_images = images or []
            session.next_references = ({"references":references or [],"images":images or []}
                                       if gui and (references or images) else None)
            session.steer_pending = steer_pending if gui else None
            session.drain_steers = drain_steers if gui else None
            session.waiting_reply = False
            failed = False
            owner.research_input = assignments.get("research") if isinstance(assignments, dict) else None
            try:
                if gui and references:
                    from .runtime.text import reference_paths
                    session.turn_references = reference_paths(references)
                    session.next_references["folders"] = [str(path) for path, folder in session.turn_references if folder]
                link.before_turn(session)
                session.cancel.oggi_session_id=session.session_id
                multi=isinstance(assignments,dict)
                direct = gui and (assignments is None or isinstance(assignments,dict) and "models" in assignments)
                if direct and skill_actions.invocation(session,message):
                    multi=True
                    assignments=None
                    session.turn(message, allow_run=allow_run)
                elif assignments is not None:
                    from .agents.desktop_workflow import investigations,panel_question
                    tasks, assignments = assignments, None
                    if isinstance(tasks,dict) and "resume_agent" in tasks:
                        from .agents.desktop_workflow import resume_investigation
                        from .runtime.desktop import payload
                        resume_investigation(session,tasks["resume_agent"])
                        emit("desktop_runtime",payload(session))
                    elif isinstance(tasks,dict) and "verify_goal" in tasks:
                        from .runtime.goals import judge
                        from .runtime.desktop import payload
                        judge(session,tasks["verify_goal"])
                        emit("desktop_runtime",payload(session))
                    elif isinstance(tasks,dict) and "compact" in tasks:
                        if tasks["compact"]!=session.session_id:
                            raise ValueError("对话已切换，请重试。")
                        record=session.compact_context(automatic=tasks.get("automatic",False),method=tasks.get("method"))
                        if record:
                            checkpoint.autosave(session)
                    elif isinstance(tasks,dict) and "research" in tasks:
                        from .research.desktop import handle as research_task
                        request=tasks["research"]
                        if request.get("action")=="auto":
                            if not cycle.handle(session,message,request):
                                raise ValueError("未找到对应研究，请刷新研究记录。")
                        elif request.get("action")=="approve_draft":
                            cycle.approve_draft(session,request,message)
                        else:
                            research_task(session,request,message)
                    elif gui and isinstance(tasks,dict) and tasks.get("models") and cycle.intent(message,session.history)=="start":
                        lead,*others=tasks["models"]
                        cycle.handle(session,message,dict(action="auto",author=lead,reviewers=others))
                    elif isinstance(tasks,dict):
                        panel_question(session,tasks)
                    else:
                        investigations(session,tasks)
                elif not gui and message.strip().split(maxsplit=1)[:1] in (["/research"], ["/discover"]):
                    from .research import cycle as studies
                    if message.strip() in ("/research", "/discover"):
                        session.notice("Use /research --plan TASK, /research TASK or /discover TOPIC.")
                    elif not studies.handle(session,message,{"plan_only":session.plan_mode or not allow_run}):
                        session.notice("No matching study in this conversation.")
                    multi=True
                elif gui and cycle.intent(message,session.history) and cycle.handle(session,message,{}):
                    multi=True
                elif gui and message.strip().lower() in ("/provider codex","/login codex"):
                    session.notice("请在设置中选择模型供应商。")
                else:
                    session.turn(message, allow_run=allow_run)
                if not multi and (not message.startswith("/") or message.startswith(("/plan ","/workflow "))):
                    titles.update(session)
            except InterruptedError as exc:
                failed = not session.cancel.is_set()
                if failed:
                    emit("error", {"message":str(exc)})
            except (Exception, SystemExit) as exc:
                failed = True
                # A CLI parser must not kill the worker and strand queued turns.
                emit("error", {"message": str(exc)})
            finally:
                session.turn_references = ()
                session.turn_images = []
                session.next_references = None
                session.steer_pending = None
                session.drain_steers = None
                if owner.research_input:
                    acknowledge(owner.research_input, not failed and not session.cancel.is_set())
                    owner.research_input = None
            with turns:
                link.publish(session,gui)
                status = ("cancelled" if session.cancel.is_set() else "failed" if failed else
                          "waiting" if (session.review_id and not session.desktop_auto) or session.waiting_reply else "completed")
                if pending and gui:
                    emit("turn_settled", {"status":status})
                # While editing, an old copy may not run. Release the lock so the
                # renderer can save, withdraw, cancel, or switch to another chat.
                active_input = None
                if pending and pending[0].editing is not None:
                    emit("progress_delta", {"phase":"queue_edit","message":"等待保存排队消息"})
                    turns.wait_for(lambda: not pending or pending[0].editing is None)
                if not pending:
                    worker = None
                    emit("turn_completed", {"status":status} if gui else {})
                    return
                item = pending.popleft()
                message, review, turn_id = item.message, item.review, item.id
                references, images = item.references, item.images
                active_input = item.key
                allow_run = (review == session.review_id and
                             (review is not None or (not session.steps and not message.startswith("/"))))
                session.cancel.clear()
                queue_update()
                if gui:
                    emit("transcript_delta", {"turn_id":turn_id, "item":{"role":"user","text":message}})
                emit("turn_started", {"turn_id": turn_id, **({"images":images, "references":references} if gui else {})})

    try:
        for line in sys.stdin:
            obj = json.loads(line)
            kind, data = obj["command_type"], obj.get("payload", {})
            if kind == "shutdown":
                break
            if gui and kind=="computer_result" and session.computer_use is not None:
                session.computer_use.accept(data)
                continue
            if gui and kind=="computer_config" and session.computer_use is not None:
                session.computer_use.enabled=data.get("enabled") is True
                continue
            if kind == "refresh_state":
                session.snapshot()
            elif kind in {"desktop_default_model","desktop_profile_preview","desktop_chat_profile","desktop_profiles", "desktop_save_profile", "desktop_switch_profile",
                          "desktop_delete_profile", "desktop_restore_profiles", "desktop_remove_model", "desktop_profile_models"}:
                profiles(kind, data)
            elif kind == "desktop_threshold" and gui:
                if data.get("session", session.session_id) != session.session_id or data.get("model_id", session.model) != session.model:
                    continue
                from .agents.desktop_info import meter_key
                if "meter_key" in data and data["meter_key"] != meter_key(session):
                    continue
                session.model_context.switch_identity(session.context_identity(),session.history)
                chars=data.get("chars")
                if type(chars) is int and 256 <= chars <= 50000000:
                    session.model_context.trim_at=chars
                if "window_tokens" in data:
                    tokens=data["window_tokens"]
                    session.model_context.window_tokens=tokens if type(tokens) is int and 0<tokens<=10**9 else None
                threshold=data.get("compact_at")
                capacity=session.model_context.window_tokens or data.get("estimate")
                if type(threshold) is int and type(capacity) is int and 0 < capacity <= 10**9:
                    maximum=max(1,capacity*80//100)
                    minimum=400000 if maximum>=400000 else max(1,capacity*40//100)
                    session.model_context.compact_at_tokens=min(maximum,max(minimum,threshold))
                    # The request budget stays independent of the automatic trigger.
                    session.model_context.trim_at=max(256,min(50000000,maximum*3))
                else:
                    session.model_context.compact_at_tokens=None
                if type(data.get("model")) is bool:
                    session.model_compaction=data["model"]
            elif kind=="desktop_compact" and gui:
                with turns:
                    if worker is not None or data.get("session")!=session.session_id:
                        emit("desktop_error",{"message":"请等当前任务结束后，在原对话中压缩上下文。"})
                        continue
                    method=data.get("method")
                    if method not in (None,"model","local") or data.get("model_id",session.model)!=session.model:
                        continue
                    session.cancel.clear()
                    next_turn+=1
                    emit("turn_started",{"turn_id":next_turn})
                    worker=threading.Thread(target=handle,args=("",next_turn,{"compact":session.session_id,
                        "method":method,"automatic":data.get("automatic") is True}),daemon=True)
                    worker.start()
            elif kind == "desktop_jobs":
                try:
                    from oggi.desktop.extras import jobs
                    emit("desktop_jobs",jobs(session.workspace,data))
                except Exception as exc:
                    emit("desktop_error",{"message":str(exc)})
            elif kind == "desktop_genomes":
                genomes(data)
            elif kind=="desktop_skills" and gui:
                try:
                    if worker is not None and data.get("action") not in ("list","codex","mcp_list"):
                        raise ValueError("请等待当前任务结束。")
                    emit("desktop_skills",skills.manage(data))
                except (OSError,ValueError,TypeError,KeyError,RuntimeError) as exc:
                    emit("desktop_skills",{"error":str(exc) if isinstance(exc,ValueError) and not isinstance(exc,UnicodeError) else "无法读取或安装，请检查文件与权限。"})
            elif kind == "desktop_info":
                enqueue_info(data)
            elif kind == "desktop_fast":
                if session.mode=="chatgpt" and session.chatgpt_catalog.get(session.model,{}).get("fast") and data.get("model")==session.model:
                    if data.get("enabled"):session.fast_disabled.discard(session.model)
                    else:session.fast_disabled.add(session.model)
            elif kind == "desktop_effort":
                try:
                    if (worker is not None or data.get("session")!=session.session_id
                            or data.get("model",session.model)!=session.model):
                        raise ValueError("会话或模型已切换，请重试。")
                    key=(session.session_id,session.effort_key())
                    value=data.get("value")
                    if value is None:
                        session.session_efforts.pop(key,None)
                    elif value in session.effort_choices()[1]:
                        session.session_efforts[key]=value
                    else:
                        raise ValueError("Unavailable reasoning level")
                except Exception as exc:
                    emit("desktop_error",{"message":str(exc)})
                session.snapshot()
            elif kind == "desktop_plan_mode" and gui:
                with turns:
                    if worker is not None or data.get("session")!=session.session_id or type(data.get("enabled")) is not bool:
                        emit("desktop_error",{"message":"会话已切换或任务仍在运行。"})
                        continue
                    try:
                        link.before_turn(session)
                        session.plan_mode=data["enabled"]
                        session.review_id=None
                        checkpoint.autosave(session)
                        session.snapshot()
                    except (OSError,ValueError,RuntimeError) as exc:
                        emit("desktop_error",{"message":str(exc)})
                    finally:
                        link.publish(session,gui)
            elif kind == "desktop_settings":
                try:
                    command = data.get("command", "")
                    if worker is not None:
                        raise ValueError("Wait for the current turn to finish.")
                    if command not in {"/model", "/api", "/effort"} and not (
                            command.startswith("/effort ") and len(command.split()) == 2):
                        raise ValueError("Unknown settings action.")
                    owner.settings = True
                    session.turn(command)
                except (Exception, SystemExit) as exc:
                    emit("settings_notice", {"text": str(exc)})
                finally:
                    owner.settings = False
                    emit("settings_finished", {})
            elif kind == "desktop_codex":
                try:
                    if worker is not None:
                        raise ValueError("Wait for the current turn to finish.")
                    from .llm.codex_cli import status
                    result = status()
                    session.select("codex")
                    emit("desktop_info", {"request": data["request"], "text": result})
                except Exception as exc:
                    emit("desktop_info", {"request": data["request"], "error": str(exc)})
            elif kind == "list_instructions":
                from .agents.instruction_files import describe
                try:
                    emit("instruction_files", describe(session.workspace))
                except (OSError, ValueError) as exc:
                    emit("instruction_files", {"error": str(exc)})
            elif kind == "desktop_suggestions":
                session.suggestions_enabled=gui and data.get("enabled") is True
            elif kind == "desktop_auto_title":
                titles.enable(gui and data.get("enabled") is True)
            elif kind == "desktop_poll":
                with turns:
                    if worker is None:
                        poll_link()
                if gui:
                    if (data.get("session", session.session_id) != session.session_id or
                            data.get("workspace", str(session.workspace)) != str(session.workspace)):
                        continue
                    after = data.get("after", 0)
                    if type(after) is not int or after < 0:
                        after = 0
                    now = time.monotonic()
                    recovered = 0
                    if after == 0 or now - last_recovery[0] >= 10:
                        recovered = session.runtime.recover_agents()
                        last_recovery[0] = now
                    packet = session.runtime.sync(after=after, recipient=session.session_id, include_messages=False)
                    emit("runtime_sync", {**packet, "recovered": recovered,
                                          "workspace": str(session.workspace), "session": session.session_id})
            elif kind == "desktop_history":
                from .agents import chat_records
                emit("desktop_history", {"items":chat_records.catalog(data.get("paths",[str(session.workspace)]))})
            elif kind == "desktop_design_turn":
                with turns:
                    if worker is not None:
                        emit("desktop_error", {"message":"Finish the active turn first."})
                        emit("desktop_design_done", {})
                        continue
                    session.cancel.clear()
                    worker = threading.Thread(target=design_turn, args=(data["message"],),
                                              name="family-design",daemon=True)
                    worker.start()
            elif kind == "desktop_workflows":
                from .agents.desktop_workflow import templates
                try:
                    with turns:
                        if data.get("action")=="from_plan" and worker is not None:
                            raise ValueError("请等待当前任务完成。")
                        emit("desktop_workflows",templates(data, session))
                except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
                    emit("desktop_error",{"message":str(exc)})
            elif kind == "desktop_research_pipeline" and gui:
                from .research import pipeline
                try:
                    if data.get("workspace") and data["workspace"]!=str(session.workspace):
                        raise ValueError("项目已切换，请重新打开流程与 Skills 配置。")
                    action=data.get("action","get")
                    if action == "sources":
                        from .research.desktop import material_catalog
                        if data.get("session") != session.session_id or data.get("workspace") != str(session.workspace):
                            raise ValueError("会话已切换，请重新选择材料。")
                        payload = material_catalog(session.workspace, data["paths"])
                    elif action in ("get","list"):
                        payload=pipeline.catalog_payload(session.workspace)
                        if data.get("draft_id"):
                            payload["active_draft"]=pipeline.public_draft(
                                pipeline.load_draft(session.workspace,str(data["draft_id"])),session.workspace)
                    elif action=="discard_draft":
                        pipeline.discard_draft(session.workspace,str(data.get("draft_id") or ""))
                        payload=pipeline.catalog_payload(session.workspace)
                    elif action=="save":
                        pipeline.save_overrides(session.workspace,data.get("config"))
                        payload=pipeline.catalog_payload(session.workspace)
                    elif action=="reset":
                        pipeline.save_overrides(session.workspace,{"version":1,"steps":{}})
                        payload=pipeline.catalog_payload(session.workspace)
                    elif action=="draft":
                        if worker is not None:
                            raise ValueError("请等待当前任务结束后再生成流程草案。")
                        payload=cycle.create_draft(session,data)
                    elif action=="update_draft":
                        active=pipeline.update_draft_overrides(session.workspace,str(data.get("draft_id") or ""),data.get("config"))
                        payload={**pipeline.catalog_payload(session.workspace),"active_draft":active}
                    elif action=="preview_step":
                        preview=pipeline.preview_step(session.workspace,str(data.get("step_id") or ""),data.get("config") or {})
                        payload={**pipeline.catalog_payload(session.workspace),"preview":preview}
                    elif action=="set_limits":
                        payload={"limits_result":cycle.set_job_limits(session,data)}
                    else:
                        raise ValueError("未知的流程配置操作")
                    payload["request"]=data.get("request")
                    payload.setdefault("action",action)
                    emit("desktop_research_pipeline",payload)
                except Exception as exc:
                    emit("desktop_research_pipeline",{"request":data.get("request"),"action":data.get("action"),
                                                       "error":str(exc)[:1000]})
            elif kind == "desktop_tool_status":
                from .agents.desktop_workflow import status
                emit("desktop_tool_status", status())
            elif kind in ("desktop_tool_prepare", "desktop_environment"):
                try:
                    if worker is not None:
                        raise ValueError("Finish the active turn first.")
                    if kind == "desktop_environment":
                        from .agents import environment
                        emit("desktop_environment", environment.apply(session,data["choice"],data.get("python")))
                        session.snapshot()
                    else:
                        from .agents.desktop_workflow import prepare
                        if data.get("append") is True:
                            link.before_turn(session)
                        try:
                            emit("desktop_tool_report",prepare(session,data,data.get("append") is True))
                        finally:
                            if data.get("append") is True:
                                link.publish(session,gui)
                except (Exception,SystemExit) as exc:
                    emit("desktop_error", {"message": str(exc)})
            elif kind == "desktop_chat_action":
                from .agents import chat_records
                with turns:
                    try:
                        if worker is not None and data.get("action") != "list":
                            raise ValueError("Finish the active turn before moving conversations.")
                        result = chat_records.handle(session, data)
                        emit("desktop_chat_records", result)
                        emit("chats_open", checkpoint.choices(session.workspace, session.session_id))
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        emit("error", {"message": str(exc)})
            elif gui and kind in ("desktop_changes", "desktop_queue", "desktop_fork"):
                with turns:
                    try:
                        if data.get("session") != session.session_id or data.get("workspace") != str(session.workspace):
                            raise ValueError("会话已切换，请重试。")
                        if kind == "desktop_changes":
                            from .runtime import changes
                            emit(kind, changes.handle(session, data, busy=worker is not None))
                        elif kind == "desktop_fork":
                            emit(kind, chat_input.fork(session, data))
                        else:
                            chat_input.edit_queue(pending, data, active_input)
                            queue_update(preview=data.get("action")=="preview")
                    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
                        emit("desktop_error", {"message": str(exc)})
            elif kind == "desktop_route" and gui:
                # An ordered barrier also covers a send immediately followed by a switch.
                with turns:
                    emit("desktop_route", {"busy": worker is not None,
                                           "session": session.session_id, "workspace": str(session.workspace)})
            elif kind in {"list_chats", "switch_chat"}:
                with turns:
                    if worker is not None:
                        emit("error", {"message": "Finish the active turn before switching conversations."})
                        continue
                    try:
                        target = Path(data["path"]).resolve(strict=True)
                        if kind == "list_chats":
                            same = target == session.workspace
                            listing = checkpoint.choices(target, session.session_id if same else "")
                            if not same and not listing["chats"] and not listing["skipped"]:
                                session.change_workspace(f'"{target}"')
                                emit("workspace_close", {})
                            else:
                                emit("chats_open", {**listing, "move": not same})
                        elif data["id"] == "move":
                            session.change_workspace(f'"{target}"')
                            emit("workspace_close", {})
                        else:
                            checkpoint.switch(session, target, data["id"])
                            if desktop:desktop.resume_chat()
                            link.publish(session,gui)
                    except (OSError, ValueError, TypeError, KeyError, RuntimeError, SystemExit) as exc:
                        emit("workspace_close", {})
                        emit("error", {"message": f"Could not open conversation: {exc}"})
            elif kind == "query_command_palette":
                query = data.get("query", "").lstrip("/")
                emit("command_palette_update", {"candidates": command_candidates(query)})
            elif kind == "list_model_choices":
                target = data["provider"]
                if target == "chatgpt" or (target == "openai" and data.get("refresh")):
                    if target not in discoveries or not discoveries[target].is_alive():
                        discoveries[target] = threading.Thread(target=list_models, args=(target, True), daemon=True)
                        discoveries[target].start()
                else:
                    list_models(target, False)
            elif kind in {"save_api", "use_model"}:
                if worker is not None:
                    emit("api_error", {"message": "Finish the active turn before saving."})
                    continue
                try:
                    if kind == "use_model" and data["provider"] == "chatgpt":
                        session.use_chatgpt_model(data["model"])
                    elif kind == "use_model":
                        selected = model_selection.activate(data["provider"], data["model"])
                        session.use_api(selected)
                    else:
                        selected = settings.save(data["base_url"], data["model"], data["api_key"],
                                                    data.get("provider", "openai"))
                        session.use_api(selected)
                except (OSError, ValueError, RuntimeError) as exc:
                    emit("api_error", {"message": str(exc)})
                else:
                    emit("api_saved", {})
                    if not data.get("desktop"):
                        session.notice(f"Model: {session.model}" if kind == "use_model" else "API settings saved.")
            elif kind == "cancel_current_turn":
                session.cancel.set()
                emit("soft_interrupt_ack", {"message": "Cancelling the active turn…"})
            elif kind=="desktop_runtime" and gui:
                action=data.get("action","get")
                if action in {"resume_agent","verify_goal"}:
                    with turns:
                        if (worker is not None or data.get("session") != session.session_id or
                                data.get("workspace", str(session.workspace)) != str(session.workspace)):
                            emit("desktop_error",{"message":"当前会话已切换或任务仍在运行。"})
                            continue
                        session.cancel.clear()
                        next_turn+=1
                        emit("turn_started",{"turn_id":next_turn})
                        assignments={"resume_agent":data.get("id","")} if action=="resume_agent" else {"verify_goal":data.get("id","")}
                        worker=threading.Thread(target=handle,args=("",next_turn,assignments),daemon=True)
                        worker.start()
                else:
                    try:
                        from .runtime.desktop import handle as runtime_action
                        emit("desktop_runtime",runtime_action(session,data))
                        if action in ("set_permission_mode", "set_execution_options"):
                            session.snapshot()
                    except Exception as exc:
                        emit("desktop_runtime",{"session":session.session_id,"error":str(exc)[:1000]})
            elif kind=="desktop_research" and gui:
                with turns:
                    if worker is not None or data.get("session")!=session.session_id or data.get("workspace")!=str(session.workspace):
                        acknowledge(data, False, "当前项目已切换或正在运行 / Workspace changed or busy")
                        continue
                    message=str(data.get("message") or data.get("question") or "Research")[:4200]
                    session.cancel.clear()
                    next_turn+=1
                    emit("transcript_delta",{"turn_id":next_turn,"item":{"role":"user","text":message}})
                    emit("turn_started",{"turn_id":next_turn})
                    worker=threading.Thread(target=handle,args=(message,next_turn,{"research":data}),daemon=True)
                    worker.start()
            elif kind == "desktop_agents":
                with turns:
                    if worker is not None or data.get("session",session.session_id) != session.session_id:
                        acknowledge(data, False, "当前会话已切换或正在运行。")
                        continue
                    tasks = data if "models" in data or "research" in data else data["tasks"]
                    message = data["message"] if isinstance(tasks,dict) else "\n".join(tasks)
                    session.cancel.clear()
                    next_turn += 1
                    emit("transcript_delta", {"turn_id":next_turn,"item":{"role":"user","text":message}})
                    emit("turn_started", {"turn_id":next_turn,"images":data.get("images") or [],
                                           "references":data.get("references") or []})
                    acknowledge(data)
                    active_input=chat_input.identity(message,data.get("references"),data.get("images"))
                    worker = threading.Thread(target=handle,args=(message,next_turn,tasks,data.get("references"),
                                                                 data.get("images")),daemon=True)
                    worker.start()
            elif kind == "submit_user_turn":
                message = data["message"]
                with turns:
                    if gui and (data.get("session",session.session_id) != session.session_id or
                                data.get("workspace",str(session.workspace)) != str(session.workspace)):
                        acknowledge(data, False, "会话已切换，请重新发送。")
                        continue
                    if worker is not None and worker.name == "family-design":
                        acknowledge(data, False, "请等待工作流设计完成。")
                        continue
                    if worker is not None and message.split(maxsplit=1)[:1] in (["/cd"], ["/workspace"], ["/new"], ["/resume"]):
                        acknowledge(data, False)
                        emit("error", {"message": "Finish the active turn before switching workspaces."})
                        continue
                    signature=chat_input.identity(message, data.get("references"), data.get("images"))
                    if worker is not None and (signature==active_input or any(q.key==signature for q in pending)):
                        acknowledge(data, False, "相同的消息和附件正在处理或已排队。")
                        continue
                    next_turn += 1
                    turn_id = next_turn
                    display = "/api" if message.split(maxsplit=1)[:1] == ["/api"] else message
                    job=getattr(session,"research_job",None)
                    event = {"turn_id":turn_id,"item":{"role":"user","text":display}}
                    if worker is None or not gui:
                        emit("transcript_delta", event)
                    if worker is not None:
                        if gui and job and job["state"]=="running":
                            action=cycle.intent(message)
                            if action in ("pause","stop"):
                                session.cancel.set()
                            elif action=="status":
                                emit("transcript_delta",event)
                                acknowledge(data)
                                emit("research_progress",cycle._public(job))
                                session.notice(f"第 {job['round']} 轮 · {job['stage']}")
                                continue
                            elif not data.get("images") and data.get("delivery") not in ("queue","next") and not message.startswith("/") and not action:
                                try:
                                    local_request=skill_actions.invocation(session,message)
                                except (ValueError,OSError) as exc:
                                    acknowledge(data, False, str(exc))
                                    continue
                                if not local_request:
                                    emit("transcript_delta",event)
                                    cycle.add_instruction(session,job,message)
                                    acknowledge(data)
                                    continue
                                acknowledge(data, False, "研究正在运行，未执行技能。请暂停研究后再发送。")
                                continue
                        if gui and display == "/api":
                            acknowledge(data, False, "请在设置中配置连接。")
                            continue
                        steer = (gui and data.get("delivery")=="steer" and not data.get("references")
                                 and not data.get("images") and not message.lstrip().startswith(("/", "@", "$")))
                        chat_input.enqueue(pending, chat_input.Input(
                            message, session.review_id, turn_id, steer or data.get("delivery")=="next",
                            data.get("references") or [], data.get("images") or [], steer))
                        queue_update()
                        acknowledge(data)
                    else:
                        session.cancel.clear()
                        emit("turn_started", {"turn_id": turn_id, **({"images":data.get("images") or [],
                              "references":data.get("references") or []} if gui else {})})
                        active_input=signature
                        acknowledge(data)
                        worker = threading.Thread(target=handle, args=(message, turn_id, None, data.get("references"), data.get("images") if gui else None), daemon=True)
                        worker.start()
    finally:
        with turns:
            titles.enable(False)
            pending.clear()
            turns.notify_all()
            session.cancel.set()
            active = worker
        if active:
            active.join(5)


if __name__ == "__main__":
    main()
