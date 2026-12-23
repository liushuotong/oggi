"""Private desktop-only connections, independent of the terminal's API selector."""
import json
import os
import re
import socket
import ssl
from threading import RLock
from hashlib import sha256
from urllib import error, request
from time import monotonic
from uuid import uuid4

from . import chatgpt, chatgpt_auth, model_selection, pi, settings
from .http_worker import _DirectEndpoint, USER_AGENT

_STORE_LOCK = RLock()


def _window_source(profile):
    return sha256(json.dumps([profile.get(key, "") for key in ("provider", "base_url", "api_key")]).encode()).hexdigest()


class ProfileError(ValueError):
    """Fixed UI messages only. Never forward arbitrary provider exceptions."""


def _path():
    return settings.config_path().with_name("desktop-profiles.json")


def _line(value):
    if not isinstance(value, str) or not value.isprintable():
        raise ProfileError("Enter single-line profile values.")
    return value.strip()


def _api(data, previous=None):
    provider = _line(data["provider"])
    if provider == "deepseek":
        provider = settings.DEEPSEEK
    base = _line(data["base_url"]).rstrip("/")
    model = _line(data["model"])
    if provider.startswith("pi:"):
        expected = settings.DEEPSEEK_URL if provider == settings.DEEPSEEK else ""
        if base and base != expected:
            raise ProfileError("Use the managed provider URL or select a custom Chat Completions endpoint.")
        if provider == settings.DEEPSEEK:
            model = model or settings.DEEPSEEK_DEFAULT
    key = data["api_key"]
    retain = key is None
    if retain:
        if not previous:
            raise ProfileError("Enter the key for this new profile, or leave it empty for a local endpoint.")
        key = previous["api_key"]
    key = _line(key)
    if provider == settings.DEEPSEEK and not key:
        raise ProfileError("Enter a DeepSeek API key.")
    try:
        result = settings.validate(base, model, key, provider)
    except ValueError:
        raise ProfileError("Check the provider, model and endpoint. Keys require HTTPS or localhost.") from None
    if retain and key and (previous["provider"], previous["base_url"]) != (provider, result["base_url"]):
        raise ProfileError("The endpoint changed. Enter a new key or explicitly clear it.")
    return result


def _model_list(values, key):
    if not isinstance(values, list) or len(values)>2048:
        raise ProfileError("Invalid model list.")
    models = []
    for value in values:
        model = _line(value)
        if not model:
            continue
        if len(model)>256 or (key and key in model):
            raise ProfileError("Invalid model ID.")
        models.append(model)
    return list(dict.fromkeys(models))


def _read():
    try:
        store = json.loads(_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"items": {}, "active": "", "model": ""}
    for identifier, data in store["items"].items():
        if not re.fullmatch("profile:[0-9a-f]{32}", identifier):
            raise ProfileError("Invalid saved desktop profile.")
        profile = _api(data)
        store["items"][identifier] = {**profile, "label": _line(data["label"]),
            "models": _model_list(data.get("models", []), profile["api_key"])}
    return store


def _catalog(store, session):
    entries = dict(store["items"])
    providers = list(settings.PROVIDERS)
    providers.extend("pi:" + p.stem.removeprefix("api-pi-")
                     for p in sorted(settings.config_path().parent.glob("api-pi-*.json")))
    for name in providers:
        try:
            profile = _api(model_selection.configured(name))
        except (OSError, ValueError, KeyError, TypeError):
            continue
        entries["legacy:" + name] = {**profile, "label": settings.provider_label(name)}
    if os.name == "posix":
        try:
            if chatgpt_auth.has_connection():
                entries["chatgpt"] = {"provider": "chatgpt", "label": "ChatGPT", "base_url": "",
                                      "model": session.models["chatgpt"]}
        except (OSError, ValueError):
            pass
    return {key:row for key,row in entries.items() if key not in store.get("removed", [])}


def _resolve(entries, identifier):
    if identifier not in entries:
        raise ProfileError("Profile not found. Refresh the list and choose a connection.")
    return entries[identifier]


def _models(profile, windows=None):
    name = profile["provider"]
    if name == "chatgpt":
        catalog=chatgpt.model_catalog()
        if windows is not None:
            windows.update({k:v["window"] for k,v in catalog.items() if type(v.get("window")) is int and v["window"]>0})
        return list(catalog)
    if name == "anthropic":
        headers = {"anthropic-version": "2023-06-01", "User-Agent": USER_AGENT, "Accept": "application/json"}
        if profile["api_key"]:
            headers["x-api-key"] = profile["api_key"]
        req = request.Request(profile["base_url"] + "/models", headers=headers)
        with request.build_opener(_DirectEndpoint).open(req, timeout=10) as response:
            body = response.read(1048577)
        if len(body) > 1048576:
            raise ProfileError("Model list exceeds 1 MiB.")
        rows=json.loads(body)["data"]
        if windows is not None:
            windows.update(model_selection.model_windows(rows))
        return [item["id"] for item in rows]
    if name.startswith("pi:") and name != settings.DEEPSEEK:
        return pi.model_ids(name[3:])
    return model_selection.endpoint_models(profile, windows=windows)


