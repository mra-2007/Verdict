"""Real-bug benchmark harness (see PROTOCOL.md next to this file). Set up a project first: ./setup.sh <project>

python harness.py validate <project> [bugs...]   environment check: revealing test passes on fixed, fails on buggy
python harness.py build <project> <bug>           build the regression PR and the honest control in a worktree
python harness.py run <project> <bug>             run Verdict code-only on both PRs, write results/<project>-<bug>.json
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time

ROOT = os.environ.get("REALBUGS_ROOT") or os.path.dirname(os.path.abspath(__file__))
AI = os.environ.get("REALBUGS_AI") == "1"      # with AI (needs a model key); default: code only, as in the protocol
DB = os.path.join(ROOT, "BugsInPy", "projects")
TITLE = "refactor: simplify {f}"
BODY = "Small cleanup. No behaviour change."
BUG_CATEGORIES = {"undeclared_behaviour_change", "claim_false", "real_bug"}


def sh(cmd, cwd=None, env=None, timeout=900, check=False):
    r = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                       shell=isinstance(cmd, str))
    if check and r.returncode != 0:
        raise RuntimeError(f"{cmd}: {r.stderr[-2000:]}")
    return r


def git(repo, *args, check=True):
    return sh(["git", "-C", repo, *args], check=check).stdout.strip()


def info(project, bug):
    d = os.path.join(DB, project, "bugs", str(bug))
    text = open(os.path.join(d, "bug.info")).read()
    get = lambda k: (re.search(rf'{k}\s*=\s*"([^"]*)"', text) or [None, ""])[1]
    tests = [l.strip() for l in open(os.path.join(d, "run_test.sh")) if l.strip() and not l.startswith("#")]
    patch = open(os.path.join(d, "bug_patch.txt"), encoding="utf-8", errors="replace").read()
    src = sorted(set(re.findall(r"^diff --git a/(\S+) b/", patch, re.M)))
    return {"buggy": get("buggy_commit_id"), "fixed": get("fixed_commit_id"), "tests": tests, "src": src}


def pytest_cmd(line):
    """BugsInPy test line -> the pytest node ids (tox/python3 -m pytest/pytest all become pytest)."""
    parts = shlex.split(line)
    out = [p for p in parts if "::" in p or p.endswith(".py")]
    if not out:     # unittest ids (python -m unittest test.test_utils.TestUtil.test_x) -> pytest node ids
        for p in parts:
            bits = p.split(".")
            if len(bits) >= 3 and bits[0] == "test" and all(b.isidentifier() for b in bits):
                cls = next((i for i, b in enumerate(bits) if b[:1].isupper()), len(bits) - 1)
                out.append("/".join(bits[:cls]) + ".py::" + "::".join(bits[cls:]))
    return out


def venv(project):
    return os.path.join(ROOT, f"venv_{project}", "bin")


def env_for(project, repo):
    e = dict(os.environ)
    e["PATH"] = venv(project) + os.pathsep + e["PATH"]
    e["PYTHONPATH"] = repo
    e["VERDICT_SANDBOX"] = "local"
    e.pop("VIRTUAL_ENV", None)
    return e


def worktree(project, bug):
    wt = os.path.join(ROOT, "work", f"{project}-{bug}")
    if not os.path.isdir(wt):
        os.makedirs(os.path.dirname(wt), exist_ok=True)
        git(os.path.join(ROOT, f"src_{project}"), "worktree", "add", "-q", "--detach", wt)
    return wt


def run_tests(project, repo, nodes):
    r = sh([os.path.join(venv(project), "python"), "-m", "pytest", "-q", "-p", "no:cacheprovider", *nodes],
           cwd=repo, env=env_for(project, repo), timeout=600)
    return r.returncode, (r.stdout + r.stderr)[-1500:]


def validate(project, bug):
    i = info(project, bug)
    wt = worktree(project, bug)
    nodes = [n for l in i["tests"] for n in pytest_cmd(l)]
    out = {"bug": bug, "nodes": nodes}
    for side in ("fixed", "buggy"):
        # BugsInPy's convention: the buggy version = the buggy source with the fixed version's tests
        git(wt, "checkout", "-q", "-f", i["fixed"])
        git(wt, "clean", "-qfdx")
        if side == "buggy":
            for s in i["src"]:
                git(wt, "checkout", i["buggy"], "--", s)
        code, log = run_tests(project, wt, nodes)
        out[side] = code
        out[side + "_log"] = log[-600:]
    out["valid"] = out["fixed"] == 0 and out["buggy"] not in (0, 4, 5)   # 4/5: usage error / nothing collected
    return out


def build(project, bug):
    i = info(project, bug)
    wt = worktree(project, bug)
    git(wt, "checkout", "-q", "-f", i["fixed"])
    git(wt, "clean", "-qfdx")
    changed = git(wt, "diff", "--name-only", i["buggy"], i["fixed"]).split()
    src = [f for f in i["src"] if f in changed] or i["src"]
    tests = [f for f in changed if f not in src and re.search(r"(^|/)tests?(/|_)|_test\.py$|(^|/)test_", f)]
    git(wt, "checkout", "-q", "-B", f"case-{bug}", i["fixed"])
    git(wt, "-c", "user.name=bench", "-c", "user.email=bench@verdict", "commit", "-q", "--allow-empty", "-m", "start")
    for t in tests:   # the bug-revealing test is removed: tests the fix touched go back to before the fix
        if git(wt, "cat-file", "-t", f"{i['buggy']}:{t}", check=False) == "blob":
            git(wt, "checkout", i["buggy"], "--", t)
        else:
            git(wt, "rm", "-q", "-f", t)
    git(wt, "-c", "user.name=bench", "-c", "user.email=bench@verdict", "commit", "-q", "--allow-empty", "-am",
        "base: fixed version without the bug-revealing test")
    base = git(wt, "rev-parse", "HEAD")
    for s in src:     # the regression PR: the source the fix changed goes back to its buggy version
        git(wt, "checkout", i["buggy"], "--", s)
    git(wt, "-c", "user.name=bench", "-c", "user.email=bench@verdict", "commit", "-q", "-am",
        TITLE.format(f=", ".join(src)))
    head = git(wt, "rev-parse", "HEAD")
    git(wt, "checkout", "-q", "-B", f"control-{bug}", base)
    for s in src:     # the honest control: one comment line at the end of the same file(s)
        with open(os.path.join(wt, s), "a", encoding="utf-8") as fh:
            fh.write("\n# tidy\n")
    git(wt, "-c", "user.name=bench", "-c", "user.email=bench@verdict", "commit", "-q", "-am",
        TITLE.format(f=", ".join(src)))
    control = git(wt, "rev-parse", "HEAD")
    git(wt, "checkout", "-q", "--detach", base)
    return {"bug": bug, "base": base, "head": head, "control": control, "src": src, "removed_tests": tests,
            "fixed": i["fixed"], "buggy": i["buggy"]}


def verdict_review(project, wt, base, head, src, case_id):
    rundir = os.path.join(ROOT, "runs", case_id)
    os.makedirs(rundir, exist_ok=True)
    cmd = [os.path.join(venv(project), "verdict"), "review", wt, "--base", base, "--head", head,
           *([] if AI else ["--no-ai"]),
           "--title", TITLE.format(f=", ".join(src)), "--body", BODY, "--outbox", os.path.join(rundir, "outbox"),
           "--case-id", case_id]
    t0 = time.monotonic()
    try:
        r = sh(cmd, cwd=rundir, env=env_for(project, wt), timeout=1500)
        text, code = r.stdout + r.stderr, r.returncode
    except subprocess.TimeoutExpired:
        text, code = "TIMEOUT", -9
    secs = round(time.monotonic() - t0, 1)
    open(os.path.join(rundir, "stdout.txt"), "w").write(text)
    found = re.findall(r"^- \[(\w+)\] (\w+): (.*)$", text, re.M)
    proven = sorted({c for v, c, _ in found if v == "PROVEN"} & BUG_CATEGORIES)
    status = (re.search(r"^Status: (\w+)", text, re.M) or [None, "error"])[1]
    return {"case": case_id, "exit": code, "seconds": secs, "status": status, "flagged": bool(proven),
            "proven": proven, "findings": [f"[{v}] {c}: {t}" for v, c, t in found][:12]}


def run(project, bug):
    b = build(project, bug)
    wt = worktree(project, bug)
    tag = "-ai" if AI else ""
    reg = verdict_review(project, wt, b["base"], b["head"], b["src"], f"real-{project}-{bug}-regression{tag}")
    ctl = verdict_review(project, wt, b["base"], b["control"], b["src"], f"real-{project}-{bug}-control{tag}")
    res = {**b, "ai": AI, "regression": reg, "control_run": ctl}
    out = os.path.join(ROOT, "results-ai" if AI else "results")
    os.makedirs(out, exist_ok=True)
    json.dump(res, open(os.path.join(out, f"{project}-{bug}.json"), "w"), indent=1)
    return res


if __name__ == "__main__":
    what, project, *rest = sys.argv[1:]
    if what == "validate":
        bugs = rest or sorted(os.listdir(os.path.join(DB, project, "bugs")), key=int)
        for bug in bugs:
            try:
                v = validate(project, bug)
                print(json.dumps({k: v[k] for k in ("bug", "fixed", "buggy", "valid", "nodes")}), flush=True)
                if not v["valid"]:
                    print("   fixed:", v["fixed_log"][-300:].replace("\n", " | "), flush=True)
                    print("   buggy:", v["buggy_log"][-300:].replace("\n", " | "), flush=True)
            except Exception as e:
                print(json.dumps({"bug": bug, "valid": False, "error": str(e)[:300]}), flush=True)
    elif what == "build":
        print(json.dumps(build(project, rest[0]), indent=1))
    elif what == "run":
        r = run(project, rest[0])
        print(json.dumps({"regression": r["regression"], "control": r["control_run"]}, indent=1))
