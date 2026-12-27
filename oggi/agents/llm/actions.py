"""The planner's model-facing action fields and local response validation."""
from functools import lru_cache
import json

TEXT = {"type": "string"}
STRINGS = {"type": "array", "items": TEXT}
STEP = {"type": "object", "properties": {"tool": TEXT, "args": STRINGS, "inputs": STRINGS,
        "outputs": STRINGS, "stdout": TEXT}, "required": ["tool", "args"]}
MAX_SUBAGENTS = 3
FIELDS = {"column":TEXT,"group_by":STRINGS,"filters":STRINGS,"focus": TEXT, "query": TEXT, "text": TEXT, "tool": TEXT, "path": TEXT, "patterns": STRINGS, "args": STRINGS, "review_id": TEXT,
          "tasks": STRINGS, "offset": {"type":"integer","minimum":0}, "length": {"type":"integer","minimum":1,"maximum":12000},
          "steps": {"type": "array", "items": STEP}, "source": TEXT, "target": TEXT}
REQUIRED = {"table": ("path",), "offer_check": ("target",), "sources": ("source", "query"), "reply": ("text",), "ask": ("text",), "explain": ("text",), "approve": ("review_id",),
            "hold": (), "decline": (), "list": (), "find": ("patterns",), "read_text": ("path",), "result": ("path",),
            "plan": ("steps",), "workflow": ("args",), "check": ("steps",), "help": ("tool",), "mcp": ("args",),
            "delegate": ("tasks",), "select": ("source",), "target": ("target",), "recheck": ()}


def function(names):
    fields = FIELDS
    if "computer_use" in names:
        from ..tools.computer_use import FIELDS as computer_fields
        fields = {**FIELDS, **computer_fields}
    params = {"type": "object", "properties": {"action": {"type": "string", "enum": names}, **fields},
              "required": ["action"], "additionalProperties": False}
    return {"type": "function", "function": {"name": "next_action", "parameters": params,
            "description": "Return one dialogue action. Use only its applicable fields. "
                           "find searches filenames recursively using patterns; reply answers in text."}}


def decode(content, names):
    obj = json.loads(content)
    if not isinstance(obj, dict) or not isinstance(obj.get("action"), str) or obj["action"] not in names:
        raise ValueError("Use one object with a supported action.")
    if obj["action"] == "computer_use":
        from ..tools.computer_use import validate
        return {"action":"computer_use", **validate({k:v for k,v in obj.items() if k!="action"})}
    if obj["action"] in ("grep", "write_file", "edit_file", "run_command"):
        from ..tools.workspace_tools import SCHEMAS
        params = SCHEMAS[obj["action"]]["parameters"]
        if set(obj) - {"action"} - set(params["properties"]):
            raise ValueError("Unexpected workspace tool argument.")
        for key in params.get("required", []):
            if key not in obj:
                raise ValueError(f"{obj['action']} requires {key}.")
        return obj
    for key in REQUIRED[obj["action"]]:
        if key not in obj:
            raise ValueError(f"{obj['action']} requires {key}.")
    for key in obj.keys() & FIELDS.keys():
        kind = FIELDS[key]["type"]
        expected = {"array": list, "integer": int}.get(kind, str)
        if (type(obj[key]) is not int if kind == "integer" else not isinstance(obj[key], expected)):
            raise ValueError(f"Invalid {key} value.")
    if obj["action"] in {"reply", "ask", "explain"} and not obj["text"].strip():
        raise ValueError("The response needs visible text.")
    if obj["action"] == "mcp" and not all(isinstance(word, str) for word in obj["args"]):
        raise ValueError("MCP inspection arguments must be strings.")
    if obj["action"] == "workflow" and not all(isinstance(word, str) and word for word in obj["args"]):
        raise ValueError("Workflow arguments must be nonempty strings.")
    if obj["action"] == "delegate":
        tasks = obj["tasks"]
        if not 1 <= len(tasks) <= MAX_SUBAGENTS or not all(
            isinstance(task, str) and 0 < len(task.strip()) <= 2000 for task in tasks
        ):
            raise ValueError(f"Give between one and {MAX_SUBAGENTS} short subagent assignments.")
        obj["tasks"] = [task.strip() for task in tasks]
        if len(set(obj["tasks"])) != len(tasks):
            raise ValueError("Each subagent needs a distinct assignment.")
    return obj


# These names are also used by the JSON fallback for text-only providers.
OPTIONAL = {
    "table": ("column", "filters", "group_by"), "list": ("path",),
    "find": ("path",), "read_text": ("offset", "length"), "sources": ("focus",),
    "plan": ("text",), "workflow": ("text",), "hold": ("text",), "decline": ("text",),
}
DESCRIPTIONS = {
    "reply": "Give the final answer in the user's language.",
    "ask": "Ask for missing information.", "explain": "Explain the pending draft.",
    "approve": "Approve only the unchanged draft explicitly confirmed by the user.",
    "hold": "Pause a pending draft.", "decline": "Cancel a pending draft.",
    "list": "List a directory.", "find": "Search file names recursively with glob patterns.",
    "read_text": "Read a bounded UTF-8 chunk from a workspace file or a file explicitly attached for this turn.",
    "table": "Inspect table columns, grouped counts or numerical summaries.",
    "result": "Preview an available output from a completed analysis.",
    "help": "Read usage for a registered tool, skill or guide.",
    "check": "Validate ordered analysis steps without executing them.",
    "plan": "Submit ordered oggi analysis steps. Check the current turn's execution mode first.",
    "workflow": "Submit a built-in recipe with CLI arguments in order.",
    "delegate": "Assign one to three independent read-only investigations.",
    "sources": "Search external sources or retrieve a record.",
    "mcp": "Inspect configured MCP tools, resources, schemas or prompts.",
    "offer_check": "Offer one local check for the user to select.",
}


def tool_functions(names, suggest=False):
    from ..tools.workspace_tools import SCHEMAS
    result = []
    for name in names:
        if name == "computer_use":
            from ..tools.computer_use import SCHEMA
            fn = SCHEMA
        elif name in SCHEMAS:
            fn = SCHEMAS[name]
        else:
            fields = {k: FIELDS[k] for k in (*REQUIRED[name], *OPTIONAL.get(name, ()))}
            if suggest and name in ("reply", "ask", "explain"):
                fields["next_steps"] = STRINGS
            fn = {"description": DESCRIPTIONS[name], "parameters": {
                "type": "object", "properties": fields, "additionalProperties": False,
                "required": list(REQUIRED[name])}}
        result.append({"type": "function", "function": {**fn, "name": name}})
    return result


def decode_call(function, allowed):
    name = function.get("name", "next_action")
    args = json.loads(function["arguments"])
    if name == "next_action":
        return decode(function["arguments"], allowed)
    if name not in allowed or not isinstance(args, dict) or "action" in args:
        raise ValueError(f"Invalid or unavailable tool: {name}")
    return decode(json.dumps({"action": name, **args}), allowed)


@lru_cache(maxsize=64)
def native_schema_size(names, suggest):
    return len(json.dumps(tool_functions(names, suggest), ensure_ascii=False).encode())
