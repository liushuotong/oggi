"""Manage a single oggi agents conversation and its pending plan."""
import json
import os
from pathlib import Path
import shlex
import threading

from . import replies
from ..analysis_dag.plan import display, step, validate
from ..analysis_dag.readiness import describe_readiness, inspect_plan
from ..analysis_dag.recipes import recipe
from ..llm import model_selection, settings
from ..llm.context import ModelContext
from ..execution.executor import execute
from ..tools import registry as tools

COMMANDS = {
    "usage": "Show reported input cache usage for this session",
    "effort": "Choose thinking effort for the active model",
    "md": "Read a local Markdown file: /md PATH",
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
        takes_args = name in {"md", "workflow", "add"}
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
        self.model_context = ModelContext(
            lambda text: self.emit("progress_delta", {"message": text}),
            lambda usage: self.emit("cache_usage", usage),
        )
        try:
            self.deepseek_effort = settings.deepseek_effort()
            self.model_efforts = settings.model_efforts()
        except (OSError, ValueError):
            self.deepseek_effort = "off"
            self.model_efforts = {}
            self.say("Could not read saved thinking effort. Use /effort to set it again.")
        self.review_number = 0
        self.review_id = None
        try:
            self.api = settings.load()
        except (OSError, ValueError):
            self.api = {"base_url": "", "model": "", "api_key": ""}
            self.say("Could not read API settings. Open /api to configure the connection.")
        self.model = self.api["model"]
        self.result = None
        self.cancel = threading.Event()

    @property
    def effort(self):
        provider = self.api.get("provider", "openai")
        if provider == settings.DEEPSEEK:
            return self.deepseek_effort
        return self.model_efforts.get(self.effort_key(), "default")

    def effort_key(self):
        return json.dumps([self.api.get("provider", "openai"), self.api.get("base_url", ""), self.model])

    def say(self, text, role="agent", *, markdown=False, context_text=None):
        self.history.append({"role": "user" if role == "user" else "assistant", "content": text[:4000]})
        self.history = self.history[-13:]
        echo = markdown and self.model_context.has_delivered_text(text)
        if not echo:
            pending_text = context_text if context_text is not None else text
            if pending_text:
                self.model_context.pending.append({**self.history[-1], "content": pending_text[:4000]})
                self.model_context.pending = self.model_context.pending[-13:]
        item = {"role": role, "text": text}
        if markdown:
            item["item_type"] = "markdown"
        self.emit("transcript_delta", {"item": item})

    def planbox(self):
        return {"items": [{"ordinal": i, "label": display(s), "status": "pending"}
                          for i, s in enumerate(self.steps, 1)]}

    def snapshot(self):
        home = Path.home()
        label = "~" if self.workspace == home else (
            "~/" + str(self.workspace.relative_to(home)) if self.workspace.is_relative_to(home) else str(self.workspace))
        self.emit("state_snapshot", {"session": {"name": label}, "commands": command_candidates(),
                  "thinking_effort": self.effort if self.model else "",
                  "cache_usage": self.model_context.usage(),
                  "active_model_profile_id": self.model or "offline", "planbox": self.planbox(),
                  "no_final_catalog_statement": "oggi + bioinformatics tools"})

    def show_plan(self):
        self.emit("planbox_update", self.planbox())
        text = "\n".join(f"{i}. {display(s)}" for i, s in enumerate(self.steps, 1))
        self.review_id = None
        if not text:
            self.say("No pending steps.")
            return
        report = inspect_plan(self.steps, self.workspace)
        if report["issues"]:
            self.say(text + "\n" + describe_readiness(report))
            return
        self.review_number += 1
        self.review_id = str(self.review_number)
        self.say(text + "\nProceed with this plan?", context_text="Proceed with the displayed current plan?")

    def converse(self, message):
        if self.model:
            from .planner import converse
            answer, decision = converse(message, self.history[:-1], self.steps, self.workspace,
                                        self.model, self.result, self.cancel, {**self.api, "effort": self.effort}, review_id=self.review_id, context=self.model_context)
        else:
            decision = replies.plain_reply(message)
            answer = ""
            if decision == "question" and self.review_id:
                self.show_plan()
                return
            if decision not in {"approve", "decline", "hold"}:
                self.say("Open /api for conversational planning, or use /workflow and /add offline.")
                return
        if self.cancel.is_set():
            return
        if decision == "approve" and self.review_id:
            if inspect_plan(self.steps, self.workspace)["issues"]:
                self.show_plan()
                return
            self.run_plan()
            return
        if decision == "explain" and self.review_id:
            self.say(answer, markdown=True)
            self.say("Proceed with the current plan?")
            return
        if decision == "hold" and not self.model:
            self.say("Plan on hold.")
            return
        self.review_id = None
        if decision == "decline":
            self.steps = []
            self.emit("planbox_update", self.planbox())
            answer = answer or "Draft cancelled."
        if answer:
            self.say(answer, markdown=True)
        if isinstance(decision, list):
            self.steps = decision
            self.show_plan()
        elif decision == "approve":
            self.say("No plan is awaiting execution.")

    def turn(self, message):
        if message.split(maxsplit=1)[:1] == ["/md"]:
            name = message.strip()[3:].strip()
            if len(name) >= 2 and name[0] in ("'", '"') and name[0] == name[-1]:
                name = name[1:-1]
            path = self.workspace / Path(name).expanduser()
            if path.suffix.lower() not in {".md", ".markdown"}:
                raise ValueError("Usage: /md PATH.md")
            if not path.is_file():
                raise ValueError(f"Markdown file not found: {path}")
            text = path.read_text(encoding="utf-8-sig")
            self.emit("markdown_document", {"title": str(path), "text": text})
            return
        if message.split(maxsplit=1)[:1] == ["/effort"]:
            if not self.model:
                raise ValueError("Select a model with /api first.")
            provider = self.api.get("provider", "openai")
            parts = message.strip().split()
            levels = settings.effort_levels(provider, self.model)
            if len(parts) == 1:
                choices = [{"usage": "/effort " + level, "description": "current" if level == self.effort else "",
                            "insert_text": "/effort " + level, "action_on_enter": "execute"} for level in levels]
                self.emit("command_palette_update", {"completion": {"items": choices,
                                                                    "selected_index": levels.index(self.effort) if self.effort in levels else 0}})
            elif len(parts) == 2 and parts[1] in levels:
                if provider == settings.DEEPSEEK:
                    settings.write_private(settings.config_path().with_name("deepseek-effort.json"), parts[1])
                    self.deepseek_effort = parts[1]
                else:
                    self.model_efforts = {**settings.model_efforts(), self.effort_key(): parts[1]}
                    settings.write_private(settings.config_path().with_name("model-efforts.json"), self.model_efforts)
                self.snapshot()
                self.say("Thinking effort: " + self.effort)
            else:
                raise ValueError("Available /effort levels: " + ", ".join(levels))
            return
        if message.strip() == "/usage":
            self.say(self.model_context.usage_text())
            return
        if message.strip() == "/model":
            self.emit("api_open", model_selection.menu(self.api.get("provider", "openai"), self.model))
            return
        if message.split(maxsplit=1)[:1] == ["/api"]:
            self.emit("api_open", settings.form(self.api.get("provider", "openai"), self.model))
            return
        self.say(message, "user")
        if message.strip() in {"pwd", "/pwd"}:
            self.say(str(self.workspace))
            return
        if not message.startswith("/"):
            self.converse(message)
            return
        if os.name == "nt":
            from ..entrypoints.windows import split_command
            parts = split_command(message[1:])
        else:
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
            if len(args) != 1:
                raise ValueError("Use /model to select a model or /model MODEL_ID.")
            self.api = model_selection.activate(self.api.get("provider", "openai"), args[0])
            self.model = self.api["model"]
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
            self.run_plan()
        elif name == "results":
            self.show_results()
        elif name in ("exit", "quit"):
            self.emit("exit", {})
        else:
            raise ValueError(f"Unknown command /{name}. Use /help.")

    def run_plan(self):
        self.review_id = None
        def progress(text):
            self.emit("progress_delta", {"message": text})
            self.say(text, context_text="")
        path, record = execute(self.steps, self.workspace, self.cancel, progress)
        self.result = {"status": record["status"], "manifest": str(path), "steps": [
            {key: item[key] for key in ("tool", "status", "outputs", "stdout", "log", "error", "selection_status") if key in item}
            for item in record["steps"]]}
        if record["status"] == "completed":
            self.steps = []
            self.emit("planbox_update", self.planbox())
        self.show_results()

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
        self.say("\n".join(lines), context_text="Displayed the latest run results.")
