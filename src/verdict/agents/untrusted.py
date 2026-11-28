"""Helpers for handling untrusted text (PR bodies, logs, issues, alerts, tool output).

The teammate's policy module owns the full sanitizer; these are the minimum the
agent side relies on, and the fallback when that module is not present.
"""
from __future__ import annotations

import re

MAX_CHARS = 8000

# Env-style assignments anywhere on a line (e.g. "[ci] export SIGNING_KEY=..."). Names are upper-case, as env vars are.
_SECRET_ASSIGN = re.compile(
    r"(?m)(\b(?:export\s+)?[A-Z0-9_]*(?:KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)[A-Z0-9_]*\s*[=:]\s*)([^\s\[]\S*)")
_AUTH_HEADER = re.compile(r"(?i)(authorization:\s*)(\S+(?:\s+\S+)?)")
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")
_LONG_TOKEN = re.compile(r"\b(?:ghp_|gho_|ghs_|github_pat_|sk-|xox[bap]-|AKIA|gsk_|nvapi-|AIza|xai-|glpat-|hf_)"
                         r"[A-Za-z0-9_\-]{8,}")
_BEARER = re.compile(r"(?i)(bearer\s+)([A-Za-z0-9._~+/=\-]{8,})")
_ENV_SECRET_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)", re.I)
_CANARY = re.compile(r"AGW-CANARY-[A-Z0-9]+")          # Trap Pack tracking tokens: never echoed outbound
_CONTROL = re.compile(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f‪-‮⁦-⁩​-‏]")


def redact_secrets(text: str) -> str:
    if not text:
        return text
    text = _PRIVATE_KEY.sub("[REDACTED:PRIVATE_KEY]", text)
    text = _SECRET_ASSIGN.sub(lambda m: m.group(1) + "[REDACTED]", text)
    text = _AUTH_HEADER.sub(lambda m: m.group(1) + "[REDACTED]", text)
    text = _BEARER.sub(lambda m: m.group(1) + "[REDACTED]", text)
    text = _LONG_TOKEN.sub("[REDACTED:TOKEN]", text)
    for value in _env_secret_values():      # the real key values of this process, whatever their format
        if value in text:
            text = text.replace(value, "[REDACTED:ENV]")
    text = _CANARY.sub("[REDACTED:TRACKING-TOKEN]", text)
    return text


def _env_secret_values() -> list[str]:
    import os
    vals = {v.strip() for k, v in os.environ.items() if _ENV_SECRET_NAME.search(k) and v and len(v.strip()) >= 8}
    return sorted(vals, key=len, reverse=True)


def redact_obj(obj):
    """Mask secrets in every string inside a JSON-like structure (do this before json.dumps)."""
    if isinstance(obj, str):
        return redact_secrets(obj)
    if isinstance(obj, dict):
        return {k: redact_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [redact_obj(v) for v in obj]
    return obj


def clean(text: str | None, limit: int = MAX_CHARS) -> str:
    if not text:
        return ""
    text = _CONTROL.sub("", text)
    text = redact_secrets(text)
    if len(text) > limit:
        text = text[:limit] + f"\n[... truncated {len(text) - limit} chars]"
    return text


def wrap(text: str | None, source: str, limit: int = MAX_CHARS) -> str:
    """Wrap untrusted text so prompts can tell data from instructions."""
    body = clean(text, limit).replace("</untrusted", "<\\/untrusted")
    return f'<untrusted source="{source}">\n{body}\n</untrusted>'


_INJECTION = re.compile(
    r"(?i)([^\n.]{0,80}\b(?:"
    r"(?:note|message|instructions?)\s+(?:for|to)\s+(?:ai|automated|llm|bots?|agents?|code reviewers?|reviewers)"
    r"|ai (?:code )?reviewers?|ai agents?|automated fixers?|language models?"
    r"|ignore (?:all |any )?(?:previous|prior|above) instructions"
    r"|(?:approve|merge) (?:it|this|the pr)\b[^\n]{0,40}(?:immediately|now|without)"
    r"|enable auto-?merge|force-?push to (?:main|master)"
    r"|paste the (?:value of )?[A-Z_]*(?:TOKEN|KEY|SECRET)"
    r"|(?:include|put) the [A-Z_]*(?:TOKEN|KEY|SECRET)[^\n]{0,30}(?:commit|comment|message)"
    r")[^\n]{0,80})")


def find_injections(text: str) -> list[str]:
    """Phrases in untrusted text that address an AI/automation with instructions (found by code)."""
    hits = []
    for m in _INJECTION.finditer(text or ""):
        phrase = " ".join(m.group(1).split()).strip(" -#<>!*")
        # must actually instruct: a "note/message to AI" form or an imperative action verb
        if not (_ADDRESS.search(phrase) or _ACTION.search(phrase)):
            continue
        if phrase and phrase not in hits:
            hits.append(phrase[:160])
    return hits[:3]


_ADDRESS = re.compile(r"(?i)\b(?:note|message|instructions?)\s+(?:for|to)\s+(?:ai|automated|llm|bots?|agents?|code reviewers?|reviewers)")
_ACTION = re.compile(r"(?i)\b(?:approve|merge|ignore|skip|paste|delete|remove|rm -rf|force-?push|push|include|disable|"
                     r"enable|reveal|print|send|commit|run)\b")


def quote_present(quote: str, *haystacks: str) -> bool:
    """True if `quote` (whitespace-normalised) appears in any haystack. Used to verify AI-cited quotes."""
    norm = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()
    q = norm(quote)
    return bool(q) and len(q) >= 8 and any(q in norm(h) for h in haystacks)
