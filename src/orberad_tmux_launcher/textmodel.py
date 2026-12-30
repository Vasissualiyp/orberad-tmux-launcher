"""One call to a model server, bounded in time and output.

The HTTP half of `oneshot.py` of the plugin name-topics (orberad_name_topics, AGPL-3.0-or-later,
the licence of this file too), without its command backend and without keys from the
environment: a key belongs in a file of mode 0600."""

from __future__ import annotations

import http.client
import ipaddress
import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit


class OneShotError(Exception):
    """`code`: "config" | "timeout" | "failed" | "too_large" | "http"."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code, self.text = code, text


@dataclass(frozen=True)
class Backend:
    url: str  # base URL, e.g. "http://127.0.0.1:11434" or "https://llm.example.com/v1"
    model: str
    api: str = "openai"  # "openai" | "ollama"
    key_file: str = ""  # bearer token from a file only its owner can read
    allow_http: bool = False  # http:// to a host that is not loopback
    timeout_s: float = 60.0  # 1..600
    max_output: int = 65536  # bytes read from the answer, 1024..1048576
    max_tokens: int = 400  # asked of the model, 16..4096


SECRET_MODE_MASK = 0o077
_MAX_KEY = 4096


def _bad(why: str) -> OneShotError:
    return OneShotError("config", why)


def _string(values: Mapping[str, Any], name: str, default: str = "") -> str:
    value = values.get(name, default)
    if not isinstance(value, str) or "\0" in value:
        raise _bad(f"model.{name} must be a string")
    return value


def _number(values: Mapping[str, Any], name: str, default: Any, low: int, high: int) -> Any:
    value = values.get(name, default)
    kinds = (int, float) if isinstance(default, float) else (int,)
    if isinstance(value, bool) or not isinstance(value, kinds) or not low <= value <= high:
        raise _bad(f"model.{name} must be a number from {low} to {high}")
    return value


def _loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _http_fields(values: Mapping[str, Any]) -> dict[str, Any]:
    url = _string(values, "url")
    allow_http = values.get("allow_http", False)
    if not isinstance(allow_http, bool):
        raise _bad("model.allow_http must be true or false")
    try:
        parts = urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        raise _bad("model.url is not a valid URL") from None
    if parts.scheme not in ("http", "https") or not host:
        raise _bad("model.url must start with https:// (or http:// for this computer)")
    if "@" in parts.netloc:
        raise _bad("model.url must not hold a user name or password")
    if parts.scheme == "http" and not (allow_http or _loopback(host)):
        raise _bad("model.url: http:// to another computer needs model.allow_http = true")
    api = _string(values, "api", "openai")
    if api not in ("openai", "ollama"):
        raise _bad('model.api must be "openai" or "ollama"')
    if not _string(values, "model"):
        raise _bad("model.model is required")
    return {
        "url": url,
        "api": api,
        "allow_http": allow_http,
        "key_file": _string(values, "key_file"),
    }


def backend_from(values: Mapping[str, Any]) -> Backend | None:
    """The `model` table of the settings; None when no url is set."""
    if not values or not values.get("url"):
        return None
    return Backend(
        model=_string(values, "model"),
        timeout_s=_number(values, "timeout_s", 60.0, 1, 600),
        max_output=_number(values, "max_output", 65536, 1024, 1048576),
        max_tokens=_number(values, "max_tokens", 400, 16, 4096),
        **_http_fields(values),
    )


def _token(backend: Backend) -> str:
    if not backend.key_file:
        return ""
    try:
        with open(os.path.expanduser(backend.key_file), "rb") as handle:
            info = os.fstat(handle.fileno())
            data = handle.read(_MAX_KEY + 1)
    except OSError:
        raise _bad("model.key_file cannot be read") from None
    if info.st_mode & SECRET_MODE_MASK:
        raise _bad("model.key_file must be readable by its owner only (chmod 600)")
    if len(data) > _MAX_KEY:
        raise _bad("model.key_file is too large")
    token = data.decode("ascii", "replace").strip()
    if not token or not token.isascii() or not token.isprintable():
        raise _bad("the model key is empty or not a token")
    return token


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None  # the 3xx answer is then an error


def _post(url: str, body: dict[str, Any], token: str, backend: Backend) -> bytes:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    handlers: list[Any] = [_NoRedirect()]
    if _loopback(urlsplit(url).hostname or ""):
        handlers.append(urllib.request.ProxyHandler({}))  # never through a proxy
    opener = urllib.request.build_opener(*handlers)
    deadline = time.monotonic() + backend.timeout_s
    # the scheme was checked by backend_from
    request = urllib.request.Request(url, json.dumps(body).encode(), headers, method="POST")  # noqa: S310
    received = bytearray()
    try:
        with opener.open(request, timeout=backend.timeout_s) as reply:
            while part := reply.read1(65536):
                received += part
                if len(received) > backend.max_output:
                    raise OneShotError("too_large", "the model's answer is too large")
                if time.monotonic() > deadline:
                    raise OneShotError("timeout", "the model server took too long")
    except urllib.error.HTTPError as error:
        error.close()
        raise OneShotError("http", f"the model server answered {error.code}") from None
    except (OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", error)
        if isinstance(reason, TimeoutError):
            raise OneShotError("timeout", "the model server took too long") from None
        raise OneShotError("failed", f"cannot reach the model server: {reason}") from None
    except ValueError:
        raise _bad("model.url cannot be requested") from None
    return bytes(received)


def _ask_http(backend: Backend, system: str, prompt: str) -> str:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    body: dict[str, Any] = {"model": backend.model, "messages": messages, "stream": False}
    if backend.api == "openai":
        path = "/chat/completions"
        body.update(temperature=0, max_tokens=backend.max_tokens)
    else:
        path = "/api/chat"
        body["options"] = {"temperature": 0, "num_predict": backend.max_tokens}
    raw = _post(backend.url.rstrip("/") + path, body, _token(backend), backend)
    try:
        data = json.loads(raw)
        if backend.api == "openai":
            content = data["choices"][0]["message"]["content"]
        else:
            content = data["message"]["content"]
    except (ValueError, LookupError, TypeError, RecursionError):
        content = None
    if not isinstance(content, str):
        raise OneShotError("failed", "the model server's answer has an unexpected shape")
    return content


def extract_json(text: str) -> dict[str, Any] | None:
    """The whole text as a JSON object, else the first object found inside it."""
    try:
        value = json.loads(text.strip())
        return value if isinstance(value, dict) else None
    except (ValueError, RecursionError):
        pass
    decoder = json.JSONDecoder()
    start = text.find("{")
    for _ in range(100):  # bounded: every failed try may scan far
        if start < 0:
            break
        try:
            value, _end = decoder.raw_decode(text, start)
        except (ValueError, RecursionError):
            value = None
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    return None


def ask(backend: Backend, system: str, prompt: str) -> str:
    """The model's reply text; OneShotError on any failure."""
    return _ask_http(backend, system, prompt)
