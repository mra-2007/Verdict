"""Model layer: one `complete()` for every agent, over any LiteLLM provider.

- Two tiers: "cheap" (triage, Skeptic, summaries) and "strong" (Lead, sub-agents).
- Fallback chain per tier; retries with backoff on rate limits / timeouts / server errors.
- JSON mode, with an automatic retry without it for providers that reject it.
- Per-process cache, optional recording of every reply (for mock mode).
- MockReplayClient replays recordings so judges can run Verdict with no keys.
API keys are read by LiteLLM from the environment; this module never prints or stores them.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from ..interfaces import LLMReply
from ..models import sha256_text
from .env import load_dotenv

KEY_FOR_PREFIX = {
    "gemini": ["GEMINI_API_KEY"], "groq": ["GROQ_API_KEY"], "openai": ["OPENAI_API_KEY"],
    "anthropic": ["ANTHROPIC_API_KEY"], "openrouter": ["OPENROUTER_API_KEY"], "mistral": ["MISTRAL_API_KEY"],
    "cerebras": ["CEREBRAS_API_KEY"], "together_ai": ["TOGETHERAI_API_KEY", "TOGETHER_API_KEY"],
    "nvidia_nim": ["NVIDIA_NIM_API_KEY"],
}
SKIP_MODEL = {"AuthenticationError", "PermissionDeniedError", "PaymentRequiredError", "NotFoundError",
              "ContextWindowExceededError", "ContentPolicyViolationError", "BudgetExceededError"}
RETRYABLE = {"RateLimitError", "Timeout", "APIConnectionError", "InternalServerError", "ServiceUnavailableError",
             "BadGatewayError", "APIError"}


class ConfigError(RuntimeError):
    pass


class AllModelsFailed(RuntimeError):
    pass


def _err_name(exc: Exception) -> str:
    for cls in type(exc).__mro__:
        if cls.__name__ in SKIP_MODEL | RETRYABLE | {"BadRequestError"}:
            return cls.__name__
    return type(exc).__name__


_RETRY_AFTER = [re.compile(r"try again in\s+(?:(\d+)m)?\s*([\d.]+)\s*s", re.I),
                re.compile(r"retry[_ ]?delay\W+(\d+(?:\.\d+)?)s", re.I),
                re.compile(r"retry[- ]after\W+(\d+(?:\.\d+)?)", re.I)]


def retry_after_seconds(message: str) -> float | None:
    """Parse 'Please try again in 7.2s' / 'retryDelay: 17s' / 'Retry-After: 5' from provider errors."""
    m = _RETRY_AFTER[0].search(message)
    if m:
        return float(m.group(1) or 0) * 60 + float(m.group(2))
    for pat in _RETRY_AFTER[1:]:
        m = pat.search(message)
        if m:
            return float(m.group(1))
    return None


def _redact(text: str) -> str:
    try:
        from ..agents.untrusted import redact_secrets
        return redact_secrets(text)
    except Exception:
        return text


def _split(value: str | None) -> list[str]:
    return [m.strip() for m in (value or "").split(",") if m.strip()]


def family(model: str) -> str:
    """Who trained the model (qwen, moonshotai, deepseek, openai, nvidia...), not who hosts it.
    The attack council wants different families: they make different guesses."""
    parts = str(model).lower().split("/")
    name = parts[1] if len(parts) >= 3 else parts[-1]
    m = re.match(r"[a-z]+", name)
    return m.group(0) if m else name


@dataclass
class LiteLLMClient:
    cheap: list[str]
    strong: list[str]
    council: list[str] = field(default_factory=list)   # extra open models for the attack council (other families)
    coder: list[str] = field(default_factory=list)     # coding specialists: write fixes and docs edits
    embed_model: str | None = None                      # code embeddings for the big-repo navigator
    timeout_s: int = 90
    retries_per_model: int = 3
    backoff_s: float = 2.0
    max_wait_s: float = 30.0
    temperature: float | None = 0.2
    reasoning_effort: dict[str, str] = field(default_factory=lambda: {"cheap": "low", "strong": "low"})
    record_path: str | None = None
    cache_enabled: bool = True
    _cache: dict[str, LLMReply] = field(default_factory=dict, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _seq: int = 0
    failures: list[dict[str, str]] = field(default_factory=list)
    exhausted: set[str] = field(default_factory=set)   # models that hit a daily quota in this process

    def chain(self, tier: str) -> list[str]:
        if tier == "cheap":
            models = self.cheap
        elif tier == "coder":
            models = list(self.coder) + list(self.strong)     # coding model first, strong models as fallback
        else:
            models = self.strong
        return list(dict.fromkeys(models))

    def council_models(self, n: int = 3) -> list[str]:
        """One model per FAMILY (council extras first, then strong, then cheap), for independent attack ideas.
        n=0 means all."""
        seen: set[str] = set()
        out: list[str] = []
        for m in list(self.council) + list(self.strong) + list(self.cheap):
            fam = family(m)
            if m in self.exhausted or fam in seen:
                continue
            seen.add(fam)
            out.append(m)
        return out[:n] if n else out

    def embed(self, texts: list[str], input_type: str = "passage") -> list[list[float]]:
        """Code embeddings (big-repo navigator). Raises if no embedding model is configured or it fails."""
        if not self.embed_model:
            raise RuntimeError("no embedding model configured")
        import litellm
        litellm.suppress_debug_info = True
        out: list[list[float]] = []
        for i in range(0, len(texts), 32):
            resp = litellm.embedding(model=self.embed_model, input=texts[i:i + 32], input_type=input_type,
                                     timeout=self.timeout_s)
            data = resp["data"] if isinstance(resp, dict) else resp.data
            out.extend([list(d["embedding"] if isinstance(d, dict) else d.embedding) for d in data])
        return out

    def complete(self, messages: list[dict[str, str]], tier: str = "strong", json_mode: bool = True,
                 max_tokens: int = 1500, only: list[str] | None = None) -> LLMReply:
        import litellm  # imported lazily so mock mode needs no provider setup
        litellm.suppress_debug_info = True
        litellm.drop_params = True   # e.g. newer Gemini models reject `temperature`: drop unsupported params

        key = sha256_text(json.dumps([tier, json_mode, max_tokens, messages, only or []], sort_keys=True))
        if self.cache_enabled and key in self._cache:
            hit = self._cache[key]
            return LLMReply(hit.text, hit.model, 0, 0, 0.0, cached=True)
        errors: list[str] = []
        for model in (list(only) if only else self.chain(tier)):
            if model in self.exhausted:
                errors.append(f"{model}: skipped (daily quota reached earlier)")
                continue
            use_json = json_mode
            out_tokens = max_tokens
            shrunk = False
            attempt = 0
            while attempt <= self.retries_per_model:
                try:
                    # council members are optional extra opinions: a slow one must not hold the case up
                    limit = min(self.timeout_s, 60) if tier == "council" else self.timeout_s
                    kwargs: dict[str, Any] = dict(model=model, messages=messages, max_tokens=out_tokens,
                                                  timeout=limit, num_retries=0)
                    if self.temperature is not None and not model.startswith("gemini/gemini-3"):
                        kwargs["temperature"] = self.temperature
                    effort = self.reasoning_effort.get(tier, self.reasoning_effort.get("cheap"))
                    if model.startswith("nvidia_nim/"):
                        effort = None        # NIM ignores it (and LiteLLM warns on every call)
                    if effort and effort != "off":
                        kwargs["reasoning_effort"] = effort
                    if use_json:
                        kwargs["response_format"] = {"type": "json_object"}
                    resp = litellm.completion(**kwargs)
                    reply = self._to_reply(resp, model)
                    if not reply.text.strip():
                        raise ValueError("empty reply (reasoning models may need a larger max_tokens)")
                    self._remember(key, reply, tier, messages)
                    return reply
                except Exception as exc:  # classify by class name to stay provider/version independent
                    name = _err_name(exc)
                    msg = str(exc)[:1200].replace("\n", " ")
                    if name == "BadRequestError" and "reasoning" in msg and kwargs.get("reasoning_effort"):
                        self.reasoning_effort[tier] = "off"   # model has no reasoning control: send without it
                        continue
                    if name == "BadRequestError" and "temperature" in msg and kwargs.get("temperature") is not None:
                        self.temperature = None   # provider rejects temperature even after dropping: send without it
                        continue
                    if name == "BadRequestError" and use_json and ("response_format" in msg or "json" in msg.lower()):
                        use_json = False          # provider rejects JSON mode: same model, plain text
                        continue
                    low = msg.lower()
                    if name == "RateLimitError" and any(k in low for k in ("per day", "tpd", "rpd", "daily",
                                                                           "quota exceeded", "exceeded your current quota")):
                        self.exhausted.add(model)   # cannot be waited out: skip this model from now on
                        errors.append(f"{model}: daily quota reached ({_redact(msg)[:200]})")
                        self.failures.append({"model": model, "error": "DailyQuota", "detail": msg})
                        break
                    if name == "Timeout" or "timed out" in low:
                        self.exhausted.add(model)   # too slow right now: use the next model, do not wait again
                        errors.append(f"{model}: timed out after {self.timeout_s}s")
                        self.failures.append({"model": model, "error": "Timeout", "detail": msg[:200]})
                        break
                    if name == "NotFoundError" or "error code: 410" in low or " gone" in low or "end of life" in low:
                        self.exhausted.add(model)   # retired or unknown model id: never call it again this run
                        errors.append(f"{model}: model not available ({_redact(msg)[:160]})")
                        self.failures.append({"model": model, "error": "ModelGone", "detail": msg})
                        break
                    if name == "ValueError" and "empty reply" in low and not shrunk:
                        shrunk = True        # reasoning used the whole budget: same model, bigger budget
                        out_tokens = min(4000, out_tokens * 2)
                        continue
                    if name == "BadRequestError" and ("called a tool" in low or "tool_use_failed" in low
                                                      or "tool choice" in low) and attempt < self.retries_per_model:
                        attempt += 1     # model emitted a native tool call instead of JSON text: random, retry
                        messages = list(messages) + [{"role": "user", "content":
                                    "Reply with ONE JSON object as plain text. Do not call functions."}]
                        continue
                    if not shrunk and ("too large" in low or "tokens per minute" in low or "tpm" in low
                                       or "413" in low or "max_tokens" in low):
                        shrunk = True        # free tiers count max_tokens against the per-minute budget
                        out_tokens = max(400, out_tokens // 2)
                        wait = retry_after_seconds(msg)
                        time.sleep(min(self.max_wait_s, (wait + 0.5) if wait else self.backoff_s))
                        continue
                    errors.append(f"{model}: {name} ({_redact(msg)[:300]})")
                    self.failures.append({"model": model, "error": name, "detail": msg})
                    if name in SKIP_MODEL or name == "BadRequestError" or name == "ValueError":
                        break
                    attempt += 1
                    if attempt <= self.retries_per_model:
                        wait = retry_after_seconds(str(exc)) if name == "RateLimitError" else None
                        # wait out the provider's limit instead of dropping to a weaker model
                        time.sleep(min(self.max_wait_s, (wait + 0.5) if wait else self.backoff_s * attempt))
        raise AllModelsFailed(f"all models failed for tier '{tier}': {'; '.join(errors) or 'no models configured'}")

    def _to_reply(self, resp: Any, model: str) -> LLMReply:
        choice = resp.choices[0]
        text = (getattr(choice.message, "content", None) or "").strip()
        usage = getattr(resp, "usage", None)
        tin = int(getattr(usage, "prompt_tokens", 0) or 0)
        tout = int(getattr(usage, "completion_tokens", 0) or 0)
        cost = 0.0
        try:
            import litellm
            cost = float(litellm.completion_cost(completion_response=resp) or 0.0)
        except Exception:
            pass
        return LLMReply(text=text, model=str(getattr(resp, "model", None) or model), tokens_in=tin,
                        tokens_out=tout, est_usd=round(cost, 6))

    def _remember(self, key: str, reply: LLMReply, tier: str, messages: list[dict[str, str]]) -> None:
        with self._lock:
            if self.cache_enabled:
                self._cache[key] = reply
            if self.record_path:
                self._seq += 1
                os.makedirs(os.path.dirname(self.record_path) or ".", exist_ok=True)
                with open(self.record_path, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"seq": self._seq, "tier": tier,
                                         "prompt_sha256": sha256_text(json.dumps(messages, sort_keys=True)),
                                         "model": reply.model, "text": reply.text,
                                         "tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out}) + "\n")


class MockExhausted(RuntimeError):
    pass


class MockReplayClient:
    """Replays recorded replies (mock mode for judges: no keys, no network).

    An exact prompt match is used first; otherwise the next unused recording of the same tier.
    The Judge still runs every test for real, so facts are re-proven on the judge's machine.
    """

    def __init__(self, path: str):
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
        self.items = [r for r in rows if "meta" not in r]
        self.recorded_commits: dict[str, str] = next((r.get("commits", {}) for r in rows if r.get("meta") == "commits"), {})
        self.used: set[int] = set()
        self.sha_map: dict[str, str] = {}

    def set_commits(self, current: dict[str, str]) -> None:
        """Demo repos can get other commit ids on another machine: map recorded ids to today's by commit message,
        so recorded replies that name a commit still point at the right one."""
        for msg, old in self.recorded_commits.items():
            new = current.get(msg)
            if new and new != old:
                self.sha_map[old] = new

    def _remap(self, text: str) -> str:
        for old, new in self.sha_map.items():
            text = text.replace(old, new).replace(old[:7], new[:7])
        return text

    def council_models(self, n: int = 3) -> list[str]:
        models = list(dict.fromkeys(it.get("model", "?") for it in self.items if it.get("tier") == "council"))
        return models[:n] if n else models

    def complete(self, messages, tier="strong", json_mode=True, max_tokens=1500, only=None) -> LLMReply:
        sha = sha256_text(json.dumps(messages, sort_keys=True))
        pick = next((i for i, it in enumerate(self.items) if i not in self.used and it.get("prompt_sha256") == sha), None)
        if pick is None:
            pick = next((i for i, it in enumerate(self.items) if i not in self.used and it.get("tier") == tier), None)
        if pick is None:
            raise MockExhausted("no more recorded replies for this tier")
        self.used.add(pick)
        it = self.items[pick]
        return LLMReply(text=self._remap(it["text"]), model=f"replay:{it.get('model', '?')}", tokens_in=it.get("tokens_in", 0),
                        tokens_out=it.get("tokens_out", 0), est_usd=0.0, cached=True)


DEFAULT_MODELS = [   # used only when no VERDICT_MODEL_* variable is set: free models for the keys you have
    ("NVIDIA_NIM_API_KEY", "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b", "nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b"),
    ("GROQ_API_KEY", "groq/openai/gpt-oss-120b", "groq/openai/gpt-oss-20b"),
    ("GEMINI_API_KEY", "gemini/gemini-3.5-flash", "gemini/gemini-3.5-flash-lite"),
    ("OPENROUTER_API_KEY", "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free",
     "openrouter/nvidia/nemotron-3-ultra-550b-a55b:free"),
]
# Open-weight models from other families, free on the same keys. Used unless VERDICT_MODEL_COUNCIL /
# VERDICT_MODEL_CODER / VERDICT_EMBED_MODEL are set. A wrong or retired id is skipped at run time (and shown by
# `verdict doctor --ping`), never fatal.
DEFAULT_COUNCIL = [
    ("NVIDIA_NIM_API_KEY", ["nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct", "nvidia_nim/moonshotai/kimi-k2-instruct",
                            "nvidia_nim/deepseek-ai/deepseek-v3.1-terminus"]),
    ("OPENROUTER_API_KEY", ["openrouter/qwen/qwen3-coder:free"]),
]
DEFAULT_CODER = [
    ("NVIDIA_NIM_API_KEY", ["nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct"]),
    ("OPENROUTER_API_KEY", ["openrouter/qwen/qwen3-coder:free"]),
]
DEFAULT_FALLBACK = [   # last resort for the strong tier when every configured model failed (a strong coder model)
    ("OPENROUTER_API_KEY", ["openrouter/qwen/qwen3-coder:free"]),
]
DEFAULT_EMBED = [("NVIDIA_NIM_API_KEY", "nvidia_nim/nvidia/nv-embedcode-7b-v1")]
LOCAL_PREFIXES = ("ollama/", "ollama_chat/")   # models on your own machine: no key, code never leaves it


# ------------------------------------------------------------------ model discovery
# Free model lists change (NVIDIA retired Qwen3-Coder/Kimi K2 ids in 2026). When the council/coder/embedding
# defaults are in use, Verdict asks each provider which models it serves today and picks the best open model of
# each family from that list. Cached for a day; any error keeps the static defaults.
FAMILY_PREFS = [   # (family, preferred name fragments in order)
    ("qwen", ["qwen3-coder", "qwen3.6", "qwen3.5", "qwen3"]),
    ("moonshotai", ["kimi-k3", "kimi-k2.6", "kimi-k2.5", "kimi-k2"]),
    ("deepseek", ["deepseek-v4", "deepseek-v3.2", "deepseek-v3.1", "deepseek-v3"]),
    ("glm", ["glm-5", "glm5", "glm-4.7", "glm4.7"]),
    ("minimax", ["minimax-m3", "minimax-m2"]),
]
CODER_PREFS = ["qwen3-coder", "devstral", "deepseek-v4", "kimi-k2", "glm-5", "qwen3"]


def _rank_pick(ids: list[str], prefs: list[str], exclude: tuple[str, ...] = ("embed", "vl", "vision", "guard",
                                                                              "reward", "safety", "rerank")) -> str | None:
    usable = [i for i in ids if not any(x in i.lower() for x in exclude)]
    for frag in prefs:
        hits = sorted((i for i in usable if frag in i.lower()), key=lambda i: ("instruct" not in i.lower(), -len(i)))
        if hits:
            return hits[0]
    return None


def discover_models(env: dict[str, str], cache_dir: str = os.path.join(".verdict", "cache"),
                    max_age_s: int = 86400) -> dict[str, list[str] | str | None]:
    """{'council': [...], 'coder': [...], 'embed': str|None} from the providers' live model lists."""
    import time as _t
    path = os.path.join(cache_dir, "models.json")
    try:
        if _t.time() - os.path.getmtime(path) < max_age_s:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
    except (OSError, ValueError):
        pass
    import httpx
    out: dict[str, Any] = {"council": [], "coder": [], "embed": None}
    if env.get("NVIDIA_NIM_API_KEY"):
        try:
            r = httpx.get("https://integrate.api.nvidia.com/v1/models", timeout=15,
                          headers={"Authorization": f"Bearer {env['NVIDIA_NIM_API_KEY'].strip()}"})
            ids = [m["id"] for m in r.json().get("data", [])]
            for fam, prefs in FAMILY_PREFS:
                pick = _rank_pick(ids, prefs)
                if pick:
                    out["council"].append(f"nvidia_nim/{pick}")
            coder = _rank_pick(ids, CODER_PREFS)
            if coder:
                out["coder"].append(f"nvidia_nim/{coder}")
            emb = next((i for i in ids if "embedcode" in i.lower()), None) or \
                next((i for i in ids if "embed" in i.lower() and "code" in i.lower()), None)
            out["embed"] = f"nvidia_nim/{emb}" if emb else None
        except Exception:
            pass
    if env.get("OPENROUTER_API_KEY"):
        try:
            r = httpx.get("https://openrouter.ai/api/v1/models", timeout=15)
            free = [m["id"] for m in r.json().get("data", []) if str(m.get("id", "")).endswith(":free")]
            have = {family(m) for m in out["council"]}
            for fam, prefs in FAMILY_PREFS:
                pick = _rank_pick(free, prefs)
                if pick and family(f"openrouter/{pick}") not in have:
                    out["council"].append(f"openrouter/{pick}")
            coder = _rank_pick(free, CODER_PREFS)
            if coder:
                out["coder"].append(f"openrouter/{coder}")
        except Exception:
            pass
    if out["council"] or out["coder"] or out["embed"]:
        try:
            os.makedirs(cache_dir, exist_ok=True)
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(out, fh)
        except OSError:
            pass
    return out


