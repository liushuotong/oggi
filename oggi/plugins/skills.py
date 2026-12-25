"""Discover and manage local SKILL.md packages without executing their scripts."""
import json
import os
from pathlib import Path
import re
import shutil
from uuid import uuid4

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}")
_MAX = 128 * 1024
_MAX_FILES = 2000
_MAX_PACKAGE_BYTES = 32 * 1024 * 1024
_RESOURCE_MAX = 64 * 1024
_RESOURCE_EXT = {".md", ".markdown", ".txt", ".json", ".csv", ".tsv", ".yaml", ".yml"}


def user_root():
    from oggi.agents.llm.settings import config_path
    return config_path().parent / "skills"


def codex_root():
    from oggi.agents.agents.instructions import codex_home
    return codex_home() / "skills"


def _entries(root):
    if not root.is_dir() or root.is_symlink():
        return
    for path in sorted(root.glob("*/SKILL.md")):
        if (_NAME.fullmatch(path.parent.name) and not path.parent.is_symlink()
                and not path.is_symlink() and path.is_file()):
            yield path.parent.name, path


def catalog():
    roots = [Path(__file__).with_name("skills"), user_root(), Path.home()/".config"/"oggi"/"skills"]
    roots.extend(Path(p).expanduser() for p in os.environ.get("OGGI_SKILLS_PATH", "").split(os.pathsep) if p)
    result = {}
    seen_roots = set()
    for root in roots:
        key = os.path.normcase(str(root.absolute()))
        if key in seen_roots:
            continue
        seen_roots.add(key)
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


def _unquote(value):
    value=value.strip()
    if len(value)>=2 and value[0]==value[-1]=='"':
        try:
            import json as _json
            return _json.loads(value)
        except ValueError:
            return value[1:-1]
    if len(value)>=2 and value[0]==value[-1]=="'":
        return value[1:-1].replace("''","'")
    if value.startswith("[") and value.endswith("]"):
        import csv
        inner=value[1:-1].strip()
        return next(csv.reader([inner]),[]) if inner else []
    if value.lower() in ("true","yes"):
        return True
    if value.lower() in ("false","no"):
        return False
    if " #" in value:
        value=value.split(" #",1)[0].rstrip()
    return value


