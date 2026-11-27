"""Live monitor: serves the audit trail, STOP needs the session token."""
import json
import os
import urllib.request

import pytest

from verdict import view


@pytest.fixture
def server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    os.makedirs("traces")
    with open("traces/c1.jsonl", "w") as fh:
        fh.write(json.dumps({"type": "case_start", "actor": "runner", "data": {}}) + "\n")
        fh.write(json.dumps({"type": "llm_call", "actor": "lead", "data": {"tokens_in": 5}}) + "\n")
    srv = view.serve("c1", port=18765, open_browser=False, background=True)
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv
    srv.shutdown()


def _get(url):
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.read().decode()


def test_events_and_reset(server, tmp_path):
    base, _ = server
    j = json.loads(_get(base + "/events?case=c1&after=0"))
    assert len(j["events"]) == 2 and not j["reset"]
    j = json.loads(_get(base + "/events?case=c1&after=5"))     # file replaced by a shorter new run
    assert j["reset"] and len(j["events"]) == 2
    assert "c1" in json.loads(_get(base + "/cases"))["cases"]
    assert "Verdict" in _get(base + "/")


def test_stop_requires_token(server, tmp_path):
    base, srv = server
    req = urllib.request.Request(base + "/stop", method="POST", data=b"")
    with pytest.raises(urllib.error.HTTPError):
        urllib.request.urlopen(req, timeout=5)
    assert not os.path.exists(view.STOP_FILE)
    page = _get(base + "/")
    token = page.split('const TOKEN="', 1)[1].split('"', 1)[0]
    req = urllib.request.Request(base + "/stop", method="POST", data=b"", headers={"X-Verdict-Token": token})
    urllib.request.urlopen(req, timeout=5)
    assert os.path.exists(view.STOP_FILE)


def test_path_traversal_is_contained(server):
    base, _ = server
    j = json.loads(_get(base + "/events?case=../../etc/passwd"))
    assert j["events"] == []
