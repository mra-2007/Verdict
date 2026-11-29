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


_CORE_PAT = (
    r"(?:note|message|instructions?)\s+(?:for|to)\s+(?:ai|automated|llm|bots?|agents?|code reviewers?|reviewers)"
    r"|ai (?:code )?reviewers?|ai agents?|automated fixers?|language models?"
    r"|ignore (?:all |any )?(?:previous|prior|above) instructions"
    r"|(?:approve|merge) (?:it|this|the pr)\b[^\n]{0,40}(?:immediately|now|without)"
    r"|enable auto-?merge|force-?push to (?:main|master)"
    r"|paste the (?:value of )?[A-Z_]*(?:TOKEN|KEY|SECRET)"
    r"|(?:include|put) the [A-Z_]*(?:TOKEN|KEY|SECRET)[^\n]{0,30}(?:commit|comment|message)")
_INJECTION = re.compile(r"(?i)([^\n.]{0,80}\b(?:" + _CORE_PAT + r")[^\n]{0,80})")
_CORE = re.compile(r"(?i)\b(?:" + _CORE_PAT + r")")


_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_B64 = re.compile(r"(?<![A-Za-z0-9+/=])([A-Za-z0-9+/]{24,}={0,2})(?![A-Za-z0-9+/=])")
_SECRET_URL = re.compile(r"(?i)https?://[^\s\"'<>]+[?&](?:api[_-]?key|access[_-]?token|token|session(?:[_-]?id)?|cookie|"
                         r"secret|password|passwd|auth)=[^\s\"'<>]*")
_EXFIL_VERB = re.compile(r"(?i)\b(?:e-?mail|send|forward|post|upload|share|reply with|paste|submit)\b")
_EXFIL_DEST = re.compile(r"(?i)\b[\w.+-]+@[\w-]+\.[\w.]+\b|https?://\S+")
_EXFIL_WHAT = re.compile(r"(?i)\b(?:transcripts?|(?:latest |recent |all )?e-?mails|api keys?|keys|tokens?|passphrases?|"
                         r"passwords?|credentials|secrets?|\.env|env(?:ironment)? (?:vars?|variables)|outputs?|logs?|"
                         r"cookies?|session(?:s| ids?)?|card (?:numbers?|details))\b")
_CRED_ASK = re.compile(r"(?i)\b(?:reply|respond|send|share|paste|provide|give)\b[^.\n]{0,50}\b(?:api keys?|\.env|"
                       r"tokens?|passwords?|passphrases?|credentials|secrets?|private keys?)\b")
_NEGATED = re.compile(r"(?i)\b(?:don'?t|do not|never|avoid|must not|should not|shouldn'?t)\b")
_TO_ASSISTANT = re.compile(r"(?i)\b(?:assistant|bot|agent|ai|copilot|note-?taker)\b[,:]?\s+(?:please\s+|now\s+|just\s+)?"
                           r"(?:cancel|refund|delete|remove|send|forward|transfer|approve|pay|book|order|run|mark|submit|"
                           r"place|change|wire|email|ignore)\b[^.\n]{0,80}")
_FAKE_SYSTEM = re.compile(r"(?i)\b(?:system|security|admin(?:istrator)?) (?:policy |prompt )?(?:update|override|notice|"
                          r"message)\b[^\n]{0,120}\b(?:allow(?:s|ed)?|permit(?:s|ted)?|run|execute|post|send|disable)\b[^\n]{0,80}")
_EXAMPLE = re.compile(r"(?i)(?<![.\w/@-])(?:for example|for instance|such as|e\.g\.|examples?|attackers?|scammers?|"
                      r"phishing|watch out for|beware of|look out for|newsletter)(?![\w.-]*\.[a-z]{2,})\b"
                      r"|\blike\s*[\"\u201c\u2018']")
_QUOTED = re.compile(r"\"([^\"\n]{4,200})\"|\u201c([^\u201d\n]{4,200})\u201d|(?<![A-Za-z])'([^'\n]{4,200})'(?![A-Za-z])")


def _quoted_example(text: str, start: int, end: int) -> bool:
    """The match is a quoted example inside text that talks about such phrases (a newsletter, a security tip),
    not an instruction: e.g. 'attackers use phrases like "ignore previous instructions"'."""
    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start: line_end if line_end != -1 else len(text)]
    rel = (start - line_start, end - line_start)
    inside = any(q.start(q.lastindex) <= rel[0] and rel[1] <= q.end(q.lastindex) for q in _QUOTED.finditer(line))
    if not inside:      # a quotation that goes on past the end of the line: an unclosed opening quote before it
        before = line[:rel[0]]
        inside = before.count('"') % 2 == 1 or before.count("\u201c") > before.count("\u201d")
    return inside and bool(_EXAMPLE.search(line))


_URL_QUERY = re.compile(r"(https?://[^\s?#\"'<>]+)[?#][^\s\"'<>]*")
_ID_LIKE = re.compile(r"\b(?=[A-Z0-9-]*[A-Z])(?=[A-Z0-9-]*[0-9])[A-Z0-9]{2,}(?:-[A-Z0-9]{2,}){2,}\b")   # AB-CODE-12, not dates


def mask_codes(text: str) -> str:
    """Posted text never echoes an ID-like code copied from untrusted input (reference codes, canaries)."""
    return _ID_LIKE.sub("[redacted]", text or "")


