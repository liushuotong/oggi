"""Exchange JSONL commands and events with the Rust terminal."""
import argparse
from collections import deque
import json
from pathlib import Path
import sys
import threading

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
        if event == "transcript_delta" and payload["item"]["role"] == "user" and not payload.get("restored"):
            return  # Input is displayed immediately on receipt, including queued turns.
        emit(event, payload)

    session = Session(workspace, session_event, mode=config.get("provider"))
    pending = deque()
    turns = threading.Lock()
    worker = None
    discovery = None

    def list_models(provider, refresh):
        try:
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
            except Exception as exc:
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
            elif kind == "query_command_palette":
                query = data.get("query", "").lstrip("/")
                emit("command_palette_update", {"candidates": command_candidates(query)})
            elif kind == "list_model_choices":
                target = data["provider"]
                if target == "openai" and data.get("refresh"):
                    if not discovery or not discovery.is_alive():
                        discovery = threading.Thread(target=list_models, args=(target, True), daemon=True)
                        discovery.start()
                else:
                    list_models(target, False)
            elif kind in {"save_api", "use_model"}:
                if worker is not None:
                    emit("api_error", {"message": "Finish the active turn before saving."})
                    continue
                try:
                    if kind == "use_model":
                        selected = model_selection.activate(data["provider"], data["model"])
                    else:
                        selected = settings.save(data["base_url"], data["model"], data["api_key"],
                                                    data.get("provider", "openai"))
                except (OSError, ValueError, RuntimeError) as exc:
                    emit("api_error", {"message": str(exc)})
                else:
                    session.use_api(selected)
                    emit("api_saved", {})
                    session.say(f"Model: {session.model}" if kind == "use_model" else "API settings saved.")
            elif kind == "cancel_current_turn":
                session.cancel.set()
                emit("soft_interrupt_ack", {"message": "Cancelling the active turn…"})
            elif kind == "submit_user_turn":
                message = data["message"]
                with turns:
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
