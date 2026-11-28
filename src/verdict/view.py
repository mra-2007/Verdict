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


def _handler(token: str, default_case: str | None, traces_dir: str):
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
            if u.path == "/":
                html = PAGE.replace("__TOKEN__", token).replace("__CASE__", json.dumps(default_case or ""))
                return self._send(200, html.encode(), "text/html; charset=utf-8")
            if u.path == "/favicon.ico":
                return self._send(204, b"", "image/x-icon")
            if u.path == "/cases":
                return self._send(200, json.dumps({"cases": list_cases(traces_dir)[:30]}).encode())
            if u.path == "/events":
                case = (q.get("case") or [""])[0] or (list_cases(traces_dir) or [""])[0]
                after = int((q.get("after") or ["0"])[0] or 0)
                events, reset = read_events(case, after, traces_dir)
                body = {"case": case, "events": events, "reset": reset, "kill_switch": os.path.exists(STOP_FILE)}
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
            if self.path == "/resume":
                if os.path.exists(STOP_FILE):
                    os.remove(STOP_FILE)
                return self._send(200, b'{"kill_switch": false}')
            return self._send(404, b'{"error": "not found"}')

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
    print(f"Live monitor: {url}  (STOP button = kill switch)")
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
:root{--bg:#0f1115;--panel:#171a21;--line:#262b36;--text:#e6e8ee;--dim:#8a93a6;--ok:#3fb950;--bad:#f85149;
--warn:#d29922;--info:#58a6ff;--ai:#bc8cff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.45 system-ui,Segoe UI,sans-serif}
header{display:flex;gap:16px;align-items:center;padding:12px 18px;border-bottom:1px solid var(--line);position:sticky;top:0;background:var(--bg);z-index:2}
h1{font-size:16px;margin:0}h1 b{color:var(--info)}select{background:var(--panel);color:var(--text);border:1px solid var(--line);padding:4px 6px;border-radius:6px}
.pill{padding:3px 10px;border-radius:999px;font-size:12px;border:1px solid var(--line)}
.running{color:var(--warn)}.complete{color:var(--ok)}.stopped{color:var(--bad)}
.stats{display:flex;gap:14px;margin-left:auto;color:var(--dim);font-size:13px}.stats b{color:var(--text)}
button{border:0;border-radius:8px;padding:8px 16px;font-weight:700;cursor:pointer}
#stop{background:var(--bad);color:#fff}#resume{background:var(--panel);color:var(--dim);border:1px solid var(--line)}
main{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(0,1fr);gap:14px;padding:14px 18px}
section{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:10px 12px;min-width:0}
section h2{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:var(--dim);margin:2px 0 8px}
#timeline{max-height:calc(100vh - 120px);overflow:auto}
.ev{display:grid;grid-template-columns:62px 92px 1fr;gap:8px;padding:5px 2px;border-bottom:1px solid var(--line)}
.t{color:var(--dim);font-variant-numeric:tabular-nums}.a{font-weight:600;overflow:hidden;text-overflow:ellipsis}
.x{overflow-wrap:anywhere}.k{color:var(--dim);font-size:12px}
.a.judge{color:var(--ok)}.a.lead,.a.polygraph,.a.nemesis,.a.skeptic,.a.build_doctor,.a.incident_responder,.a.triage{color:var(--ai)}
.a.runner,.a.baseline,.a.fallback,.a.salvage,.a.reporter,.a.codegraph,.a.ml{color:var(--info)}
.blocked{color:var(--bad)}.proven{color:var(--ok);font-weight:700}.inconclusive,.cannot_verify{color:var(--warn)}.disproven{color:var(--bad)}
.f{padding:6px 0;border-bottom:1px solid var(--line)}.f .fact{color:var(--dim);font-size:12.5px}
.h{display:flex;gap:8px;padding:3px 0}.h span:first-child{min-width:34px;color:var(--dim)}
.legend{color:var(--dim);font-size:12px;margin-top:6px}.legend b.ai{color:var(--ai)}.legend b.code{color:var(--ok)}
#banner{display:none;background:var(--bad);color:#fff;padding:8px 18px;font-weight:700}
</style></head><body>
<div id="banner">KILL SWITCH ON: running experiments are being stopped; no new step will start.</div>
<header>
  <h1>Verdict <b>live</b></h1>
  <select id="case"></select>
  <span id="status" class="pill running">waiting</span>
  <div class="stats">AI calls <b id="calls">0</b> tokens <b id="tokens">0</b> evidence <b id="evs">0</b>
    proven <b id="proven">0</b> blocked actions <b id="blocked">0</b></div>
  <button id="stop" title="Kill switch: stops running tests within ~0.1 s">STOP</button>
  <button id="resume">resume</button>
</header>
<main>
  <section><h2>Timeline (from the audit trail)</h2><div id="timeline"></div>
    <div class="legend"><b class="ai">purple</b> = AI decides what to check &nbsp; <b class="code">green</b> = code proves what is true</div></section>
  <div style="display:grid;gap:14px;align-content:start">
    <section id="mapbox" style="display:none"><h2>Blast radius (code graph)</h2><div id="map"></div>
      <div class="legend">tests &rarr; <b style="color:var(--warn)">changed functions</b> &rarr; callers that can be
        affected &nbsp;·&nbsp; <b style="color:var(--bad)">red</b> = a proven problem</div></section>
    <section><h2>Findings</h2><div id="findings"><span class="k">none yet</span></div></section>
    <section><h2>Hypotheses</h2><div id="hyps"><span class="k">none yet</span></div></section>
  </div>
</main>
<script>
const TOKEN="__TOKEN__"; let CASE=__CASE__; let after=0, calls=0, tokens=0, evs=0, blocked=0;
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
  if(t==="error") return ["error", short(JSON.stringify(d),200)];
  return [t, short(JSON.stringify(d),200)];}
