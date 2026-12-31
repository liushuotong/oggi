"""Command-line access to the same project studies and drafts as the desktop."""
import argparse
import json
from pathlib import Path
import re
import shlex
import signal
import sys

from ..agents import checkpoint, desktop_workflow, link
from ..agents.conversation import Session
from ..llm import desktop_profiles
from ..research import cycle, desktop, pipeline, scoping


def _limit(value):
    if value.lower() in ("unlimited", "none"):
        return None
    return int(value)


def parser():
    p = argparse.ArgumentParser(prog="oggi research cycle", description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="List project studies, drafts, reports and registered studies").add_argument(
        "--all", action="store_true", help="Include older cycles and drafts")
    sub.add_parser("profiles", help="List local connection identifiers without credentials")
    sub.add_parser("workflows", help="List the shared analysis workflow library")
    sub.add_parser("save-workflow", help="Import a version 1 workflow as a new template").add_argument("file", type=Path)
    sub.add_parser("pipeline", help="Show the pipeline, skills and project defaults")
    sub.add_parser("configure", help="Validate and save project defaults").add_argument("file", type=Path)
    sub.add_parser("sources", help="Preview available materials").add_argument("paths", nargs="+", type=Path)
    for name in ("show", "discard", "edit", "approve"):
        op = sub.add_parser(name, help=name.capitalize() + " a draft")
        op.add_argument("draft_id")
        if name == "approve":
            op.add_argument("--revision", required=True, help="Revision from the reviewed plan")
        if name == "edit":
            op.add_argument("file", type=Path, help="Pipeline overrides JSON")
    for name in ("status", "pause", "resume", "cancel", "limits"):
        op = sub.add_parser(name, help=name.capitalize() + " by study ID")
        op.add_argument("id")
        if name == "limits":
            _budgets(op)
    for name, desc in (("plan","Preview a study offline"), ("start","Start a research cycle"),
                       ("discover","Review questions only"), ("outline","Write a study design"),
                       ("draft","Write a manuscript"), ("review","Review a manuscript")):
        op = sub.add_parser(name, help=desc)
        op.add_argument("question")
        op.add_argument("--session", help="Use an existing project conversation")
        op.add_argument("--options", type=Path, help="Team, materials, limits or workflow options as JSON")
        if name == "discover":
            op.add_argument("--through", type=int)
            op.add_argument("--batches", type=int)
            op.add_argument("--minutes", type=int)
            op.add_argument("--exclude-doi", action="append", default=[])
        else:
            op.add_argument("--file", dest="files", type=Path, action="append")
            op.add_argument("--run", help="Completed registered study as a source")
            op.add_argument("--language", choices=["en","zh"])
            if name in ("start","plan"):
                op.add_argument("--workflow-id")
                op.add_argument("--question-batches", type=int)
                _budgets(op)
    return p


def _budgets(op):
    for flag, key in (("--rounds","limit"), ("--minutes","minutes"), ("--tokens","budget")):
        op.add_argument(flag, dest=key, type=_limit, default=argparse.SUPPRESS, help="Positive integer or unlimited")


def _json(path):
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Expected a JSON object")
    return value


def _preview(public):
    result = dict(public)
    result["revision"] = result.pop("approval_token")
    return result


def _request(args, root):
    allowed = {"author", "reviewers", "effort", "parallel"}
    if args.action != "discover":
        allowed.update(("files", "language", "history", "run"))
    if args.action in ("plan", "start"):
        allowed.update(("limit", "minutes", "budget", "question_batches", "workflow_id", "overrides"))
    data = _json(args.options) if args.options else {}
    if data.keys() - allowed:
        raise ValueError("Unknown research options: " + ", ".join(sorted(data.keys() - allowed)))
    data.update({key:val for key,val in vars(args).items()
                 if key in allowed and (val is not None or key in ("limit","minutes","budget"))})
    data.setdefault("history", False)
    for flag in ("history", "parallel"):
        if flag in data and not isinstance(data[flag], bool):
            raise ValueError(f"{flag} must be a JSON boolean")
    if data.get("language", "en") not in ("zh","en"):
        raise ValueError("Language must be zh or en")
    reviewers = data.get("reviewers",[])
    if not isinstance(reviewers,list) or len(reviewers)>6:
        raise ValueError("Expected a list of up to six reviewers")
    for route in [data.get("author",{"id":"current"}), *reviewers]:
        if (not isinstance(route,dict) or set(route) - {"id","model"}
                or not isinstance(route.get("id"),str) or not route["id"].strip()
                or not isinstance(route.get("model",""),str)):
            raise ValueError("Choose saved profiles by id and optional model")
    for key in ("run","workflow_id","effort"):
        if key in data and not isinstance(data[key],str):
            raise ValueError(f"{key} must be a string")
    if "files" in data:
        if not isinstance(data["files"], list) or not all(isinstance(x,(str,Path)) for x in data["files"]):
            raise ValueError("Expected a list of files")
        # Only explicitly supplied --file paths can grant access outside the project.
        if args.files:
            data["files"] = data["source_references"] = [str((root/x).resolve(strict=True)) for x in args.files]
        else:
            data["source_references"] = []
    if args.action == "discover":
        opts = [f"--{k} {getattr(args,k)}" for k in ("through","batches","minutes") if getattr(args,k) is not None]
        opts.extend("--exclude-doi " + shlex.quote(x) for x in args.exclude_doi)
        question = " ".join(["/discover", *opts, shlex.quote(args.question)])
        scoping.parse_discovery(question)
    else:
        question = args.question.strip()
        if not question:
            raise ValueError("Enter a question")
    data["question"] = question
    return data


