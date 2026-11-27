"""Persistent JSONL audit trail for Verdict."""

import json
import os
import re
import hashlib
from pathlib import Path
from threading import RLock

from ..models import TraceEvent, TraceType
from ..agents.untrusted import clean


SENSITIVE_FIELD = re.compile(
    r"(?:^|_)(?:token|password|secret|api_key|credential|authorization|private_key)(?:$|_)",
    re.I,
)

SECRET_ASSIGN = re.compile(
    r"""(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)[A-Z0-9_]*)\s*[:=]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s]+)"""
)


def sanitize(value):
    """Redact sensitive values before writing to disk."""

    if isinstance(value, str):
        value = SECRET_ASSIGN.sub(
            lambda m: f"{m.group(1)}=[REDACTED:{m.group(1)}]",
            value,
        )
        return clean(value, 8000)

    if isinstance(value, dict):
        result = {}

        for key, item in value.items():
            safe_key = clean(str(key), 300)

            if SENSITIVE_FIELD.search(str(key)):
                result[safe_key] = "[REDACTED]"
            else:
                result[safe_key] = sanitize(item)

        return result

    if isinstance(value, (list, tuple)):
        return [sanitize(item) for item in value]

    return value


class TraceWriter:
    """File-backed implementation of the TraceSink protocol."""

    def __init__(self, path, fresh: bool = False):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if fresh and self.path.exists():   # a new run of the same case id: keep the old trace, never mix runs
            os.replace(self.path, self.path.with_suffix(".prev.jsonl"))
        self.events = []
        self._lock = RLock()

    def emit(self, event: TraceEvent) -> None:
        payload = sanitize(event.model_dump(mode="json"))
        safe_event = TraceEvent.model_validate(payload)
        line = safe_event.to_jsonl() + "\n"

        with self._lock:
            fd = os.open(
                self.path,
                os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                0o600,
            )

            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(line)
                fh.flush()
                os.fsync(fh.fileno())

            self.events.append(safe_event)

    def of_type(self, event_type: TraceType):
        with self._lock:
            return [
                event for event in self.events
                if event.type == event_type
            ]

    def read_events(self):
        with self._lock:
            if not self.path.exists():
                return []

            with self.path.open(encoding="utf-8") as fh:
                return [
                    TraceEvent.model_validate(json.loads(line))
                    for line in fh
                    if line.strip()
                ]


def evidence_sha256(path):
    """Calculate the SHA-256 digest of an existing evidence file."""

    digest = hashlib.sha256()

    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)

    return digest.hexdigest()


def verify_evidence(path, expected_sha256):
    """Check whether an evidence file matches its recorded digest."""

    return evidence_sha256(path) == expected_sha256
