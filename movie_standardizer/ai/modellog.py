"""Full transcript log of every model call, one JSON object per line.

Lives next to classify.log as model_calls.jsonl so runs can be analysed later
(wasted thinking, ambiguous prompt rules). Non-ASCII text is written as-is.
"""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path

from .. import config

MAX_BYTES = 50 * 1024 * 1024   # rotate to model_calls.jsonl.1 past this size

_lock = threading.Lock()


def log_path() -> Path:
    return config.LOGS_DIR / "model_calls.jsonl"


def record(kind: str, messages: list[dict], thinking: str = "", reply: str = "",
           started: float | None = None, options: dict | None = None,
           think: bool | None = None, error: str | None = None,
           extra: dict | None = None) -> None:
    """Append one model call. Never raises: logging must not break a classify run."""
    entry = {
        "time":     datetime.now().isoformat(timespec="seconds"),
        "kind":     kind,
        "model":    config.OLLAMA_MODEL,
        "think":    think,
        "options":  options or {},
        "seconds":  round(time.time() - started, 1) if started else None,
        "messages": messages,
        "thinking": thinking,
        "reply":    reply,
        "error":    error,
    }
    if extra:
        entry.update(extra)
    try:
        path = log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry, ensure_ascii=False, default=str) + "\n"
        with _lock:
            if path.exists() and path.stat().st_size > MAX_BYTES:
                path.replace(path.with_name(path.name + ".1"))
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(line)
    except Exception:
        pass
