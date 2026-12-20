"""Exchange JSONL commands and events with the Rust terminal."""
import argparse
from collections import deque
import json
from pathlib import Path
import sys
import threading

from .agents import checkpoint
from .agents.conversation import Session, command_candidates
from .llm import model_selection, settings

def main():
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup-config", required=True)
    config = json.loads(parser.parse_args().startup_config)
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
        if getattr(owner, "settings", False) and event == "transcript_delta":
            if payload["item"]["role"] != "user":
                emit("settings_notice", {"text": payload["item"]["text"]})
            return
        if event == "transcript_delta" and payload["item"]["role"] == "user" and not payload.get("restored"):
            return  # Input is displayed immediately on receipt, including queued turns.
        emit(event, payload)

    session = Session(workspace, session_event, mode=config.get("provider"))
    pending = deque()
    turns = threading.Lock()
    worker = None
    discoveries = {}

    def desktop_info(data):
        from .agents.desktop_info import query
        try:
            result = query(session, data["section"], data.get("name", ""))
        except (Exception, SystemExit) as exc:
            result = {"error": str(exc)}
        emit("desktop_info", {"request": data["request"], **result})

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

    def handle(message, turn_id):
        nonlocal worker
        allow_run = True
        while True:
            owner.turn_id = turn_id
            try:
                session.turn(message, allow_run=allow_run)
            except (Exception, SystemExit) as exc:
                # A CLI parser must not kill the worker and strand queued turns.
                emit("error", {"message": str(exc)})
            with turns:
                if not pending:
                    worker = None
                    emit("turn_completed", {})
                    return
                message, review, turn_id = pending.popleft()
                allow_run = review is not None and review == session.review_id
                session.cancel.clear()
                emit("queued_input_update", {"count": len(pending)})
                emit("turn_started", {"turn_id": turn_id})

    try:
        for line in sys.stdin:
            obj = json.loads(line)
            kind, data = obj["command_type"], obj.get("payload", {})
            if kind == "shutdown":
                break
            if kind == "refresh_state":
                session.snapshot()
            elif kind == "desktop_info":
                threading.Thread(target=desktop_info, args=(data,), daemon=True).start()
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
            elif kind == "submit_user_turn":
                message = data["message"]
                with turns:
                    if worker is not None and message.split(maxsplit=1)[:1] in (["/cd"], ["/workspace"], ["/new"], ["/resume"]):
                        emit("error", {"message": "Finish the active turn before switching workspaces."})
                        continue
                    next_turn += 1
                    turn_id = next_turn
                    display = "/api" if message.split(maxsplit=1)[:1] == ["/api"] else message
                    emit("transcript_delta", {"turn_id": turn_id, "item": {"role": "user", "text": display}})
                    if worker is not None:
                        pending.append((message, session.review_id, turn_id))
                        emit("queued_input_update", {"count": len(pending)})
                    else:
                        session.cancel.clear()
                        emit("turn_started", {"turn_id": turn_id})
                        worker = threading.Thread(target=handle, args=(message, turn_id), daemon=True)
                        worker.start()
    finally:
        with turns:
            pending.clear()
            session.cancel.set()
            active = worker
        if active:
            active.join(5)


if __name__ == "__main__":
    main()
