"""Live monitor: watch an investigation as it happens, and stop it from the browser.

    verdict view            # newest case in traces/
    verdict view demo-pr    # a specific case
    verdict demo pr --view  # run a demo and open the monitor next to it

Local only (binds 127.0.0.1). The page polls the case's trace file (the audit trail) once a second, so it
shows exactly what the trace records: agents, tool calls, evidence, findings, policy decisions, cost.
The STOP button turns on the same kill switch as `verdict stop` (a running test is killed within ~0.1 s).
State-changing requests need a per-session token, so other web pages cannot press STOP or RESUME.
"""
from __future__ import annotations

import glob
import json
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

STOP_FILE = os.path.join(".verdict", "STOP")
PAGES = {"/": "intro", "/monitor": "monitor", "/review": "review"}     # address -> what the page opens on
TRACES = "traces"


def list_cases(traces_dir: str = TRACES) -> list[str]:
    files = [f for f in glob.glob(os.path.join(traces_dir, "*.jsonl")) if not f.endswith(".prev.jsonl")]
    files.sort(key=os.path.getmtime, reverse=True)
    return [os.path.basename(f)[: -len(".jsonl")] for f in files]


def read_events(case_id: str, after: int = 0, traces_dir: str = TRACES) -> tuple[list[dict], bool]:
    """Events after line `after`; reset=True when the file was replaced by a new run (it got shorter)."""
    path = os.path.join(traces_dir, f"{os.path.basename(case_id)}.jsonl")
    if not os.path.exists(path):
        return [], after > 0
    with open(path, encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()
    reset = after > len(lines)
    if reset:
        after = 0
    out = []
    if True:
        for n, line in enumerate(lines):
            if n < after or not line.strip():
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                out.append({"type": "error", "actor": "view", "data": {"unreadable_line": n}})
    return out, reset


def has_ai_key(env_file: str = ".env") -> bool:
    """True when a model is configured (a free key in .env or the environment, a local model, or mock replay)."""
    from .models_llm.client import KEY_FOR_PREFIX
    from .models_llm.env import load_dotenv
    try:
        load_dotenv(env_file)
    except Exception:
        pass
    names = {n for ns in KEY_FOR_PREFIX.values() for n in ns}
    return any((os.environ.get(n) or "").strip() for n in names) or bool(
        os.environ.get("VERDICT_MOCK_REPLAY") or (os.environ.get("VERDICT_MODEL_STRONG") or "").startswith("ollama"))


def _failure(log_path: str, limit: int = 600) -> str:
    """The last lines a review wrote before it stopped with an error (shown in the page instead of waiting forever)."""
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            lines = [ln.rstrip() for ln in fh.readlines() if ln.strip()]
    except OSError:
        return "the review stopped before it wrote anything"
    import re
    for ln in reversed(lines):                 # a Python error: show its last line, not the traceback
        m = re.match(r"^(?:[\w.]+\.)?(\w*(?:Error|Exception|Exit))(?::\s*(.*))?$", ln)
        if m:
            return (f"{m.group(1)}: {m.group(2)}" if m.group(2) else m.group(1))[-limit:]
    tail = [ln for ln in lines if not ln[:1].isspace() and not ln.lstrip().startswith("^")][-3:]
    return ("\n".join(tail) or "the review stopped with an error")[-limit:]


def _handler(token: str, default_case: str | None, traces_dir: str):
    procs: dict = {}                      # case id -> (process, log path) for reviews started from the page
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):   # keep the terminal for the investigation output
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path in PAGES:          # one app, three addresses: the first screen, the monitor, the review form
                html = PAGE.replace("__TOKEN__", token).replace("__CASE__", json.dumps(default_case or "")) \
                    .replace("__HAS_AI__", "true" if has_ai_key() else "false").replace("__VIEW__", PAGES[u.path])
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            if u.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if u.path == "/cases":
                return self._send(200, json.dumps({"cases": list_cases(traces_dir)[:30]}).encode())
            if u.path == "/events":
                case = (q.get("case") or [""])[0] or (list_cases(traces_dir) or [""])[0]
                try:
                    after = max(0, int((q.get("after") or ["0"])[0] or 0))
                except ValueError:
                    after = 0
                events, reset = read_events(case, after, traces_dir)
                body = {"case": case, "events": events, "reset": reset, "kill_switch": os.path.exists(STOP_FILE)}
                proc, log_path = procs.get(case, (None, None))
                if proc is not None and proc.poll() not in (None, 0):
                    body["failed"] = _failure(log_path)
                return self._send(200, json.dumps(body, default=str).encode())
            return self._send(404, b'{"error": "not found"}')

        def do_POST(self):
            if self.headers.get("X-Verdict-Token") != token:
                return self._send(403, b'{"error": "bad token"}')
            if self.path == "/stop":
                os.makedirs(os.path.dirname(STOP_FILE), exist_ok=True)
                with open(STOP_FILE, "w", encoding="utf-8") as fh:
                    fh.write("stopped from the live monitor (verdict view)\n")
                return self._send(200, b'{"kill_switch": true}')
            if self.path == "/review":
                return self._review()
            if self.path == "/resume":
                if os.path.exists(STOP_FILE):
                    os.remove(STOP_FILE)
                return self._send(200, b'{"kill_switch": false}')
            return self._send(404, b'{"error": "not found"}')

        def _review(self):
            """Start `verdict review` on a local repository chosen in the page (localhost + token only)."""
            import re
            import subprocess
            import sys
            import time
            try:
                n = int(self.headers.get("Content-Length") or 0)
                req = json.loads(self.rfile.read(min(n, 20000)) or b"{}")
            except ValueError:
                return self._send(400, b'{"error": "bad request"}')
            path = os.path.abspath(os.path.expanduser(str(req.get("path") or "").strip().strip('"')))
            if not path or not os.path.isdir(path) or not os.path.exists(os.path.join(path, ".git")):
                return self._send(400, json.dumps({"error": f"not a git repository: {path}"}).encode())
            name = re.sub(r"[^A-Za-z0-9_.-]", "-", os.path.basename(path))[:24] or "repo"
            case_id = f"review-{name}-{time.strftime('%H%M%S')}"
            for key in ("base", "head"):
                val = str(req.get(key) or "").strip()
                if val and not re.fullmatch(r"[\w./@^~-]{1,120}", val):
                    return self._send(400, json.dumps({"error": f"bad {key}"}).encode())
            if not req.get("no_ai") and not has_ai_key():
                return self._send(400, json.dumps({"error": (
                    "no AI key found (.env in " + os.getcwd() + "): choose 'Code proofs only', or add a free key "
                    "to .env and start verdict view again")}).encode())
            try:                                   # check the versions now, so a typo is an error here, not a silent stop
                from .cli import review_case
                case = review_case(path, str(req.get("base") or "").strip() or None,
                                   str(req.get("head") or "").strip() or None, case_id=case_id)
            except (Exception, SystemExit) as exc:
                msg = str(exc)
                which = "old version" if str(req.get("base") or "").strip() and str(req.get("base")).strip() in msg \
                    else "new version" if str(req.get("head") or "").strip() and str(req.get("head")).strip() in msg else ""
                text = (f"{which} not found in this repository: check the branch, tag or commit name" if which
                        else "could not read the repository: " + msg[:200])
                return self._send(400, json.dumps({"error": text}).encode())
            if case.base_ref == case.head_ref:
                return self._send(400, json.dumps({"error": (
                    f"nothing to review: the old and the new version are the same commit ({case.head_ref[:7]}). "
                    "Put the branch with your change in 'New version'")}).encode())
            cmd = [sys.executable, "-m", "verdict.cli", "review", path, "--case-id", case_id]
            for key in ("base", "head", "title"):
                val = str(req.get(key) or "").strip()
                if val:
                    if key != "title" and not re.fullmatch(r"[\w./@^~-]{1,120}", val):
                        return self._send(400, json.dumps({"error": f"bad {key}"}).encode())
                    cmd += [f"--{key}", val[:300]]
            if req.get("no_ai"):
                cmd.append("--no-ai")
            os.makedirs(traces_dir, exist_ok=True)      # first run in a new folder: there is no traces/ yet
            log_path = os.path.join(traces_dir, f"{case_id}.log")
            with open(log_path, "w", encoding="utf-8") as log:
                proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            procs[case_id] = (proc, log_path)
            return self._send(200, json.dumps({"case": case_id}).encode())

    return Handler


