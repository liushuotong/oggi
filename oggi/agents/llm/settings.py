"""Local connection settings for the selectable chat providers."""
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from . import pi


def config_path():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "oggi" / "api.json"


# Keep the existing profile ID and filename for saved DeepSeek keys.
DEEPSEEK = "pi:deepseek"
DEEPSEEK_URL = "https://api.deepseek.com"
DEEPSEEK_DEFAULT = "deepseek-flash"
DEEPSEEK_DEFAULT_EFFORT = "high"
EFFORT_LEVELS = ("off", "low", "high", "max")


def deepseek_effort():
    try:
        value = json.loads(config_path().with_name("deepseek-effort.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEEPSEEK_DEFAULT_EFFORT
    if value not in EFFORT_LEVELS:
        raise ValueError("Invalid saved DeepSeek thinking effort.")
    return value


PROVIDERS = {"openai": "api.json", "responses": "api-responses.json", "anthropic": "api-anthropic.json"}


def provider_label(provider):
    return {DEEPSEEK: "DeepSeek", "openai": "Custom · Chat Completions", "responses": "OpenAI · Responses",
            "anthropic": "Claude · Anthropic Messages"}.get(provider, provider.removeprefix("pi:"))


def profile_file(provider):
    if provider in PROVIDERS:
        return PROVIDERS[provider]
    if re.fullmatch(r"pi:[a-z0-9-]+", provider):
        return "api-" + provider.replace(":", "-") + ".json"
    raise ValueError("Unknown API provider.")


def validate(base, model, key, provider="openai"):
    profile_file(provider)
    base, model, key = base.strip().rstrip("/"), model.strip(), key.strip()
    if not model or any(c in model + key for c in "\r\n"):
        raise ValueError("Enter a model ID and a single-line key.")
    if provider.startswith("pi:"):
        return {"provider": provider, "base_url": DEEPSEEK_URL if provider == DEEPSEEK else "",
                "model": model, "api_key": key}
    url = urlsplit(base)
    if (url.scheme not in {"http", "https"} or not url.hostname or url.username is not None
            or url.password is not None or url.query or url.fragment or any(c.isspace() for c in base)):
        raise ValueError("Enter an API base URL, such as https://host/v1.")
    if key and url.scheme == "http" and url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Use HTTPS for an API key, or a localhost endpoint.")
    if provider == "responses":
        base = base.removesuffix("/responses")
    elif provider == "anthropic":
        base = base.removesuffix("/messages")
        if not urlsplit(base).path:
            base += "/v1"
    else:
        base = base.removesuffix("/chat/completions")
    return {"provider": provider, "base_url": base, "model": model, "api_key": key}


def load(provider=None):
    if provider is None:
        try:
            active = json.loads(config_path().with_name("api-active.json").read_text(encoding="utf-8"))
            if isinstance(active, dict):
                if not isinstance(active.get("provider"), str) or not isinstance(active.get("model"), str):
                    raise ValueError("Invalid saved model selection.")
                return {**load(active["provider"]), "model": active["model"]}
            provider = active
        except FileNotFoundError:
            custom = (config_path().exists() or os.environ.get("OPENAI_COMPATIBLE_MODEL")
                      or os.environ.get("OPENAI_COMPATIBLE_BASE_URL"))
            provider = "anthropic" if os.environ.get("ANTHROPIC_MODEL") and not custom else "openai"
    if not isinstance(provider, str):
        raise ValueError("Invalid saved API provider.")
    try:
        data = json.loads(config_path().with_name(profile_file(provider)).read_text(encoding="utf-8"))
    except FileNotFoundError:
        if provider.startswith("pi:") or provider == "responses":
            return {"provider": provider, "base_url": "", "model": "", "api_key": ""}
        if provider == "anthropic":
            return {"provider": provider, "base_url": os.environ.get("ANTHROPIC_BASE_URL") or "https://api.anthropic.com/v1",
                    "model": os.environ.get("ANTHROPIC_MODEL", ""), "api_key": os.environ.get("ANTHROPIC_API_KEY", "")}
        return {"provider": provider, **{field: os.environ.get("OPENAI_COMPATIBLE_" + name, "") for field, name in
                (("base_url", "BASE_URL"), ("model", "MODEL"), ("api_key", "API_KEY"))}}
    try:
        return validate(data["base_url"], data["model"], data["api_key"], provider)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Invalid saved API settings. Open /api to replace them.") from exc


def form(active, model):
    profiles = {}
    notice = ""
    try:
        catalog = pi.catalog()
    except (RuntimeError, OSError) as exc:
        catalog = {}
        notice = str(exc)
    options = {"openai": {"label": provider_label("openai"), "models": []},
               "anthropic": {"label": provider_label("anthropic"), "models": catalog.get("anthropic", {}).get("models", [])},
               DEEPSEEK: {"label": provider_label(DEEPSEEK), "models": []}}
    options.update({"pi:" + name: info for name, info in catalog.items() if name not in {"anthropic", "deepseek"}})
    for name, info in options.items():
        try:
            data = load(name)
        except ValueError:
            data = {"base_url": "", "model": "", "api_key": ""}
        profiles[name] = {**info, "base_url": data["base_url"], "has_key": bool(data["api_key"]),
                          "model": model if name == active else data["model"]}
    return {"provider": active, "profiles": profiles, "order": list(options), "notice": notice}


def save(base, model, key, provider="openai"):
    if provider == DEEPSEEK:
        from .model_selection import endpoint_models
        saved = load(provider) if key is None else {}
        key = saved.get("api_key") if key is None else key
        if not key or not key.strip():
            raise ValueError("Enter your DeepSeek API key.")
        preferred = model.strip() or DEEPSEEK_DEFAULT
        data = validate(base, preferred, key, provider)
        models = endpoint_models(data)
        if not models:
            raise ValueError("DeepSeek returned an empty model list.")
        model = next((m for m in (preferred, DEEPSEEK_DEFAULT) if m in models), models[0])
    data = validate(base, model, key or "", provider)
    if provider != DEEPSEEK and provider.startswith("pi:") and model not in pi.catalog().get(provider[3:], {}).get("models", []):
        raise ValueError("Choose one of this provider's catalog models.")
    if key is None:
        previous = load(provider)
        if previous["base_url"].rstrip("/") == data["base_url"]:
            data = validate(base, model, previous["api_key"], provider)
        elif previous["api_key"]:
            raise ValueError("The endpoint changed. Enter its key, or clear the key with Ctrl+U.")
    path = config_path()
    write_private(path.with_name(profile_file(provider)), data)
    write_private(path.with_name("api-active.json"), provider)
    return data


def effort_levels(provider, model):
    if provider == DEEPSEEK:
        return EFFORT_LEVELS
    if provider.startswith("pi:"):
        levels = pi.effort_levels(provider[3:], model)
        return ("default", *levels) if levels != ["off"] else ("default",)
    return ("default", "low", "medium", "high")


def model_efforts():
    try:
        data = json.loads(config_path().with_name("model-efforts.json").read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
            raise ValueError("Invalid saved thinking effort.")
        return data
    except FileNotFoundError:
        return {}


def write_private(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp_file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8")
    temp = Path(temp_file.name)
    try:
        with temp_file as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
