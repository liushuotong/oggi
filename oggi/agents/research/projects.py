"""Operator-registered asynchronous projects using the same journal as ordinary runs."""

import json
import sys
from pathlib import Path

from . import Engine, Stage, Workflow
from .auto import settings
from .engine import require
from .integrity import digest


def definitions(path):
    path = Path(path).resolve()
    items = json.loads(path.read_text())
    require(isinstance(items, dict), "Expected a project map")
    return {
        k: {
            **v,
            "config": str((path.parent / v["config"]).resolve(strict=True)),
            "manifest": str((path.parent / v["manifest"]).resolve(strict=True)),
        }
        for k, v in items.items()
    }


def begin(engine, path, name, request_id):

    item = definitions(path)[name]
    kind = item["kind"]
    require(kind in ("repository", "suite", "paper"), "Unknown project type")
    flow = Workflow(
        "operator-project-v1", (Stage(kind, "Execute an approved manifest.", ("outcome",)),)
    )
    scoped = Engine(engine.path.parent, flow)
    state = scoped.research_create(
        item["question"],
        request_id,
        inputs={
            "execution": "managed",
            "project": name,
            "native": True,
            "configuration": digest(item),
            "settings": digest(json.loads(Path(item["config"]).read_text())),
            "manifest": digest(json.loads(Path(item["manifest"]).read_text())),
        },
    )
    return state


def adapter(path, home, job):
    return {
        job["stage"]: dict(
            agent="operator-" + job["stage"],
            timeout=7200,
            env_vars=[
                "USER",
                "HOME",
                "XDG_CONFIG_HOME",
                "DOCKER_HOST",
                "DOCKER_CONFIG",
            ],
            argv=["{python}", "-m", "oggi.agents.research.projects", str(path), str(home)],
        )
    }


def execute(packet, path, home):
    item = definitions(path)[packet["inputs"]["project"]]
    require(digest(item) == packet["inputs"]["configuration"], "Project definition changed")
    file = Path(item["manifest"])
    require(
        digest(json.loads(file.read_text())) == packet["inputs"]["manifest"], "Manifest changed"
    )
    require(digest(json.loads(Path(item["config"]).read_text())) == packet["inputs"]["settings"],
            "Project settings changed")
    config = settings(item["config"])
    if item["kind"] == "repository":
        from .repository import develop

        dest = Path(home) / "candidates" / packet["run_id"] / str(packet["attempts"])
        result = develop(file, config, dest)
    else:
        from .benchmark import campaign
        from .paper import publish

        result = (
            campaign(file.parent, config)
            if item["kind"] == "suite"
            else publish(file.parent, config)
        )
        result["paper"] = (file.parent / "paper" / "paper.md").read_text()
    return {"result": {"outcome": result}, "action": "advance"}


if __name__ == "__main__":
    print(json.dumps(execute(json.load(sys.stdin), sys.argv[1], sys.argv[2])))