def _discovery_failure(exc):
    """Return only safe codes. Provider errors may echo private headers or URLs."""
    cause = exc.__cause__ or exc
    if isinstance(cause, error.HTTPError):
        with cause:
            return {"status": cause.code, "reason": "http"}
    if isinstance(cause, error.URLError):
        cause = cause.reason
    if isinstance(cause, ssl.SSLError):
        return {"reason": "tls"}
    if isinstance(cause, socket.gaierror):
        return {"reason": "dns"}
    if isinstance(cause, TimeoutError):
        return {"reason": "timeout"}
    if isinstance(cause, OSError):
        return {"reason": "network"}
    if isinstance(cause, (json.JSONDecodeError, UnicodeError, KeyError, TypeError, AttributeError, ValueError)):
        return {"reason": "format"}
    return {"reason": "unavailable"}


class DesktopProfiles:
    def __init__(self, session, emit):
        self.session = session
        self.emit = emit
        self.active = ""
        self.restored = False
        self.picks = {}
        self.default_connection = None

    def restore(self):
        if self.restored:
            return
        self.restored = True
        store = _read()
        if store["active"] == "codex" or store.get("disconnected") or (self.session.mode=="codex" and not store["active"]):
            self._disconnect()
        elif store["active"]:
            self._switch(store, store["active"], store["model"], restore=True)

    def _disconnect(self):
        self.default_connection = ("", "api", "", dict(provider="openai", model="", api_key="", base_url=""))
        self._apply_chat(self.default_connection)

    def _switch(self, store, identifier, model, *, restore=False):
        profile = _resolve(_catalog(store, self.session), identifier)
        chosen = _line(model or store.get("defaults",{}).get(identifier) or profile["model"])
        if identifier != "chatgpt":
            connection = _api({**profile, "model": chosen})
        if not restore:
            store.update(active=identifier, model=chosen, disconnected=False)
            store.setdefault("defaults",{})[identifier]=chosen
            settings.write_private(_path(), store)
        mode = identifier if identifier == "chatgpt" else "api"
        self._apply_chat((identifier, mode, chosen, connection if mode=="api" else dict(self.session.api)))

    def _connection(self):
        s=self.session
        return (self.active,s.mode,s.model,dict(s.api))

    def _apply_chat(self,connection):
        s=self.session
        previous=self._connection()
        self.active,s.mode,model,s.api=connection
        s.models[s.mode]=model
        old=s.model_context
        identity=s.context_identity()
        if previous != connection:
            old.window_tokens=None
            # A different credential/profile can invalidate provider replay even
            # if its public endpoint and model name happen to be identical.
            if old.identity == identity and previous[3].get("api_key") != s.api.get("api_key"):
                old.switch_identity(("changed", "", "", ""), s.history)
        old.switch_identity(identity, s.history)
        s.review_id=None
        s.snapshot()

    def resume_chat(self):
        if self.default_connection:
            self._apply_chat(self.picks.get(self.session.session_id,self.default_connection))
            self.handle("desktop_profiles",{})

    def _current(self, entries):
        if self.session.mode != "api":
            return self.session.mode if self.session.mode in entries else ""
        if self.active in entries and entries[self.active]["provider"] == self.session.api.get("provider"):
            return self.active
        if not self.session.model:
            return ""
        legacy = "legacy:" + self.session.api.get("provider", "openai")
        return legacy if legacy in entries else ""

    def handle(self, kind, data):
        with _STORE_LOCK:
            return self._handle(kind, data)

    def _handle(self, kind, data):
        self.restore()
        store = _read()
        identifier = data.get("id", "")
        response = {}
        if store["active"] == "codex":
            store.update(active="", model="", disconnected=True)
        if kind == "desktop_default_model":
            entries=_catalog(store,self.session)
            profile=_resolve(entries,identifier)
            chosen=_line(data["model"])
            if not chosen or len(chosen)>256 or (profile.get("api_key") and profile["api_key"] in chosen):
                raise ProfileError("Invalid model ID.")
            mode=identifier if identifier == "chatgpt" else "api"
            api=_api({**profile,"model":chosen}) if mode=="api" else dict(self.session.api)
            default_id=store["active"] or ((self.default_connection or (None,))[0] or self._current(entries))
            store.setdefault("defaults",{})[identifier]=chosen
            if identifier in store["items"]:
                row=store["items"][identifier]
                row["models"]=list(dict.fromkeys([*row.get("models",[]),row["model"]]))
                row["model"]=chosen
            if identifier==default_id:
                store.update(active=identifier,model=chosen)
            settings.write_private(_path(),store)
            if identifier==default_id:
                self.default_connection=(identifier,mode,chosen,api)
                if self.session.session_id not in self.picks:
                    self._apply_chat(self.default_connection)
            response.update(notice="default")
        elif kind == "desktop_chat_profile":
            if data.get("session") != self.session.session_id:
                raise ProfileError("Session changed.")
            profile=_resolve(_catalog(store,self.session),identifier)
            chosen=_line(data.get("model") or profile["model"])
            mode=identifier if identifier == "chatgpt" else "api"
            api=_api({**profile,"model":chosen}) if mode=="api" else dict(self.session.api)
            if not self.default_connection:
                old=self._connection()
                self.default_connection=(self._current(_catalog(store,self.session)),*old[1:])
            choice=(identifier,mode,chosen,api)
            self.picks[self.session.session_id]=choice
            self._apply_chat(choice)
            response.update(notice="chat")
        elif kind == "desktop_save_profile":
            previous = store["items"].get(identifier)
            if identifier and not previous:
                raise ProfileError("This profile is read-only. Create a new connection.")
            label = _line(data["label"])
            if not label:
                raise ProfileError("Enter a profile name.")
            identifier = identifier or "profile:" + uuid4().hex
            profile = _api(data, previous)
            if previous and any(previous.get(field) != profile.get(field) for field in ("provider", "base_url", "api_key")):
                store.get("windows", {}).pop(identifier, None)
                store.get("window_sources", {}).pop(identifier, None)
            key = profile["api_key"]
            if len(key) >= 6 and any(key in field for field in (label, profile["base_url"], profile["model"])):
                raise ProfileError("Keep the API key in the private key field only.")
            models = _model_list(data.get("models", (previous or {}).get("models", [])), key)
            hidden = store.get("removed_models",{}).get(identifier,[])
            if hidden:
                store["removed_models"][identifier] = [m for m in hidden if m not in models and m!=profile["model"]]
            store["items"][identifier] = {**profile, "label": label, "models": models}
            store.setdefault("defaults",{})[identifier]=profile["model"]
            if identifier == store["active"]:
                store["model"] = store["items"][identifier]["model"]
            settings.write_private(_path(), store)
            # A changed endpoint or key must not linger in any cached connection.
            choice = (identifier, "api", profile["model"], profile)
            if self.default_connection and self.default_connection[0] == identifier:
                self.default_connection = choice
            for sid,old in list(self.picks.items()):
                if old[0]==identifier:
                    self.picks[sid]=choice
            if self.active==identifier:
                self._apply_chat(choice)
            response.update(notice="saved", saved_id=identifier)
        elif kind == "desktop_switch_profile":
            self._switch(store, identifier, data.get("model"))
            self.default_connection=self._connection()
            self.picks.pop(self.session.session_id,None)
            response.update(notice="switched")
        elif kind == "desktop_delete_profile":
            entries = _catalog(store, self.session)
            _resolve(entries, identifier)
            current = self._current(entries)
            default = store["active"] or (self.default_connection or [current])[0]
            if identifier in (current,default) and not data.get("confirmed"):
                raise ProfileError("Confirm removal of the active connection.")
            if identifier in store["items"]:
                del store["items"][identifier]
            else:
                store.setdefault("removed", []).append(identifier)
            store.get("defaults",{}).pop(identifier,None)
            store.get("removed_models",{}).pop(identifier,None)
            store.get("windows",{}).pop(identifier,None)
            store.get("window_sources",{}).pop(identifier,None)
            if identifier == default:
                store.update(active="",model="",disconnected=True)
            settings.write_private(_path(), store)
            self.picks={k:v for k,v in self.picks.items() if v[0]!=identifier}
            if identifier == default:
                old=self._connection()
                self._disconnect()
                if current and current!=identifier:
                    self._apply_chat(old)
            elif identifier == current:
                self._apply_chat(self.default_connection)
            response.update(notice="deleted",deleted_id=identifier)
        elif kind == "desktop_restore_profiles":
            store.pop("removed", None)
            settings.write_private(_path(),store)
            response.update(notice="restored")
        elif kind == "desktop_remove_model":
            entries = _catalog(store,self.session)
            profile = _resolve(entries,identifier)
            removed = store.setdefault("removed_models",{})
            model = _line(data.get("model",""))
            if data.get("restore"):
                previous=removed.pop(identifier,[])
                if identifier in store["items"]:
                    profile["models"]=list(dict.fromkeys([*profile["models"],*previous]))
            else:
                if not _model_list([model],profile.get("api_key")):
                    raise ProfileError("Invalid model")
                default=store.get("defaults",{}).get(identifier) or profile["model"]
                if model==default or (self._current(entries)==identifier and self.session.model==model):
                    raise ProfileError("请先切换默认或当前模型 / Switch models first")
                removed[identifier]=list(dict.fromkeys([*removed.get(identifier,[]),model]))
                self.picks={sid:c for sid,c in self.picks.items() if (c[0],c[2])!=(identifier,model)}
                if identifier in store["items"]:
                    profile["models"]=[m for m in profile["models"] if m!=model]
            settings.write_private(_path(),store)
            response.update(notice="models")
        entries = _catalog(store, self.session)
        active = self._current(entries)
        default_id=store["active"] or (self.default_connection[0] if self.default_connection else active)
        items = []
        for key, profile in entries.items():
            row = {field: profile[field] for field in ("provider", "label", "model", "base_url")}
            row["saved_model"] = row["model"]
            row["removed_models"] = store.get("removed_models",{}).get(key,[])
            row["windows"] = (store.get("windows",{}).get(key,{})
                              if store.get("window_sources",{}).get(key)==_window_source(profile) else {})
            row["models"] = [m for m in profile.get("models", []) if m not in row["removed_models"]]
            row["is_default"] = key == default_id
            row["default_model"] = (store.get("defaults",{}).get(key)
                or (store.get("model") if key==store["active"] else "") or row["model"])
            row["model"]=row["default_model"]
            if key == active:
                row["model"] = self.session.model
            row.update(id=key, has_key=bool(profile.get("api_key")), active=key == active,
                       editable=key in store["items"])
            items.append(row)
        self.emit("provider_profiles", {"active": active, "items": items, "removed":len(store.get("removed",[])), **response})

    def preview(self, data):
        """Only the explicit discovery button sends a request. Never save drafts."""
        started=monotonic()
        event={"request":data.get("request"),"models":[]}
        try:
            store=_read()
            previous=store["items"].get(data.get("id"))
            draft=_api({**data,"model":data.get("model") or "discovery"},previous)
            key=draft["api_key"]
            result=_models(draft)
            event["models"]=list(dict.fromkeys(m.strip() for m in result if isinstance(m,str)
                and m.strip() and m.isprintable() and len(m)<=256 and (not key or key not in m)))[:2048]
        except ProfileError as exc:
            event["error"]=str(exc)
        except Exception as exc:
            event.update(error="unavailable", **_discovery_failure(exc))
        event["elapsed"]=round(1000*(monotonic()-started))
        self.emit("profile_preview",event)

    def discover(self, identifier):
        started = monotonic()
        event = {"profile_id": identifier, "provider": "", "models": []}
        try:
            profile = _resolve(_catalog(_read(), self.session), identifier)
            event["provider"] = profile["provider"]
            windows = {}
            if identifier=="chatgpt":
                catalog=self.session.chatgpt_models(refresh=True)
                windows={k:v["window"] for k,v in catalog.items() if type(v.get("window")) is int and v["window"]>0}
                models=list(catalog)
            else:
                models = _models(profile, windows)
            key = profile.get("api_key")
            event["models"] = list(dict.fromkeys(m for m in models if isinstance(m, str)
                and m and m.isprintable() and len(m) <= 256 and (not key or key not in m)))
            event["windows"] = {m:windows[m] for m in event["models"] if m in windows}
            try:
                with _STORE_LOCK:
                    store = _read()
                    latest = _catalog(store, self.session).get(identifier)
                    if not latest or any(latest.get(field) != profile.get(field) for field in ("provider", "base_url", "api_key")):
                        self.emit("model_choices", {"profile_id": identifier, "models": [], "stale": True})
                        return
                    store.setdefault("windows", {})[identifier] = event["windows"]
                    store.setdefault("window_sources", {})[identifier] = _window_source(profile)
                    settings.write_private(_path(), store)
            except (OSError, ValueError, KeyError, TypeError):
                pass
        except Exception as exc:
            event.update(_discovery_failure(exc))
            event["error"] = "Could not list models for this connection."
            self.emit("api_error", {"message": event["error"]})
        event["elapsed"] = round((monotonic()-started)*1000)
        self.emit("model_choices", event)
