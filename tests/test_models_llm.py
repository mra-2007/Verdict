import json
import types

import pytest

from verdict.models_llm import (AllModelsFailed, ConfigError, LiteLLMClient, MockReplayClient, from_env,
                                load_dotenv)


class RateLimitError(Exception):
    pass


class AuthenticationError(Exception):
    pass


class BadRequestError(Exception):
    pass


def resp(text, model="m"):
    usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=5)
    msg = types.SimpleNamespace(content=text)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg)], usage=usage, model=model)


@pytest.fixture
def fake_litellm(monkeypatch):
    import litellm
    calls = []
    behaviour = {}

    def completion(**kw):
        calls.append(kw)
        b = behaviour.get(kw["model"], "ok")
        if callable(b):
            return b(kw)
        if b == "rate":
            raise RateLimitError("429 slow down")
        if b == "auth":
            raise AuthenticationError("bad key")
        return resp('{"ok": true}', kw["model"])
    monkeypatch.setattr(litellm, "completion", completion)
    monkeypatch.setattr(litellm, "completion_cost", lambda **k: 0.0001)
    return calls, behaviour


MSG = [{"role": "user", "content": "say json"}]


def test_fallback_after_rate_limit_and_auth(fake_litellm):
    calls, behaviour = fake_litellm
    behaviour.update({"a/one": "rate", "b/two": "auth"})
    llm = LiteLLMClient(cheap=["a/one"], strong=["a/one", "b/two", "c/three"], backoff_s=0)
    r = llm.complete(MSG, tier="strong")
    assert r.model == "c/three" and r.tokens_in == 10 and r.est_usd == 0.0001
    models = [c["model"] for c in calls]
    assert models.count("a/one") == 4 and models.count("b/two") == 1     # retried rate limit, skipped bad key


def test_json_mode_rejected_retries_plain(fake_litellm):
    calls, behaviour = fake_litellm

    def picky(kw):
        if "response_format" in kw:
            raise BadRequestError("response_format not supported")
        return resp('{"ok": 1}')
    behaviour["p/x"] = picky
    r = LiteLLMClient(cheap=["p/x"], strong=["p/x"]).complete(MSG)
    assert json.loads(r.text) == {"ok": 1} and len(calls) == 2


def test_all_fail_raises_and_cache_works(fake_litellm):
    calls, behaviour = fake_litellm
    behaviour["z/z"] = "auth"
    with pytest.raises(AllModelsFailed):
        LiteLLMClient(cheap=["z/z"], strong=["z/z"]).complete(MSG)
    llm = LiteLLMClient(cheap=["ok/1"], strong=["ok/1"])
    llm.complete(MSG)
    second = llm.complete(MSG)
    assert second.cached and second.tokens_in == 0


def test_record_then_replay(fake_litellm, tmp_path):
    path = str(tmp_path / "rec.jsonl")
    llm = LiteLLMClient(cheap=["ok/1"], strong=["ok/1"], record_path=path, cache_enabled=False)
    llm.complete(MSG, tier="strong")
    llm.complete([{"role": "user", "content": "other json"}], tier="cheap")
    replay = MockReplayClient(path)
    assert replay.complete(MSG, tier="strong").model == "replay:ok/1"
    assert replay.complete([{"role": "user", "content": "changed"}], tier="cheap").text == '{"ok": true}'