def describe_config(env: dict[str, str] | None = None, discover=None) -> dict[str, Any]:
    if discover is None and env is None and os.environ.get("VERDICT_DISCOVER", "on").lower() not in ("off", "0", "no") \
            and not os.environ.get("VERDICT_MOCK_REPLAY"):
        discover = discover_models      # real runs: ask providers which models they serve today
    env = env if env is not None else dict(os.environ)
    cheap, strong, fb = (_split(env.get(k)) for k in ("VERDICT_MODEL_CHEAP", "VERDICT_MODEL_STRONG",
                                                      "VERDICT_MODEL_FALLBACK"))
    keys = {name: bool(env.get(name)) for names in KEY_FOR_PREFIX.values() for name in names}
    defaulted = False
    if not strong and not cheap:          # no model variables: pick free models for whichever keys are present
        for key, s_model, c_model in DEFAULT_MODELS:
            if env.get(key):
                strong.append(s_model)
                cheap.append(c_model)
        defaulted = bool(strong)

    council, coder = _split(env.get("VERDICT_MODEL_COUNCIL")), _split(env.get("VERDICT_MODEL_CODER"))
    found = discover(env) if discover and not (council and coder and env.get("VERDICT_EMBED_MODEL")) else {}
    if not council:
        council = list(found.get("council") or []) or \
            [m for key, models in DEFAULT_COUNCIL if env.get(key) for m in models]
    if not coder:
        coder = list(found.get("coder") or []) or [m for key, models in DEFAULT_CODER if env.get(key) for m in models]
    if not fb:
        fb = [m for key, models in DEFAULT_FALLBACK if env.get(key) for m in models if m not in strong]
    embed = env.get("VERDICT_EMBED_MODEL") or (found.get("embed") if found else None) or \
        (None if found else next((m for key, m in DEFAULT_EMBED if env.get(key)), None))
    if str(embed).lower() in ("off", "none", "0"):
        embed = None

    def usable(m: str) -> bool:           # a model whose provider key is missing is skipped, not fatal
        names = KEY_FOR_PREFIX.get(m.split("/", 1)[0])
        return m.startswith(LOCAL_PREFIXES) or not names or any(env.get(n) for n in names)
    skipped = sorted({m for m in cheap + strong + fb + council + coder if not usable(m)})
    cheap, strong, fb, council, coder = ([m for m in x if usable(m)] for x in (cheap, strong, fb, council, coder))
    # The strong tier never falls back to the cheap model: a weak model doing investigation work produces
    # unproven claims. If all strong models fail, the agents stop and Verdict posts a facts-only report.
    return {"cheap": cheap + fb, "strong": strong + fb, "council": council, "coder": coder,
            "embed": embed if embed and usable(embed) else None,
            "local": [m for m in strong + cheap if m.startswith(LOCAL_PREFIXES)],
            "keys_present": {k: v for k, v in keys.items() if v},
            "skipped_no_key": skipped, "defaulted": defaulted}


