"""Discover and manage local, instruction-only SKILL.md files."""
import json
import os
from pathlib import Path
import re
from uuid import uuid4

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
_MAX = 128 * 1024


def user_root():
    from oggi.agents.llm.settings import config_path
    return config_path().parent / "skills"


def codex_root():
    from oggi.agents.agents.instructions import codex_home
    return codex_home() / "skills"


def _entries(root):
    for path in sorted(root.glob("*/SKILL.md")):
        if (_NAME.fullmatch(path.parent.name) and not path.parent.is_symlink()
                and not path.is_symlink() and path.is_file()):
            yield path.parent.name, path


def catalog():
    roots = [Path(__file__).with_name("skills"), user_root(), Path.home()/".config"/"oggi"/"skills"]
    roots.extend(Path(p).expanduser() for p in os.environ.get("OGGI_SKILLS_PATH", "").split(os.pathsep) if p)
    result = {}
    for root in roots:
        for name,path in _entries(root):
            result.setdefault(name,path)
    return result


def _read(path):
    from oggi.agents.agents.instructions import _PRIVATE
    if path.name != "SKILL.md" or path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError("请选择技能文件夹或 SKILL.md")
    with path.open("rb") as src:
        raw = src.read(_MAX+1)
    if not raw.strip() or len(raw)>_MAX or b"\0" in raw:
        raise ValueError("需要非空的 UTF-8 文本，最大 128 KB")
    text=raw.decode("utf-8-sig")
    if _PRIVATE.search(text):
        raise ValueError("说明中可能含凭据，请移除后再使用。")
    return text


def _metadata(path,text):
    lines=text.splitlines()
    fields={}
    if lines and lines[0].strip()=="---":
        for line in lines[1:]:
            if line.strip()=="---":
                break
            key,_,value=line.partition(":")
            if key in ("name","description"):
                fields[key]=value.strip().strip("'\"")
    name=fields.get("name") or path.parent.name
    if not _NAME.fullmatch(name) or name.endswith("."):
        raise ValueError("技能名请用字母、数字、点、短横线或下划线。")
    return name, fields.get("description","")[:280]


def install(source):
    path=Path(source).expanduser().absolute()
    if path.is_dir():
        path=path/"SKILL.md"
    text=_read(path)
    name,_=_metadata(path,text)
    root=user_root()
    folder=root/name
    target=folder/"SKILL.md"
    old=next((p for k,p in catalog().items() if k.casefold()==name.casefold()),None)
    if old:
        if old==target and _read(old)==text:
            return name
        raise ValueError("已有同名技能，请先移除旧版或改名。")
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if folder.is_symlink() or folder.exists():
        raise ValueError("同名目录已存在，未覆盖任何文件。")
    folder.mkdir(mode=0o700)
    try:
        with target.open("x",encoding="utf-8",newline="") as output:
            output.write(text)
    except Exception:
        if not target.exists():
            folder.rmdir()
        raise
    return name


def remove(name):
    root=user_root()
    path=catalog().get(name)
    if not path or path.parent.parent!=root or path.parent.is_symlink():
        raise ValueError("仅可移除本机安装的技能。")
    if any(f!=path for f in path.parent.iterdir()):
        raise ValueError("目录内还有其他文件，请先在文件管理器中检查。")
    # Move only the managed directory. Never touch the source installation.
    path.parent.rename(root/(".removed-"+uuid4().hex))


def local_text(name):
    entries = catalog()
    if name is None:
        return "Available skills: " + ", ".join(entries)
    if name not in entries:
        raise ValueError("Unknown skill: " + name)
    return _read(entries[name])[:24000]


def describe(name: str | None = None) -> str:
    """Only non-sensitive guidance may cross the model or MCP boundary."""
    from .skill_actions import profile, guidance
    if name and name in catalog():
        actions=profile(name)
        if actions:
            return guidance(actions)
    return local_text(name)


def invocation(message):
    """Resolve a user-authored invocation. Ignore model output and embedded examples."""
    message=message.strip()
    match=re.fullmatch(r"(?:/skill\s+|[@$]|/)([\w.-]+)(?:[\s，,：:]+(.*))?",message,re.S)
    if not match:
        match=re.fullmatch(r"(?:请|帮我|请帮我)?(?:使用|调用|用)\s*(?:技能\s*)?([a-zA-Z0-9_.-]+)(?:[\s，,：:]+(.*))?",message,re.S)
    if not match:
        return None
    name,task=match[1],(match[2] or "").strip()
    if name not in catalog():
        if message.startswith("/skill "):
            raise ValueError("未安装该技能，请在设置的插件与技能中安装。")
        return None
    if message.startswith("/"+name) and not message.startswith("/skill "):
        from oggi.agents.agents.conversation import COMMANDS
        if name in COMMANDS or name=="research":
            return None
    return name,task


def inventory():
    from .skill_actions import profile
    items=[]
    for name,path in catalog().items():
        kind="user" if path.parent.parent==user_root() else "builtin" if path.parent.parent==Path(__file__).with_name("skills") else "external"
        try:
            _,description=_metadata(path,_read(path))
            spec=profile(name)
            choices=[f"{target} {action}" for target,item in spec["targets"].items()
                     for action in item["actions"]] if spec else []
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            description="请检查技能说明和本地配置。"
            choices=[]
        items.append(dict(name=name,description=description,kind=kind,local=bool(choices),choices=choices))
    return sorted(items,key=lambda x:(x["kind"]!="user",x["name"]))


def manage(data):
    action=data.get("action","list")
    value=data.get("value","")
    result={}
    if action=="codex":
        result["candidates"]=[name for name,_ in _entries(codex_root())]
    elif action=="import":
        source=dict(_entries(codex_root())).get(value)
        if not source:
            raise ValueError("找不到本机 Codex 技能。")
        result["installed"]=install(source)
    elif action=="install":
        result["installed"]=install(value)
    elif action=="mcp":
        from .mcp_config import import_servers
        result["servers"]=import_servers(value)
    elif action=="remove":
        remove(value)
        result["removed"]=value
    elif action!="list":
        raise ValueError("Unknown skill action")
    return dict(result,items=inventory())


def discovery(limit=4096):
    """A bounded description index. Never include skill bodies or local connection data."""
    from oggi.agents.agents.instructions import _PRIVATE
    from .skill_actions import profile
    items = {}
    for name, path in sorted(catalog().items(),key=lambda pair:(pair[1].parent.parent!=user_root(),pair[0])):
        try:
            if profile(name):
                description="Local read-only server status and resource checks. Host selection and execution stay in oggi."
            else:
                with path.open("rb") as src:
                    head=src.read(4096).decode("utf-8-sig","ignore")
                if re.search(r"(?mi)^disable-model-invocation:\s*(true|yes|1)\s*$",head):
                    continue
                _, description=_metadata(path,head)
            if _PRIVATE.search(description) or _PRIVATE.search(name):
                continue
            description=description[:180]
            cost=len(json.dumps([name,description],ensure_ascii=False).encode())
            if cost<=limit:
                items[name]=description
                limit-=cost
        except (OSError,ValueError):
            continue
    return items