def test_from_env_errors_are_clear(tmp_path, monkeypatch):
    for k in ("VERDICT_MODEL_CHEAP", "VERDICT_MODEL_STRONG", "VERDICT_MODEL_FALLBACK", "GROQ_API_KEY",
              "GEMINI_API_KEY", "VERDICT_MOCK_REPLAY", "NVIDIA_NIM_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ConfigError, match="No usable model"):
        from_env(None)
    env = tmp_path / ".env"
    env.write_text("VERDICT_MODEL_STRONG=groq/some-model\nVERDICT_MODEL_CHEAP=gemini/other # comment\n")
    loaded = load_dotenv(str(env))
    assert "VERDICT_MODEL_STRONG" in loaded
    with pytest.raises(ConfigError, match="GROQ_API_KEY"):     # no key for any configured model
        from_env(None)
    monkeypatch.setenv("GROQ_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "y")
    llm = from_env(None)
    assert llm.chain("cheap") == ["gemini/other"] and llm.chain("strong") == ["groq/some-model"]


def test_temperature_rejected_is_dropped(fake_litellm):
    calls, behaviour = fake_litellm

    def no_temp(kw):
        if "temperature" in kw:
            raise BadRequestError("gemini does not support parameters: ['temperature']")
        return resp('{"ok": 2}')
    behaviour["g/x"] = no_temp
    r = LiteLLMClient(cheap=["g/x"], strong=["g/x"]).complete(MSG)
    assert json.loads(r.text) == {"ok": 2} and "temperature" not in calls[-1]


def test_reasoning_effort_sent_and_dropped_when_rejected(fake_litellm):
    calls, behaviour = fake_litellm

    def no_reasoning(kw):
        if "reasoning_effort" in kw:
            raise BadRequestError("reasoning_effort is not supported for this model")
        return resp('{"ok": 3}')
    behaviour["r/x"] = no_reasoning
    llm = LiteLLMClient(cheap=["r/x"], strong=["r/x"])
    assert json.loads(llm.complete(MSG).text) == {"ok": 3}
    assert calls[0]["reasoning_effort"] == "low" and "reasoning_effort" not in calls[-1]


def test_rate_limit_waits_then_succeeds_on_same_model(fake_litellm, monkeypatch):
    from verdict.models_llm.client import retry_after_seconds
    assert retry_after_seconds("Rate limit reached. Please try again in 7.2s.") == 7.2
    assert retry_after_seconds("Please try again in 1m3.5s") == 63.5
    assert retry_after_seconds('"retryDelay": "17s"') == 17.0
    calls, behaviour = fake_litellm
    slept = []
    monkeypatch.setattr("verdict.models_llm.client.time.sleep", lambda s: slept.append(s))
    state = {"n": 0}

    def flaky_limit(kw):
        state["n"] += 1
        if state["n"] == 1:
            raise RateLimitError("Please try again in 3s")
        return resp('{"ok": 4}', "fast/model")
    behaviour["fast/model"] = flaky_limit
    r = LiteLLMClient(cheap=["fast/model"], strong=["fast/model", "slow/other"]).complete(MSG)
    assert r.model == "fast/model" and slept == [3.5]


def test_request_too_large_shrinks_max_tokens(fake_litellm, monkeypatch):
    calls, behaviour = fake_litellm
    monkeypatch.setattr("verdict.models_llm.client.time.sleep", lambda s: None)

    def tpm(kw):
        if kw["max_tokens"] > 1000:
            raise BadRequestError("Request too large for model: tokens per minute (TPM): Limit 8000, Requested 9500")
        return resp('{"ok": 5}')
    behaviour["groq/x"] = tpm
    r = LiteLLMClient(cheap=["groq/x"], strong=["groq/x"]).complete(MSG, max_tokens=1500)
    assert json.loads(r.text) == {"ok": 5} and calls[-1]["max_tokens"] == 750


def test_native_tool_call_error_is_retried(fake_litellm):
    calls, behaviour = fake_litellm
    state = {"n": 0}

    def sometimes_tool(kw):
        state["n"] += 1
        if state["n"] == 1:
            raise BadRequestError('GroqException - {"error":{"message":"Tool choice is none, but model called a tool"}}')
        return resp('{"ok": 6}')
    behaviour["groq/oss"] = sometimes_tool
    r = LiteLLMClient(cheap=["groq/oss"], strong=["groq/oss", "never/used"]).complete(MSG)
    assert json.loads(r.text) == {"ok": 6} and all(c["model"] == "groq/oss" for c in calls)


def test_daily_quota_skips_model_for_the_session(fake_litellm, monkeypatch):
    calls, behaviour = fake_litellm
    monkeypatch.setattr("verdict.models_llm.client.time.sleep", lambda s: None)

    def daily(kw):
        raise RateLimitError("Rate limit reached for model on tokens per day (TPD): Limit 200000, Used 199000")
    behaviour["groq/big"] = daily
    llm = LiteLLMClient(cheap=["ok/1"], strong=["groq/big", "ok/1"])
    assert llm.complete(MSG).model == "ok/1"
    assert llm.complete([{"role": "user", "content": "second json"}]).model == "ok/1"
    assert [c["model"] for c in calls].count("groq/big") == 1


def test_default_models_from_keys(monkeypatch):
    from verdict.models_llm.client import describe_config
    cfg = describe_config({"GROQ_API_KEY": "x"})
    assert cfg["defaulted"] and cfg["strong"] == ["groq/openai/gpt-oss-120b"]
    cfg = describe_config({"VERDICT_MODEL_STRONG": "nvidia_nim/a,groq/b", "GROQ_API_KEY": "x"})
    assert cfg["strong"] == ["groq/b"] and cfg["skipped_no_key"] == ["nvidia_nim/a"]


def test_council_picks_one_model_per_family():
    from verdict.models_llm.client import LiteLLMClient, family
    assert family("nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct") == "qwen"
    assert family("openrouter/qwen/qwen3-coder:free") == "qwen"
    assert family("groq/openai/gpt-oss-120b") == "openai"
    assert family("gemini/gemini-3.5-flash") == "gemini"
    assert family("ollama_chat/qwen3-coder:30b") == "qwen"
    c = LiteLLMClient(cheap=["groq/openai/gpt-oss-20b"], strong=["nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b",
                                                                 "groq/openai/gpt-oss-120b"],
                      council=["nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct", "openrouter/qwen/qwen3-coder:free",
                               "nvidia_nim/moonshotai/kimi-k2-instruct"])
    assert c.council_models(0) == ["nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct",
                                   "nvidia_nim/moonshotai/kimi-k2-instruct",
                                   "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b", "groq/openai/gpt-oss-120b"]
    assert c.chain("coder")[0] == "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"   # no coder set: strong first
    c.coder = ["nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct"]
    assert c.chain("coder")[0] == "nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct"


def test_open_model_defaults_follow_the_keys_present():
    from verdict.models_llm.client import describe_config
    cfg = describe_config({"NVIDIA_NIM_API_KEY": "x", "VERDICT_MODEL_STRONG": "nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b"})
    assert "nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct" in cfg["council"]
    assert cfg["coder"] == ["nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct"]
    assert cfg["embed"] == "nvidia_nim/nvidia/nv-embedcode-7b-v1"
    none = describe_config({"GROQ_API_KEY": "x"})
    assert none["council"] == [] and none["coder"] == [] and none["embed"] is None
    local = describe_config({"VERDICT_MODEL_STRONG": "ollama_chat/qwen3-coder:30b"})
    assert local["strong"] == ["ollama_chat/qwen3-coder:30b"] and local["local"]
    off = describe_config({"NVIDIA_NIM_API_KEY": "x", "VERDICT_EMBED_MODEL": "off"})
    assert off["embed"] is None


def test_discovery_picks_live_models_per_family(monkeypatch, tmp_path):
    from verdict.models_llm import client as cl
    ids = ["nvidia/nemotron-3-ultra-550b-a55b", "qwen/qwen3.5-397b-a17b", "qwen/qwen3-coder-next-80b",
           "moonshotai/kimi-k2.6", "deepseek-ai/deepseek-v4-flash", "z-ai/glm-5.1", "nvidia/nv-embedcode-8b-v2",
           "qwen/qwen3-vl-235b"]

    class R:
        def __init__(self, data): self._d = data
        def json(self): return self._d
    import httpx
    monkeypatch.setattr(httpx, "get", lambda url, **k: R({"data": [{"id": i} for i in ids]}) if "nvidia" in url
                        else R({"data": [{"id": "qwen/qwen3-coder:free"}, {"id": "openai/gpt-oss-120b:free"}]}))
    got = cl.discover_models({"NVIDIA_NIM_API_KEY": "k", "OPENROUTER_API_KEY": "k"}, cache_dir=str(tmp_path))
    assert got["council"][:4] == ["nvidia_nim/qwen/qwen3-coder-next-80b", "nvidia_nim/moonshotai/kimi-k2.6",
                                  "nvidia_nim/deepseek-ai/deepseek-v4-flash", "nvidia_nim/z-ai/glm-5.1"]
    assert got["coder"][0] == "nvidia_nim/qwen/qwen3-coder-next-80b"
    assert got["embed"] == "nvidia_nim/nvidia/nv-embedcode-8b-v2"
    cfg = cl.describe_config({"NVIDIA_NIM_API_KEY": "k"}, discover=lambda env: got)
    assert cfg["council"][0] == "nvidia_nim/qwen/qwen3-coder-next-80b" and cfg["embed"] == got["embed"]
