"""Optional local shortcuts. Only an explicit user message can start a read-only check."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import time

from . import skills

# A SKILL.md cannot define an executable, argument list or shell command.
_UNIX={"状态":"hostname && uptime","负载":"uptime","磁盘":"df -h .",
       "内存":"free -h","队列":'squeue -u "$USER"',"作业":'sacct -X --starttime today --format=JobID,State,Elapsed'}
_WINDOWS={"状态":"hostname","磁盘":"powershell -NoProfile -Command Get-PSDrive -PSProvider FileSystem"}


def profile(name):
    if not skills._NAME.fullmatch(name):
        return None
    path=skills.user_root().parent/"skill-actions"/(name+".json")
    if not path.is_file():
        return None
    if path.is_symlink() or path.stat().st_size>32768:
        raise ValueError("请检查本机技能快捷操作配置。")
    return json.loads(path.read_text(encoding="utf-8"))


def guidance(spec):
    return ("oggi itself can run these read-only checks directly in this project chat. "
            "No separate app or external agent is needed. Only the local dispatcher handles requests, "
            "never generate a shell command or claim execution without a result. "
            "For a request outside these checks explain the relevant limitation.\n" + help_text(spec))


def help_text(spec):
    return "\n".join(f"- {name}　{' / '.join(target['actions'])}" for name,target in spec["targets"].items())


def _argv(target,action):
    if action not in target["actions"]:
        raise ValueError("该机器未配置此操作。")
    kind=target["type"]
    command=(_WINDOWS if kind=="windows" else _UNIX)[action]
    if kind=="hpc":
        return [str(Path.home()/".local/bin/westlake-hpc"),command]
    if kind not in ("ssh","windows"):
        raise ValueError("不支持的连接类型。")
    def host(name):
        if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.@-]*",name):
            raise ValueError("无效的主机配置。")
        return name
    exe="/usr/bin/ssh" if os.name=="posix" else "ssh.exe"
    argv=[exe,"-T","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes",
          "-o","ConnectTimeout=10","-o","ClearAllForwardings=yes","-o","ForwardAgent=no"]
    if target.get("jump"):
        argv.extend(["-J",host(target["jump"])])
    if "port" in target:
        port=int(target["port"])
        if not 0<port<65536:
            raise ValueError("无效的连接端口。")
        argv.extend(["-p",str(port)])
    return [*argv,host(target["host"]),command]


def _check(argv,cancel):
    from oggi.agents.execution.executor import safe_detail
    if cancel.is_set():
        raise InterruptedError("已取消")
    with subprocess.Popen(argv,cwd=Path.home(),stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                          start_new_session=os.name=="posix") as proc:
        deadline=time.monotonic()+35
        try:
            while not cancel.is_set():
                if time.monotonic()>deadline:
                    raise TimeoutError("连接超时，未重试。")
                try:
                    out,errors=proc.communicate(timeout=.25)
                    break
                except subprocess.TimeoutExpired:
                    pass
            else:
                raise InterruptedError("已取消")
        finally:
            if proc.poll() is None:
                try:
                    if os.name=="posix":
                        os.killpg(proc.pid,signal.SIGKILL)
                    else:
                        proc.kill()
                except ProcessLookupError:
                    pass
                proc.wait()
        if proc.returncode:
            # Never print SSH stderr: it can contain private hosts and paths.
            message=errors.decode("utf-8","replace").lower()
            for token,reason in (("host key verification failed","主机密钥校验失败"),
                                 ("remote host identification has changed","主机密钥发生变化，已停止"),
                                 ("permission denied","身份验证失败"),
                                 ("could not resolve","无法解析主机名"),
                                 ("connection refused","服务器拒绝连接"),
                                 ("timed out","连接超时"),
                                 ("no route to host","网络不可达")):
                if token in message:
                    raise ValueError(reason+"，未重试。")
            raise ValueError("检查失败，请核对本机登录状态、主机密钥和网络，未重试。")
        return safe_detail(out.decode("utf-8","replace"),8192) or "无返回记录"


# Match intent and target independently, never interpolate the user text into a command.
_SIGNALS = {
    "状态": r"连接|连通|连得上|能连上|连一下|连上|登录|登陆|在线|状态|可达|通不通|能不能连|能否连|连不连得上|连不上|能登上|登一下|通吗|通不|\b(?:status|connect(?:ivity)?|login|reachable|online)\b",
    "内存": r"内存|\b(?:memory|ram)\b",
    "负载": r"负载|负荷|CPU占用|CPU 使用|\b(?:load|uptime)\b",
    "磁盘": r"硬盘|磁盘|剩余空间|存储空间|\b(?:disk|storage)\b",
    "队列": r"队列|排队|\b(?:queue|squeue)\b",
    "作业": r"作业|\b(?:jobs?|sacct)\b",
}
_NEGATIVE = re.compile(
    r"别|不(?:要|用|许|准|需|必|想|再|连接|登录|执行|操作|检查|联网|访问)|禁止|取消|停止|无需|暂缓|"
    r"假装|举个|是否应该|不方便|没让|没叫|仅分析|只分析|描述|记录显示|不允许|不需要|不去|不打算|不希望|先不|禁止|取消|取消掉|拒绝|命令|例子|脚本|写法|方法|教程|原理|意思|告诉我怎么|能做什么|上一次|之前|刚才|为什么|啥意思|"
    r"\b(?:command|script|syntax|without|instead|would|could have|did you|previous|explanation)\b|"
    r"怎么|如何|为什么|为啥|解释|举例|示例|假如|假设|如果|模拟|只(?:想|给|说|要|写|看方案)|计划|"
    r"\b(?:not|don.t|never|avoid|example|explain|why|how|dry[ -]?run|plan|simulate|if)\b",re.I)
_DANGEROUS = re.compile(
    r"""[;&|$`<>\n\r'"“”‘’\\/]|删除|清理|杀掉|重启|关机|提交|下载|上传|传输|写入|修改|更改|安装|"""
    r"\b(?:rm|sudo|kill|reboot|submit|shutdown|delete|install|copy|upload|download)\b",re.I)
_REQUEST = re.compile(
    r"帮我|给我|试|检查|查询|查看|看看|看下|看一下|连接|连一下|测试|登录|登陆|能否连|能不能连|"
    r"\b(?:check|connect|test|show|inspect|try|login)\b",re.I)
_FOLLOW = re.compile(r"(?:请|那|你|现在|帮我|再|就|可以|直接)*(?:试试|试一下|尝试一下|试一试|重试|再试|测试一下|连接一下|执行检查|try again|retry)[吧。！! ]*",re.I)
_MODE_NOTE = re.compile(r"(?:我|现在|已经|刚才|刚刚|已|现|就|你)*(?:退出|推出|关闭)了?(?:规划|计划)模式了?[。！! ]*")


def _profiles():
    folder=skills.user_root().parent/"skill-actions"
    if not folder.is_dir():
        return
    installed=skills.catalog()
    for file in sorted(folder.glob("*.json")):
        if file.stem in installed:
            try:
                spec=profile(file.stem)
                if spec and isinstance(spec.get("targets"),dict):
                    yield file.stem,spec
            except (ValueError, OSError, AttributeError):
                continue


def _targets(text,spec):
    matches=[]
    for name,target in spec["targets"].items():
        for alias in [name,*target.get("aliases",[])]:
            token=r"(?<![a-zA-Z0-9_.@-])"+re.escape(alias)+r"(?![a-zA-Z0-9_@-]|\.[a-zA-Z0-9])"
            if re.search(token,text,re.I):
                matches.append(name)
                break
    return matches


def _action(text):
    signals=[k for k,pattern in _SIGNALS.items() if re.search(pattern,text,re.I)]
    if "队列" in signals and "作业" in signals and "作业队列" in text:
        signals.remove("作业")
    if len(signals)>1 and "状态" in signals:
        signals.remove("状态")
    if len(signals)==1:
        return signals[0]
    if not signals and re.search(r"(?<![a-zA-Z])ssh(?![a-zA-Z])",text,re.I) and _REQUEST.search(text):
        return "状态"
    return None


def _matched(name,task):
    spec=profile(name)
    if not spec:
        return None
    labels=_targets(task,spec)
    action=_action(task)
    if len(labels)!=1 or not action or action not in spec["targets"][labels[0]]["actions"]:
        return None
    return name,labels[0],action


def _recent(session):
    """Only a user-authored request can supply the target of a short follow-up."""
    previous=getattr(session,"last_local_check",None)
    if previous and previous[0]==(session.session_id,str(session.workspace),len(session.history)):
        return previous[1]
    users=[m["content"] for m in session.history[-6:] if m["role"]=="user"]
    for text in reversed(users):
        if _MODE_NOTE.fullmatch(text.strip()) or text.strip()=="/plan off":
            continue
        selected=skills.invocation(text)
        if selected and not _NEGATIVE.search(selected[1]) and not _DANGEROUS.search(selected[1]):
            return _matched(*selected)
        break
    return None


def invocation(session,message):
    """One resolver for the desktop, multi-model panel, research queue and TUI."""
    explicit=skills.invocation(message)
    if explicit:
        return explicit
    text=message.strip()
    if not text or text.startswith(("/","@","$")) or len(text)>240:
        return None
    if getattr(session,"local_checks",None) and re.fullmatch(
            r"(?:上次|刚才|刚刚|刚才的)(?:检查|测试|连接)?(?:结果|成功了吗|连上了吗|怎么样|结果如何)[？?。 ]*",text):
        return session.local_checks[-1]["name"],"上次检查结果"
    if _FOLLOW.fullmatch(text) or _MODE_NOTE.fullmatch(text) or re.fullmatch(
            r"(?:那|再|也|看看|看下|查看|检查|查一下|还有|\s)*(?:负载|内存|磁盘|队列|作业|状态)(?:呢|如何|怎么样|[？?。\s])*",text):
        previous=_recent(session)
        if previous and previous[0] in skills.catalog():
            name,label,verb=previous
            if _MODE_NOTE.fullmatch(text):
                return name,text
            return name,label+" "+(_action(text) or verb)
    if _DANGEROUS.search(text) or _NEGATIVE.search(text):
        return None
    if not (_REQUEST.search(text) or _action(text)):
        return None
    found=[]
    for name,spec in _profiles():
        labels=_targets(text,spec)
        if labels and (_action(text) or _REQUEST.search(text) and re.search("ssh|登录|连接|负载|内存|磁盘|队列|作业",text,re.I)):
            if _REQUEST.search(text) or len(text)<=24:
                found.append((name,text))
    return found[0] if len(found)==1 else None


def available(message,selected=None):
    """Publish literal choices for ambiguous tasks. No host addresses or commands."""
    # Showing a choice does not grant permission to execute it. A constraint
    # on a different operation must not hide all read-only capabilities.
    if message.startswith("/") and not selected:
        return []
    choices=[]
    for name,spec in _profiles():
        if selected and selected!=name:
            continue
        labels=_targets(message,spec)
        if not labels and selected==name:
            labels=list(spec["targets"])
        for label in labels:
            for verb in spec["targets"][label]["actions"]:
                choices.append(dict(target=label,action=verb,message=f"@{name} {label} {verb}"))
    return choices


def _offer(session,name,labels,spec,reason,verb=None):
    choices=[dict(target=label,action=action,message=f"@{name} {label} {action}")
             for label in labels for action in spec["targets"][label]["actions"]
             if not verb or action==verb]
    session.notice(reason)
    if getattr(session,"desktop_activity",False):
        session.emit("skill_choices",dict(session=session.session_id,choices=choices))
    else:
        session.notice("\n".join(c["message"] for c in choices))


def local(session,name,task):
    spec=profile(name)
    if not spec:
        return False
    targets=spec["targets"]
    if task=="上次检查结果" and getattr(session,"local_checks",None):
        item=session.local_checks[-1]
        session.notice(f"{item['time']} · {item['label']} · {item['action']} · {item['status']}")
        return True
    if not task or task.lower() in ("帮助","help","列表"):
        session.last_local_check=None
        _offer(session,name,list(targets),spec,"可用的只读检查\n\n"+help_text(spec))
        return True
    if _MODE_NOTE.fullmatch(task):
        previous=_recent(session)
        if previous and previous[0]==name and previous[1] in targets:
            _offer(session,name,[previous[1]],spec,"已退出规划模式，选择下方操作即可检查。" if not session.plan_mode
                   else "仍在规划模式，退出后可执行检查。",previous[2])
            return True
    if _NEGATIVE.search(task) or _DANGEROUS.search(task):
        session.last_local_check=None
        return False
    labels=_targets(task,spec)
    chosen=_matched(name,task)
    if not chosen:
        if _action(task) or (labels and re.search(r"试|检查|登录|测试|ssh|连",task,re.I)) or task.strip() in labels:
            session.last_local_check=None
            _offer(session,name,labels or list(targets),spec,"请选择一台主机和一项检查，尚未连接。")
            return True
        return False
    _,label,verb=chosen
    session.last_local_check=((session.session_id,str(session.workspace),len(session.history)),chosen)
    if session.plan_mode:
        _offer(session,name,[label],spec,f"已识别 {label} · {verb}。当前处于规划模式，尚未连接。",verb)
        return True
    argv=_argv(targets[label],verb)
    title=f"{label} · {verb}"
    session.emit("progress_delta",{"message":f"正在检查 {title}"})
    started=time.monotonic()
    output=""
    try:
        output=_check(argv,session.cancel)
    except InterruptedError:
        status="已取消"
    except (OSError,ValueError) as exc:
        status=str(exc) if isinstance(exc,(ValueError,TimeoutError)) else "无法启动本机连接工具。"
    else:
        status="连接成功"
    summary=f"{title} · {status}"
    if getattr(session,"desktop_activity",False):
        from ..agents.agents import checkpoint
        from datetime import datetime,timezone,timedelta
        stamp=datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
        session.local_checks.append(dict(after=len(session.history),name=name,label=label,action=verb,
            status=status,elapsed_ms=round(1000*(time.monotonic()-started)),time=stamp))
        session.local_checks=session.local_checks[-100:]
        checkpoint.autosave(session)
    if output:
        summary+="\n\n```text\n"+output.replace("```","")[:8192]+"\n```"
    session.notice(summary)
    return True
