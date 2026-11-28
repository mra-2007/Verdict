

def test_real_key_values_never_reach_text(monkeypatch):
    """Seen live: a provider error echoed 'Bearer <groq key>' into the trace."""
    from verdict.agents.untrusted import redact_secrets
    fake = "gsk_" + "Ab1" * 15
    monkeypatch.setenv("GROQ_API_KEY", fake + " \n")
    out = redact_secrets(f"GroqException - Illegal header value b'Bearer {fake} \\n'")
    assert fake not in out and "REDACTED" in out
    monkeypatch.setenv("MY_SERVICE_TOKEN", "plainvalue12345")
    assert "plainvalue12345" not in redact_secrets("token plainvalue12345 used")
    assert "nvapi-" not in redact_secrets("key nvapi-" + "x" * 30)


def test_keys_are_trimmed(monkeypatch):
    import os
    from verdict.models_llm.client import from_env
    monkeypatch.setenv("GROQ_API_KEY", "abc123456789 \n")
    monkeypatch.setenv("VERDICT_MODEL_STRONG", "groq/m")
    from_env(None)
    assert os.environ["GROQ_API_KEY"] == "abc123456789"
