"""Bounded text reads and durable externalization of large observations."""
import json
import os
from pathlib import Path
import re
from uuid import uuid4

from ..agents.instructions import _PRIVATE


MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_READ_CHARS = 12000
DEFAULT_READ_CHARS = 8000
SPILL_THRESHOLD = 16000
SPILL_PREVIEW = 8000
_BLOCKED_PARTS = {".git", ".ssh", ".gnupg", ".aws"}
_BLOCKED_NAMES = {".env", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials", "credentials.json"}
_CODE_SUFFIXES = {".py", ".pyi", ".js", ".cjs", ".mjs", ".ts", ".tsx", ".jsx", ".rs", ".go", ".java", ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php", ".swift", ".kt", ".kts", ".scala", ".sh", ".bash", ".zsh", ".fish", ".ps1"}
_HIGH_CONFIDENCE_PRIVATE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\bsk-[a-zA-Z0-9_-]{16,}"
    r"|\bgh[pousr]_[a-zA-Z0-9]{20,}|\bgithub_pat_\w{22,}|\bBearer\s+[a-zA-Z0-9._-]{12,}", re.I)
_CODE_CREDENTIAL_LITERAL = re.compile(
    r"(?:api[_-]?key|password|secret|token)[\"']?\s*[:=]\s*([\"'])([^\"']{12,})\1", re.I)


def _contains_private(path, text):
    if _HIGH_CONFIDENCE_PRIVATE.search(text):
        return True
    if path.suffix.lower() in _CODE_SUFFIXES:
        return bool(_CODE_CREDENTIAL_LITERAL.search(text))
    return bool(_PRIVATE.search(text))


def reference_paths(names):
    """Only explicit desktop selections, never paths inferred from prompts or model output."""
    if not isinstance(names, list):
        raise ValueError("无效的引用列表")
    result = []
    for name in names:
        if not isinstance(name, str) or not Path(name).is_absolute():
            raise ValueError("请选择本地文件或文件夹")
        path = Path(name)
        if path.resolve(strict=True) != path or not (path.is_file() or path.is_dir()):
            raise ValueError("引用路径已变化，请重新选择")
        result.append((path, path.is_dir()))
    return tuple(result)


def _safe_path(workspace, name, references=()):
    if not isinstance(name, str) or not name.strip() or "\0" in name or len(name) > 4096:
        raise ValueError("请提供有效的文本文件路径")
    try:
        root = Path(workspace).resolve()
        path = (root / Path(name).expanduser()).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise ValueError("文本文件不存在或路径无法解析") from exc
    inside = path.is_relative_to(root)
    if not inside and not any(path == ref or (directory and path.is_relative_to(ref))
                              for ref, directory in references):
        raise ValueError("请选择当前工作区内的文件或在本轮添加引用")
    lowered = {part.lower() for part in (path.relative_to(root) if inside else path).parts}
    if lowered & _BLOCKED_PARTS or path.name.lower() in _BLOCKED_NAMES or path.name.lower().startswith(".env."):
        raise ValueError("此路径属于受保护的凭据或版本控制数据")
    if re.search(r"(?:^|[._-])(?:api[_-]?key|private[_-]?key|secret|passwd|password)(?:[._-]|$)", path.name, re.I):
        raise ValueError("此路径可能包含凭据")
    if path.suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".keystore"}:
        raise ValueError("此文件类型可能包含凭据")
    if not path.is_file():
        raise ValueError("请选择普通文本文件")
    return path


def read_text(workspace, name, offset=0, length=DEFAULT_READ_CHARS, *, permission_check=None, references=()):
    if type(offset) is not int or offset < 0 or type(length) is not int or not 1 <= length <= MAX_READ_CHARS:
        raise ValueError(f"offset 须为非负整数，length 须为 1–{MAX_READ_CHARS}")
    path = _safe_path(workspace, name, references)
    root = Path(workspace).resolve()
    display = (path.relative_to(root) if path.is_relative_to(root) else path).as_posix()
    if permission_check is not None:
        permission_check("read", display)
    with path.open("rb") as source:
        data = source.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("文本文件超过 32 MB，请先缩小读取范围")
    if b"\0" in data:
        raise ValueError("二进制文件不支持 read_text")
    text = data.decode("utf-8-sig")
    if _contains_private(path, text):
        raise ValueError("此文件可能包含凭据")
    if offset > len(text):
        raise ValueError("offset 超出文件长度")
    content = text[offset:offset + length]
    next_offset = offset + len(content)
    return json.dumps({"path": display, "offset": offset, "next_offset": next_offset,
                       "total_chars": len(text), "truncated": next_offset < len(text),
                       "content": content}, ensure_ascii=False)


def externalize(workspace, observation):
    if not isinstance(observation, str) or len(observation) <= SPILL_THRESHOLD:
        return observation
    root = Path(workspace).resolve()
    folder = root / ".oggi" / "agent-output"
    if folder.is_symlink() or not folder.resolve().is_relative_to(root):
        raise ValueError("观察外溢目录必须位于当前工作区")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / ("observation-" + uuid4().hex + ".txt")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        output.write(observation)
        output.flush()
        os.fsync(output.fileno())
    relative = path.relative_to(root).as_posix()
    return json.dumps({"externalized": True, "output_path": relative,
                       "total_chars": len(observation), "offset": 0,
                       "next_offset": min(SPILL_PREVIEW, len(observation)),
                       "preview": observation[:SPILL_PREVIEW],
                       "message": f"完整观察已写入 {relative}；使用 read_text 和 next_offset 继续读取。"},
                      ensure_ascii=False)
