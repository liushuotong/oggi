"""Local connection settings for the OpenAI-compatible chat provider."""
import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlsplit


def config_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "oggi" / "api.json"


def validate(base, model, key):
    base, model, key = base.strip().rstrip("/"), model.strip(), key.strip()
    url = urlsplit(base)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment or any(c.isspace() for c in base)):
        raise ValueError("Enter an API base URL, such as https://host/v1.")
    if not model or any(c in model + key for c in "\r\n"):
        raise ValueError("Enter a model ID and a single-line key.")
    if key and url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Use HTTPS for an API key, or a localhost endpoint.")
    return {"base_url": base.removesuffix("/chat/completions"), "model": model, "api_key": key}


def load():
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {field: os.environ.get("OPENAI_COMPATIBLE_" + name, "") for field, name in
                (("base_url", "BASE_URL"), ("model", "MODEL"), ("api_key", "API_KEY"))}
    try:
        return validate(data["base_url"], data["model"], data["api_key"])
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Invalid saved API settings. Open /api to replace them.") from exc


def save(base, model, key):
    data = validate(base, model, key)
    path = config_path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(temp_file.name)
    try:
        with temp_file as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return data