function add(e){const d=e.data||{};
  if(e.type==="llm_call"){calls++; tokens+=(d.tokens_in||0)+(d.tokens_out||0);}
  if(e.type==="evidence") evs++;
  if(e.type==="policy_decision" && d.allowed===false) blocked++;
  const [k,x]=describe(e); const row=el("div","ev");
  row.append(el("span","t",(e.ts||"").slice(11,19)), el("span","a "+(e.actor||""),e.actor||""));
  const body=el("span","x"); const kk=el("b",(k==="BLOCKED"?"blocked":String(k).toLowerCase()), k+" "); body.append(kk, document.createTextNode(x));
  if(e.hypothesis_id) body.append(el("span","k"," ["+e.hypothesis_id+"]")); row.append(body);
  const tl=$("timeline"); const atEnd=tl.scrollTop+tl.clientHeight>=tl.scrollHeight-40; tl.append(row); if(atEnd) tl.scrollTop=tl.scrollHeight;
  if(e.type==="hypothesis_update" && d.board){const h=$("hyps"); h.textContent="";
    for(const b of d.board){const r=el("div","h"); r.append(el("span","",b.id), el("span",b.status==="supported"?"proven":b.status==="rejected"?"disproven":"", `${b.text} (${b.status}${(b.evidence_ids||[]).length? ", "+b.evidence_ids.join(" "):""})`)); h.append(r);}}
  if(e.type==="finding" && d.category){const f=$("findings"); if(f.querySelector(".k")) f.textContent="";
    const r=el("div","f"); r.append(el("span",d.verdict,(d.verdict||"").toUpperCase()+" "), document.createTextNode(`${d.category}: ${d.title||""}`));
    r.append(el("div","fact",d.fact||"")); f.append(r);}
  if(e.type==="tool_call" && d.tool==="blast_radius"){MAP=d; drawMap();}
  if(e.type==="finding" && d.category && d.verdict==="proven" && MAP){for(const fn of MAP.changed){const s=shortName(fn);
      if(String(d.fact||"").includes(s+"(")||String(d.title||"").includes(s+"(")) HOT.add(s);} drawMap();}
  if(e.type==="case_start"){$("status").className="pill running"; $("status").textContent="running";}
  if(e.type==="case_end"){$("status").className="pill "+(d.status==="stopped"?"stopped":"complete"); $("status").textContent=d.status;}
  $("calls").textContent=calls; $("tokens").textContent=tokens.toLocaleString(); $("evs").textContent=evs; $("blocked").textContent=blocked;
  $("proven").textContent=document.querySelectorAll("#findings .proven").length;}
