"""OGGI's own local Sign in with ChatGPT registration. Never read another app's tokens."""
import base64
from contextlib import contextmanager
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import secrets
import tempfile
import time
from urllib import error, parse, request
import uuid
import webbrowser

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
GRANT = "chatgpt.tokens.use.direct"
TOKEN = ISSUER + "/api/accounts/oauth/token"
REVOKE = ISSUER + "/api/accounts/oauth/revoke"
USAGE = "https://chatgpt.com/settings/usage"
LOGIN_CLOCK_SKEW_SECONDS = 15


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_request(url, *, body=None, headers=None, timeout=30):
    # The three fixed origins/paths are chosen by the caller, never from the model or workspace.
    return request.build_opener(_NoRedirect).open(request.Request(url, data=body, headers=headers or {}),
                                                  timeout=timeout)


def _form(url, fields):
    try:
        with open_request(url, body=parse.urlencode(fields).encode(),
                          headers={"Content-Type": "application/x-www-form-urlencoded"}) as response:
            return json.loads(response.read()) if url == TOKEN else None
    except error.HTTPError as exc:
        with exc:
            if url == TOKEN and exc.code in (400, 401, 403):
                raise ValueError(f"ChatGPT authorization rejected (HTTP {exc.code}). Use /login again.") from None
            raise ValueError(f"ChatGPT authorization service returned HTTP {exc.code}.") from None
    except (error.URLError, OSError) as exc:
        raise ValueError("Could not reach the ChatGPT authorization service.") from exc


def _directory():
    root = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return root / "oggi" / "agents"


