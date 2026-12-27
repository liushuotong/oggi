"""Validated desktop commands for durable runtime state."""
import json


def _goal(row):
    item = dict(row)
    if item.get("verdict", "").startswith("{"):
        try:
            item["verdict"] = json.loads(item["verdict"])
        except ValueError:
            pass
    return item


def payload(session, agent_id=""):
    store = session.runtime
    result = {"session": session.session_id, "workspace": str(session.workspace),
              "permissions": session.permission_policy.load(),
              "agents": store.agents(session=session.session_id),
              "goals": [_goal(row) for row in store.goals()],
              "unread": store.unread_count(session.session_id),
              "inbox": store.inbox(session.session_id, limit=100)}
    if agent_id:
        agent = store.agent(agent_id)
        if agent["session"] != session.session_id:
            raise ValueError("子代理不属于当前会话")
        result["agent_inbox"] = store.inbox(agent_id, limit=100)
        result["selected_agent"] = agent_id
    return result


def handle(session, data):
    from .goals import GoalController

    if data.get("session", session.session_id) != session.session_id:
        raise ValueError("会话已切换，请刷新后重试")
    if data.get("workspace", str(session.workspace)) != str(session.workspace):
        raise ValueError("工作区已切换，请刷新后重试")
    action = data.get("action", "get")
    store = session.runtime
    if action in {"get_execution_options", "set_execution_options"}:
        # Opening General settings must not load agents, goals or inbox contents.
        policy = session.permission_policy
        if action == "set_execution_options":
            options = policy.set_options(data.get("options"))
            store.append("runtime_control", {"action": action}, session=session.session_id)
        else:
            options = policy.options()
        return {"session": session.session_id, "workspace": str(session.workspace), "action": "execution_options",
                "mode": policy.load()["mode"], "execution_options": options}
    if action in {"inbox_list", "inbox_open", "inbox_ack"}:
        from ..agents.chat_records import catalog

        chats = {row["id"]: row["title"] for row in catalog([str(session.workspace)])
                 if row["area"] != "trash" and row["id"] != "saved"}
        chats.setdefault(session.session_id, session.conversation_title or "")
        target = data.get("chat")
        result = {"session": session.session_id, "workspace": str(session.workspace), "action": action}
        if action != "inbox_list":
            if not isinstance(target, str) or target not in chats:
                raise ValueError("该对话不在当前工作区。")
            if action == "inbox_ack":
                if "ids" in data:
                    store.ack(data["ids"], target)
                else:
                    store.ack_all(target)
            result.update(chat=target, messages=store.inbox(target, limit=100))
        stats = store.inbox_stats()
        result["chats"] = [{"id": chat, "title": title, **stats.get(chat, {"total": 0, "unread": 0, "errors": 0})}
                           for chat, title in chats.items()]
        return result
    if action == "get":
        return payload(session, data.get("agent_id", ""))
    if action == "set_permission_mode":
        session.permission_policy.set_mode(data.get("mode"))
    elif action == "add_permission_rule":
        session.permission_policy.add_rule(data.get("action_kind"), data.get("target", "*"), data.get("effect"))
    elif action == "remove_permission_rule":
        session.permission_policy.remove_rule(data.get("id"))
    elif action == "ack":
        recipient = data.get("recipient", session.session_id)
        if recipient != session.session_id:
            agent = store.agent(recipient)
            if agent["session"] != session.session_id:
                raise ValueError("子代理不属于当前会话")
        if "ids" in data:
            store.ack(data["ids"], recipient)
        else:
            store.ack_all(recipient)
    elif action == "send":
        agent = store.agent(data.get("agent_id", ""))
        if agent["session"] != session.session_id:
            raise ValueError("子代理不属于当前会话")
        store.send(agent["id"], data.get("body", ""), session=session.session_id,
                   sender=session.session_id, message_id=data.get("message_id") or None)
    elif action == "create_goal":
        GoalController(store).create(data.get("objective", ""), data.get("criterion", ""),
                                     session=session.session_id, turn_limit=data.get("turn_limit"),
                                     machine_checks=data.get("machine_checks"))
    elif action == "set_goal_checks":
        GoalController(store).set_checks(data.get("id", ""), data.get("machine_checks"), session=session.session_id)
    elif action == "goal_status":
        GoalController(store).set_status(data.get("id", ""), data.get("status"), session=session.session_id)
    else:
        raise ValueError("未知的运行控制操作")
    store.append("runtime_control", {"action": action}, session=session.session_id)
    return payload(session, data.get("agent_id", ""))
