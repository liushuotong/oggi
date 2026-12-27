"""Persistent, ordered permission rules for reads, delegation and execution."""
from fnmatch import fnmatchcase
import re
from uuid import uuid4


MODES = {"open", "standard", "read_only", "strict"}
ACTIONS = {"read", "external", "delegate", "execute"}
EFFECTS = {"allow", "review", "deny"}
DEFAULTS = {
    "open": {action: "allow" for action in ACTIONS},
    "standard": {"read": "allow", "external": "allow", "delegate": "allow", "execute": "review"},
    "read_only": {"read": "allow", "external": "allow", "delegate": "allow", "execute": "deny"},
    "strict": {"read": "allow", "external": "review", "delegate": "review", "execute": "review"},
}

EXECUTION_DEFAULTS = {"auto_execute": True, "max_auto_fix": 3, "max_tool_steps": 60}


def _execution_options(value):
    if not isinstance(value, dict) or value.keys() - EXECUTION_DEFAULTS.keys():
        raise ValueError("执行设置格式无效")
    options = {**EXECUTION_DEFAULTS, **value}
    if type(options["auto_execute"]) is not bool:
        raise ValueError("自动执行开关无效")
    for key, low, high in (("max_auto_fix", 0, 100), ("max_tool_steps", 1, 1000)):
        if type(options[key]) is not int or not low <= options[key] <= high:
            raise ValueError(f"{key} 需为 {low} 到 {high} 的整数")
    return options


class PermissionPolicy:
    def __init__(self, store):
        self.store = store

    def load(self):
        value = self.store.get_metadata("permissions", {"version": 1, "mode": "open", "rules": []})
        return self.validate(value)

    def options(self):
        return _execution_options(self.store.get_metadata("execution_options", {}))

    def set_options(self, changes):
        if not isinstance(changes, dict) or not changes:
            raise ValueError("执行设置格式无效")
        options = _execution_options({**self.options(), **changes})
        return self.store.set_metadata("execution_options", options)

    def validate(self, value):
        if not isinstance(value, dict) or value.get("version") != 1 or value.get("mode") not in MODES:
            raise ValueError("权限配置格式无效")
        rules = value.get("rules")
        if not isinstance(rules, list) or len(rules) > 100:
            raise ValueError("权限规则数量无效")
        result = []
        ids = set()
        for rule in rules:
            if not isinstance(rule, dict) or set(rule) != {"id", "action", "target", "effect"}:
                raise ValueError("权限规则字段无效")
            identifier = rule["id"]
            action, target, effect = rule["action"], rule["target"], rule["effect"]
            if (not isinstance(identifier, str) or not re.fullmatch(r"[a-f0-9]{32}", identifier)
                    or identifier in ids or action not in ACTIONS or effect not in EFFECTS
                    or not isinstance(target, str) or not 1 <= len(target) <= 256 or "\0" in target):
                raise ValueError("权限规则内容无效")
            ids.add(identifier)
            result.append(dict(id=identifier, action=action, target=target, effect=effect))
        return {"version": 1, "mode": value["mode"], "rules": result}

    def save(self, value):
        value = self.validate(value)
        self.store.set_metadata("permissions", value)
        return value

    def set_mode(self, mode):
        value = self.load()
        value["mode"] = mode
        return self.save(value)

    def add_rule(self, action, target, effect):
        value = self.load()
        rule = {"id": uuid4().hex, "action": action, "target": target, "effect": effect}
        return self.save({**value, "rules": [*value["rules"], rule]})

    def remove_rule(self, identifier):
        value = self.load()
        rules = [rule for rule in value["rules"] if rule["id"] != identifier]
        if len(rules) == len(value["rules"]):
            raise ValueError("权限规则不存在")
        return self.save({**value, "rules": rules})

    def decide(self, action, target=""):
        if action not in ACTIONS or not isinstance(target, str):
            raise ValueError("权限对象无效")
        value = self.load()
        decision = DEFAULTS[value["mode"]][action]
        matched = None
        if value["mode"] == "open" or (value["mode"] == "read_only" and action == "execute"):
            return {"decision": decision, "rule": None, "action": action, "target": target}
        for rule in value["rules"]:
            if rule["action"] == action and fnmatchcase(target.casefold(), rule["target"].casefold()):
                decision, matched = rule["effect"], rule["id"]
        return {"decision": decision, "rule": matched, "action": action, "target": target}

    def require(self, action, target="", *, approved=False):
        result = self.decide(action, target)
        decision = result["decision"]
        if decision == "deny":
            raise PermissionError(f"权限规则已拒绝 {action} · {target or '*'}")
        if decision == "review" and not approved:
            raise PermissionError(f"此操作需要人工权限确认：{action} · {target or '*'}。")
        return result

    def require_plan(self, steps):
        for item in steps:
            self.require("execute", item["tool"], approved=True)
