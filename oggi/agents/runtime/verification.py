"""Deterministic local checks used alongside a Goal referee verdict."""
import hashlib
import json
from pathlib import Path
import re


TYPES = {"file_exists", "file_sha256", "run_completed"}


def validate_checks(value):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError("目标本地验收规则须为至多 20 项的数组")
    result = []
    for item in value:
        if not isinstance(item, dict) or item.get("type") not in TYPES:
            raise ValueError("目标本地验收规则类型无效")
        kind = item["type"]
        expected = {"type"} if kind == "run_completed" else {"type", "path"}
        if kind == "file_sha256":
            expected.add("sha256")
        if set(item) != expected:
            raise ValueError("目标本地验收规则字段无效")
        row = {"type": kind}
        if kind != "run_completed":
            path = item["path"]
            if (not isinstance(path, str) or not 1 <= len(path) <= 1024 or "\0" in path
                    or Path(path).is_absolute() or ".." in Path(path).parts):
                raise ValueError("目标验收文件须为工作区内的相对路径")
            row["path"] = path
        if kind == "file_sha256":
            digest = item["sha256"]
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise ValueError("目标SHA-256 验收值无效")
            row["sha256"] = digest
        result.append(row)
    return result


def _local_file(session, name):
    root = Path(session.workspace).resolve()
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("验收文件不可用")
    return path


def project_result(session):
    return session.runtime.get_metadata("project.last_run", session.result)


def _run_completed(session):
    result = project_result(session)
    if not isinstance(result, dict) or result.get("status") != "completed":
        return False, "当前项目没有已完成的运行"
    path = _local_file(session, result.get("manifest", ""))
    if path.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("运行记录过大")
    record = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(record, dict):
        raise ValueError("运行记录格式无效")
    steps = record.get("steps")
    passed = (record.get("status") == "completed" and isinstance(steps, list) and bool(steps)
              and all(isinstance(item, dict) and item.get("status") == "completed" for item in steps))
    root = Path(session.workspace).resolve()
    state = "已完成" if passed else "未完成"
    return passed, f"{path.relative_to(root).as_posix()} · {state} · {len(steps) if isinstance(steps, list) else 0} 步"


def evaluate(session, goal):
    rows = json.loads(goal["machine_checks"]) if isinstance(goal["machine_checks"], str) else goal["machine_checks"]
    results = []
    for check in validate_checks(rows):
        kind = check["type"]
        try:
            if kind == "run_completed":
                passed, evidence = _run_completed(session)
            else:
                path = _local_file(session, check["path"])
                if kind == "file_exists":
                    passed, evidence = True, f"文件存在 · {check['path']}"
                else:
                    digest = hashlib.sha256()
                    with path.open("rb") as stream:
                        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                            digest.update(chunk)
                    actual = digest.hexdigest()
                    passed, evidence = actual == check["sha256"], f"SHA-256 · {actual}"
        except FileNotFoundError:
            passed, evidence = False, "未找到验收文件 · " + check.get("path", "运行记录")
        except PermissionError:
            passed, evidence = False, "没有权限读取验收文件"
        except json.JSONDecodeError:
            passed, evidence = False, "运行记录格式无效"
        except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
            passed, evidence = False, str(exc)[:400]
        results.append({**check, "passed": bool(passed), "evidence": evidence})
    return results
