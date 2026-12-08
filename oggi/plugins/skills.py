"""Discover bundled and user-installed SKILL.md instructions on demand."""
import os
from pathlib import Path


def catalog():
    bundled = Path(__file__).with_name("skills")
    roots = [bundled, Path.home()/".config"/"oggi"/"skills"]
    roots.extend(Path(p).expanduser() for p in os.environ.get("OGGI_SKILLS_PATH", "").split(os.pathsep) if p)
    result = {}
    for root in roots:
        for path in sorted(root.glob("*/SKILL.md")):
            result.setdefault(path.parent.name, path)
    return result


def describe(name: str | None = None) -> str:
    entries = catalog()
    if name is None:
        return "Available skills: " + ", ".join(entries)
    if name not in entries:
        raise ValueError("Unknown skill: " + name)
    with entries[name].open(encoding="utf-8") as src:
        return src.read(24000)
