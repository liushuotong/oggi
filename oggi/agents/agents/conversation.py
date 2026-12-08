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
from ..execution.results import preview
from ..tools import registry as tools
from ..llm.provider import MODES, default_mode

COMMANDS = {
    "save": "Save this conversation, draft and last results in this workspace",
    "resume": "Restore this workspace’s saved conversation and draft",
    "skills": "List analysis and figure skills or read /skills NAME",
    "mcp": "Browse MCP tools, resources and prompts",
    "literature": "Search papers by topic or title",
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
    "results": "Inspect the latest run or preview a completed output with /results PATH",
    "clear": "Discard the current draft",
    "model": "Select a configured provider and model",
    "api": "Configure the API endpoint, model and key",
    "provider": "Show or switch the active model connection",
    "login": "Sign in to ChatGPT with /login, or use a local Codex login with /login codex",
    "account": "Show oggi accounts or select one with /account NUMBER",
    "logout": "Disconnect the selected ChatGPT account from oggi",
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
        takes_args = name in {"md", "workflow", "add", "provider", "literature"}
        candidates.append({"name": name, "description": description, "usage": "/" + name,
                           "insert_text": "/" + name + (" " if takes_args else ""),
                           "action_on_enter": "insert" if takes_args else "execute"})
    return candidates


class Session:
    def __init__(self, workspace, emit, mode=None):
        self.workspace = workspace
        self.emit = emit
        self.steps = []
        self.draft_requests = []
        self.history = []
        self.model_context = ModelContext(
            lambda text: self.emit("progress_delta", {"message": text}),
            lambda usage: self.emit("cache_usage", usage),
            lambda text: self.emit("thinking_delta", {"text": text}),
            lambda text, phase: self.emit("progress_delta", {"message": text, "phase": phase}),
        )
        try:
            self.deepseek_effort = settings.deepseek_effort()
        except (OSError, ValueError):
            self.deepseek_effort = settings.DEEPSEEK_DEFAULT_EFFORT
            self.say("Could not read saved DeepSeek thinking effort. Use /effort to set it again.")
        try:
            self.model_efforts = settings.model_efforts()
        except (OSError, ValueError):
            self.model_efforts = {}
            self.say("Could not read saved thinking effort. Use /effort to set it again.")
        self.review_number = 0
        self.review_id = None
        try:
            self.api = settings.load()
        except (OSError, ValueError):
            self.api = {"base_url": "", "model": "", "api_key": ""}
            self.say("Could not read API settings. Open /api to configure the connection.")
        self.mode = mode or default_mode()
        if self.mode not in MODES:
            raise ValueError("Unknown provider. Choose " + ", ".join(MODES))
        self.models = {"api": self.api["model"],
                       "chatgpt": os.environ.get("OGGI_CHATGPT_MODEL", ""),
                       "codex": os.environ.get("OGGI_CODEX_MODEL", "")}
        self.run_state = ("", "")
        self.run_steps = []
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
        self.history.append({"role": "user" if role == "user" else "assistant", "content": text})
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

    def notice(self, text, role="agent"):
        """Show local account and session notices without sending them to a model."""
        self.emit("transcript_delta", {"item": {"role": role, "text": text}})

    @property
    def model(self):
        return self.models[self.mode]

    @model.setter
    def model(self, value):
        self.models[self.mode] = value

    def reset_context(self):
        self.history.clear()
        self.model_context = ModelContext(self.model_context.progress, self.model_context.usage_changed,
                                          self.model_context.thinking_changed, self.model_context.stage_changed)
        self.review_id = None

    def select(self, mode):
        if mode not in MODES:
            raise ValueError("Choose " + ", ".join(MODES) + " with /provider.")
        if mode != self.mode:
            self.reset_context()
        self.mode = mode
        self.snapshot()

    def use_api(self, profile):
        if self.api != profile:
            self.reset_context()
        self.api = profile
        self.models["api"] = profile["model"]
        self.select("api")

    def planbox(self):
        same_draft = self.steps == [s for s, _ in self.run_steps]
        return {"items": [{"ordinal": i + 1, "label": display(s),
                           "status": self.run_steps[i][1] if same_draft else "pending"}
                          for i, s in enumerate(self.steps)]}

    def update_run(self, manifest, record):
        self.run_state = (manifest.parent.name, record["status"])
        self.run_steps = [(step, item["status"]) for step, item in zip(self.steps, record["steps"])]
        self.snapshot()

    def snapshot(self):
        home = Path.home()
        label = (Path("~") / self.workspace.relative_to(home)
                 if self.workspace.is_relative_to(home) else self.workspace)
        run_id, status = self.run_state
        name = self.mode
        if self.mode == "api" and self.api.get("provider", "openai") != "openai":
            name += "/" + self.api["provider"].removeprefix("pi:")
        label_model = self.model or ("unconfigured" if self.mode == "api" else "default")
        provider = self.api.get("provider", "openai")
        display_name = settings.provider_label(provider) if self.mode == "api" else self.mode
        self.emit("state_snapshot", {"session": {"name": str(label)}, "commands": command_candidates(),
                  "model_label": f"{display_name} · {label_model}",
                  "thinking_effort": self.effort if self.mode == "api" and self.model else "",
                  "cache_usage": self.model_context.usage(),
                  "active_model_profile_id": f"{name}/{label_model}", "planbox": self.planbox(),
                  "selected_run_id": run_id, "run_status": status,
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

    def converse(self, message, *, allow_run=True):
        online = self.mode != "api" or bool(self.model)
        if online:
            from .planner import converse
            recent = [{**m, "content": m["content"][:4000]} for m in self.history[-13:-1]]
            answer, decision = converse(message, recent, self.steps, self.workspace,
                                        self.model, self.result, self.cancel,
                                        {**self.api, "effort": self.effort} if self.mode == "api" else None,
                                        review_id=self.review_id, mode=self.mode, context=self.model_context)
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
            if not allow_run:
                self.show_plan()
                return
            if inspect_plan(self.steps, self.workspace)["issues"]:
                self.show_plan()
                return
            self.run_plan()
            return
        if decision == "explain" and self.review_id:
            self.say(answer, markdown=True)
            self.say("Proceed with the current plan?")
            return
        if decision == "hold" and not online:
            self.say("Plan on hold.")
            return
        self.review_id = None
        if decision == "decline":
            self.steps = []
            self.draft_requests.clear()
            self.emit("planbox_update", self.planbox())
            answer = answer or "Draft cancelled."
        if answer:
            self.say(answer, markdown=True)
        if isinstance(decision, list):
            if not self.steps:
                self.draft_requests.clear()
            self.draft_requests.append(message[:4000])
            self.draft_requests = self.draft_requests[:1] + self.draft_requests[1:][-3:]
            self.steps = decision
            self.show_plan()
        elif decision == "approve":
            self.say("No plan is awaiting execution.")

    def turn(self, message, *, allow_run=True):
        if message.strip() in {"/save", "/resume"}:
            from . import checkpoint
            if message.strip() == "/save":
                self.notice(f"Saved session to {checkpoint.save(self)}")
            else:
                self.notice(f"Restored session from {checkpoint.resume(self)}")
            return
        if message.strip() == "/literature":
            self.notice("Usage: /literature TOPIC or PAPER TITLE")
            return
        if message.split(maxsplit=1)[:1] == ["/literature"]:
            from oggi.plugins.plant_sources import literature
            self.say(message, "user")
            self.emit("progress_delta", {"message": "Searching Europe PMC and Crossref…", "phase": "tool"})
            records = literature(message.strip()[len("/literature"):].strip())
            lines = [f"- {p['title']} ({p['year'] or 'year unavailable'}). {p['url']}" for p in records["papers"]]
            if not lines:
                lines.append("No papers returned.")
            lines.extend(f"{name} unavailable: {error}" for name, error in records["errors"].items())
            self.say("\n".join(lines), markdown=True)
            return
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
            if self.mode != "api" or not self.model:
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
        if message.split(maxsplit=1)[:1] == ["/skills"]:
            from oggi.plugins.skills import describe
            self.say(describe(*message.strip().split(maxsplit=1)[1:]), markdown=True)
            return
        if message.strip() == "/usage":
            self.say(self.model_context.usage_text())
            return
        if message.strip() == "/model" and self.mode == "api":
            self.emit("api_open", model_selection.menu(self.api.get("provider", "openai"), self.model))
            return
        if message.split(maxsplit=1)[:1] == ["/api"]:
            self.emit("api_open", settings.form(self.api.get("provider", "openai"), self.models["api"]))
            return
        self.say(message, "user")
        if message.strip() in {"pwd", "/pwd"}:
            self.say(str(self.workspace))
            return
        if not message.startswith("/"):
            self.converse(message, allow_run=allow_run)
            return
        if os.name == "nt":
            from ..entrypoints.windows import split_command
            parts = split_command(message[1:])
        else:
            parts = shlex.split(message[1:])
        name, args = (parts[0], parts[1:]) if parts else ("help", [])
        if name in ("help", "commands"):
            self.say(tools.describe(args[0]) if args else "\n".join(f"/{k}  {v}" for k, v in COMMANDS.items()))
        elif name == "mcp":
            from oggi.plugins.mcp_tools import inspect_in_chat
            self.say(inspect_in_chat(args, self.cancel, self.workspace))
        elif name == "tools":
            self.say(tools.catalog())
        elif name == "workflow":
            if not args:
                self.say(EXAMPLE)
                return
            self.steps = validate(recipe(args))
            self.draft_requests.clear()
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
        elif name == "login":
            if args == ["codex"]:
                from ..llm.codex_cli import status
                self.select("codex")
                self.notice(status())
                return
            from ..llm import chatgpt_auth
            if args not in ([], ["new"], ["again"]):
                raise ValueError("Use /login, /login again, /login new, or /login codex.")
            self.select("chatgpt")
            notice = chatgpt_auth.login(args[0] if args else "", self.notice, self.cancel)
            self.reset_context()
            self.notice(notice)
        elif name == "account":
            if self.mode == "codex" and not args:
                from ..llm.codex_cli import status
                self.notice(status())
                return
            from ..llm import chatgpt_auth
            if len(args) > 1:
                raise ValueError("Use /account [NUMBER].")
            notice = chatgpt_auth.account(args[0] if args else None)
            if args:
                self.select("chatgpt")
                self.reset_context()
            self.notice(notice)
        elif name == "logout":
            from ..llm import chatgpt_auth
            if args or self.mode != "chatgpt":
                raise ValueError("/logout disconnects only OGGI's own ChatGPT account; choose /provider chatgpt first.")
            self.notice(chatgpt_auth.logout())
            self.reset_context()
        elif name == "provider":
            if len(args) > 1:
                raise ValueError("Use /provider [api|chatgpt|codex].")
            if args:
                self.select(args[0])
            active = settings.provider_label(self.api.get("provider", "openai")) if self.mode == "api" else self.mode
            self.notice(f"Provider: api ({active}). Use /model to select a model." if self.mode == "api"
                        else f"Provider: {active}. Use /account to check the account.")
        elif name == "model":
            if self.mode == "api":
                if len(args) != 1:
                    raise ValueError("Use /model to select a model or /model MODEL_ID.")
                self.api = model_selection.activate(self.api.get("provider", "openai"), args[0])
                self.model = self.api["model"]
            elif self.mode == "chatgpt" and args == ["list"]:
                from ..llm.chatgpt import models
                self.say("\n".join(models()))
                return
            elif args:
                self.model = args[0]
            self.snapshot()
            self.notice(f"Provider: {self.mode}. Model: {self.model or 'default'}.")
        elif name == "plan":
            self.show_plan()
        elif name == "check":
            self.say(describe_readiness(inspect_plan(self.steps, self.workspace)) if self.steps else "No pending steps.")
        elif name == "clear":
            self.steps = []
            self.draft_requests.clear()
            self.show_plan()
        elif name == "run":
            if allow_run:
                self.run_plan()
            else:
                self.show_plan()
        elif name == "results":
            if len(args) > 1:
                raise ValueError('Use /results or /results "output filename".')
            if args:
                self.notice(preview(self.result, self.workspace, args[0]))
            else:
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
        try:
            path, record = execute(self.steps, self.workspace, self.cancel, progress, on_update=self.update_run)
        except Exception:
            if self.run_state[1] == "running":
                self.run_state = (self.run_state[0], "failed")
                self.snapshot()
            raise
        self.result = {"status": record["status"], "manifest": str(path), "steps": [
            {key: item[key] for key in ("tool", "status", "outputs", "stdout", "log", "error", "selection_status") if key in item}
            for item in record["steps"]]}
        if record["status"] == "completed":
            self.steps = []
            self.emit("planbox_update", self.planbox())
        self.show_results()
        if record["status"] == "completed" and (self.mode != "api" or self.model):
            from .interpretation import interpret
            try:
                interpret(self)
            except (OSError, ValueError, RuntimeError) as exc:
                self.notice(f"Analysis completed. Interpretation unavailable: {exc}")
        if record["status"] == "completed":
            self.draft_requests.clear()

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
        if self.result.get("interpretation"):
            lines.append(f"Interpretation: {self.result['interpretation']}")
        self.say("\n".join(lines), context_text="Displayed the latest run results.")
