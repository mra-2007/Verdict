from verdict.policy import CaseRateLimiter
from verdict.cli import _admit_case
from verdict.models import Case
from verdict.interfaces import ListTrace


def test_persistence_across_instances(tmp_path):
    path = tmp_path / "limits.sqlite3"

    for _ in range(3):
        assert CaseRateLimiter(
            max_cases=3, state_path=path
        ).admit()

    assert not CaseRateLimiter(
        max_cases=3, state_path=path
    ).admit()


def test_persistent_hourly_reset(tmp_path):
    path = tmp_path / "limits.sqlite3"
    now = [10000]

    def admit():
        return CaseRateLimiter(
            max_cases=1,
            clock=lambda: now[0],
            state_path=path
        ).admit()

    assert admit()
    assert not admit()

    now[0] += 3600
    assert admit()


def test_persistent_concurrency(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = tmp_path / "limits.sqlite3"

    def admit(_):
        return CaseRateLimiter(
            max_cases=5, state_path=path
        ).admit()

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(admit, range(20)))

    assert sum(results) == 5


def test_cli_admission_gate(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VERDICT_MAX_CASES_PER_HOUR", "2")

    case = Case(case_id="rate-test", type="pr")
    trace = ListTrace()

    assert _admit_case(case, trace)
    assert _admit_case(case, trace)
    assert not _admit_case(case, trace)


def test_invalid_configuration(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VERDICT_MAX_CASES_PER_HOUR", "invalid")

    case = Case(case_id="invalid-limit", type="pr")

    assert not _admit_case(case, ListTrace())


def test_denial_is_traced(tmp_path, monkeypatch, capsys):
    from verdict.models import TraceType

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VERDICT_MAX_CASES_PER_HOUR", "1")

    case = Case(case_id="trace-limit", type="pr")
    trace = ListTrace()

    assert _admit_case(case, trace)
    assert not _admit_case(case, trace)

    events = trace.of_type(TraceType.POLICY_DECISION)

    assert len(events) == 2
    assert events[0].data["allowed"] is True
    assert events[1].data["allowed"] is False
    assert events[1].data["rule"] == "case_rate_limit"
    assert "Hourly case limit reached" in capsys.readouterr().out


def test_run_and_event_skip_before_investigation(
    tmp_path, monkeypatch, capsys
):
    import json
    from verdict.cli import main
    from verdict.agents import runner
    from verdict import models_llm
    from verdict.triggers import case_from_event

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("VERDICT_MAX_CASES_PER_HOUR", "1")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    case = Case(case_id="cli-limit", type="pr")

    assert _admit_case(case, ListTrace())

    def forbidden(*args, **kwargs):
        raise AssertionError("Investigation must not start")

    monkeypatch.setattr(runner, "run_case", forbidden)
    monkeypatch.setattr(models_llm, "from_env", forbidden)

    case_file = tmp_path / "case.json"
    case_file.write_text(case.model_dump_json())

    assert main(["run", "--case", str(case_file)]) == 0

    payload = {
        "action": "opened",
        "repository": {"full_name": "acme/shop"},
        "pull_request": {
            "number": 7,
            "title": "Update calculation",
            "body": "Update calculation",
            "draft": False,
            "user": {"login": "demo"},
            "base": {"sha": "a" * 40},
            "head": {"sha": "b" * 40},
        },
    }

    event_file = tmp_path / "event.json"
    event_file.write_text(json.dumps(payload))

    event_case = case_from_event("pull_request", payload)

    assert main([
        "event",
        "--event-name", "pull_request",
        "--event-path", str(event_file),
    ]) == 0

    for case_id in (case.case_id, event_case.case_id):
        path = tmp_path / "traces" / f"{case_id}.jsonl"

        events = [
            json.loads(line)
            for line in path.read_text().splitlines()
        ]

        assert any(
            e["type"] == "policy_decision"
            and e["data"]["allowed"] is False
            and e["data"]["rule"] == "case_rate_limit"
            for e in events
        )

    assert capsys.readouterr().out.count(
        "Hourly case limit reached"
    ) == 2

    assert not (tmp_path / "outbox").exists()