@contextmanager
def _state(*, write=False):
    """Serialize multi-process updates including rotating refresh tokens on POSIX."""
    if os.name != "posix":
        raise ValueError("Direct ChatGPT sign-in requires macOS or Linux. Use /api on native Windows.")
    import fcntl
    directory = _directory()
    if not write and not directory.exists():
        yield {"profiles": [], "active": None}
        return
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077:
        raise ValueError(f"OGGI credentials require an owner-only directory (0700): {directory}")
    lock = os.open(directory / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
    dest = directory / "chatgpt.json"
    try:
        fcntl.flock(lock, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
        if dest.exists():
            if dest.stat().st_uid != os.getuid() or dest.stat().st_mode & 0o077:
                raise ValueError("OGGI credentials require owner-only file permissions (0600).")
            state = json.loads(dest.read_text())
        else:
            state = {"profiles": [], "active": None, "host": "urn:uuid:" + str(uuid.uuid4())}
        yield state
        if write:
            with tempfile.NamedTemporaryFile("w", dir=directory, delete=False) as out:
                tmp = Path(out.name)
                try:
                    json.dump(state, out)
                    out.flush()
                    os.fsync(out.fileno())
                except BaseException:
                    tmp.unlink(missing_ok=True)
                    raise
            try:
                os.replace(tmp, dest)
            finally:
                tmp.unlink(missing_ok=True)
    finally:
        os.close(lock)


def _find(state, client):
    return next((p for p in state["profiles"] if p["client"] == client), None)


def _label(p):
    return f"Account {p['number']}" + (f" ({p['email']})" if p.get("email") else "")


def has_connection():
    with _state() as state:
        p = _find(state, state["active"])
        return bool(p and p.get("access_token") and GRANT in p.get("scopes", ()))


def account(number=None):
    with _state(write=number is not None) as state:
        if number is not None:
            profile = next((p for p in state["profiles"] if str(p["number"]) == number), None)
            if not profile:
                raise ValueError("Choose a saved account from /account.")
            state["active"] = profile["client"]
        return "\n".join(
            f"{'*' if p['client'] == state['active'] else '-'} {_label(p)} — "
            + ("plan enabled" if p.get("access_token") and GRANT in p.get("scopes", ()) else "not connected")
            for p in state["profiles"]) or "No OGGI ChatGPT account. Use /login (Continue with ChatGPT)."


def _identity(encoded, client, nonce=None):
    import jwt
    try:
        with open_request(ISSUER + "/.well-known/jwks.json") as response:
            keys = jwt.PyJWKSet.from_json(response.read())
        kid = jwt.get_unverified_header(encoded)["kid"]
        claims = jwt.decode(encoded, keys[kid].key, algorithms=["RS256"], issuer=ISSUER,
                            audience=client, leeway=LOGIN_CLOCK_SKEW_SECONDS,
                            options={"require": ["exp", "iss", "aud", "sub"]})
        # PyJWT applies leeway to expiration too. Keep the original expiry cutoff.
        if int(claims["exp"]) <= time.time():
            raise jwt.ExpiredSignatureError("Expired ID token")
        if nonce is not None and not hmac.compare_digest(claims.get("nonce", ""), nonce):
            raise ValueError("nonce mismatch")
        return claims
    except jwt.ImmatureSignatureError as exc:
        raise ValueError("ChatGPT ID token is not valid yet. Check your system clock and use /login again.") from exc
    except (jwt.PyJWTError, ValueError, TypeError, KeyError, OSError) as exc:
        raise ValueError("Could not verify the ChatGPT identity. Use /login again.") from exc


def _grant(data, previous=None):
    previous = previous or {}
    scopes = data.get("scope", " ".join(previous.get("scopes", []))).split()
    if GRANT not in scopes:
        raise ValueError("ChatGPT plan permission was not granted. Use /login again to enable it.")
    if not isinstance(data.get("access_token"), str) or not data["access_token"]:
        raise ValueError("ChatGPT did not issue an access token.")
    lifetime = int(data.get("expires_in", 0))
    if lifetime <= 0:
        raise ValueError("ChatGPT did not issue a valid token lifetime.")
    return {"scopes": scopes, "access_token": data["access_token"],
            "refresh_token": data.get("refresh_token", previous.get("refresh_token")),
            "expires": time.time() + lifetime}


def login(action, notify, cancel):
    try:
        import jwt.algorithms
        if not jwt.algorithms.has_crypto:
            raise ImportError
    except ImportError as exc:
        raise ValueError("Install OGGI's ChatGPT login dependency: python -m pip install 'PyJWT[crypto]>=2.10.1,<3'") from exc
    with _state(write=True) as state:
        host = state["host"]
        current = _find(state, state["active"])
        if current is None and state["profiles"]:
            current = state["profiles"][-1]
        if action == "new":
            current = None
        if current and action == "" and current["client"] == state["active"] and current.get("access_token"):
            return f"{_label(current)} selected. Use /login again to reauthorize."
        client = current["client"] if current else None

    verifier, nonce, expected = (secrets.token_urlsafe(40) for _ in range(3))
    result = {}
    class Callback(BaseHTTPRequestHandler):
        def do_GET(self):
            url = parse.urlsplit(self.path)
            q = parse.parse_qs(url.query)
            ok = (self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
                  and url.path == "/auth/callback" and q.get("state") == [expected])
            msg = b"Request not recognized."
            if ok:
                result.update({k: vals[0] for k, vals in q.items() if len(vals) == 1})
                msg = b"Return to OGGI in your terminal to see the sign-in result."
            self.send_response(200 if ok else 400)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(msg)

        def log_message(self, *args):
            pass  # Callback URLs contain one-time authorization codes.

    with HTTPServer(("127.0.0.1", 0), Callback) as server:
        uri = f"http://127.0.0.1:{server.server_port}/auth/callback"
        params = {"client_id": client or "dynamic_agent_client", "ext_agent_host_id": host,
                  "response_type": "code", "redirect_uri": uri, "state": expected, "nonce": nonce,
                  "code_challenge_method": "S256", "resource": RESOURCE,
                  "scope": "openid profile email offline_access resource.invoke " + GRANT,
                  "code_challenge": base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")}
        if not client:
            params["agent_name_hint"] = "OGGI"
        if action == "new":
            params["prompt"] = "select_account"
        url = ISSUER + "/api/accounts/authorize?" + parse.urlencode(params)
        notify("Continue with ChatGPT in the browser and enable plan usage for OGGI. Ctrl-C cancels.")
        if not webbrowser.open(url):
            # No ID-token hint, access token, or refresh token in this URL.
            notify("Open this URL on the machine running OGGI:\n" + url)
        server.timeout = 0.2
        deadline = time.monotonic() + 300
        while not result:
            if cancel.is_set():
                raise InterruptedError("ChatGPT sign-in cancelled.")
            if time.monotonic() >= deadline:
                raise ValueError("ChatGPT sign-in expired. Use /login to start again.")
            server.handle_request()
    if result.get("error") or not result.get("code"):
        raise ValueError("ChatGPT sign-in was denied or incomplete. No credentials exchanged.")
    issued = result.get("client_id", client)
    if not issued or issued == "dynamic_agent_client" or (client and issued != client):
        raise ValueError("ChatGPT did not return the expected application registration.")
    with _state(write=True) as state:
        p = _find(state, issued)
        if not p:
            state["profiles"].append({"client": issued, "number": len(state["profiles"]) + 1})
    data = _form(TOKEN, {"grant_type": "authorization_code", "client_id": issued, "code": result["code"],
                         "code_verifier": verifier, "redirect_uri": uri, "resource": RESOURCE})
    claims = _identity(data.get("id_token"), issued, nonce)
    grant = _grant(data)
    with _state(write=True) as state:
        p = _find(state, issued)
        if p.get("sub") and p["sub"] != claims["sub"]:
            raise ValueError("ChatGPT returned a different account. Use /login new to add it.")
        p.update(grant, sub=claims["sub"], email=claims.get("email"))
        state["active"] = issued
        return f"{_label(p)} connected. ChatGPT plan usage enabled for OGGI."


def credential():
    with _state() as state:
        current = _find(state, state["active"])
        if not current or not current.get("access_token") or GRANT not in current.get("scopes", ()):
            raise ValueError("No authorized OGGI ChatGPT plan. Use /login, or /login codex for a local Codex login.")
        if current["expires"] > time.time() + 60:
            return current["access_token"]
        client = current["client"]
    # Recheck under the exclusive lock in case another process refreshed first.
    with _state(write=True) as state:
        if state["active"] != client:
            raise ValueError("The active OGGI account changed. Submit the request again.")
        p = _find(state, state["active"])
        if not p or not p.get("access_token") or GRANT not in p.get("scopes", ()):
            raise ValueError("No authorized OGGI ChatGPT plan. Use /login, or /login codex for a local Codex login.")
        if p["expires"] <= time.time() + 60:
            if not p.get("refresh_token"):
                raise ValueError("ChatGPT authorization expired. Use /login again.")
            data = _form(TOKEN, {"grant_type": "refresh_token", "client_id": p["client"],
                                 "refresh_token": p["refresh_token"], "resource": RESOURCE})
            replacement = _grant(data, p)
            if data.get("id_token") and _identity(data["id_token"], p["client"])["sub"] != p["sub"]:
                raise ValueError("ChatGPT returned a different account during refresh. Use /login again.")
            p.update(replacement)
        return p["access_token"]


def logout():
    with _state(write=True) as state:
        p = _find(state, state["active"])
        if not p:
            return "No OGGI account selected."
        message = f"{_label(p)} signed out of OGGI."
        if p.get("refresh_token"):
            try:
                _form(REVOKE, {"token": p["refresh_token"], "token_type_hint": "refresh_token", "client_id": p["client"]})
            except ValueError:
                message += " Remote revocation could not be confirmed. Disconnect OGGI in ChatGPT settings."
        for field in ("access_token", "refresh_token", "scopes", "expires"):
            p.pop(field, None)
        # Keep the registration selected so a future sign-in reuses its client ID.
        return message
