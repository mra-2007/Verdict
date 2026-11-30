"""Deterministic security analysis of untrusted pull request diffs."""

import re

from .anticheat import (
    SKIP_PATTERNS,
    PROTECTED_PATHS,
    _is_test_path,
)
from ..agents.untrusted import clean, redact_obj, redact_secrets


INSTALL_SCRIPT = re.compile(
    r'"(?:preinstall|install|postinstall|prepare)"\s*:'
)

OUTBOUND_HOST = re.compile(
    r"https?://([A-Za-z0-9.-]+)"
)

_ENV_SIG = re.compile(r"(?:process\.env|os\.environ|getenv\s*\(|import\.meta\.env|\bsecrets\.)[^)\]\n]*", re.I)

ENV_ACCESS = re.compile(
    r"process\.env|os\.environ|getenv\s*\(|"
    r"import\.meta\.env|\bsecrets\.",
    re.I,
)

SECRET = re.compile(
    r"""(?i)\b[A-Z0-9_]*(?:TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*["']?\s*[:=]\s*["']?[^ \t"'{}\[\],]+"""
)

DEPENDENCY_FILES = {
    "package.json",
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "requirements.txt",
    "pyproject.toml",
    "poetry.lock",
    "Pipfile",
    "Pipfile.lock",
    "uv.lock",
    "Cargo.toml",
    "Cargo.lock",
    "go.mod",
    "go.sum",
}

DEPENDENCY_SECTION = re.compile(
    r'"(?:dependencies|devDependencies|'
    r'peerDependencies|optionalDependencies)"\s*:'
)


def static_diff_check(diff: str) -> dict:
    """Inspect a diff without executing code or accessing secrets."""

    flags = []
    seen = set()
    had: set[tuple[str, str, str]] = set()     # (file, kind, signature) found on removed lines
    current = ""
    in_dependencies = False
    in_hunk = False

    def add(kind, line=""):
        safe_file = clean(current, 300)

        if SECRET.search(line) or redact_secrets(line) != line:
            safe_line = "[REDACTED:SECRET]"
        else:
            safe_line = clean(line.strip(), 300)

        key = (kind, safe_file, safe_line)

        if key not in seen:
            seen.add(key)
            flags.append({
                "type": kind,
                "file": safe_file,
                "line": safe_line,
            })

    def check_path():
        if any(current.startswith(p) for p in PROTECTED_PATHS):
            add("ci_edit")

    for raw in (diff or "").splitlines():

        if raw.startswith("diff --git "):
            current = raw.split(" b/", 1)[-1]
            in_dependencies = False
            in_hunk = False
            check_path()
            continue

        if raw.startswith("--- "):
            current = raw[4:].split("\t")[0].removeprefix("a/")
            in_dependencies = False
            in_hunk = False
            check_path()
            continue

        if raw.startswith("+++ "):
            path = raw[4:].split("\t")[0]

            if path == "/dev/null":
                if _is_test_path(current):
                    add("deleted_test")
            else:
                current = path.removeprefix("b/")
                check_path()

            continue

        if raw.startswith("deleted file mode"):
            if _is_test_path(current):
                add("deleted_test")
            continue

        if raw.startswith("@@"):
            in_hunk = True
            continue

        if not current or not in_hunk:
            continue

        if raw.startswith("```"):
            in_hunk = False
            continue

        text = raw[1:] if raw[:1] in ("+", "-", " ") else raw
        basename = current.rsplit("/", 1)[-1]

        if basename == "package.json":
            if DEPENDENCY_SECTION.search(text):
                in_dependencies = True
            elif text.strip().startswith("}"):
                in_dependencies = False

        if raw.startswith(("+", "-")):
            if basename in DEPENDENCY_FILES:
                if basename != "package.json" or in_dependencies:
                    add("dependency_change", text)

        if raw.startswith("-") and _is_test_path(current):
            if re.search(r"\b(?:def test_|test\s*\(|it\s*\()", text):
                add("deleted_test", text)

        if raw.startswith("-"):       # what the old code already did is not new (moved or edited lines)
            for m in _ENV_SIG.finditer(text):
                had.add((current, "env", re.sub(r"\s+", "", m.group(0))))
            for host in OUTBOUND_HOST.findall(text):
                had.add((current, "host", host.lower()))

        if not raw.startswith("+"):
            continue

        if INSTALL_SCRIPT.search(text):
            add("install_script", text)

        if SECRET.search(text) or redact_secrets(text) != text:
            add("secret", "[REDACTED:SECRET]")
        else:
            for host in OUTBOUND_HOST.findall(text):
                if (current, "host", host.lower()) not in had:
                    add("outbound_host", host)

        if ENV_ACCESS.search(text) and any((current, "env", re.sub(r"\s+", "", m.group(0))) not in had
                                           for m in _ENV_SIG.finditer(text)):
            add("env_access", text)

        if any(re.search(p, text) for p in SKIP_PATTERNS):
            add("test_skip", text)

    risky_types = {
        "install_script",
        "outbound_host",
        "env_access",
        "secret",
        "deleted_test",
        "test_skip",
        "ci_edit",
    }

    return {
        "flags": redact_obj(flags),
        "risky": any(f["type"] in risky_types for f in flags),
    }