def serve(case_id: str | None = None, port: int = 8765, open_browser: bool = True, background: bool = False,
          traces_dir: str = TRACES) -> ThreadingHTTPServer:
    token = secrets.token_urlsafe(16)
    server = None
    for p in range(port, port + 20):   # next free port if 8765 is taken
        try:
            server = ThreadingHTTPServer(("127.0.0.1", p), _handler(token, case_id, traces_dir))
            break
        except OSError:
            continue
    if server is None:
        raise OSError("no free port for the live monitor")
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Live monitor: {url}  (STOP button = kill switch) · monitor: {url}monitor · review a repo: {url}review")
    if open_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    if background:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    else:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return server


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Verdict live monitor</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
:root{--bg:#0c0b09;--panel:#141310;--panel2:#1a1814;--line:#2a2721;--text:#ece6da;--dim:#8f877a;
--gold:#c9a24a;--gold2:#e3c47a;--ok:#6fae7f;--bad:#d4614f;--warn:#c9a24a;--info:#9fb3c8;--ai:#c9a24a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:13.5px/1.5 "Inter","Segoe UI",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased}
header{display:flex;gap:18px;align-items:center;padding:14px 22px;border-bottom:1px solid var(--line);
  position:sticky;top:0;background:rgba(12,11,9,.94);backdrop-filter:blur(6px);z-index:2}
h1{margin:0;font:600 19px/1 Georgia,"Times New Roman",serif;letter-spacing:.02em;display:flex;align-items:baseline;gap:10px}
h1#home{cursor:pointer}
h1::before{content:"";width:9px;height:9px;background:var(--gold);transform:rotate(45deg);display:inline-block;align-self:center}
h1 b{font:500 10.5px/1 ui-monospace,Consolas,monospace;letter-spacing:.18em;text-transform:uppercase;color:var(--gold);
  border:1px solid rgba(201,162,74,.45);padding:3px 6px;border-radius:3px}
select{background:var(--panel);color:var(--text);border:1px solid var(--line);padding:6px 8px;border-radius:4px;
  font:12.5px ui-monospace,Consolas,monospace}
.pill{padding:3px 10px;border-radius:3px;font:600 11px/1.6 ui-monospace,Consolas,monospace;letter-spacing:.08em;
  text-transform:uppercase;border:1px solid var(--line);background:var(--panel)}
.running{color:var(--gold2);border-color:rgba(201,162,74,.4)}.complete{color:var(--ok);border-color:rgba(111,174,127,.4)}
.stopped{color:var(--bad);border-color:rgba(212,97,79,.4)}
.stats{display:flex;gap:2px;margin-left:auto}
.stats span{display:flex;flex-direction:column;align-items:flex-end;padding:2px 12px;border-left:1px solid var(--line);
  color:var(--dim);font-size:10.5px;letter-spacing:.08em;text-transform:uppercase}
.stats b{color:var(--text);font:600 15px/1.2 ui-monospace,Consolas,monospace;letter-spacing:0}
button{border-radius:4px;padding:8px 16px;font:700 12px/1 ui-monospace,Consolas,monospace;letter-spacing:.1em;
  cursor:pointer;text-transform:uppercase}
#stop{background:transparent;color:var(--bad);border:1px solid var(--bad)}#stop:hover{background:var(--bad);color:#120d0b}
#resume{background:transparent;color:var(--dim);border:1px solid var(--line)}#resume:hover{color:var(--text)}
main{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:16px;padding:16px 22px}
section{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:12px 14px;min-width:0}
section h2{font:600 10.5px/1 ui-monospace,Consolas,monospace;letter-spacing:.16em;text-transform:uppercase;
  color:var(--gold);margin:2px 0 12px;padding-bottom:9px;border-bottom:1px solid var(--line)}
#timeline{max-height:calc(100vh - 140px);overflow:auto}
#timeline::-webkit-scrollbar{width:8px}#timeline::-webkit-scrollbar-thumb{background:var(--line);border-radius:4px}
.ev{display:grid;grid-template-columns:64px 104px 1fr;gap:10px;padding:6px 2px;border-bottom:1px solid #1f1d18}
.ev:hover{background:var(--panel2)}
.t{color:var(--dim);font:12px ui-monospace,Consolas,monospace;font-variant-numeric:tabular-nums}
.a{font:600 12px ui-monospace,Consolas,monospace;overflow:hidden;text-overflow:ellipsis}
.x{overflow-wrap:anywhere}.k{color:var(--dim);font-size:12px}
.a.judge{color:var(--ok)}.a.lead,.a.polygraph,.a.nemesis,.a.skeptic,.a.build_doctor,.a.incident_responder,.a.triage,
.a.answerer,.a.fixit{color:var(--gold)}
.a.runner,.a.baseline,.a.fallback,.a.salvage,.a.reporter,.a.codegraph,.a.ml,.a.navigator{color:var(--info)}
.blocked{color:var(--bad)}.proven{color:var(--ok);font-weight:700}.inconclusive,.cannot_verify{color:var(--gold2)}
.disproven{color:var(--bad)}
.f{padding:8px 0 8px 10px;border-bottom:1px solid #1f1d18;border-left:2px solid var(--line);margin-bottom:2px}
.f:has(.proven){border-left-color:var(--ok)}
.f .fact{color:var(--dim);font-size:12.5px;margin-top:2px}
.h{display:flex;gap:10px;padding:4px 0}.h span:first-child{min-width:38px;color:var(--gold);font:12px ui-monospace,Consolas,monospace}
.legend{color:var(--dim);font-size:11.5px;margin-top:10px}.legend b.ai{color:var(--gold)}.legend b.code{color:var(--ok)}
#gohome{background:transparent;color:var(--text);border:1px solid var(--line)}#gohome:hover{border-color:var(--gold);color:var(--gold)}
#addrepo{margin-left:0;background:var(--gold);color:#14110a;border:1px solid var(--gold)}#addrepo:hover{background:var(--gold2)}
/* ---------- intro (shown once per tab) ---------- */
#intro{position:fixed;inset:0;z-index:50;background:radial-gradient(1200px 600px at 70% 40%,#16130d 0%,#0c0b09 60%);
  display:grid;grid-template-columns:1fr 1.05fr;align-items:center;gap:56px;padding:0 7vw;transition:opacity .7s,visibility .7s}
#intro.gone{opacity:0;visibility:hidden}
#intro .rule{position:absolute;left:7vw;right:7vw;top:64px;height:1px;background:linear-gradient(90deg,var(--gold),transparent)}
#intro .rule.b{top:auto;bottom:64px;background:linear-gradient(270deg,var(--gold),transparent)}
#intro .meta{position:absolute;top:36px;left:7vw;right:7vw;display:flex;justify-content:space-between;
  font:500 10.5px ui-monospace,Consolas,monospace;letter-spacing:.22em;text-transform:uppercase;color:var(--dim)}
#intro .word{font:400 clamp(56px,8vw,120px)/.9 Georgia,"Times New Roman",serif;letter-spacing:-.01em;color:var(--text);
  display:flex;align-items:center;gap:22px}
#intro .word i{width:.32em;height:.32em;background:var(--gold);transform:rotate(45deg);display:inline-block;
  animation:spin 1.4s cubic-bezier(.7,0,.2,1) both}
#intro .word span{display:inline-block;overflow:hidden}
#intro .word span b{display:inline-block;font-weight:400;animation:rise .9s .25s cubic-bezier(.2,.8,.2,1) both}
#intro .tag{margin-top:26px;font:italic 400 21px/1.45 Georgia,serif;color:#cfc6b5;max-width:30ch;animation:fade 1s 1s both}
#intro .tag em{color:var(--gold);font-style:normal}
#intro .cta{margin-top:34px;display:flex;gap:12px;animation:fade 1s 1.4s both}
#intro .cta button{padding:12px 20px}
#enter{background:var(--gold);color:#14110a;border:1px solid var(--gold)}#enter:hover{background:var(--gold2)}
#intro-review{background:transparent;color:var(--gold);border:1px solid rgba(201,162,74,.55)}
#intro .hint{margin-top:16px;font:11px ui-monospace,Consolas,monospace;color:#5f594f;letter-spacing:.08em;animation:fade 1s 2s both}
#intro .case{position:relative;background:#12100c;border:1px solid #2e2a22;border-radius:4px;padding:26px 28px 30px;
  font:13px/1.7 ui-monospace,Consolas,monospace;box-shadow:0 30px 80px rgba(0,0,0,.45);animation:fade .8s .5s both}
#intro .case .hd{display:flex;justify-content:space-between;color:var(--dim);font-size:10.5px;letter-spacing:.2em;
  text-transform:uppercase;border-bottom:1px dashed #2e2a22;padding-bottom:10px;margin-bottom:14px}
