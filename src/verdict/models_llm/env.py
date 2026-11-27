"""Tiny .env loader (no extra dependency). Existing environment variables always win."""
from __future__ import annotations

import os


def load_dotenv(path: str = ".env") -> list[str]:
    """Load KEY=VALUE lines into os.environ. Returns the names loaded (never the values)."""
    if not path or not os.path.exists(path):
        return []
    loaded = []
    with open(path, encoding="utf-8-sig") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:]
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if " #" in value and not value.startswith(("'", '"')):
                value = value.split(" #", 1)[0].strip()
            value = value.strip('"').strip("'")
            if key and value and key not in os.environ:
                os.environ[key] = value
                loaded.append(key)
    return loaded
