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


def test_monitor_draws_the_blast_radius_map():
    """The page script draws tests -> changed functions -> callers and marks a function with a proven problem."""
    import re
    import shutil
    import subprocess
    if not shutil.which("node"):
        import pytest
        pytest.skip("node not installed")
    from verdict import view
    src = open(view.__file__, encoding="utf-8").read()
    js = re.search(r"<script>(.*?)</script>", src, re.S).group(1).replace("__TOKEN__", "t").replace("__CASE__", "null")
    stub = ("const E={};function mk(id){return E[id]||={id,style:{},textContent:'',innerHTML:'',className:'',append(){},"
            "querySelector(){return null},scrollTop:0,clientHeight:0,scrollHeight:0,classList:{add(){}}};}"
            "global.document={getElementById:mk,createElement:()=>({append(){}}),createTextNode:t=>t,querySelectorAll:()=>[],"
            "addEventListener(){},removeEventListener(){}};"
            "global.fetch=async()=>({json:async()=>({cases:[],events:[]})});global.setTimeout=()=>0;global.setInterval=()=>0;")
    check = ("add({type:'tool_call',data:{tool:'blast_radius',changed:['calc.total'],callers:[{function:'api.checkout',"
             "distance:1,via:'calc.total'}],tests:[{name:'t.test_total',reaches:['calc.total']}]}});"
             "add({type:'finding',data:{category:'claim_false',verdict:'proven',title:'x',fact:'`total([1])` BROKEN'}});"
             "const s=E['map'].innerHTML;if(!s.includes('checkout')||!s.includes('#7f1d1d'))process.exit(3);")
    r = subprocess.run(["node", "-e", stub + js + check], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr[-500:]


def test_review_a_repo_from_the_monitor(tmp_path, monkeypatch):
    """Localhost + token only; only a real git folder; refs checked; starts `verdict review` in the background."""
    import json
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from verdict import view
    from verdict.agents.livecheck import build_pr_repo
    repo, _, _ = build_pr_repo()
    started = []
    monkeypatch.setattr("subprocess.Popen", lambda cmd, **k: started.append(cmd))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), view._handler("tok", None, str(tmp_path)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}/review"

    def post(body, tok="tok"):
        req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                     headers={"X-Verdict-Token": tok, "Content-Type": "application/json"})
        try:
            return 200, json.loads(urllib.request.urlopen(req).read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())
    assert post({"path": repo}, tok="x")[0] == 403
    assert post({"path": str(tmp_path)})[0] == 400
    assert post({"path": repo, "head": "main; rm -rf /"})[0] == 400
    code, body = post({"path": repo, "base": "main", "title": "Fix crash", "no_ai": True})
    srv.shutdown()
    assert code == 200 and body["case"].startswith("review-")
    cmd = started[0]
    assert cmd[1:4] == ["-m", "verdict.cli", "review"] and "--no-ai" in cmd and cmd[cmd.index("--base") + 1] == "main"