def _frontmatter_fields(text):
    """Parse the YAML subset used by SKILL.md metadata without external packages."""
    lines=text.splitlines()
    if not lines or lines[0].strip()!="---":
        return {}
    fields={}
    i=1
    key_re=re.compile(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$")
    while i<len(lines):
        raw=lines[i]
        stripped=raw.strip()
        if stripped=="---":
            break
        if not stripped or stripped.startswith("#"):
            i+=1
            continue
        m=key_re.match(raw.lstrip())
        if not m:
            i+=1
            continue
        key,value=m.group(1),m.group(2).strip()
        indent=len(raw)-len(raw.lstrip())
        if value in ("|","|-",">",">-"):
            block=[]
            i+=1
            while i<len(lines):
                nxt=lines[i]
                nind=len(nxt)-len(nxt.lstrip())
                if nxt.strip() and nind<=indent:
                    break
                block.append(nxt[indent+2:] if len(nxt)>=indent+2 else nxt.strip())
                i+=1
            text_block="\n".join(block) if value.startswith("|") else " ".join(x.strip() for x in block if x.strip())
            fields[key]=text_block.strip()
            continue
        if value=="":
            items=[]
            j=i+1
            while j<len(lines):
                nxt=lines[j]
                nind=len(nxt)-len(nxt.lstrip())
                ns=nxt.strip()
                if ns and nind<=indent:
                    break
                if ns.startswith("- "):
                    items.append(_unquote(ns[2:]))
                j+=1
            if items:
                fields[key]=items
                i=j
                continue
            fields[key]=""
            i+=1
            continue
        fields[key]=_unquote(value)
        i+=1
    return fields


def metadata_fields(path,text):
    fields=_frontmatter_fields(text)
    name=fields.get("name") or path.parent.name
    if not isinstance(name,str) or not _NAME.fullmatch(name) or name.endswith("."):
        raise ValueError("技能名请用字母、数字、点、短横线或下划线。")
    desc=fields.get("description","")
    if desc is None or desc is False:
        desc=""
    if not isinstance(desc,str):
        desc=str(desc)
    when=fields.get("whenToUse") or fields.get("when-to-use") or fields.get("when_to_use") or ""
    if not isinstance(when,str):
        when=str(when)
    args=fields.get("arguments") or []
    if isinstance(args,str):
        args=args.split()
    if not isinstance(args,list):
        args=[]
    args=[a for a in (str(x).strip() for x in args) if a and not a.isdigit()][:32]
    disable=fields.get("disable-model-invocation",fields.get("disable_model_invocation",False))
    return {
        "name":name,"description":desc[:1000],"when_to_use":when[:500],
        "arguments":args,
        "disable_model_invocation":disable is True or str(disable).lower()=="true",
        "autoinvoke":fields.get("autoinvoke") is not False,
    }


def _metadata(path,text):
    fields=metadata_fields(path,text)
    return fields["name"],fields["description"][:280]


def _package_files(root):
    """Return {relative_posix: absolute_path} for a regular-file-only skill tree."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError("技能目录无效或包含符号链接。")
    files = {}
    total = 0
    for current, dirs, names in os.walk(root, followlinks=False):
        base = Path(current)
        for d in list(dirs):
            p = base / d
            if p.is_symlink():
                raise ValueError("技能包内不能包含符号链接目录：" + d)
        for name in sorted(names):
            p = base / name
            if p.is_symlink():
                raise ValueError("技能包内不能包含符号链接文件：" + name)
            if not p.is_file():
                raise ValueError("技能包内只能包含普通文件：" + name)
            rel = p.relative_to(root).as_posix()
            size = p.stat().st_size
            total += size
            if total > _MAX_PACKAGE_BYTES:
                raise ValueError("技能包总大小不能超过 32 MB。")
            files[rel] = p
            if len(files) > _MAX_FILES:
                raise ValueError("技能包文件数量不能超过 2000。")
    return files


def _same_tree(source_files, target_files):
    if set(source_files) != set(target_files):
        return False
    for rel, src in source_files.items():
        dst = target_files[rel]
        if src.stat().st_size != dst.stat().st_size or src.read_bytes() != dst.read_bytes():
            return False
    return True


def install(source):
    path=Path(source).expanduser().absolute()
    if path.is_dir():
        source_dir=path
        skill_md=path/"SKILL.md"
        files=_package_files(source_dir)
        if "SKILL.md" not in files:
            raise ValueError("文件夹中没有 SKILL.md。")
    else:
        skill_md=path
        source_dir=path.parent
        files={"SKILL.md":skill_md}
    text=_read(skill_md)
    name,_=_metadata(skill_md,text)
    from oggi.agents.agents.instructions import _PRIVATE
    for rel,p in files.items():
        if p.suffix.lower() in _RESOURCE_EXT|{".py",".sh",".js",".mjs",".toml",".html",".xml"} and p.stat().st_size<=_MAX:
            body=p.read_bytes().decode("utf-8-sig","ignore")
            if _PRIVATE.search(body):
                raise ValueError("技能包文件中可能含有凭据：" + rel)
    root=user_root()
    folder=root/name
    target=folder/"SKILL.md"
    old=next((p for k,p in catalog().items() if k.casefold()==name.casefold()),None)
    if old:
        target_files=_package_files(folder) if old==target and folder.is_dir() and not folder.is_symlink() else {}
        if old==target and target_files and _same_tree(files,target_files):
            return name
        raise ValueError("已有同名技能，请先移除旧版或改名。")
    root.mkdir(mode=0o700,parents=True,exist_ok=True)
    if folder.is_symlink() or folder.exists():
        raise ValueError("同名目录已存在，未覆盖任何文件。")
    staging=root/(".installing-"+uuid4().hex)
    try:
        staging.mkdir(mode=0o700)
        for rel in sorted(files):
            dest=staging/rel
            dest.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with dest.open("xb") as out:
                out.write(files[rel].read_bytes())
        staging.rename(folder)
    except Exception:
        shutil.rmtree(staging,ignore_errors=True)
        raise
    return name


def remove(name):
    root=user_root()
    path=catalog().get(name)
    if not path or path.parent.parent!=root or path.parent.is_symlink():
        raise ValueError("仅可移除本机安装的技能。")
    # Move the whole managed package aside; never touch the original source tree.
    path.parent.rename(root/(".removed-"+uuid4().hex))


def local_text(name):
    entries = catalog()
    if name is None:
        return "Available skills: " + ", ".join(entries)
    if name not in entries:
        raise ValueError("Unknown skill: " + name)
    return _read(entries[name])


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
        items.append(dict(name=name,description=description,kind=kind,local=bool(choices),choices=choices,
                          resources=len(resource_files(path.parent))))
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
    elif action in ("mcp_list", "mcp_enable", "mcp_disable", "mcp_remove"):
        from . import mcp_config
        if action == "mcp_enable":
            mcp_config.set_server_enabled(value, True)
        elif action == "mcp_disable":
            mcp_config.set_server_enabled(value, False)
        elif action == "mcp_remove":
            mcp_config.remove_server(value)
        result["mcp"] = mcp_config.all_servers()
        result["mcpAction"] = action
        result["mcpTarget"] = value
    elif action=="remove":
        remove(value)
        result["removed"]=value
    elif action!="list":
        raise ValueError("Unknown skill action")
    return dict(result,items=inventory())


def body(text):
    """Return the Markdown body of SKILL.md without YAML frontmatter."""
    lines=text.splitlines()
    if lines and lines[0].strip()=="---":
        for i in range(1,len(lines)):
            if lines[i].strip()=="---":
                return "\n".join(lines[i+1:]).strip()
    return text.strip()


def resource_files(root, limit=80):
    """List readable text references/assets without following symlinks."""
    root=Path(root)
    if root.is_symlink() or not root.is_dir():
        return []
    found=[]
    for folder in ("references","assets"):
        base=root/folder
        if not base.is_dir() or base.is_symlink():
            continue
        for current,dirs,names in os.walk(base,followlinks=False):
            dirs[:]=sorted(d for d in dirs if not (Path(current)/d).is_symlink() and not d.startswith("."))
            for name in sorted(names):
                p=Path(current)/name
                if (p.is_symlink() or not p.is_file() or p.suffix.lower() not in _RESOURCE_EXT
                        or name.startswith(".")):
                    continue
                size=p.stat().st_size
                if size<=_RESOURCE_MAX:
                    found.append(dict(path=p.relative_to(root).as_posix(),bytes=size))
                if len(found)>=limit:
                    return sorted(found,key=lambda x:x["path"])
    return sorted(found,key=lambda x:x["path"])


def read_resource(root, rel):
    """Read one text resource inside a skill directory after containment checks."""
    from oggi.agents.agents.instructions import _PRIVATE
    if not isinstance(rel,str) or not rel.strip() or "\0" in rel or len(rel)>240:
        raise ValueError("无效的参考文件路径")
    rel_path=Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts:
        raise ValueError("参考文件必须使用技能目录内的相对路径")
    root=Path(root).resolve()
    candidate=root/rel_path
    try:
        resolved=candidate.resolve(strict=True)
    except OSError:
        raise ValueError("技能参考文件不存在：" + rel) from None
    if not resolved.is_relative_to(root) or resolved==root/"SKILL.md":
        raise ValueError("参考文件超出技能目录：" + rel)
    cursor=candidate
    while cursor!=root and cursor!=cursor.parent:
        if cursor.is_symlink():
            raise ValueError("参考文件路径不能包含符号链接：" + rel)
        cursor=cursor.parent
    if (not resolved.is_file() or resolved.suffix.lower() not in _RESOURCE_EXT
            or resolved.stat().st_size>_RESOURCE_MAX):
        raise ValueError("参考文件类型不支持或超过 64 KB：" + rel)
    raw=resolved.read_bytes()
    if b"\0" in raw:
        raise ValueError("参考文件不是纯文本：" + rel)
    text=raw.decode("utf-8-sig")
    if _PRIVATE.search(text):
        raise ValueError("参考文件可能含有凭据，已阻止发送：" + rel)
    return text


def find(ref, workspace=None):
    """Resolve a skill name (managed, Codex or project) or an explicit folder/SKILL.md path."""
    if not isinstance(ref,str) or not ref.strip() or "\0" in ref or len(ref.strip())>500:
        raise ValueError("无效的技能名称或路径")
    value=ref.strip()
    entries=catalog()
    if value in entries:
        return entries[value]
    lowered=value.casefold()
    matches=[p for k,p in entries.items() if k.casefold()==lowered]
    if len(matches)==1:
        return matches[0]
    if _NAME.fullmatch(value) and not value.endswith("."):
        roots=[codex_root(), Path.home()/".agents"/"skills"]
        if workspace:
            ws=Path(workspace).resolve()
            roots.extend([ws/".agents"/"skills", ws/".codex"/"skills", ws/".claude"/"skills"])
        for base in roots:
            candidate=base/value/"SKILL.md"
            try:
                resolved=candidate.resolve(strict=True)
                home_base=base.resolve()
                if resolved.is_relative_to(home_base):
                    _read(resolved)
                    return resolved
            except (OSError,ValueError):
                continue
    p=Path(value).expanduser()
    if not p.is_absolute() and workspace:
        p=Path(workspace)/p
    if p.is_dir():
        p=p/"SKILL.md"
    try:
        resolved=p.resolve(strict=True)
    except OSError:
        raise ValueError(f"未找到技能：{value}。请从已安装技能中选择，或填写技能文件夹 / SKILL.md 路径。") from None
    _read(resolved)
    return resolved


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
