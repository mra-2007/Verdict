"""Smoke test: `python -m verdict.models_llm` — checks .env, then sends one tiny JSON prompt per tier."""
from __future__ import annotations

import json
import sys
import time

from ..agents.untrusted import redact_secrets
from .client import ConfigError, describe_config, from_env
from .env import load_dotenv


def main() -> int:
    loaded = load_dotenv(".env")
    cfg = describe_config()
    print("Loaded from .env:", ", ".join(loaded) or "(nothing new)")
    print("cheap chain :", cfg["cheap"] or "(empty)")
    print("strong chain:", cfg["strong"] or "(empty)")
    print("keys present:", ", ".join(cfg["keys_present"]) or "(none)")
    try:
        llm = from_env(None)
    except ConfigError as exc:
        print("CONFIG PROBLEM:", exc)
        return 2
    ok = True
    for tier in ("cheap", "strong"):
        start = time.monotonic()
        try:
            reply = llm.complete([{"role": "system", "content": "Reply with JSON only."},
                                  {"role": "user", "content": 'Return {"ok": true, "tier": "' + tier + '"}'}],
                                 tier=tier, max_tokens=800)
            data = json.loads(reply.text[reply.text.find("{"):reply.text.rfind("}") + 1] or "{}")
            print(f"[{tier}] OK  model={reply.model} tokens={reply.tokens_in}+{reply.tokens_out} "
                  f"{time.monotonic() - start:.1f}s reply={data}")
        except Exception as exc:
            ok = False
            print(f"[{tier}] FAILED: {type(exc).__name__}: {redact_secrets(str(exc))[:300]}")
    for f in getattr(llm, "failures", []):
        print(f"   - {f['model']}: {f['error']}: {redact_secrets(f['detail'])}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
