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
    js = re.search(r"<script>(.*?)</script>", src, re.S).group(1).replace("__TOKEN__", "t").replace("__CASE__", "null") \
        .replace("__HAS_AI__", "false")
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
    import subprocess
    real = subprocess.Popen       # git still runs (the versions are checked before anything starts)
    monkeypatch.setattr("subprocess.Popen", lambda cmd, **k: started.append(cmd) if cmd[1:4] == ["-m", "verdict.cli", "review"]
                        else real(cmd, **k))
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
    code, body = post({"path": repo, "base": "main", "head": "ai-agent/fix-12", "title": "Fix crash", "no_ai": True})
    srv.shutdown()
    assert code == 200 and body["case"].startswith("review-")
    cmd = started[0]
    assert cmd[1:4] == ["-m", "verdict.cli", "review"] and "--no-ai" in cmd and cmd[cmd.index("--base") + 1] == "main"


# ---- found by clicking through the page in a real browser (30 Nov): "+ Review a repo" must never fail silently
def _repo(tmp_path):
    import subprocess
    repo = str(tmp_path / "app")
    os.makedirs(repo)
    git = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    open(os.path.join(repo, "m.py"), "w").write("def f(n):\n    return n + 1\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    open(os.path.join(repo, "m.py"), "w").write("def f(n):\n    return n + 2\n")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "change")
    return repo, base, git("rev-parse", "HEAD")


def _post(base, token, body):
    req = urllib.request.Request(base + "/review", method="POST", data=json.dumps(body).encode(),
                                 headers={"X-Verdict-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode())


def test_review_a_repo_explains_every_problem_and_never_waits_forever(tmp_path, monkeypatch):
    import subprocess
    work = tmp_path / "elsewhere"                     # verdict view started in a folder with no traces/ yet
    work.mkdir()
    monkeypatch.chdir(work)
    for name in ("NVIDIA_NIM_API_KEY", "GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY", "VERDICT_MOCK_REPLAY",
                 "VERDICT_MODEL_STRONG", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "MISTRAL_API_KEY", "CEREBRAS_API_KEY",
                 "TOGETHERAI_API_KEY", "TOGETHER_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    started = []

    real = subprocess.Popen

    class Crashing:                                   # stands in for `verdict review`: it stops with an error
        def __new__(cls, cmd, stdout=None, **kw):
            if cmd[1:4] != ["-m", "verdict.cli", "review"]:
                return real(cmd, stdout=stdout, **kw)  # git itself still runs
            started.append(cmd)
            stdout.write("Traceback (most recent call last):\n  File \"x.py\", line 1\n"
                         "verdict.judge.gitops.GitError: git diff failed: fatal: bad object\n")
            stdout.flush()
            return super().__new__(cls)

        def __init__(self, *a, **kw):
            pass

        def poll(self):
            return 1

    repo, old, new = _repo(tmp_path)
    monkeypatch.setattr(subprocess, "Popen", Crashing)
    srv = view.serve(None, port=18775, open_browser=False, background=True)
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        page = _get(base + "/")
        assert "const HAS_AI=false" in page                       # no key: the form starts on "Code proofs only"
        token = page.split('const TOKEN="', 1)[1].split('"', 1)[0]
        code, j = _post(base, token, {"path": repo, "base": old, "head": new})
        assert code == 400 and "no AI key" in j["error"]           # the AI engine without a key: said at once
        code, j = _post(base, token, {"path": repo, "base": "no-such-branch", "no_ai": True})
        assert code == 400 and j["error"].startswith("old version not found")
        code, j = _post(base, token, {"path": repo, "base": new, "head": new, "no_ai": True})
        assert code == 400 and j["error"].startswith("nothing to review")
        assert not started
        code, j = _post(base, token, {"path": repo, "base": old, "head": new, "no_ai": True})
        assert code == 200 and started and "--no-ai" in started[0]
        assert os.path.isdir(work / "traces")                     # created on the first review
        ev = json.loads(_get(base + f"/events?case={j['case']}&after=x"))      # a bad 'after' is not a crash
        assert ev["failed"] == "GitError: git diff failed: fatal: bad object"  # shown in the page, not a forever wait
    finally:
        srv.shutdown()


def test_each_part_of_the_web_app_has_its_own_address(server):
    base, _ = server
    for path, view_name in (("/", "intro"), ("/monitor", "monitor"), ("/review", "review")):
        page = _get(base + path)
        assert f'const VIEW="{view_name}"' in page and "__VIEW__" not in page and "Point Verdict at your code" in page
        assert 'id="gohome"' in page and "goHome" in page          # a visible way back to the first screen
    with pytest.raises(urllib.error.HTTPError):
        _get(base + "/nope")
