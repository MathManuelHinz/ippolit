"""The local language model: one question, one answer, through the model server's OpenAI-style API.

The server is the llama-server router of the local-llm-agent folder. It holds one model at a time,
so a model that is already loaded is always used: asking for another would unload it, perhaps in
the middle of something else (the morning briefing loads its own). Only when nothing is loaded is
settings.llm.model asked for, which the router then loads.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

from ..config import settings


class LlmError(Exception):
    """The model could not answer; the message says why, for the person."""


def _call(path: str, body: Optional[dict] = None, timeout: float = 10) -> Any:
    request = urllib.request.Request(
        settings.llm.url.rstrip("/") + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read() or b"null")


def pick_model() -> str:
    """The loaded model, else the configured one."""
    try:
        models = _call("/v1/models", timeout=5)["data"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise LlmError(f"the model server at {settings.llm.url} is not reachable ({e}); "
                       "start it with: systemctl --user start llm-server") from e
    loaded = [m["id"] for m in models if (m.get("status") or {}).get("value", "loaded") == "loaded"]
    if loaded:
        return loaded[0]
    ids = [m["id"] for m in models]
    if settings.llm.model in ids:
        return settings.llm.model
    if ids:
        return ids[0]
    raise LlmError("the model server has no models")


def ask(system: str, text: str) -> tuple[str, str]:
    """(answer, model). Waits up to settings.llm.timeout_s, loading of the model included."""
    model = pick_model()
    body = {"model": model, "temperature": 0.3, "max_tokens": 16000,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}]}
    try:
        out = _call("/v1/chat/completions", body, timeout=settings.llm.timeout_s)
    except urllib.error.HTTPError as e:
        raise LlmError(f"the model refused the request: {e.code} {e.read()[:300]!r}") from e
    except (OSError, ValueError) as e:
        raise LlmError(f"no answer from the model ({e})") from e
    try:
        choice = out["choices"][0]
        answer = (choice["message"].get("content") or "").strip()
    except (KeyError, IndexError, TypeError) as e:
        raise LlmError(f"the model's answer could not be read ({e})") from e
    if not answer:
        raise LlmError("the model returned no text"
                       + (" (it ran out of room while thinking)" if choice.get("finish_reason") == "length" else ""))
    return answer, model