#intro .case .claim{font:400 19px/1.4 Georgia,serif;color:var(--text);position:relative;display:inline-block}
#intro .case .claim .typed{border-right:2px solid var(--gold);white-space:nowrap;overflow:hidden;display:inline-block;
  vertical-align:bottom;width:0;animation:type 1.6s 1s steps(33) forwards,caret .7s 1s 4 step-end,nocaret .1s 3.8s forwards}
#intro .case .claim::after{content:"";position:absolute;left:0;top:55%;height:2px;width:0;background:var(--bad);
  animation:strike .5s 5.2s cubic-bezier(.7,0,.3,1) forwards}
#intro .case .lab{color:var(--gold);font-size:10.5px;letter-spacing:.2em;text-transform:uppercase;margin:18px 0 6px}
.ex{display:grid;grid-template-columns:1.25fr 1fr 1fr auto;gap:12px;padding:7px 0;border-bottom:1px solid #1f1c16;
  opacity:0;transform:translateY(6px);animation:row .45s forwards}
.ex:nth-of-type(1){animation-delay:2.9s}.ex:nth-of-type(2){animation-delay:3.4s}.ex:nth-of-type(3){animation-delay:3.9s}
.ex .c{color:var(--text)}.ex .v{color:var(--dim)}.ex .r{font-weight:700;letter-spacing:.06em}
.ex .r.bad{color:var(--bad)}.ex .r.ok{color:var(--ok)}
.ex .run{width:0;height:2px;background:var(--gold);align-self:center;grid-column:1/-1;margin-top:-2px}
.foot{margin-top:16px;color:#6d665a;font-size:11px;opacity:0;animation:fade .6s 5.6s forwards}
.foot b{color:var(--ok);font-weight:600}
@keyframes spin{from{transform:rotate(-135deg) scale(0)}to{transform:rotate(45deg) scale(1)}}
@keyframes rise{from{transform:translateY(105%)}to{transform:none}}
@keyframes fade{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
@keyframes type{to{width:33ch}}@keyframes nocaret{to{border-right-color:transparent}}@keyframes caret{50%{border-color:transparent}}
@keyframes strike{to{width:100%}}
@keyframes row{to{opacity:1;transform:none}}
#intro{background-size:140% 140%;animation:drift 18s ease-in-out infinite alternate}
#intro .word i{animation:spin 1.4s cubic-bezier(.7,0,.2,1) both,breathe 4s 1.6s ease-in-out infinite}
#intro .rule{background-size:200% 100%;animation:shimmer 6s linear infinite}
#intro .case::before{content:"";position:absolute;left:0;right:0;top:0;height:42px;pointer-events:none;
  background:linear-gradient(180deg,transparent,rgba(201,162,74,.07),transparent);opacity:0;
  animation:scan 4.5s 4.6s ease-in-out infinite}
.ex .r{transition:text-shadow .3s}.ex .r.bad{animation:glow 3s 4.8s ease-in-out infinite}
.dots{display:inline-flex;gap:4px;margin-left:8px;vertical-align:middle}
.dots i{width:4px;height:4px;border-radius:50%;background:var(--gold);opacity:.25;animation:dot 1.2s infinite}
.dots i:nth-child(2){animation-delay:.2s}.dots i:nth-child(3){animation-delay:.4s}
@keyframes drift{from{background-position:0% 0%}to{background-position:100% 60%}}
@keyframes breathe{50%{transform:rotate(45deg) scale(.86);box-shadow:0 0 18px rgba(201,162,74,.35)}}
@keyframes shimmer{to{background-position:-200% 0}}
@keyframes scan{0%{top:0;opacity:0}15%{opacity:1}85%{opacity:1}100%{top:calc(100% - 42px);opacity:0}}
@keyframes glow{50%{text-shadow:0 0 10px rgba(212,97,79,.55)}}
@keyframes dot{40%{opacity:1}}
/* ---------- extra motion & texture ---------- */
#intro{perspective:1400px}
#intro .ledger{position:absolute;inset:0;overflow:hidden;pointer-events:none;opacity:.12;
  -webkit-mask-image:radial-gradient(70% 70% at 50% 50%,#000 20%,transparent 75%);mask-image:radial-gradient(70% 70% at 50% 50%,#000 20%,transparent 75%)}
#intro .ledger div{position:absolute;top:0;white-space:pre;font:11px/1.9 ui-monospace,Consolas,monospace;color:var(--gold);
  animation:ledger 60s linear infinite}
#intro .spot{position:absolute;width:520px;height:520px;border-radius:50%;pointer-events:none;left:-260px;top:-260px;
  background:radial-gradient(circle,rgba(201,162,74,.13),transparent 65%);transform:translate(50vw,50vh);transition:transform .25s ease-out}
#intro > div:not(.ledger):not(.spot):not(.meta):not(.rule){position:relative;z-index:1}
#intro .word span b{background:linear-gradient(100deg,#ece6da 40%,#f3dc9a 50%,#ece6da 60%);background-size:250% 100%;
  -webkit-background-clip:text;background-clip:text;color:transparent;animation:rise .9s .25s cubic-bezier(.2,.8,.2,1) both,
  sheen 5s 2.2s ease-in-out infinite}
#intro .word{position:relative}
#intro .word::after{content:"";position:absolute;left:0;bottom:-14px;height:2px;width:0;background:var(--gold);
  animation:under 1.1s 1.1s cubic-bezier(.7,0,.2,1) forwards}
#intro .case{transform-style:preserve-3d;transition:transform .25s ease-out,box-shadow .25s}
#intro .case:hover{box-shadow:0 40px 100px rgba(0,0,0,.55),0 0 0 1px rgba(201,162,74,.25)}
#intro .case .count{float:right;color:var(--gold);font-variant-numeric:tabular-nums}
#intro .cta button{position:relative;overflow:hidden}
#intro .cta button::after,#addrepo::after,#rv-go::after{content:"";position:absolute;top:0;left:-60%;width:40%;height:100%;
  background:linear-gradient(100deg,transparent,rgba(255,255,255,.35),transparent);transform:skewX(-20deg);transition:left .6s}
#intro .cta button:hover::after,#addrepo:hover::after,#rv-go:hover::after{left:130%}
#addrepo,#rv-go{position:relative;overflow:hidden}
@keyframes ledger{from{transform:translateY(0)}to{transform:translateY(-50%)}}
@keyframes sheen{0%,60%{background-position:120% 0}100%{background-position:-120% 0}}
@keyframes under{to{width:62%}}
/* monitor polish */
body::before{content:"";position:fixed;inset:0;pointer-events:none;z-index:0;
  background:radial-gradient(1000px 500px at 85% -10%,rgba(201,162,74,.07),transparent 60%),
  radial-gradient(800px 400px at -10% 110%,rgba(201,162,74,.04),transparent 60%)}
header,main,#reviewbox{position:relative;z-index:1}
header::after{content:"";position:absolute;left:0;right:0;bottom:-1px;height:1px;
  background:linear-gradient(90deg,transparent,var(--gold),transparent);background-size:200% 100%;animation:shimmer 8s linear infinite;opacity:.6}
section{transition:border-color .3s}section:hover{border-color:#3a352b}
section h2::before{content:"";display:inline-block;width:6px;height:6px;background:var(--gold);transform:rotate(45deg);
  margin-right:9px;vertical-align:1px}
.ev{animation:slidein .35s ease-out}.f{animation:slidein .45s ease-out}
@keyframes slidein{from{opacity:0;transform:translateX(-6px)}to{opacity:1;transform:none}}
.stats b{transition:color .4s}.stats b.bump{color:var(--gold2)}
.pill.running{animation:pulse 1.8s ease-in-out infinite}
@keyframes pulse{50%{box-shadow:0 0 0 4px rgba(201,162,74,.12)}}
/* ---------- new review modal ---------- */
#reviewbox{display:none;position:fixed;inset:0;z-index:40;background:rgba(6,5,4,.72);backdrop-filter:blur(8px);
  align-items:center;justify-content:center;padding:24px}
