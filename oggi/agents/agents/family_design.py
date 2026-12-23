"""Discuss one gene-family design without invoking the planner or executor."""
import json
import re
from graphlib import CycleError, TopologicalSorter

from ..llm import provider
from ..llm.context import ToolReply
from .instructions import guidance


_FIELDS = {"reply", "goal", "family", "species", "inputs", "questions", "nodes"}
_NODE = {"id", "title", "detail", "parents"}
_PROMPT = """You are oggi's gene-family study designer. Use the language of this turn.
Revise the previous design only where requested. Resolve follow-ups using the prior
questions and explicit discussion. Give a concise, useful response, not an inventory.
Use only data stated in the discussion. Never claim a search, file inspection, result
or analysis took place. Never invoke tools, approve execution, or generate commands.
Propose a testable question, relevant controls, confounders and discriminating evidence
where appropriate. Distinguish individual gene copies, ancestral copies, families and
species. Distinguish missing annotations from loss. Include only relevant analysis steps.
Species selection is optional. Ask about taxa only if a specific comparison requires them.
Ask focused questions about missing decisions. Proposals for additional taxa or files
belong in questions, not confirmed fields. Respect explicit exclusions and replacements.
Return a single JSON object with exactly these fields:
{"reply":"response","goal":"scientific goal","family":"family name","species":["taxon"],
"inputs":["input"],"questions":["question"],"nodes":[{"id":"n1","title":"step",
"detail":"purpose, evidence and checks","parents":[]}]}
Copy each confirmed family name, taxon and input verbatim from this message or the
corresponding previous field. Unknowns are empty strings or arrays. Nodes are editable
research-design descriptions, never commands. Use unique ASCII IDs and a directed
acyclic graph of prerequisites. Include at least one relevant node, at most 32.
If the provider requires an action, use reply with the complete JSON in text."""


