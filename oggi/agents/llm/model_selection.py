"""Select a configured connection without reading the full provider catalog."""
import json
from urllib import error, request

from . import pi, settings
from .http_worker import _DirectEndpoint


def configured(provider):
    profile = settings.load(provider)
    if not profile["model"] or not (provider.startswith("pi:") or profile["base_url"]):
        raise ValueError("Configure this provider with /api first.")
    return profile


def menu(active, model):
    labels = {"openai": "Custom · Chat Completions", "anthropic": "Claude · Anthropic Messages"}
    folder = settings.config_path().parent
    for path in sorted(folder.glob("api-pi-*.json")):
        name = path.stem.removeprefix("api-pi-")
        labels["pi:" + name] = name
    profiles = {}
    for name, label in labels.items():
        try:
            profile = configured(name)
        except (OSError, ValueError):
            continue
        current = model if name == active and model else profile["model"]
        profiles[name] = {"label": label, "model": current, "models": [current]}
    return {"provider": active, "profiles": profiles, "order": list(profiles), "model_only": True,
            "notice": "" if profiles else "No configured providers. Open /api to add one."}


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


def endpoint_models(profile):
    base = profile["base_url"].rstrip("/")
    # Apply the same URL and credential rules to environment-based profiles.
    settings.validate(base, profile["model"], profile["api_key"])
    headers = {"Accept": "application/json"}
    if profile["api_key"]:
        headers["Authorization"] = "Bearer " + profile["api_key"]
    http = request.Request(base + "/models", headers=headers)
    try:
        with request.build_opener(_DirectEndpoint).open(http, timeout=10) as response:
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError("Model list exceeds 1 MiB.")
        return [item["id"] for item in json.loads(raw)["data"] if isinstance(item.get("id"), str)]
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