let MAP=null, HOT=new Set();
function shortName(n){const p=String(n).split("."); return p[p.length-1];}
function drawMap(){if(!MAP){$("mapbox").style.display="none"; return;} $("mapbox").style.display="block";
  const cols=[MAP.tests.map(t=>t.name), MAP.changed, MAP.callers.map(c=>c.function)];
  const rows=Math.max(1,...cols.map(c=>c.length)), W=440, H=Math.max(60, rows*30+20), X=[8,160,312], BW=124, BH=22;
  const pos={}; let svg=`<svg viewBox="0 0 ${W} ${H}" width="100%" style="max-height:340px" font-size="10">`;
  cols.forEach((col,ci)=>{const top=(H-col.length*30)/2+4; col.forEach((n,i)=>{pos[ci+":"+n]=[X[ci],top+i*30];});});
  const line=(a,b,dash)=>{if(!a||!b) return ""; return `<line x1="${a[0]+BW}" y1="${a[1]+BH/2}" x2="${b[0]}" y2="${b[1]+BH/2}" stroke="#5b6478" stroke-width="1" ${dash?'stroke-dasharray="3 3"':""}/>`;};
  for(const t of MAP.tests) for(const fn of (t.reaches.length?t.reaches:MAP.changed)) svg+=line(pos["0:"+t.name],pos["1:"+fn],!t.reaches.length);
  for(const c of MAP.callers) svg+=line(pos["1:"+(c.via||MAP.changed[0])],pos["2:"+c.function],c.distance>1);
  const esc=s=>String(s).replace(/[&<>"]/g,ch=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[ch]));
  cols.forEach((col,ci)=>col.forEach(n=>{const [x,y]=pos[ci+":"+n]; const hot=ci===1&&HOT.has(shortName(n));
    const fill=ci===1?(hot?"#7f1d1d":"#5c4410"):ci===0?"#1f2a3a":"#14304a"; const stroke=hot?"#f87171":ci===1?"#fbbf24":"#3b4a63";
    svg+=`<g><title>${esc(n)}</title><rect x="${x}" y="${y}" width="${BW}" height="${BH}" rx="5" fill="${fill}" stroke="${stroke}"/>`+
         `<text x="${x+6}" y="${y+14}" fill="#e6e9ef">${esc(short(shortName(n),20))}</text></g>`;}));
  $("map").innerHTML=svg+"</svg>";}
function reset(){MAP=null; HOT=new Set(); drawMap(); after=0; calls=tokens=evs=blocked=0; $("timeline").textContent=""; $("findings").innerHTML='<span class="k">none yet</span>'; $("hyps").innerHTML='<span class="k">none yet</span>'; $("status").textContent="waiting";}
async function cases(){const r=await fetch("/cases"); const j=await r.json(); const s=$("case"); const cur=CASE||j.cases[0]||"";
  s.textContent=""; for(const c of j.cases){const o=el("option","",c); o.value=c; if(c===cur) o.selected=true; s.append(o);} if(!CASE) CASE=cur;}
async function poll(){try{const r=await fetch(`/events?case=${encodeURIComponent(CASE)}&after=${after}`); const j=await r.json();
  if(!CASE) CASE=j.case; if(j.reset) reset(); for(const e of j.events) add(e); after+=j.events.length; $("banner").style.display=j.kill_switch?"block":"none";}catch(err){}
  setTimeout(poll,1000);}
async function post(path){await fetch(path,{method:"POST",headers:{"X-Verdict-Token":TOKEN}});}
$("stop").onclick=()=>post("/stop"); $("resume").onclick=()=>post("/resume");
$("case").onchange=e=>{CASE=e.target.value; reset();};
cases().then(poll); setInterval(cases,10000);
</script></body></html>
"""
