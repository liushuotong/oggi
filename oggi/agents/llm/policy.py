"""Shared model-call retry and recovery policy for oggi providers."""
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
import errno
import json
import math
import random
import re
import socket
import time


OFFLINE_NAMES = {"ENOTFOUND", "EAI_AGAIN", "ENETUNREACH", "EHOSTUNREACH", "ENETDOWN"}
OFFLINE_ERRNOS = {
    getattr(errno, name) for name in OFFLINE_NAMES if hasattr(errno, name)
}
RETRY_STATUSES = {408, 425, 429, 500, 502, 503, 504, 529}
QUOTA_RE = re.compile(
    r"insufficient_quota|no api fallback|plan limits|exceeded your current quota|"
    r"billing_hard_limit|credit balance is too low",
    re.I,
)
TLS_RE = re.compile(
    r"ERR_CERT_|ERR_TLS_CERT_|SELF_SIGNED_CERT|certificate verify failed|self[ -]signed certificate|"
    r"SSLCertVerificationError|CERTIFICATE_VERIFY_FAILED|UNKNOWN_CA|CERT_HAS_EXPIRED",
    re.I,
)
OVERFLOW_RE = re.compile(
    r"context[_ -]?(?:length|window|overflow|size)|maximum context|too many tokens|"
    r"exceeds.{0,40}(?:context|token)|input.{0,30}too (?:long|large)",
    re.I,
)


