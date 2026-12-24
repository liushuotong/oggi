"""The planner's model-facing action fields and local response validation."""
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
    params = {"type": "object", "properties": {"action": {"type": "string", "enum": names}, **FIELDS},
              "required": ["action"], "additionalProperties": False}
    return {"type": "function", "function": {"name": "next_action", "parameters": params,
            "description": "Return one dialogue action. Use only its applicable fields. "
                           "find searches filenames recursively using patterns; reply answers in text."}}


def decode(content, names):
    obj = json.loads(content)
    if not isinstance(obj, dict) or not isinstance(obj.get("action"), str) or obj["action"] not in names:
        raise ValueError("Use one object with a supported action.")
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