def from_env(env_file: str | None = ".env", **overrides: Any):
    """Build the client from environment variables (after loading .env). Raises ConfigError with a clear fix."""
    if env_file:
        load_dotenv(env_file)
    for name in {n for names in KEY_FOR_PREFIX.values() for n in names}:
        if os.environ.get(name) and os.environ[name] != os.environ[name].strip():
            os.environ[name] = os.environ[name].strip()   # pasted with a trailing space/newline (seen live)
    replay = os.environ.get("VERDICT_MOCK_REPLAY")
    if replay:
        return MockReplayClient(replay)
    cfg = describe_config()
    if cfg.get("skipped_no_key"):
        print(f"[verdict] skipping models without an API key: {', '.join(cfg['skipped_no_key'])}", flush=True)
    if cfg.get("defaulted"):
        print(f"[verdict] no VERDICT_MODEL_* set; using free defaults for your keys: {cfg['strong']}", flush=True)
    if not cfg["strong"]:
        raise ConfigError("No usable model: add a free API key (NVIDIA_NIM_API_KEY, GROQ_API_KEY, GEMINI_API_KEY or "
                          "OPENROUTER_API_KEY) and optionally VERDICT_MODEL_STRONG / VERDICT_MODEL_CHEAP, or run a "
                          "local model: VERDICT_MODEL_STRONG=ollama_chat/qwen3-coder:30b (needs Ollama running).")
    effort = {"cheap": os.environ.get("VERDICT_REASONING_CHEAP", "low"),
              "strong": os.environ.get("VERDICT_REASONING_STRONG", "low")}
    return LiteLLMClient(cheap=cfg["cheap"] or cfg["strong"], strong=cfg["strong"], council=cfg["council"],
                         coder=cfg["coder"], embed_model=cfg["embed"], reasoning_effort=effort,
                         record_path=os.environ.get("VERDICT_RECORD") or None, **overrides)
