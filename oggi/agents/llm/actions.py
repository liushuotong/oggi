"""The planner's model-facing action fields and local response validation."""
import json

TEXT = {"type": "string"}
STRINGS = {"type": "array", "items": TEXT}
STEP = {"type": "object", "properties": {"tool": TEXT, "args": STRINGS, "inputs": STRINGS,
        "outputs": STRINGS, "stdout": TEXT}, "required": ["tool", "args"]}
FIELDS = {"text": TEXT, "tool": TEXT, "path": TEXT, "patterns": STRINGS, "review_id": TEXT,
          "steps": {"type": "array", "items": STEP}, "source": TEXT, "target": TEXT}
REQUIRED = {"reply": ("text",), "ask": ("text",), "explain": ("text",), "approve": ("review_id",),
            "hold": (), "decline": (), "list": (), "find": ("patterns",), "result": ("path",),
            "plan": ("steps",), "check": ("steps",), "help": ("tool",),
            "select": ("source",), "target": ("target",), "recheck": ()}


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
        expected = list if FIELDS[key]["type"] == "array" else str
        if not isinstance(obj[key], expected):
            raise ValueError(f"Invalid {key} value.")
    if obj["action"] in {"reply", "ask", "explain"} and not obj["text"].strip():
        raise ValueError("The response needs visible text.")
    return obj