def _text(value, limit, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or "\x00" in value or (
            not empty and not value.strip()):
        raise ValueError("Invalid or oversized family design text.")
    return value.strip()


def _strings(values, maximum, length):
    if not isinstance(values, list) or len(values) > maximum:
        raise ValueError("Invalid family design list.")
    return list(dict.fromkeys(_text(value, length) for value in values))


def validate(data):
    """Validate the whole design, including all edges, before replacing prior state."""
    if not isinstance(data, dict) or set(data) != _FIELDS:
        raise ValueError("Expected one complete family design.")
    result = {"reply": _text(data["reply"], 5000), "goal": _text(data["goal"], 2000, empty=True),
              "family": _text(data["family"], 160, empty=True),
              "species": _strings(data["species"], 500, 160),
              "inputs": _strings(data["inputs"], 128, 1024),
              "questions": _strings(data["questions"], 16, 512)}
    nodes = data["nodes"]
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 32:
        raise ValueError("Expected 1–32 design nodes.")
    by_id = {}
    for node in nodes:
        if not isinstance(node, dict) or set(node) != _NODE:
            raise ValueError("Unexpected node fields. Only design descriptions are allowed.")
        key = _text(node["id"], 64)
        if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key in by_id:
            raise ValueError("Invalid or duplicate design node ID.")
        by_id[key] = {"id": key, "title": _text(node["title"], 160),
                      "detail": _text(node["detail"], 1500),
                      "parents": _strings(node["parents"], 32, 64)}
    graph = {key: node["parents"] for key, node in by_id.items()}
    if any(parent not in graph for parents in graph.values() for parent in parents):
        raise ValueError("Unknown design prerequisite.")
    try:
        result["nodes"] = [by_id[key] for key in TopologicalSorter(graph).static_order()]
    except CycleError:
        raise ValueError("Circular dependency in family design.") from None
    if len(json.dumps(result, ensure_ascii=False)) > 24000:
        raise ValueError("The design is too large. Shorten the discussion.")
    return result


def _decode(raw):
    if isinstance(raw, ToolReply) or not isinstance(raw, str) or len(raw) > 150000:
        raise ValueError("Expected design text only.")
    data = json.loads(provider.unwrap_json(raw))
    if isinstance(data, dict) and set(data) == {"action", "text"} and data["action"] == "reply":
        data = json.loads(provider.unwrap_json(_text(data["text"], 150000)))
    return validate(data)


_FAMILY = r"[A-Za-z0-9][A-Za-z0-9_+./-]{0,79}"
_PATH = re.compile(
    r"""(?:"([^"\n]+)"|'([^'\n]+)'|((?:[A-Za-z]:[\\/])?[^\s,，、;；。：:"'()（）]+))""")
_FILE = re.compile(r"\.(?:fa|faa|fna|fasta|pep|cds|gff3?|gtf|hmm|tsv|csv|bed|nwk|treefile|txt)(?:\.gz)?$", re.I)
_SPECIES = re.compile(
    r"(?:物种(?:列表)?\s*(?:[：:]|包括|是|为|改成|改为)?|"
    r"\b(?:species|taxa)\s*(?:[:=]|include|are|to)|"
    r"\b(?:add|include|remove|exclude|drop)\s+|添加|加入|新增|删除|去掉|移除|排除|只保留)"
    r"\s*([^;；。\n!?！？]+)", re.I)
_SPLIT = re.compile(r"\s*(?:[,，、]|以及|和|与|及|\band\b)\s*", re.I)


def _local(message, old):
    zh = bool(re.search(r"[\u3400-\u9fff]", message)) and not re.match(
        r"(?:add|include|remove|exclude|study|compare|family|species|drop|goal)\b", message, re.I)

    def tr(cn, en):
        return cn if zh else en

    family = old.get("family", "")
    species = list(old.get("species", []))
    inputs = list(old.get("inputs", []))
    goal = old.get("goal", "")
    for clause in re.split(r"[;；。\n!?！？]+", message):
        clause = clause.strip().rstrip(".")
        if not clause:
            continue
        match = re.search(r"(?:家族(?:名称)?|family)\s*(?:[：:=]|为|是|改为|改成|is\b|to\b)\s*("+_FAMILY+")", clause, re.I)
        if not match:
            match = re.search(r"("+_FAMILY+r")\s*(?:基因)?家族|("+_FAMILY+r")\s+(?:gene\s+)?family\b", clause, re.I)
        if match:
            family = next(value for value in match.groups() if value)
        goal_match = re.search(r"(?:目标|科学问题|goal|question)\s*(?:[：:=]|是|为|改为|is\b)\s*(.+)", clause, re.I)
        if goal_match:
            goal = goal_match[1]
        removing = re.search(r"删除|去掉|移除|排除|\b(?:remove|exclude|drop)\b", clause, re.I)
        files = [token for tokens in _PATH.findall(clause) for token in tokens if _FILE.search(token)]
        if files:
            if removing:
                inputs = [value for value in inputs if value not in files]
            else:
                inputs.extend(files)
        taxa = _SPECIES.search(clause)
        if not taxa and match:
            taxa = re.search(r"\b(?:in|across|among)\s+(.+)$|(?:研究|比较|分析)(.+?)(?:中的|中|的)\s*"+re.escape(family), clause, re.I)
        if taxa:
            names = next(v for v in taxa.groups() if v)
            names = re.sub(r"^(?:物种|species\b|taxa\b)\s*[：:]?\s*", "", names, flags=re.I)
            names = re.split(r"(?:，|,)\s*(?:家族|输入|目标|family|inputs?|goal)\s*[：:=]", names, flags=re.I)[0]
            values = [v.strip() for v in _SPLIT.split(names) if v.strip() and not _FILE.search(v.strip())]
            if removing:
                species = [v for v in species if v.casefold() not in {x.casefold() for x in values}]
            elif re.search(r"只保留|改为|改成|replace|only", clause, re.I):
                species = values
            else:
                species.extend(values)
    if not goal and not old and not re.match(r"^(?:物种|家族|输入|species|family|inputs?)\s*[：:]", message, re.I):
        goal = message[:2000]
    questions = []
    if not family:
        questions.append(tr("目标基因家族是什么？", "Which gene family should we study?"))
    if not inputs:
        questions.append(tr("有哪些序列、注释和参考成员可用？", "Which sequences, annotations and reference members are available?"))
    if not goal:
        questions.append(tr("想检验什么科学问题？", "Which biological question should the study test?"))
    nodes = [
        {"id": "inputs", "title": tr("核对取样和注释", "Review sampling and annotations"),
         "detail": tr("核对物种、组装与注释版本，记录缺失和重复转录本。",
                      "Check species, assembly and annotation versions. Flag missing data and duplicate isoforms."), "parents": []},
        {"id": "members", "title": tr("界定家族成员", "Define family membership"),
         "detail": tr("用已知成员和近缘家族作对照，检查同源性与结构域证据。",
                      "Compare homology and domain evidence against known members and related families."), "parents": ["inputs"]},
        {"id": "compare", "title": tr("比较基因拷贝", "Compare gene copies"),
         "detail": tr("按基因位点计数，复核异常缺失和重复是否与注释质量有关。",
                      "Count gene loci and check whether annotation quality explains missing or extra copies."),
         "parents": ["members"]},
    ]
    if old:
        nodes = old["nodes"]
    reply = tr("未配置模型。已按明确字段整理基础草案，未核实文件或分析数据。",
               "No model is configured. This basic draft uses explicit fields only. Files and data are unverified.")
    return validate(dict(reply=reply, goal=goal, family=family, species=species,
                         inputs=inputs, questions=questions, nodes=nodes))


def turn(session, message, design):
    """Return the next design without changing session, history or execution state."""
    message = _text(message, 8000)
    old = validate(design) if design else {}
    if session.cancel.is_set():
        raise InterruptedError("Cancelled")
    if session.mode == "api" and (not session.model or not (
            session.api.get("base_url") or session.api.get("provider", "").startswith("pi:"))):
        return _local(message, old)
    api = dict(session.api) if session.mode == "api" else {}
    api.pop("actions", None)
    api["effort"] = session.effort
    api["purpose"] = "design"
    discussion = {"previous": old, "message": message}
    messages = [{"role": "system", "content": _PROMPT + guidance(session.workspace)},
                {"role": "user", "content": json.dumps(discussion, ensure_ascii=False)}]
    raw = provider.completion(session.mode, messages, session.model, session.cancel, api=api)
    if session.cancel.is_set():
        raise InterruptedError("Cancelled")
    result = _decode(raw)
    for field in ("species", "inputs", "family"):
        previous = old.get(field, [])
        values = result[field]
        if field == "family":
            previous, values = [previous], [values]
        if any(value not in previous and not _mentioned(value, message, field) for value in values):
            raise ValueError("An unconfirmed family, species or input was returned. Please give the exact names.")
    return result


def _mentioned(value, message, field=""):
    """Only accept a new name the user wrote as a whole token, not a substring."""
    value = " ".join(str(value).split()).casefold()
    if not value:
        return field == "family" and bool(re.search(r"(?:清除|取消|去掉|删除|移除|clear|remove)\s*(?:当前\s*|the\s+)?(?:家族|family)", message, re.I))
    text = " ".join(message.split()).casefold()
    if field == "inputs" or _FILE.search(value):
        # Quoted paths are one token, including spaces. Unquoted paths may be
        # followed by a sentence-ending period, but extensions cannot be split.
        for double, single, bare in _PATH.findall(message):
            path = double or single or bare.rstrip(".")
            if " ".join(path.split()).casefold() == value:
                return True
        return False
    if re.search(r"[\u3400-\u9fff]", value):
        if re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", text):
            return True
        if field == "species":
            names = _local(message, {}).get("species", [])
            return value in {" ".join(name.split()).casefold() for name in names}
        return False
    return re.search(r"(?<![0-9a-z_.+/-])" + re.escape(value) + r"(?![0-9a-z_+/-]|\.[0-9a-z])", text) is not None
