"""Select a configured connection without reading the full provider catalog."""
import json
import os
from urllib import error, request

from . import chatgpt_auth, pi, settings
from .http_worker import _DirectEndpoint, USER_AGENT


def configured(provider):
    profile = settings.load(provider)
    if not profile["model"] or not (provider.startswith("pi:") or profile["base_url"]):
        raise ValueError("Configure this provider with /api first.")
    return profile


def menu(active, model, *, chatgpt_model=""):
    folder = settings.config_path().parent
    providers = list(settings.PROVIDERS)
    for path in sorted(folder.glob("api-pi-*.json")):
        providers.append("pi:" + path.stem.removeprefix("api-pi-"))
    profiles = {}
    if os.name == "posix":
        try:
            connected = chatgpt_auth.has_connection()
        except (ValueError, OSError):
            connected = False
        if connected or active == "chatgpt":
            profiles["chatgpt"] = {"label": "ChatGPT", "model": chatgpt_model, "models": []}
    for name in providers:
        try:
            profile = configured(name)
        except (OSError, ValueError):
            continue
        current = model if name == active and model else profile["model"]
        profiles[name] = {"label": settings.provider_label(name), "model": current, "models": [current]}
    return {"provider": active if active in profiles else next(iter(profiles), active),
            "profiles": profiles, "order": list(profiles), "model_only": True,
            "notice": "" if profiles else "No configured providers. Use /login for ChatGPT or /api for an API."}


def list_models(provider, refresh=False):
    profile = configured(provider)
    if provider == settings.DEEPSEEK:
        return endpoint_models(profile)
    if provider == "openai":
        ids = endpoint_models(profile) if refresh else []
    elif provider == "anthropic":
        try:
            ids = pi.model_ids("anthropic")
        except (RuntimeError, OSError):
            ids = []
    else:
        ids = pi.model_ids(provider.removeprefix("pi:"))
    return list(dict.fromkeys([profile["model"], *ids]))


def model_windows(rows):
    """Only accept explicit context sizes, never infer them from output limits."""
    windows={}
    for row in rows:
        key=row.get("id")
        if not isinstance(key,str) or not key:
            continue
        for field in ("context_window","context_length","max_context_length","max_model_len"):
            value=row.get(field)
            if type(value) is int and 0<value<=10**9:
                windows[key]=value
                break
    return windows


def endpoint_models(profile, *, windows=None):
    base = profile["base_url"].rstrip("/")
    # Apply the same URL and credential rules to environment-based profiles.
    settings.validate(base, profile["model"], profile["api_key"])
    headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
    if profile["api_key"]:
        headers["Authorization"] = "Bearer " + profile["api_key"]
    http = request.Request(base + "/models", headers=headers)
    try:
        with request.build_opener(_DirectEndpoint).open(http, timeout=10) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("Model list exceeds 1 MiB.")
        rows = json.loads(raw)["data"]
        if not isinstance(rows, list):
            raise ValueError("Expected a list of models.")
        rows = [item for item in rows if isinstance(item, dict) and isinstance(item.get("id"), str)]
        if windows is not None:
            windows.update(model_windows(rows))
        return [item["id"] for item in rows]
    except error.HTTPError as exc:
        raise ValueError(f"Model list request failed (HTTP {exc.code}). Check the endpoint and API key.") from exc
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise ValueError("Could not list models at this endpoint. Enter a model ID to use it.") from exc


def activate(provider, model):
    profile = configured(provider)
    selected = settings.validate(profile["base_url"], model, profile["api_key"], provider)
    if provider.startswith("pi:") and selected["model"] != profile["model"]:
        if selected["model"] not in list_models(provider):
            raise ValueError("Choose a catalog model for this provider.")
    settings.write_private(settings.config_path().with_name("api-active.json"),
                           {"provider": provider, "model": selected["model"]})
    return selected
