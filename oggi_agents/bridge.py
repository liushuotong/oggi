"""GFA-Agent JSONL bridge. One conversational workspace, one active turn."""
import argparse
import json
import os
from pathlib import Path
import shlex
import sys
import threading

from . import tools, workflow

COMMANDS = {
    "tools": "List OGGI commands and standalone tools",
    "help": "Show available commands or /help TOOL",
    "workflow": "Draft family, phylogeny or combined workflow",
    "add": "Append a step using native arguments",
    "plan": "Show the draft and exact commands",
    "run": "Execute the displayed draft",
    "results": "Inspect the latest run",
    "clear": "Discard the current draft",
    "model": "Show or set the model for this session",
    "quit": "Exit the terminal UI",
}

EXAMPLE = ("/workflow family --gff-dir gff --genome-dir genomes --hmm family.hmm "
           "--ref refs.faa -o results\n/workflow phylogeny --manifest processed/assembly_manifest.tsv "
           "--lineage viridiplantae_odb12.2 -o results\nUse combined with both sets of inputs.")


class Session:
    def __init__(self, workspace, emit):
        self.workspace = workspace
        self.emit = emit
        self.steps = []
        self.history = []
        self.model = os.environ.get("OPENAI_COMPATIBLE_MODEL", "")
        self.result = None
        self.cancel = threading.Event()

    def say(self, text, role="agent"):
        self.emit("transcript_delta", {"item": {"role": role, "text": text}})

    def planbox(self):
        return {"items": [{"ordinal": i, "label": workflow.display(s), "status": "pending"}
                          for i, s in enumerate(self.steps, 1)]}

    def snapshot(self):
        self.emit("state_snapshot", {"session": {"name": self.workspace.name or str(self.workspace)},
                  "active_model_profile_id": self.model or "offline", "planbox": self.planbox(),
                  "no_final_catalog_statement": "OGGI + bioinformatics tools"})

    def show_plan(self):
        self.emit("planbox_update", self.planbox())
        text = "\n".join(f"{i}. {workflow.display(s)}" for i, s in enumerate(self.steps, 1))
        self.say(text + "\n/run executes this draft." if text else "No pending steps.")

    def turn(self, message):
        self.say(message, "user")
        if message.strip().lower() in {"运行", "执行", "开始执行", "执行计划", "run it", "run the plan"}:
            message = "/run"
        if not message.startswith("/"):
            from .provider import converse
            answer, draft = converse(message, self.history, self.steps, self.workspace,
                                     self.model, self.result, self.cancel)
            self.history.extend([{"role": "user", "content": message}, {"role": "assistant", "content": answer}])
            self.history = self.history[-12:]
            self.say(answer)
            if draft is not None:
                self.steps = draft
                self.show_plan()
            return
        parts = shlex.split(message[1:])
        name, args = (parts[0], parts[1:]) if parts else ("help", [])
        if name in ("help", "commands"):
            self.say(tools.describe(args[0]) if args else "\n".join(f"/{k}  {v}" for k, v in COMMANDS.items()))
        elif name == "tools":
            self.say("OGGI: " + ", ".join(t for t in tools.names() if t not in tools.EXTERNAL)
                     + "\nStandalone: " + ", ".join(sorted(tools.EXTERNAL)))
        elif name == "workflow":
            if not args:
                self.say(EXAMPLE)
                return
            self.steps = workflow.validate(workflow.recipe(args))
            self.show_plan()
        elif name == "add":
            if args[:1] == ["oggi"]:
                args = args[1:]
            if not args:
                self.say("Example: /add blastp -query refs.faa -subject family.fa -outfmt 6 -out hits.tsv")
                return
            stdout = None
            if len(args) >= 3 and args[-2] == ">":
                stdout = args[-1]
                args = args[:-2]
            self.steps.extend(workflow.validate([workflow.step(args[0], args[1:], stdout=stdout)]))
            self.show_plan()
        elif name == "model":
            if args:
                self.model = args[0]
            self.snapshot()
            self.say(f"Model: {self.model or 'offline'}. Endpoint: OPENAI_COMPATIBLE_BASE_URL.")
        elif name == "plan":
            self.show_plan()
        elif name == "clear":
            self.steps = []
            self.show_plan()
        elif name == "run":
            def progress(text):
                self.emit("progress_delta", {"message": text})
                self.say(text)
            path, record = workflow.execute(self.steps, self.workspace, self.cancel, progress)
            self.result = {"status": record["status"], "manifest": str(path), "steps": [
                {key: item[key] for key in ("tool", "status", "outputs", "stdout", "log", "error", "selection_status") if key in item}
                for item in record["steps"]]}
            if record["status"] == "completed":
                self.steps = []
                self.emit("planbox_update", self.planbox())
            self.show_results()
        elif name == "results":
            self.show_results()
        elif name in ("exit", "quit"):
            self.emit("exit", {})
        else:
            raise ValueError(f"Unknown command /{name}. Use /help.")

    def show_results(self):
        if not self.result:
            self.say("No run in this session.")
            return
        lines = [self.result["status"] + "  " + self.result["manifest"]]
        for item in self.result["steps"]:
            files = list(item["outputs"])
            if item.get("stdout") and item["stdout"] not in files:
                files.append(item["stdout"])
            lines.append("  ".join(filter(None, (item["tool"], item["status"], ", ".join(files), item.get("selection_status"), item.get("error")))))
        self.say("\n".join(lines))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--startup-config", required=True)
    workspace = Path(json.loads(parser.parse_args().startup_config)["workspace"]).resolve(strict=True)
    lock = threading.Lock()

    def emit(event, payload):
        with lock:
            print(json.dumps({"event_type": event, "payload": payload}, ensure_ascii=False), flush=True)

    session = Session(workspace, emit)
    worker = None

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
                emit("command_palette_update", {"candidates": [
                    {"name": name, "description": desc, "usage": "/" + name, "insert_text": "/" + name +
                     (" " if name in {"add", "workflow", "model"} else ""), "action_on_enter":
                     "insert" if name in {"add", "workflow", "model"} else "execute"}
                    for name, desc in COMMANDS.items() if name.startswith(query)]})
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