def parse_retry_after(raw, now=None):
    """Return non-negative delay seconds from numeric or HTTP-date Retry-After."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    try:
        value = float(text)
        return max(0.0, value) if value >= 0 else None
    except ValueError:
        pass
    try:
        ts = parsedate_to_datetime(text).timestamp()
        base = time.time() if now is None else now
        return max(0.0, ts - base)
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass(frozen=True)
class RetryConfig:
    max_attempts: int = 5
    base_delay: float = 1.0
    max_delay: float = 10.0
    jitter: float = 0.25
    retry_after_cap: float = 180.0
    offline_window: float = 45.0
    max_recoveries: int = 3
    max_validation_retries: int = 2

    @classmethod
    def from_api(cls, api):
        raw = (api or {}).get("retry_config") or {}
        if not isinstance(raw, dict):
            return cls()
        values = {}
        for key in cls.__dataclass_fields__:
            if key not in raw:
                continue
            value = raw[key]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                continue
            if isinstance(value, float) and not math.isfinite(value):
                continue
            if key in ("max_attempts", "max_recoveries", "max_validation_retries"):
                values[key] = int(min(value, 100))
            elif key == "jitter":
                values[key] = float(min(value, 1.0))
            else:
                values[key] = float(min(value, 3600.0))
        if "max_attempts" in values and values["max_attempts"] < 1:
            values["max_attempts"] = 1
        return cls(**values)


class ModelEndpointError(RuntimeError):
    """Structured transport failure carrying status, headers and failure phase."""

    def __init__(self, message, *, status=None, retry_after=None, kind=None, code=None, phase=None, body=""):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        self.kind_hint = kind
        self.code = code
        self.phase = phase
        self.body = body or ""


@dataclass(frozen=True)
class Failure:
    category: str
    retryable: bool
    status: int | None = None
    retry_after: float | None = None
    offline: bool = False
    recoverable_overflow: bool = False


def _status_of(exc):
    status = getattr(exc, "status", None)
    if type(status) is int:
        return status
    m = re.search(r"HTTP (\d{3})\b", str(exc))
    return int(m.group(1)) if m else None


def _errno_name(exc):
    code = getattr(exc, "code", None)
    if isinstance(code, str) and code:
        return code
    raw = getattr(exc, "errno", None)
    if type(raw) is int and raw > 0:
        return errno.errorcode.get(raw)
    return None


def classify_exception(exc):
    if isinstance(exc, InterruptedError):
        return Failure("cancelled", False)
    status = _status_of(exc)
    body = getattr(exc, "body", "") or ""
    hint = getattr(exc, "kind_hint", None)
    code_name = _errno_name(exc)
    reason = getattr(exc, "reason", None)
    if reason is not None and code_name is None:
        code_name = _errno_name(reason)
    retry_after = parse_retry_after(getattr(exc, "retry_after", None))

    if hint == "tls" or TLS_RE.search(f"{type(exc).__name__} {code_name or ''} {exc}"):
        return Failure("tls", False, status=status)

    text = f"{body} {exc}"
    if status in (400, 413, 422) and OVERFLOW_RE.search(text):
        return Failure("context_overflow", False, status=status, recoverable_overflow=True)

    if QUOTA_RE.search(text):
        return Failure("quota", False, status=status)
    if status == 429:
        return Failure("rate_limit", True, status=status, retry_after=retry_after)
    if status in (503, 529):
        return Failure("overload", True, status=status, retry_after=retry_after)
    if status == 408:
        return Failure("timeout", True, status=status, retry_after=retry_after)
    if status in RETRY_STATUSES:
        return Failure("server", True, status=status, retry_after=retry_after)
    if status is not None:
        return Failure("http", False, status=status)

    if code_name in OFFLINE_NAMES or hint == "unreachable" or isinstance(exc, socket.gaierror):
        return Failure("unreachable", True, offline=True)
    if isinstance(exc, TimeoutError) or code_name == "ETIMEDOUT" or hint == "timeout" or isinstance(reason, TimeoutError):
        return Failure("timeout", True)
    if hint == "stream_incomplete" or "Incomplete model stream" in str(exc):
        return Failure("stream", True)
    if hint == "network" or (isinstance(exc, OSError) and not isinstance(exc, FileNotFoundError)):
        return Failure("network", True)
    return Failure("other", False)


class _Rejected(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _cancelled(cancel):
    return cancel is not None and cancel.is_set()


def _wait(seconds, cancel, sleeper):
    if seconds <= 0:
        return bool(_cancelled(cancel))
    if sleeper is not None:
        return bool(sleeper(seconds, cancel))
    if cancel is not None and hasattr(cancel, "wait"):
        return bool(cancel.wait(seconds))
    time.sleep(seconds)
    return False


def _backoff(config, index, rng):
    base = min(config.base_delay * (2 ** max(0, index)), config.max_delay)
    factor = 1.0 + (rng.random() * 2 - 1) * config.jitter if rng is not None else 1.0
    return max(0.05, base * factor)


def _truncate_text(text, limit):
    if len(text) <= limit:
        return text
    head = int(limit * 0.65)
    tail = limit - head - 80
    return text[:head] + "\n...[中段已省略，完整内容已外溢或可在前文查阅]...\n" + text[-max(0, tail):]


def _msg_units(msgs):
    """Group messages so assistant tool_calls always stay with their tool replies."""
    units = []
    i = 0
    while i < len(msgs):
        group = [msgs[i]]
        if msgs[i].get("tool_calls"):
            i += 1
            while i < len(msgs) and msgs[i].get("role") == "tool":
                group.append(msgs[i])
                i += 1
            units.append(group)
            continue
        i += 1
        units.append(group)
    return units


def trim_messages(messages, target_bytes=110000, keep_recent=4):
    """Compact an active tool loop in place-safe way after a context overflow."""
    if not messages:
        return None
    first_user = next((i for i, m in enumerate(messages) if m.get("role") == "user"), None)
    prefix = [messages[0]] if messages[0].get("role") == "system" else []
    start = 1 if prefix else 0
    if first_user is not None and first_user >= start:
        prefix.append(messages[first_user])
        start = first_user + 1

    body = []
    for unit in _msg_units(messages[start:]):
        row = []
        for m in unit:
            item = dict(m)
            if item.get("role") in ("tool", "user") and isinstance(item.get("content"), str) and len(item["content"]) > 6000:
                item["content"] = _truncate_text(item["content"], 6000)
            row.append(item)
        body.append(row)

    def build(units):
        out = [*prefix]
        for unit in units:
            out.extend(unit)
        return out

    candidate = build(body)
    units = body
    while len(units) > keep_recent and len(json.dumps(candidate, ensure_ascii=False).encode("utf-8")) > target_bytes:
        units = units[1:]
        candidate = build(units)
    if len(json.dumps(candidate, ensure_ascii=False).encode("utf-8")) >= len(json.dumps(messages, ensure_ascii=False).encode("utf-8")) and len(candidate) == len(messages):
        tail = [m for unit in body[-keep_recent:] for m in unit] if keep_recent else []
        candidate = build([]) + tail if tail else build([])
    return candidate if candidate else [messages[0]]


def run_with_policy(fn, *, cancel=None, config=None, recover=None, validate=None,
                    on_event=None, on_reset=None, sleeper=None, rng=None, initial_messages=None):
    """Run model attempt callable with retries and request recoveries.

    fn receives a mutable attempt state dict containing messages, attempt, recoveries
    and validation_error. Only a complete validated return value is returned; failed
    attempts never become part of the caller's committed history.
    """
    config = config or RetryConfig()
    rng = rng if rng is not None else random.Random()
    state = {"messages": list(initial_messages) if initial_messages is not None else None,
             "attempt": 1, "recoveries": [], "validation_error": None}
    transport_failures = 0
    validation_retries = 0
    recoveries_used = 0
    offline_since = None

    def notify(kind, failure, delay=0.0):
        if on_event:
            try:
                on_event({
                    "type": kind, "category": failure.category, "status": failure.status,
                    "attempt": transport_failures + 1, "delay": round(delay, 2),
                })
            except Exception:
                pass

    while True:
        if _cancelled(cancel):
            raise InterruptedError("Cancelled")
        try:
            result = fn(state)
            if validate is not None:
                reason = validate(result)
                if reason:
                    raise _Rejected(reason)
            return result
        except _Rejected as rejected:
            if _cancelled(cancel):
                raise InterruptedError("Cancelled") from None
            failure = Failure("validation", True)
            if on_reset:
                on_reset()
            if validation_retries < config.max_validation_retries:
                validation_retries += 1
                state["validation_error"] = rejected.reason
                state["attempt"] += 1
                notify("retry", failure, 0.3)
                if _wait(0.3, cancel, sleeper):
                    raise InterruptedError("Cancelled") from None
                continue
            err = ValueError(f"Model response rejected by validator: {str(rejected.reason)[:200]}")
            err.policy_exhausted = True
            raise err from None
        except Exception as exc:
            if _cancelled(cancel):
                raise InterruptedError("Cancelled") from None
            if isinstance(exc, InterruptedError):
                raise
            failure = classify_exception(exc)
            if failure.recoverable_overflow and recover and recoveries_used < config.max_recoveries:
                applied = recover(failure, state)
                if applied:
                    recoveries_used += 1
                    state["recoveries"] = list(state.get("recoveries", [])) + [failure.category]
                    state["validation_error"] = None
                    if on_reset:
                        on_reset()
                    notify("recover", failure, 0.0)
                    continue
            if not failure.retryable:
                raise
            if failure.offline:
                now = time.monotonic()
                if offline_since is None:
                    offline_since = now
                remaining = config.offline_window - (now - offline_since)
                if remaining <= 0 or transport_failures + 1 >= config.max_attempts:
                    exc.policy_exhausted = True
                    raise
                delay = min(max(0.5, config.base_delay * (2 ** min(transport_failures, 5))), 30.0)
                delay = min(remaining, delay * (1.0 + rng.random() * config.jitter))
                transport_failures += 1
                notify("offline", failure, delay)
                state["attempt"] += 1
                if on_reset:
                    on_reset()
                if _wait(delay, cancel, sleeper):
                    raise InterruptedError("Cancelled") from None
                continue
            offline_since = None
            if transport_failures + 1 >= config.max_attempts:
                exc.policy_exhausted = True
                raise
            delay = _backoff(config, transport_failures, rng)
            if failure.retry_after is not None:
                delay = max(delay, min(failure.retry_after, config.retry_after_cap))
            transport_failures += 1
            state["attempt"] = transport_failures + 1
            if on_reset:
                on_reset()
            notify("retry", failure, delay)
            if _wait(delay, cancel, sleeper):
                raise InterruptedError("Cancelled") from None
