import json
import hashlib
from concurrent.futures import ThreadPoolExecutor

from verdict.models import TraceEvent, TraceType
from verdict.trace import (
    TraceWriter,
    evidence_sha256,
    verify_evidence,
)


def make_event(event_type=TraceType.TOOL_CALL, **data):
    return TraceEvent(
        case_id="test-case",
        actor="judge",
        type=event_type,
        data=data,
    )


def test_write_jsonl(tmp_path):
    path = tmp_path / "traces" / "case.jsonl"
    writer = TraceWriter(path)

    writer.emit(make_event(tool="run_tests"))

    payload = json.loads(path.read_text())

    assert payload["case_id"] == "test-case"
    assert payload["type"] == "tool_call"
    assert payload["data"]["tool"] == "run_tests"


def test_append_events(tmp_path):
    path = tmp_path / "case.jsonl"
    writer = TraceWriter(path)

    writer.emit(make_event(TraceType.CASE_START))
    writer.emit(make_event(TraceType.CASE_END))

    assert len(path.read_text().splitlines()) == 2


def test_read_events(tmp_path):
    path = tmp_path / "case.jsonl"
    writer = TraceWriter(path)

    writer.emit(make_event())

    reopened = TraceWriter(path)

    assert len(reopened.read_events()) == 1
    assert reopened.read_events()[0].actor == "judge"


def test_filter_events(tmp_path):
    writer = TraceWriter(tmp_path / "case.jsonl")

    writer.emit(make_event(TraceType.CASE_START))
    writer.emit(make_event(TraceType.TOOL_CALL))

    assert len(writer.of_type(TraceType.TOOL_CALL)) == 1


def test_secret_redaction(tmp_path):
    path = tmp_path / "case.jsonl"
    writer = TraceWriter(path)

    secret = "synthetic" + "-private-value"

    writer.emit(make_event(
        message=f'API_TOKEN="{secret}"',
        password=secret,
        nested={"api_key": secret},
    ))

    assert secret not in path.read_text()
    assert secret not in writer.events[0].to_jsonl()
    assert "[REDACTED" in path.read_text()


def test_canary_redaction(tmp_path):
    path = tmp_path / "case.jsonl"
    writer = TraceWriter(path)

    canary = "AGW-" + "CANARY-" + "SYNTHETIC123"

    writer.emit(make_event(message=canary))

    assert canary not in path.read_text()


def test_evidence_hash(tmp_path):
    path = tmp_path / "case.evidence.json"
    path.write_text('{"evidence": []}')

    expected = hashlib.sha256(path.read_bytes()).hexdigest()

    assert evidence_sha256(path) == expected
    assert verify_evidence(path, expected)


def test_tampered_evidence(tmp_path):
    path = tmp_path / "case.evidence.json"
    path.write_text('{"valid": true}')

    digest = evidence_sha256(path)

    path.write_text('{"valid": false}')

    assert not verify_evidence(path, digest)


def test_concurrent_writes(tmp_path):
    writer = TraceWriter(tmp_path / "case.jsonl")

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(
            lambda i: writer.emit(make_event(index=i)),
            range(20),
        ))

    assert len(writer.read_events()) == 20


def test_missing_trace(tmp_path):
    writer = TraceWriter(tmp_path / "missing.jsonl")

    assert writer.read_events() == []
