"""Exchange JSONL commands and events with the Rust terminal."""
import argparse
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

    def emit(event, payload):
        with lock:
            print(json.dumps({"event_type": event, "payload": payload}, ensure_ascii=False), flush=True)

    session = Session(workspace, emit, mode=config.get("provider"))
    worker = None
    discovery = None

    def list_models(provider, refresh):
        try:
            models = model_selection.list_models(provider, refresh)
            emit("model_choices", {"provider": provider, "models": models})
        except (ValueError, RuntimeError, OSError) as exc:
            emit("model_choices", {"provider": provider, "error": str(exc)})

    def handle(message):
        emit("turn_started", {})
        try:
            session.turn(message)
        except Exception as exc:
            emit("error", {"message": str(exc)})
        finally:
            emit("turn_completed", {})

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
                if worker and worker.is_alive():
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
                if worker and worker.is_alive():
                    emit("error", {"message": "A turn is running. Ctrl-C cancels it."})
                    continue
                session.cancel.clear()
                worker = threading.Thread(target=handle, args=(data["message"],), daemon=True)
                worker.start()
    finally:
        session.cancel.set()
        if worker:
            worker.join(5)


if __name__ == "__main__":
    main()
