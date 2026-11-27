"""Deterministic CI log analysis with secret redaction."""

import re

from ..agents.untrusted import redact_secrets


SECRET_ASSIGN = re.compile(
    r"""(?i)\b([A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*)\s*[=:]\s*(?:"[^"\n]*"|'[^'\n]*'|[^\s]+)"""
)

ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")

CONTROL = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]"
)

FAILURE = re.compile(
    r"^(?:FAIL(?:ED)?\b|ERROR\b|[●✕×✗]|"
    r".+\bFAILED(?:\s+\[\s*\d+%\])?$)",
    re.IGNORECASE,
)

ERROR = re.compile(
    r"Traceback|AssertionError|Error:|Exception:|"
    r"^\s*(?:FAIL|FAILED|ERROR)\b",
    re.IGNORECASE,
)


def _sanitize(text: str) -> str:
    text = ANSI.sub("", text)
    text = CONTROL.sub("", text)

    text = SECRET_ASSIGN.sub(
        lambda m: f"{m.group(1)}=[REDACTED:{m.group(1)}]",
        text,
    )

    return redact_secrets(text)


def parse_ci_log(log: str) -> dict:
    """Extract observable failure details without executing log content."""

    lines = _sanitize(log or "").splitlines()

    failing = []
    expected = []
    received = []
    env = {}
    error_indices = []
    exit_code = None

    for i, raw in enumerate(lines):
        line = raw.strip()

        line = re.sub(
            r"^\d{4}-\d{2}-\d{2}T\S+\s+",
            "",
            line,
        )

        if FAILURE.search(line):
            if line not in failing:
                failing.append(line)
            error_indices.append(i)

        if re.match(r"Expected\b", line, re.I):
            expected.append(line)

        if re.match(r"(Received|Actual)\b", line, re.I):
            received.append(line)

        if ERROR.search(line):
            error_indices.append(i)

        for key, value in re.findall(
            r"\b(TZ|NODE_ENV|LANG|LC_ALL|CI|PYTHONHASHSEED)"
            r"\s*[=:]\s*[\"']?([A-Za-z0-9_./+:-]+)",
            line,
        ):
            env[key] = value

        runtime = re.search(
            r"\b(Node(?:\.js)?|Python|npm)\s+v?(\d+\.\d+(?:\.\d+)?)",
            line,
            re.I,
        )

        if runtime:
            env[runtime.group(1).lower()] = runtime.group(2)

        match = re.search(
            r"(?:exit(?:ed)?\s+(?:with\s+)?code|exit_code)"
            r"\s*[:=]?\s*(-?\d+)",
            line,
            re.I,
        )

        if match:
            exit_code = int(match.group(1))

    context = set()

    for i in error_indices:
        context.update(
            range(max(0, i - 15), min(len(lines), i + 15))
        )

        if len(context) >= 300:
            break

    return {
        "failing": failing[:20],
        "expected": expected[:5],
        "received": received[:5],
        "env": env,
        "exit_code": exit_code,
        "error_lines": [
            lines[i][:1000] for i in sorted(context)[:300]
        ],
    }
