"""Manage a single oggi agents conversation and its pending plan."""
from pathlib import Path
import shlex
import threading

from ..analysis_dag.plan import display, step, validate
from ..analysis_dag.readiness import describe_readiness, inspect_plan
from ..analysis_dag.recipes import recipe
from ..llm import model_selection, settings
from ..execution.executor import execute
from ..tools import registry as tools

COMMANDS = {
    "tools": "List oggi commands and standalone tools",
    "help": "Show available commands or /help TOOL",
    "workflow": "Draft family, phylogeny or combined workflow",
    "add": "Append a step using native arguments",
    "plan": "Show the draft and exact commands",
    "check": "Check declared inputs, step dependencies and direct tools",
    "run": "Execute the displayed draft",
    "results": "Inspect the latest run",
    "clear": "Discard the current draft",
    "model": "Select a configured provider and model",
    "api": "Configure the API endpoint, model and key",
    "quit": "Exit the terminal UI",
}

EXAMPLE = ("/workflow family --gff-dir gff --genome-dir genomes --hmm family.hmm "
           "--ref refs.faa -o results\n/workflow phylogeny --manifest processed/assembly_manifest.tsv "
           "--lineage viridiplantae_odb12.2 -o results\nUse combined with both sets of inputs.")


def command_candidates(prefix=""):
    candidates = []
    for name, description in COMMANDS.items():
        if not name.startswith(prefix):
            continue
        takes_args = name in {"workflow", "add"}
        candidates.append({"name": name, "description": description, "usage": "/" + name,
                           "insert_text": "/" + name + (" " if takes_args else ""),
                           "action_on_enter": "insert" if takes_args else "execute"})
    return candidates


class Session:
    def __init__(self, workspace, emit):
        self.workspace = workspace
        self.emit = emit
        self.steps = []
        self.history = []
        try:
            self.api = settings.load()
        except (OSError, ValueError):
            self.api = {"base_url": "", "model": "", "api_key": ""}
            self.say("Could not read API settings. Open /api to configure the connection.")
        self.model = self.api["model"]
        self.result = None
        self.cancel = threading.Event()

    def say(self, text, role="agent"):
        self.emit("transcript_delta", {"item": {"role": role, "text": text}})

    def planbox(self):
        return {"items": [{"ordinal": i, "label": display(s), "status": "pending"}
                          for i, s in enumerate(self.steps, 1)]}

    def snapshot(self):
        home = Path.home()
        label = "~" if self.workspace == home else (
            "~/" + str(self.workspace.relative_to(home)) if self.workspace.is_relative_to(home) else str(self.workspace))
        self.emit("state_snapshot", {"session": {"name": label}, "commands": command_candidates(),
                  "active_model_profile_id": self.model or "offline", "planbox": self.planbox(),
                  "no_final_catalog_statement": "oggi + bioinformatics tools"})

    def show_plan(self):
        self.emit("planbox_update", self.planbox())
        text = "\n".join(f"{i}. {display(s)}" for i, s in enumerate(self.steps, 1))
        self.say(text + "\n/run executes this draft." if text else "No pending steps.")

    def turn(self, message):
        if message.strip() == "/model":
            self.emit("api_open", model_selection.menu(self.api.get("provider", "openai"), self.model))
            return
        if message.split(maxsplit=1)[:1] == ["/api"]:
            self.emit("api_open", settings.form(self.api.get("provider", "openai"), self.model))
            return
        self.say(message, "user")
        if message.strip().lower() in {"运行", "执行", "开始执行", "执行计划", "run it", "run the plan"}:
            message = "/run"
        if not message.startswith("/"):
            from .planner import converse
            answer, draft = converse(message, self.history, self.steps, self.workspace,
                                     self.model, self.result, self.cancel, self.api)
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
            self.say(tools.catalog())
        elif name == "workflow":
            if not args:
                self.say(EXAMPLE)
                return
            self.steps = validate(recipe(args))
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
            self.steps.extend(validate([step(args[0], args[1:], stdout=stdout)]))
            self.show_plan()
        elif name == "model":
            if args:
                self.model = args[0]
            self.snapshot()
            self.say(f"Model: {self.model or 'offline'}. Use /api for connection settings.")
        elif name == "plan":
            self.show_plan()
        elif name == "check":
            self.say(describe_readiness(inspect_plan(self.steps, self.workspace)) if self.steps else "No pending steps.")
        elif name == "clear":
            self.steps = []
            self.show_plan()
        elif name == "run":
            def progress(text):
                self.emit("progress_delta", {"message": text})
                self.say(text)
            path, record = execute(self.steps, self.workspace, self.cancel, progress)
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
            artifacts = ", ".join(files)
            if artifacts and item["status"] != "completed":
                artifacts = "planned: " + artifacts
            lines.append("  ".join(filter(None, (item["tool"], item["status"], artifacts,
                                                  item.get("selection_status"), item.get("error")))))
        self.say("\n".join(lines))