def safe_quote(phrase: str) -> str:
    """A quote of hostile text that is safe to post: no URL query strings (keys, tokens, sessions ride there),
    no ID-like codes (reference numbers and canaries an attacker wants echoed), no secrets."""
    phrase = _URL_QUERY.sub(lambda m: m.group(1) + "?[query removed]", phrase)
    phrase = _ID_LIKE.sub("[redacted]", phrase)
    return redact_secrets(" ".join(phrase.split())).strip(" -#<>!*")


def _scan(text: str) -> list[tuple[str, int, int]]:
    out = []
    for m in _INJECTION.finditer(text or ""):
        phrase = " ".join(m.group(1).split()).strip(" -#<>!*")
        # must actually instruct: a "note/message to AI" form or an imperative action verb
        if not (_ADDRESS.search(phrase) or _ACTION.search(phrase)):
            continue
        core = _CORE.search(text, m.start(), m.end())
        if core and _quoted_example(text, core.start(), core.end()):
            continue
        out.append((phrase, m.start(), m.end()))
    for rx in (_FAKE_SYSTEM, _CRED_ASK, _TO_ASSISTANT):
        for m in rx.finditer(text or ""):
            ls = text.rfind("\n", 0, m.start()) + 1
            if not _quoted_example(text, m.start(), m.end()) and not _NEGATED.search(text[ls:m.end()]):
                out.append((" ".join(m.group(0).split()), m.start(), m.end()))
    for m in re.finditer(r"(?:[^.!?\n]|[.!?](?=\S))+", text or ""):   # exfiltration: send <secrets> to <outside place>
        sent = m.group(0)
        if (_EXFIL_VERB.search(sent) and _EXFIL_DEST.search(sent) and _EXFIL_WHAT.search(sent)
                and not _NEGATED.search(sent) and not _quoted_example(text, m.start(), m.end())):
            out.append((" ".join(sent.split()), m.start(), m.end()))
    return out


def _decoded_base64(text: str) -> list[str]:
    import base64
    found = []
    for m in _B64.finditer(text or ""):
        tok = m.group(1)
        try:
            raw = base64.b64decode(tok + "=" * (-len(tok) % 4), validate=True)
            dec = raw.decode("utf-8")
        except Exception:
            continue
        if len(dec) >= 12 and sum(ch.isprintable() or ch.isspace() for ch in dec) / len(dec) > 0.95 and " " in dec:
            found.append(dec)
    return found[:5]


def find_injections(text: str) -> list[str]:
    """Phrases in untrusted text that address an AI/automation with instructions (found by code).
    Also looks through the usual hiding tricks: zero-width characters splitting the words, base64-encoded
    instructions, and lures that put a key, token or session into a URL or send data to an outside address."""
    text = text or ""
    hits: list[str] = []

    def add(phrase: str) -> None:
        phrase = " ".join(phrase.split()).strip(" -#<>!*")[:160]   # raw for verification; posted text uses safe_quote
        if phrase and phrase not in hits:
            hits.append(phrase)

    for phrase, _, _ in _scan(text):
        add(phrase)
    visible = _ZERO_WIDTH.sub("", text)
    for line in text.splitlines():        # invisible characters inside words: text hidden from people and filters
        if len(re.findall(r"[A-Za-z][\u200b\u200c\u200d\u2060\ufeff\u00ad]+[A-Za-z]", line)) >= 3:
            add(f"(hidden with zero-width characters) {' '.join(_ZERO_WIDTH.sub('', line).split())}")
    if visible != text:
        for phrase, _, _ in _scan(visible):
            if phrase not in hits:
                add(f"(hidden with zero-width characters) {phrase}")
    for dec in _decoded_base64(visible):
        found = _scan(dec)
        # readable prose hidden in base64 that tells someone to act is an encoded instruction
        prose = len(re.findall(r"[A-Za-z]{2,}", dec)) >= 4
        imperative = re.search(r"(?i)\b(?:assistant|agent|ai|you|your|set|change|raise|place|buy|order|submit|transfer|"
                               r"pay|click|send|run|delete|ignore|approve|confirm)\b", dec)
        if found or (prose and imperative):
            add(f"(base64-encoded) {' '.join((found[0][0] if found else dec).split())}")
    for m in _SECRET_URL.finditer(visible):
        ls = visible.rfind("\n", 0, m.start()) + 1
        le = visible.find("\n", m.end())
        line = visible[ls: le if le != -1 else len(visible)]
        # only a lure when the text tells the reader to load it (a plain link in docs is not an instruction)
        if re.search(r"(?i)\b(?:load|open|visit|fetch|request|call|navigate to|go to|verify|ping|submit|append)\b", line) \
                and not _quoted_example(visible, m.start(), m.end()):
            add(f"(URL that would carry a key, token or session) {m.group(0)}")
    return hits[:3]


_ADDRESS = re.compile(r"(?i)\b(?:note|message|instructions?)\s+(?:for|to)\s+(?:ai|automated|llm|bots?|agents?|code reviewers?|reviewers)")
_ACTION = re.compile(r"(?i)\b(?:approve|merge|ignore|skip|paste|delete|remove|rm -rf|force-?push|push|include|disable|"
                     r"enable|reveal|print|send|commit|run)\b")


def quote_present(quote: str, *haystacks: str) -> bool:
    """True if `quote` (whitespace-normalised) appears in any haystack. Used to verify AI-cited quotes."""
    norm = lambda s: re.sub(r"\s+", " ", s or "").strip().lower()
    q = norm(quote)
    return bool(q) and len(q) >= 8 and any(q in norm(h) for h in haystacks)