def run(args):
    root = Path.cwd().resolve()
    action = args.action
    if action == "list":
        return dict(**desktop.library(root), cycles=cycle.history(root,limit=None if args.all else 40),
                    drafts=pipeline.list_drafts(root,limit=sys.maxsize if args.all else 12))
    if action == "workflows":
        return desktop_workflow.templates({})
    if action == "save-workflow":
        doc = _json(args.file)
        return desktop_workflow.templates(dict(action="save", name=doc["name"], nodes=doc["nodes"], version=doc.get("version",1)))
    if action == "pipeline":
        return pipeline.catalog_payload(root)
    if action == "configure":
        pipeline.save_overrides(root, _json(args.file))
        return pipeline.load_overrides(root)
    if action == "sources":
        return desktop.material_catalog(root, [str(p.resolve(strict=True)) for p in args.paths])
    if action == "show":
        return _preview(pipeline.public_draft(pipeline.load_draft(root,args.draft_id),root))
    if action == "edit":
        return _preview(pipeline.update_draft_overrides(root,args.draft_id,_json(args.file)))
    if action == "discard":
        return pipeline.discard_draft(root,args.draft_id)

    session_id = getattr(args,"session",None)
    if action == "approve":
        session_id = pipeline.load_draft(root,args.draft_id)["session"]
    if hasattr(args,"id"):
        job = cycle.study(root,args.id)
        if action == "status":
            return job
        session_id = job["session"]
    events = {}
    def emit(kind, data):
        if kind in ("research_progress","research_plan_draft"):
            events[kind] = data
    s = Session(root,emit)
    if action == "limits":
        return cycle.set_job_limits(s,dict(vars(args),job_id=args.id))
    if action == "profiles":
        profiles = desktop_profiles._catalog(desktop_profiles._read(),s)
        return [{"id":key,"label":row.get("label",key),"model":row.get("model","")} for key,row in profiles.items()]
    if session_id is not None:
        if not re.fullmatch("[a-f0-9]{32}",session_id):
            raise ValueError("Invalid conversation ID")
        # Capture the stamp before reading. A concurrent save during the read
        # must not be treated as the revision this process actually loaded.
        stamp = link._checkpoint(root,session_id)
        if stamp is None:
            raise ValueError("Original conversation unavailable. Check archived conversations.")
        checkpoint.switch(s,root,session_id)
        s._link_version = (root,session_id,stamp)
        link.before_turn(s)
        if s.session_id != session_id:
            raise ValueError("The conversation is busy or changed. Refresh it before continuing.")
    previous = signal.signal(signal.SIGINT, lambda *_: s.cancel.set())
    try:
        desktop_profiles.DesktopProfiles(s,emit).restore()
        before = len(s.history)
        if action == "approve":
            cycle.approve_draft(s,dict(draft_id=args.draft_id,token=args.revision))
        elif action in ("resume","pause","cancel"):
            if not cycle.handle(s,"/research "+action,{"job_id":args.id}):
                raise ValueError("Study not available")
        else:
            data = _request(args,root)
            if action == "plan":
                return _preview(cycle.create_draft(s,data)["active_draft"])
            if action in ("outline","draft","review"):
                s.permission_policy.require("execute","research",approved=True)
                desktop.handle(s,dict(data,action=action,workspace=str(root),session=s.session_id),data["question"])
            else:
                message = data["question"] if action=="discover" else "/research "+data["question"]
                if cycle.intent(message,s.history) != "start":
                    raise ValueError("Use an explicit study action with its ID")
                cycle.handle(s,message,dict(data,plan_only=s.plan_mode))
        if "research_plan_draft" in events:
            return _preview(events["research_plan_draft"])
        if "research_progress" in events:
            return events["research_progress"]
        if action not in ("outline","draft","review"):
            reason = s.history[-1]["content"] if len(s.history)>before else "Study did not start"
            raise ValueError(reason)
        return dict(session=s.session_id, messages=s.history[before:])
    finally:
        signal.signal(signal.SIGINT,previous)
        link.publish(s,False)


def main(argv):
    p = parser()
    args = p.parse_args(argv)
    try:
        result = run(args)
    except (ValueError, OSError, KeyError, TypeError, RuntimeError) as exc:
        p.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if isinstance(result,dict) and result.get("state")=="failed":
        raise SystemExit(2)