#reviewbox.open{display:flex;animation:fadein .25s ease-out}
.rvcard{width:min(860px,100%);max-height:calc(100vh - 48px);overflow:auto;background:linear-gradient(180deg,#17140f,#100e0b);
  border:1px solid rgba(201,162,74,.35);border-radius:10px;box-shadow:0 40px 120px rgba(0,0,0,.7),inset 0 1px 0 rgba(255,255,255,.03);
  animation:pop .35s cubic-bezier(.2,1.2,.4,1)}
.rvhead{display:flex;justify-content:space-between;gap:20px;padding:26px 30px 18px;border-bottom:1px solid var(--line);
  background:radial-gradient(500px 160px at 0% 0%,rgba(201,162,74,.12),transparent 70%)}
.eyebrow{font:600 10.5px ui-monospace,Consolas,monospace;letter-spacing:.24em;text-transform:uppercase;color:var(--gold)}
.rvhead h3{margin:8px 0 6px;font:400 30px/1.1 Georgia,serif;color:var(--text)}
.rvhead p{margin:0;color:var(--dim);max-width:62ch}
.rvx{background:transparent;border:1px solid var(--line);color:var(--dim);width:36px;height:36px;padding:0;font:400 22px/1 Georgia,serif;
  border-radius:50%}.rvx:hover{color:var(--text);border-color:var(--gold)}
.rvbody{padding:22px 30px 8px;display:grid;gap:18px}
.fld{display:flex;flex-direction:column;gap:8px}
.lbl{font:600 10.5px ui-monospace,Consolas,monospace;letter-spacing:.18em;text-transform:uppercase;color:var(--gold)}
.lbl em{font-style:normal;color:var(--dim);letter-spacing:.04em;text-transform:none;font-weight:400;margin-left:6px}
.inwrap{display:flex;align-items:center;gap:10px;background:#0b0a08;border:1px solid var(--line);border-radius:6px;padding:0 14px;
  transition:border-color .2s,box-shadow .2s}
.inwrap:focus-within{border-color:var(--gold);box-shadow:0 0 0 4px rgba(201,162,74,.12)}
.inwrap svg{width:18px;height:18px;fill:none;stroke:var(--gold);stroke-width:1.5;flex:none}
.inwrap input{flex:1;background:transparent;border:0;outline:0;color:var(--text);padding:12px 0;font:14px ui-monospace,Consolas,monospace}
.fld.big .inwrap input{font-size:16px;padding:15px 0}
.br{color:var(--gold);font-style:normal;font-size:15px}
textarea{background:#0b0a08;border:1px solid var(--line);border-radius:6px;color:var(--text);padding:12px 14px;resize:vertical;
  font:italic 15px/1.5 Georgia,serif;outline:0;transition:border-color .2s,box-shadow .2s}
textarea:focus{border-color:var(--gold);box-shadow:0 0 0 4px rgba(201,162,74,.12)}
.recent{display:flex;flex-wrap:wrap;gap:6px}.recent:empty{display:none}
.recent button{background:#1b1813;border:1px solid var(--line);color:var(--dim);padding:5px 10px;border-radius:999px;
  font:11.5px ui-monospace,Consolas,monospace;letter-spacing:0;text-transform:none}.recent button:hover{color:var(--gold);border-color:var(--gold)}
.flow{display:grid;grid-template-columns:1fr auto 1fr;gap:14px;align-items:end}
.arrow{display:flex;flex-direction:column;align-items:center;gap:6px;padding-bottom:12px;min-width:120px}
.arrow span{height:1px;width:100%;background:linear-gradient(90deg,transparent,var(--gold),transparent);position:relative;overflow:visible}
.arrow span::after{content:"";position:absolute;top:-3px;left:0;width:7px;height:7px;background:var(--gold);transform:rotate(45deg);
  animation:travel 2.4s ease-in-out infinite}
.arrow b{font:500 10px ui-monospace,Consolas,monospace;letter-spacing:.16em;text-transform:uppercase;color:var(--dim)}
.mode{display:flex;align-items:center;gap:16px}
.seg{position:relative;display:inline-flex;background:#0b0a08;border:1px solid var(--line);border-radius:999px;padding:4px}
.seg button{position:relative;z-index:1;background:transparent;border:0;color:var(--dim);padding:9px 16px;border-radius:999px;
  font:600 11.5px ui-monospace,Consolas,monospace;letter-spacing:.06em;text-transform:none;transition:color .25s}
.seg button.on{color:#14110a}
.seg i{position:absolute;top:4px;bottom:4px;left:4px;border-radius:999px;background:var(--gold);transition:all .3s cubic-bezier(.3,1.3,.5,1)}
.pipe{list-style:none;margin:4px 0 0;padding:16px 0 4px;display:grid;grid-template-columns:repeat(5,1fr);gap:10px;border-top:1px dashed var(--line)}
.pipe li{position:relative;color:var(--dim);font-size:12px;line-height:1.35;padding-top:12px;border-top:2px solid #26221b;transition:color .3s}
.pipe li b{display:block;font:600 10.5px ui-monospace,Consolas,monospace;color:#5d564a;letter-spacing:.12em;margin-bottom:3px}
.pipe li::before{content:"";position:absolute;top:-2px;left:0;height:2px;width:0;background:var(--gold);transition:width .6s}
.pipe.run li{animation:lit .01s forwards}.pipe.run li::before{width:100%}
.pipe.run li:nth-child(1)::before{transition-delay:0s}.pipe.run li:nth-child(2)::before{transition-delay:.5s}
.pipe.run li:nth-child(3)::before{transition-delay:1s}.pipe.run li:nth-child(4)::before{transition-delay:1.5s}
.pipe.run li:nth-child(5)::before{transition-delay:2s}
.pipe.run li:nth-child(1){animation-delay:.2s}.pipe.run li:nth-child(2){animation-delay:.7s}.pipe.run li:nth-child(3){animation-delay:1.2s}
.pipe.run li:nth-child(4){animation-delay:1.7s}.pipe.run li:nth-child(5){animation-delay:2.2s}
.rvfoot{display:flex;align-items:center;gap:16px;padding:16px 30px 24px}
.safe{color:#6d665a;font-size:12px;margin-right:auto}
#rv-go{display:inline-flex;align-items:center;gap:12px;background:var(--gold);color:#14110a;border:1px solid var(--gold);
  padding:14px 22px;border-radius:6px;font:700 12.5px ui-monospace,Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;
  box-shadow:0 10px 30px rgba(201,162,74,.22);position:relative;overflow:hidden}
#rv-go em{font-style:normal;transition:transform .25s}#rv-go:hover em{transform:translateX(4px)}#rv-go:hover{background:var(--gold2)}
#rv-go.busy{pointer-events:none;opacity:.85}#rv-go.busy em{animation:spinr 1s linear infinite}
.nokey{display:block;margin:-6px 0 4px;font:11px ui-monospace,Consolas,monospace;color:var(--dim)}#rv-msg{font:12px ui-monospace,Consolas,monospace}#rv-msg.err{color:var(--bad)}#rv-msg.ok{color:var(--ok)}
@keyframes pop{from{opacity:0;transform:translateY(14px) scale(.98)}to{opacity:1;transform:none}}
@keyframes fadein{from{opacity:0}to{opacity:1}}
@keyframes travel{0%{left:0}50%{left:calc(100% - 7px)}100%{left:0}}
@keyframes lit{to{color:var(--text)}}
@keyframes spinr{to{transform:rotate(360deg)}}
@media (max-width:760px){.flow{grid-template-columns:1fr}.arrow{display:none}.pipe{grid-template-columns:1fr 1fr}}
/* ---------- monitor redesign ---------- */
#hero{position:relative;z-index:1;display:grid;grid-template-columns:minmax(220px,1fr) 2.2fr minmax(280px,1.1fr);gap:28px;align-items:center;
  margin:16px 22px 0;padding:22px 26px;border:1px solid var(--line);border-radius:10px;
  background:radial-gradient(600px 200px at 0% 0%,rgba(201,162,74,.10),transparent 70%),linear-gradient(180deg,#15130f,#100e0b)}
.hline{display:flex;align-items:center;gap:14px;margin:6px 0 4px}
#h-num{font:400 64px/1 Georgia,serif;color:var(--text);min-width:.6em}
.hof{font:600 10.5px/1.4 ui-monospace,Consolas,monospace;letter-spacing:.16em;text-transform:uppercase;color:var(--dim)}
.hsub{font:12px ui-monospace,Consolas,monospace;color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stages{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(5,1fr);position:relative}
.stages::before{content:"";position:absolute;left:10%;right:10%;top:9px;height:1px;background:var(--line)}
.stages li{position:relative;text-align:center;padding-top:28px}
.stages li i{position:absolute;left:50%;top:0;width:18px;height:18px;margin-left:-9px;border-radius:50%;background:#0c0b09;
  border:1px solid #3a352b;transition:all .4s}
.stages li b{display:block;font:600 11px ui-monospace,Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:#6d665a;transition:color .4s}
.stages li span{display:block;font-size:11.5px;color:#585248;margin-top:3px}
.stages li.done i{background:var(--gold);border-color:var(--gold);box-shadow:0 0 0 4px rgba(201,162,74,.12)}
.stages li.done b{color:var(--text)}
.stages li.now i{border-color:var(--gold);background:radial-gradient(circle,var(--gold) 35%,transparent 40%);animation:ping 1.4s infinite}
.stages li.now b{color:var(--gold2)}
@keyframes ping{0%{box-shadow:0 0 0 0 rgba(201,162,74,.5)}100%{box-shadow:0 0 0 12px rgba(201,162,74,0)}}
.gauges{display:flex;align-items:center;gap:18px}
.ring{width:108px;height:108px;flex:none;transform:rotate(-90deg)}
.ring circle{fill:none;stroke-width:8}.ring .trk{stroke:#221f19}.ring .val{stroke:var(--ok);stroke-linecap:round;
  stroke-dasharray:314;stroke-dashoffset:314;transition:stroke-dashoffset .8s cubic-bezier(.3,1,.4,1)}
.ring text{transform:rotate(90deg);transform-origin:60px 60px;text-anchor:middle;fill:var(--text);font:400 24px Georgia,serif}
.ring text.sm{font:600 8px ui-monospace,Consolas,monospace;letter-spacing:.2em;fill:var(--dim);text-transform:uppercase}
.split{flex:1;min-width:0}.sl{display:flex;justify-content:space-between;font-size:11px;color:var(--dim);text-transform:uppercase;letter-spacing:.1em}
.sl b{font:600 15px ui-monospace,Consolas,monospace;color:var(--gold);letter-spacing:0}.sl.r b{color:var(--ok)}
.bar{height:6px;border-radius:3px;background:rgba(111,174,127,.35);margin:8px 0;overflow:hidden}
.bar i{display:block;height:100%;width:50%;background:var(--gold);transition:width .6s}
section h2 em{font-style:normal;color:#5f594f;letter-spacing:.08em;text-transform:none;font-weight:400;margin-left:8px}
/* timeline as a rail */
#timeline{position:relative;padding-left:4px}
.ev{display:grid;grid-template-columns:62px 18px 1fr;gap:10px;padding:8px 4px;border-bottom:0;position:relative}
.ev::before{content:"";position:absolute;left:84px;top:0;bottom:0;width:1px;background:#2a2620}
.ev .node{position:relative;z-index:1;width:9px;height:9px;margin:5px 0 0 4px;border-radius:50%;background:#3a352b;border:2px solid var(--panel)}
.ev.ai .node{background:var(--gold)}.ev.code .node{background:var(--ok)}.ev.sys .node{background:var(--info)}
.ev.win .node{box-shadow:0 0 0 4px rgba(111,174,127,.25)}
.ev:hover{background:linear-gradient(90deg,rgba(201,162,74,.05),transparent)}
.x .top{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.chip{font:600 10.5px ui-monospace,Consolas,monospace;letter-spacing:.06em;padding:2px 7px;border-radius:3px;border:1px solid}
.chip.ai{color:var(--gold);border-color:rgba(201,162,74,.35);background:rgba(201,162,74,.07)}
.chip.code{color:var(--ok);border-color:rgba(111,174,127,.35);background:rgba(111,174,127,.07)}
.chip.sys{color:var(--info);border-color:rgba(159,179,200,.3);background:rgba(159,179,200,.05)}
.x .top b{font-weight:600;color:var(--text)}.via{color:#6d665a;font-size:11px}.hid{font:11px ui-monospace,Consolas,monospace;color:#6d665a}
.x .txt{color:#b9b1a3;font-size:12.5px;margin-top:3px;overflow-wrap:anywhere}
.ev.win .txt{color:var(--text)}
.legend .dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin:0 6px 0 12px;vertical-align:0}
.legend .dot:first-child{margin-left:0}.dot.ai{background:var(--gold)}.dot.code{background:var(--ok)}.dot.sys{background:var(--info)}
/* findings as cards */
#findings{display:grid;gap:10px}
.f{border:1px solid var(--line);border-left-width:3px;border-radius:6px;padding:12px 14px;background:#110f0c;margin:0}
.f.proven{border-left-color:var(--ok);background:linear-gradient(90deg,rgba(111,174,127,.06),#110f0c 40%)}
.f.inconclusive,.f.cannot_verify{border-left-color:var(--gold)}.f.disproven{border-left-color:var(--bad)}
.fh{display:flex;align-items:center;gap:10px;margin-bottom:6px}
.badge{font:700 10px ui-monospace,Consolas,monospace;letter-spacing:.14em;text-transform:uppercase;padding:3px 8px;border-radius:3px}
.badge.proven{background:var(--ok);color:#0d140f}.badge.inconclusive,.badge.cannot_verify{border:1px solid var(--gold);color:var(--gold)}
.badge.disproven{background:var(--bad);color:#140d0b}
.who{margin-left:auto;display:flex;gap:5px;align-items:center}.who .chip{font-size:9.5px;padding:1px 6px}
.cat{font:600 10.5px ui-monospace,Consolas,monospace;letter-spacing:.12em;text-transform:uppercase;color:var(--dim)}
.ft{font:400 16px/1.35 Georgia,serif;color:var(--text)}
.f .fact{font:12px/1.55 ui-monospace,Consolas,monospace;color:#9b9384;margin-top:6px}
.ids{display:flex;gap:6px;margin-top:8px}.eid{font:11px ui-monospace,Consolas,monospace;color:var(--gold);border:1px solid #3a352b;
  border-radius:3px;padding:1px 6px}
/* hypotheses with confidence */
#hyps{display:grid;gap:12px}
.h{display:block;padding:0}.hh{display:flex;gap:10px;align-items:center;font:11px ui-monospace,Consolas,monospace}
.hh .hid{color:var(--gold)}.hs{color:var(--dim);text-transform:uppercase;letter-spacing:.12em}.hc{margin-left:auto;color:var(--text)}
.h.supported .hs{color:var(--ok)}.h.rejected .hs{color:var(--bad)}
.ht{font-size:12.5px;color:#cfc6b5;margin:4px 0 6px}
.hbar{height:3px;background:#221f19;border-radius:2px;overflow:hidden}.hbar i{display:block;height:100%;background:var(--gold);transition:width .6s}
.h.supported .hbar i{background:var(--ok)}.h.rejected .hbar i{background:var(--bad)}
@media (max-width:1100px){#hero{grid-template-columns:1fr}}
@media (max-width:900px){header{gap:10px;padding:12px 14px}header button{padding:6px 10px}}
@media (max-width:1180px){header{flex-wrap:wrap;row-gap:10px}.stats{order:5;width:100%;margin-left:0;justify-content:flex-start}
  .stats span{align-items:flex-start}.stats span:first-child{border-left:0;padding-left:0}#gohome{margin-left:auto}}
@media (max-width:900px){#intro{grid-template-columns:1fr;padding-top:90px;overflow:auto}}
@media (prefers-reduced-motion:reduce){#intro *{animation-duration:.01s!important;animation-delay:0s!important}}
#banner{display:none;background:var(--bad);color:#120d0b;padding:8px 22px;font:700 12px ui-monospace,Consolas,monospace;
  letter-spacing:.06em}
</style></head><body>
<div id="intro" role="dialog" aria-label="Verdict">
  <div class="ledger"><div id="ledger"></div></div><div class="spot" id="spot"></div>
  <div class="meta"><span>Agentware 2026 &middot; Developer workflow</span><span>Don't trust it. Replay it.</span></div>
  <div class="rule"></div><div class="rule b"></div>
  <div>
    <div class="word"><i></i><span><b>Verdict</b></span></div>
    <div class="tag">The code reviewer that proves every claim by running it.
      <em>AI decides what to check. Code decides what is true.</em></div>
    <div class="cta"><button id="enter">Enter the monitor &rarr;</button><button id="intro-review">+ Review a repo</button></div>
    <div class="hint">press any key to skip</div>
  </div>
  <div class="case">
    <div class="hd"><span>Pull request #13</span><span>ai-coding-agent[bot]</span></div>
    <div class="claim"><span class="typed">&ldquo;Fixes #12. No behaviour change.&rdquo;</span></div>
    <div class="lab">Experiments &middot; base vs head<span class="dots"><i></i><i></i><i></i></span><span class="count" id="count">0 / 3</span></div>
    <div class="ex"><span class="c">average([])</span><span class="v">ZeroDivisionError</span><span class="v">ZeroDivisionError</span><span class="r bad">BROKEN</span></div>
    <div class="ex"><span class="c">total([0.005])</span><span class="v">0.01</span><span class="v">0.0</span><span class="r bad">CHANGED</span></div>
    <div class="ex"><span class="c">total([10, 20])</span><span class="v">30</span><span class="v">30</span><span class="r ok">HOLDS</span></div>
    <div class="foot">3 experiments run by code &middot; <b>2 facts proven</b> &middot; claim disproved &middot; 0 opinions</div>
  </div>
</div>
<div id="banner">KILL SWITCH ON: running experiments are being stopped; no new step will start.</div>
<header>
  <h1 id="home" title="First screen">Verdict <b>live</b></h1>
  <select id="case"></select>
  <span id="status" class="pill running">waiting</span>
  <div class="stats"><span>AI calls<b id="calls">0</b></span><span>tokens<b id="tokens">0</b></span>
    <span>evidence<b id="evs">0</b></span><span>proven<b id="proven">0</b></span><span>blocked<b id="blocked">0</b></span></div>
  <button id="gohome" title="Back to the first screen">&#8962; Home</button>
  <button id="addrepo" title="Review a change in your own repository">+ Review a repo</button>
  <button id="stop" title="Kill switch: stops running tests within ~0.1 s">STOP</button>
  <button id="resume">resume</button>
</header>
<div id="reviewbox" aria-modal="true" role="dialog">
 <div class="rvcard">
  <div class="rvhead">
    <div><div class="eyebrow">New review</div><h3>Point Verdict at your code</h3>
      <p>It reviews the change between two versions of your repository like a pull request &mdash; and proves every finding by running it.</p></div>
    <button class="rvx" id="rv-close" title="Close">&times;</button>
  </div>
  <div class="rvbody">
    <label class="fld big"><span class="lbl">Repository folder</span>
      <div class="inwrap"><svg viewBox="0 0 24 24"><path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h4.2l2 2h8.8A1.5 1.5 0 0 1 21 8.5v9a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 17.5z"/></svg>
      <input id="rv-path" spellcheck="false" placeholder="C:\Users\you\projects\my-app"></div>
      <div class="recent" id="rv-recent"></div></label>
    <div class="flow">
      <label class="fld"><span class="lbl">Old version</span><div class="inwrap ref"><i class="br">&#x2387;</i><input id="rv-base" spellcheck="false" placeholder="main"></div></label>
      <div class="arrow"><span></span><b>compared to</b></div>
      <label class="fld"><span class="lbl">New version</span><div class="inwrap ref"><i class="br">&#x2387;</i><input id="rv-head" spellcheck="false" placeholder="HEAD"></div></label>
    </div>
    <label class="fld"><span class="lbl">What the change claims <em>optional &middot; defaults to the commit messages</em></span>
      <textarea id="rv-title" rows="2" placeholder="Fix the empty-cart crash. No behaviour change."></textarea></label>
    <div class="mode"><span class="lbl">Engine</span>
      <div class="seg" id="rv-seg"><button data-v="ai" class="on">AI agents + code proofs</button><button data-v="code">Code proofs only</button><i></i></div>
      <input type="checkbox" id="rv-noai" hidden></div>
    <ol class="pipe" id="rv-pipe">
      <li><b>01</b>Read the diff</li><li><b>02</b>Agents choose experiments</li><li><b>03</b>Run them on both versions</li>
      <li><b>04</b>Keep only proven facts</li><li><b>05</b>Report &amp; fix</li></ol>
  </div>
  <div class="rvfoot"><span class="safe">&#x25C7; Runs in throwaway copies &mdash; your files are never modified</span>
    <span id="rv-msg" class="k"></span><button id="rv-go"><span>Start review</span><em>&rarr;</em></button></div>
 </div>
</div>
<div id="hero">
  <div class="hcase"><div class="eyebrow" id="h-kind">Case</div>
    <div class="hline"><span id="h-num">0</span><span class="hof">proven<br>finding(s)</span></div>
    <div class="hsub" id="h-sub">Waiting for the first event&hellip;</div></div>
  <ol class="stages" id="stages"><li><i></i><b>Triage</b><span>sizes the case</span></li>
    <li><i></i><b>Investigate</b><span>agents pick experiments</span></li><li><i></i><b>Experiment</b><span>code runs both versions</span></li>
    <li><i></i><b>Challenge</b><span>Skeptic objects</span></li><li><i></i><b>Report</b><span>comment, status, PR</span></li></ol>
  <div class="gauges">
    <svg viewBox="0 0 120 120" class="ring"><circle cx="60" cy="60" r="50" class="trk"/><circle cx="60" cy="60" r="50" class="val" id="ring"/>
      <text x="60" y="58" id="ring-t">0%</text><text x="60" y="76" class="sm">proven</text></svg>
    <div class="split"><div class="sl"><span>AI decisions</span><b id="g-ai">0</b></div>
      <div class="bar"><i id="g-bar"></i></div><div class="sl r"><span>code experiments</span><b id="g-code">0</b></div></div>
  </div>
</div>
<main>
  <section><h2>Timeline <em>audit trail</em></h2><div id="timeline"></div>
    <div class="legend"><span class="dot ai"></span> AI decides what to check <span class="dot code"></span> code proves what is true
      <span class="dot sys"></span> Verdict itself</div></section>
  <div style="display:grid;gap:14px;align-content:start">
    <section id="mapbox" style="display:none"><h2>Blast radius <em>code graph</em></h2><div id="map"></div>
      <div class="legend">tests &rarr; <b style="color:var(--gold)">changed functions</b> &rarr; callers that can be
        affected &nbsp;·&nbsp; <b style="color:var(--bad)">red</b> = a proven problem</div></section>
    <section><h2>Findings <em>decided by code from evidence</em></h2><div id="findings"><span class="k">none yet</span></div></section>
    <section><h2>Hypotheses <em>the agents' board</em></h2><div id="hyps"><span class="k">none yet</span></div></section>
  </div>
</main>
<script>
const VIEW="__VIEW__"; let FORCE_INTRO=false;
try{const q=new URLSearchParams(location.search); FORCE_INTRO=q.has("intro");}catch(e){}
function go(path, replace){try{if(location.pathname===path) return; const q=new URLSearchParams(location.search); q.delete("intro");
  const u=path+(String(q)?"?"+q:""); if(replace) history.replaceState({},"",u); else history.pushState({},"",u);}catch(e){}}
const TOKEN="__TOKEN__"; const HAS_AI=__HAS_AI__; let CASE=__CASE__; try{const c=new URLSearchParams(location.search).get("case"); if(c) CASE=c;}catch(e){}
let after=0, calls=0, tokens=0, evs=0, blocked=0, FAILED=false;
const $=id=>document.getElementById(id);
function el(tag, cls, text){const e=document.createElement(tag); if(cls) e.className=cls; if(text!==undefined) e.textContent=text; return e;}
function short(s,n){s=String(s??""); return s.length>n? s.slice(0,n)+"…" : s;}
function describe(e){const d=e.data||{}, t=e.type;
  if(t==="llm_call") return ["thinking", `${d.model||""} (${d.tokens_in||0}+${d.tokens_out||0} tokens)`];
  if(t==="tool_call") return [d.tool||"tool", short(e.reasoning||JSON.stringify(d.args||{}),220)];
  if(t==="evidence") return ["evidence "+(d.evidence_id||""), `${d.kind} valid=${d.valid}` + (d.invalid_reason? " ("+d.invalid_reason+")":"")];
  if(t==="dispatch") return ["sends sub-agent", `${d.subagent}${d.guaranteed?" (guaranteed by code)":""}${d.models?" ["+d.models.join(", ")+"]":""}: ${short(d.goal||d.reason||"",160)}`];
  if(t==="finding") return d.category? [d.verdict||"finding", `${d.category}: ${short(d.title,120)}`] : ["reports", `${d.raw_findings??""} finding(s)`];
  if(t==="policy_decision") return [d.allowed===false? "BLOCKED":"policy", `${d.tool||""} ${d.rule||""} ${short(d.finish_review||d.detail||"",140)}`];
  if(t==="hypothesis_update") return ["hypotheses", (d.notes||[]).join(", ")];
  if(t==="objection") return ["objection", short(d.text||d.claim||JSON.stringify(d),200)];
  if(t==="kill_switch") return ["KILL SWITCH", short(JSON.stringify(d),200)];
  if(t==="case_end") return ["case end", `${d.status} · ${d.findings} finding(s) · labels: ${(d.labels||[]).join(", ")}`];
  if(t==="case_start") return ["case start", `${d.type} ${d.base? "base "+String(d.base).slice(0,7):""} head ${String(d.head||"").slice(0,7)}`];
  if(t==="output") return ["output", `${d.kind} allowed=${d.allowed} ${d.ref||""}`];
  if(t==="error"){if(/no AI in this run/i.test(String(d.llm_error||""))) return ["skipped", "no AI in this run: code proofs only"];
    return ["error", short(JSON.stringify(d),200)];}
  return [t, short(JSON.stringify(d),200)];}
function add(e){const d=e.data||{};
  if(e.type==="llm_call"){calls++; tokens+=(d.tokens_in||0)+(d.tokens_out||0);}
  if(e.type==="evidence") evs++;
  if(e.type==="policy_decision" && d.allowed===false) blocked++;
  const [k,x]=describe(e); const kind=(e.type==="finding"&&d.category)?"code":kindOf(e.actor); const row=el("div","ev "+kind+(e.type==="finding"&&d.verdict==="proven"?" win":""));
  row.append(el("span","t",(e.ts||"").slice(11,19)), el("span","node"));
  const body=el("div","x"); const top=el("div","top");
  if(e.type==="finding"&&d.category){            // AI proposed it, code (the Judge) decided the verdict
    const by=String(d.source_agent||"").split(/[ ,(]/)[0]||"agent";
    top.append(el("span","chip "+kindOf(by),by), el("span","via","\u2192"), el("span","chip code","judge"));
  } else top.append(el("span","chip "+kind,e.actor||""));
  top.append(el("b",(k==="BLOCKED"?"blocked":String(k).toLowerCase()), k));
  if(e.hypothesis_id) top.append(el("span","hid",e.hypothesis_id)); body.append(top, el("div","txt",x)); row.append(body);
  stage(e);
  const tl=$("timeline"); const atEnd=tl.scrollTop+tl.clientHeight>=tl.scrollHeight-40; tl.append(row); if(atEnd) tl.scrollTop=tl.scrollHeight;
  if(e.type==="hypothesis_update" && d.board){const h=$("hyps"); h.textContent="";
    for(const b of d.board){const r=el("div","h "+(b.status||"")); const c=Math.round((b.confidence||0)*100);
      const head=el("div","hh"); head.append(el("span","hid",b.id), el("span","hs",b.status||"open"), el("span","hc",c+"%"));
      const bar=el("div","hbar"); const fill=el("i"); fill.style.width=c+"%"; bar.append(fill);
      r.append(head, el("div","ht",b.text||""), bar); h.append(r);}}
  if(e.type==="finding" && d.category){const f=$("findings"); if(f.querySelector(".k")) f.textContent="";
    const r=el("div","f "+(d.verdict||"")); const head=el("div","fh");
    head.append(el("span","badge "+(d.verdict||""),(d.verdict||"").replace("_"," ")), el("span","cat",String(d.category||"").replace(/_/g," ")));
    const by=String(d.source_agent||"").split(/[ ,(]/)[0]; if(by){const w=el("span","who"); w.append(el("span","chip "+kindOf(by),by),
      el("span","via","\u2192"), el("span","chip code","judge")); head.append(w);}
    r.append(head, el("div","ft",d.title||""), el("div","fact",d.fact||""));
    const ids=el("div","ids"); for(const id of (d.evidence_ids||[])) ids.append(el("span","eid",id)); if((d.evidence_ids||[]).length) r.append(ids);
    f.append(r); hero(d);}
  if(e.type==="tool_call" && d.tool==="blast_radius"){MAP=d; drawMap();}
  if(e.type==="finding" && d.category && d.verdict==="proven" && MAP){for(const fn of MAP.changed){const s=shortName(fn);
      if(String(d.fact||"").includes(s+"(")||String(d.title||"").includes(s+"(")) HOT.add(s);} drawMap();}
  if(e.type==="case_start"){$("status").className="pill running"; $("status").textContent="running";}
  if(e.type==="case_end"){$("status").className="pill "+(d.status==="stopped"?"stopped":"complete"); $("status").textContent=d.status;}
  $("calls").textContent=calls; $("tokens").textContent=tokens.toLocaleString(); $("evs").textContent=evs; $("blocked").textContent=blocked;
  const pv=document.querySelectorAll("#findings .f.proven").length; $("proven").textContent=pv; gauges(pv);
  if(e.type==="case_start"){$("h-kind").textContent=(d.type||"case")+" review"; $("h-sub").textContent=`base ${String(d.base||"").slice(0,7)} \u2192 head ${String(d.head||"").slice(0,7)}`;}
  if(e.type==="case_end"){$("h-sub").textContent=`${d.status} \u00b7 ${(d.labels||[]).join(" \u00b7 ")}`; stageTo(5,true);}}
const AI=new Set(["lead","polygraph","nemesis","skeptic","build_doctor","incident_responder","triage","answerer","fixit","council"]);
const CODE=new Set(["judge","fallback","salvage","baseline","codegraph","navigator","ml","clerk"]);
function kindOf(a){a=String(a||""); return AI.has(a)||a.startsWith("council")?"ai":CODE.has(a)?"code":"sys";}
let STAGE=0, FIND=0, ENDED=false;
function stageTo(n,done){if(ENDED&&!done) return; if(done&&n===5) ENDED=true; if(n<STAGE&&!done) return; STAGE=Math.max(STAGE,n); const li=document.querySelectorAll("#stages li");
  li.forEach((x,i)=>{x.classList.toggle("done",i<STAGE-1||(done&&i<STAGE)); x.classList.toggle("now",i===STAGE-1&&!done);});}
function stage(e){const a=String(e.actor||""), t=e.type;
  if(t==="triage"||a==="triage") stageTo(1); else if(t==="dispatch"||(t==="llm_call"&&AI.has(a))) stageTo(2);
  else if(t==="evidence") stageTo(3); else if(t==="objection"||a==="skeptic") stageTo(4); else if(t==="output") stageTo(5);}
function hero(d){FIND++;}
function gauges(pv){$("h-num").textContent=pv; const tot=Math.max(FIND,1), pct=Math.round(pv/tot*100);
  const C=2*Math.PI*50, r=$("ring"); if(r&&r.style){r.style.strokeDasharray=C; r.style.strokeDashoffset=C*(1-pct/100);}
  $("ring-t").textContent=(FIND?pct:0)+"%"; $("g-ai").textContent=calls; $("g-code").textContent=evs;
  const b=$("g-bar"); if(b&&b.style) b.style.width=(calls+evs? Math.round(calls/(calls+evs)*100):50)+"%";}
let MAP=null, HOT=new Set();
function shortName(n){const p=String(n).split("."); return p[p.length-1];}
function drawMap(){if(!MAP){$("mapbox").style.display="none"; return;} $("mapbox").style.display="block";
  const cols=[MAP.tests.map(t=>t.name), MAP.changed, MAP.callers.map(c=>c.function)];
  const rows=Math.max(1,...cols.map(c=>c.length)), W=440, H=Math.max(60, rows*30+20), X=[8,160,312], BW=124, BH=22;
  const pos={}; let svg=`<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-height:340px" font-size="10">`;
  cols.forEach((col,ci)=>{const top=(H-col.length*30)/2+4; col.forEach((n,i)=>{pos[ci+":"+n]=[X[ci],top+i*30];});});
  const line=(a,b,dash)=>{if(!a||!b) return ""; return `<line x1="${a[0]+BW}" y1="${a[1]+BH/2}" x2="${b[0]}" y2="${b[1]+BH/2}" stroke="#4a463c" stroke-width="1" ${dash?'stroke-dasharray="3 3"':""}/>`;};
  for(const t of MAP.tests) for(const fn of (t.reaches.length?t.reaches:MAP.changed)) svg+=line(pos["0:"+t.name],pos["1:"+fn],!t.reaches.length);
  for(const c of MAP.callers) svg+=line(pos["1:"+(c.via||MAP.changed[0])],pos["2:"+c.function],c.distance>1);
  const esc=s=>String(s).replace(/[&<>"]/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));
  cols.forEach((col,ci)=>col.forEach(n=>{const [x,y]=pos[ci+":"+n]; const hot=ci===1&&HOT.has(shortName(n));
    const fill=ci===1?(hot?"#7f1d1d":"#3a2f17"):ci===0?"#1b1a16":"#1d2126"; const stroke=hot?"#d4614f":ci===1?"#c9a24a":"#3a372f";
    svg+=`<g><title>${esc(n)}</title><rect x="${x}" y="${y}" width="${BW}" height="${BH}" rx="5" fill="${fill}" stroke="${stroke}"/>`+
         `<text x="${x+6}" y="${y+14}" fill="#ece6da">${esc(short(shortName(n),20))}</text></g>`;}));
  $("map").innerHTML=svg+"</svg>";}
function reset(){MAP=null; HOT=new Set(); STAGE=0; FIND=0; ENDED=false; FAILED=false; try{stageTo(0,true); gauges(0); $("h-sub").textContent="Waiting for the first event\u2026";}catch(e){} drawMap(); after=0; calls=tokens=evs=blocked=0; $("timeline").textContent=""; $("findings").innerHTML='<span class="k">none yet</span>'; $("hyps").innerHTML='<span class="k">none yet</span>'; $("status").textContent="waiting";}
async function cases(){const r=await fetch("/cases"); const j=await r.json(); const s=$("case"); const cur=CASE||j.cases[0]||"";
  s.textContent=""; for(const c of j.cases){const o=el("option","",c); o.value=c; if(c===cur) o.selected=true; s.append(o);} if(!CASE) CASE=cur;}
async function poll(){try{const r=await fetch(`/events?case=${encodeURIComponent(CASE)}&after=${after}`); const j=await r.json();
  if(!CASE) CASE=j.case; if(j.reset) reset(); for(const e of j.events) add(e); after+=j.events.length; $("banner").style.display=j.kill_switch?"block":"none";
  if(j.failed && !FAILED){FAILED=true; $("status").className="pill stopped"; $("status").textContent="failed";
    $("h-sub").textContent="The review stopped with an error (details in the timeline)";
    const row=el("div","ev sys"); row.append(el("span","t",""), el("span","node")); const x=el("div","x"); const top=el("div","top");
    top.append(el("span","chip sys","verdict"), el("b","blocked","error")); x.append(top, el("div","txt",j.failed)); row.append(x); $("timeline").append(row);}}catch(err){}
  setTimeout(poll,1000);}
(function intro(){const box=$("intro"); let seen=false;
  try{seen=sessionStorage.getItem("verdict-intro")==="1";}catch(e){}
  if(VIEW!=="intro"||(seen&&!FORCE_INTRO)){box.classList.add("gone"); if(VIEW==="review") setTimeout(()=>openReview(false),80); return;}
  if(FORCE_INTRO){try{history.replaceState({},"","/");}catch(e){}}
  const close=(review)=>{box.classList.add("gone"); try{sessionStorage.setItem("verdict-intro","1");}catch(e){}
    if(!review) go("/monitor");
    document.removeEventListener("keydown",key); if(review) openReview();};
  const key=()=>close(false);
  $("enter").onclick=()=>close(false); $("intro-review").onclick=()=>close(true);
  document.addEventListener("keydown",key);})();
(function introFx(){try{const box=$("intro"); if(!box||!box.addEventListener) return;
  const L=$("ledger"); if(L&&L.append){const rows=["E1 static_diff_check  valid  sha256 9f2c41","E2 api_diff           valid  total(prices, coupon_code=) -> (prices, code=)",
    "E3 run_old_tests      fail   test_total_coupon","E4 mutate              4/6 caught","E5 check_contracts    average([])  ZeroDivisionError -> ZeroDivisionError",
    "E6 check_contracts    total([0.005])  0.01 -> 0.0  CHANGED","E7 solver_diff        total([-0.001])  -0.0 -> -0.01","E8 shadow_replay      3 calls replayed",
    "E9 verify_fix         average([]) now 0.0  suite pass"]; let t=""; for(let i=0;i<60;i++) t+=rows[i%rows.length].replace(/\s+/g," ").slice(0,30)+"\n";
    for(let c=0;c<4;c++){const d=document.createElement("div"); d.textContent=t+t; d.style.left=(3+c*25)+"%";
      d.style.animationDuration=(50+c*17)+"s"; d.style.animationDelay=(-c*11)+"s"; L.append(d);}}
  const spot=$("spot"), card=document.querySelector?document.querySelector("#intro .case"):null;
  box.addEventListener("mousemove",e=>{if(spot) spot.style.transform=`translate(${e.clientX}px,${e.clientY}px)`;
    if(card){const r=card.getBoundingClientRect(); const x=(e.clientX-r.left)/r.width-.5, y=(e.clientY-r.top)/r.height-.5;
      if(Math.abs(x)<.9&&Math.abs(y)<.9) card.style.transform=`rotateY(${x*7}deg) rotateX(${-y*7}deg)`; else card.style.transform="";}});
  [2900,3400,3900].forEach((ms,i)=>setTimeout(()=>{const c=$("count"); if(c) c.textContent=(i+1)+" / 3";},ms));}catch(e){}})();
const RV=$("reviewbox");
function openReview(push){RV.classList.add("open"); if(push!==false) go("/review");
  setTimeout(()=>{try{const g=$("rv-seg"); const b=g.querySelector("button.on")||g.querySelector("button"); if(b) b.click();}catch(e){}},40);
  try{const r=JSON.parse(localStorage.getItem("verdict-recent")||"[]");
    const box=$("rv-recent"); box.textContent=""; for(const p of r.slice(0,4)){const b=el("button","",p.split(/[\\/]/).pop()||p);
      b.title=p; b.onclick=(ev)=>{ev.preventDefault(); $("rv-path").value=p;}; box.append(b);}}catch(e){}
  setTimeout(()=>$("rv-path").focus(),60);}
function closeReview(push){const was=RV.classList.contains&&RV.classList.contains("open"); RV.classList.remove("open");
  if(push!==false&&was) go("/monitor", true);}
function goHome(){try{location.href="/?intro";}catch(e){}}
try{window.addEventListener("popstate",()=>{const p=location.pathname;
  if(p==="/"){goHome(); return;}               // Back to the first screen
  $("intro").classList.add("gone"); if(p==="/review") openReview(false); else closeReview(false);});}catch(e){}
try{$("home").onclick=goHome; $("gohome").onclick=goHome;}catch(e){}
$("addrepo").onclick=openReview; $("rv-close").onclick=closeReview;
RV.onclick=(e)=>{if(e.target===RV) closeReview();};
document.addEventListener("keydown",e=>{if(e.key==="Escape") closeReview();});
(function seg(){try{const g=$("rv-seg"), knob=g.querySelector("i"), bs=[...g.querySelectorAll("button")];
  const put=(b)=>{bs.forEach(x=>x.classList.toggle("on",x===b)); knob.style.left=b.offsetLeft+"px"; knob.style.width=b.offsetWidth+"px";
    $("rv-noai").checked=b.dataset.v==="code";};
  bs.forEach(b=>b.onclick=(e)=>{e.preventDefault(); put(b);}); setTimeout(()=>put(HAS_AI? bs[0] : bs[1]),50);
  if(!HAS_AI){const h=el("div","k nokey","No AI key in .env here, so: code proofs only. Add a free key for the AI agents (README: Run it with real AI)."); g.parentElement.after(h);}
  $("addrepo").addEventListener("click",()=>setTimeout(()=>put(bs.find(b=>b.classList.contains("on"))||bs[0]),30));}catch(e){}})();
$("rv-go").onclick=async()=>{const go=$("rv-go"), msg=$("rv-msg"); const body={path:$("rv-path").value,base:$("rv-base").value,
    head:$("rv-head").value,title:$("rv-title").value,no_ai:$("rv-noai").checked};
  msg.className="k"; msg.textContent="starting..."; go.classList.add("busy"); $("rv-pipe").classList.remove("run");
  try{const r=await fetch("/review",{method:"POST",headers:{"X-Verdict-Token":TOKEN,"Content-Type":"application/json"},
      body:JSON.stringify(body)}); const j=await r.json(); go.classList.remove("busy");
    if(j.error){msg.className="err"; msg.textContent=j.error; return;}
    try{const r2=JSON.parse(localStorage.getItem("verdict-recent")||"[]").filter(x=>x!==body.path); r2.unshift(body.path);
      localStorage.setItem("verdict-recent",JSON.stringify(r2.slice(0,6)));}catch(e){}
    msg.className="ok"; msg.textContent="started "+j.case; void $("rv-pipe").offsetWidth; $("rv-pipe").classList.add("run");
    CASE=j.case; reset(); setTimeout(cases,1500); setTimeout(closeReview,3000);
  }catch(e){go.classList.remove("busy"); msg.className="err"; msg.textContent="could not start the review";}};
async function post(path){await fetch(path,{method:"POST",headers:{"X-Verdict-Token":TOKEN}});}
$("stop").onclick=()=>post("/stop"); $("resume").onclick=()=>post("/resume");
$("case").onchange=e=>{CASE=e.target.value; reset();};
cases().then(poll); setInterval(cases,10000);
</script></body></html>
"""
