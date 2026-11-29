"""Collision check: open PRs that pass alone but break when merged together (semantic conflicts)."""
from types import SimpleNamespace

from verdict.agents.livecheck import _commit, _git, build_collision_repo
from verdict.agents.runner import CaseRunner, run_case
from verdict.interfaces import ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Case, CaseType
from verdict.policy import VerdictPolicy
from verdict.report import FileOutbox, apply_actions
from verdict.triggers import case_from_event


def test_two_prs_that_pass_alone_break_when_merged():
    repo, base, a, b = build_collision_repo()
    ev = Judge(repo).merge_check(a, b)
    r = ev.result
    assert ev.valid and r["semantic_conflict"] and not r["textual_conflict"]
    assert r["a"]["failed"] == 0 and r["b"]["failed"] == 0 and r["merged_run"]["failed"] == 1
    assert r["new_failures"] == ["tests.test_loyalty::test_loyalty_price"] and "-400" in r["first_failure"]
    assert set(_git(repo, "branch", "--list").replace("*", "").split()) == {"main", "loyalty", "refactor-discount"}


def test_unrelated_and_textually_conflicting_prs():
    repo, base, a, b = build_collision_repo()
    _git(repo, "checkout", "-q", "-b", "docs", base)
    docs = _commit(repo, {"README.md": "shop\n"}, "docs")
    clean = Judge(repo).merge_check(a, docs).result
    assert not clean["semantic_conflict"] and not clean["textual_conflict"] and clean["merged_run"]["failed"] == 0
    _git(repo, "checkout", "-q", "-b", "same-line", base)
    other = _commit(repo, {"pricing.py": open(f"{repo}/pricing.py").read().replace("percent / 100", "percent / 50")},
                    "conflicting edit")
    _git(repo, "checkout", "-q", "main")
    clash = Judge(repo).merge_check(a, other).result
    assert clash["textual_conflict"] and clash["conflicts"] == ["pricing.py"] and not clash["semantic_conflict"]


def test_why_prs_are_checked():
    o = CaseRunner._overlap
    assert o(({"apply_discount"}, {"pricing.py"}, ""), (set(), {"loyalty.py"}, "return apply_discount(value, 5)")) == \
        "it calls `apply_discount`, which this PR changes"
    assert o(({"loyalty_price"}, {"loyalty.py"}, "x = total(y)"), ({"total"}, {"calc.py"}, "")) == \
        "this PR calls `total`, which it changes"
    assert o((set(), {"calc.py"}, ""), (set(), {"calc.py"}, "")) == "both change `calc.py`"
    assert o(({"total"}, {"calc.py"}, ""), ({"other"}, {"docs.py"}, "self.total(1)")) is None   # a method, not ours


def _case(repo, base, a, open_prs, mode="collision"):
    return Case(case_id="col-1", type=CaseType.PR, repo=repo, base_ref=base, head_ref=a, pr_number=21,
                meta={"mode": mode, "open_prs": open_prs} if mode else {"open_prs": open_prs})


def test_only_overlapping_fetched_prs_are_merged_and_the_reply_is_safe(tmp_path):
    repo, base, a, b = build_collision_repo()
    _git(repo, "checkout", "-q", "-b", "docs", base)
    docs = _commit(repo, {"README.md": "shop\n"}, "docs")
    _git(repo, "checkout", "-q", "main")
    prs = [{"number": 30, "title": "not fetched", "head_sha": "f" * 40},
           {"number": 31, "title": "docs only", "head_sha": docs},
           {"number": 22, "title": "Add loyalty | pricing", "head_sha": b}]
    case = _case(repo, base, a, prs)
    trace = ListTrace()
    policy = VerdictPolicy(case, sandbox_enabled=True)
    v = run_case(case, ScriptedLLM([]), judge=Judge(repo, trace=trace, case_id="col-1"), policy=policy,
                 trace=trace, traces_dir=str(tmp_path))
    assert [x["number"] for x in v.collisions] == [22] and v.collisions[0]["status"] == "conflict"
    assert [a_.kind for a_ in v.actions] == ["post_comment"] and not v.labels
    out = apply_actions(v, case, policy, FileOutbox(str(tmp_path / "o")), trace)
    body = open(out[0]["ref"], encoding="utf-8").read()
    assert "💥 **Breaks when merged**" in body and "Add loyalty \\| pricing" in body and "nothing was pushed" in body


def test_a_normal_review_reports_the_collision_and_labels_it(tmp_path):
    repo, base, a, b = build_collision_repo()
    case = _case(repo, base, a, [{"number": 22, "title": "loyalty", "head_sha": b}], mode=None)
    v = run_case(case, ScriptedLLM([]), judge=Judge(repo), policy=VerdictPolicy(case, sandbox_enabled=True),
                 trace=ListTrace(), traces_dir=str(tmp_path))
    assert "verdict:collision" in v.labels and v.collisions[0]["status"] == "conflict"


class _Client:
    repo = SimpleNamespace(get_pull=lambda n: SimpleNamespace(
        user=SimpleNamespace(login="dev"), body="", title="t", base=SimpleNamespace(sha="b" * 40, ref="main"),
        head=SimpleNamespace(sha="h" * 40)))


class _Reader:
    def open_prs(self, exclude, base_branch=None, limit=8):
        return [{"number": 22, "title": "x", "head_sha": "c" * 40, "base": base_branch}]

    def review_comments(self, number, review_id=None, limit=40):
        return []


def test_collision_command_and_pr_events_list_open_prs():
    ev = {"action": "created", "repository": {"full_name": "o/r"}, "issue": {"number": 21, "pull_request": {"url": "x"}},
          "comment": {"id": 5, "body": "@verdict collisions", "author_association": "OWNER",
                      "user": {"login": "ali", "type": "User"}}}
    case = case_from_event("issue_comment", ev, client=_Client(), reader=_Reader())
    assert case.meta["mode"] == "collision" and case.meta["open_prs"][0]["base"] == "main"
    from tests.test_triggers import pr_event
    pr = case_from_event("pull_request_target", pr_event(), reader=_Reader())
    assert pr.meta["open_prs"][0]["number"] == 22


def test_failures_from_a_moved_base_branch_are_not_blamed_on_the_other_pr(tmp_path):
    """The base branch moved on since this PR branched (a new test there uses the old API): merging this PR TODAY
    breaks that test - reported as its own row - and only the real collision is blamed on the other PR."""
    repo, base, a, b = build_collision_repo()
    tip = _commit(repo, {"tests/test_main_moved.py": "from pricing import apply_discount\n\n\n"
                         "def test_half_price():\n    assert apply_discount(200, 50) == 100.0\n"}, "test on main")
    case = Case(case_id="col-2", type=CaseType.PR, repo=repo, base_ref=base, head_ref=a, pr_number=21,
                meta={"mode": "collision", "base_branch": "main", "base_tip": tip,
                      "open_prs": [{"number": 22, "title": "loyalty", "head_sha": b}]})
    r = CaseRunner(case, ScriptedLLM([]), judge=Judge(repo), trace=ListTrace(), traces_dir=str(tmp_path))
    rows = {x["number"]: x for x in r._collisions()}
    assert rows["main"]["status"] == "conflict" and rows["main"]["new_failures"] == ["tests.test_main_moved::test_half_price"]
    assert rows[22]["status"] == "conflict" and rows[22]["new_failures"] == ["tests.test_loyalty::test_loyalty_price"]
    assert rows[22]["up_to_date"] is True


def test_extra_checks_are_skipped_when_the_run_is_out_of_time(tmp_path):
    from verdict.models import Budget
    repo, base, a, b = build_collision_repo()
    case = Case(case_id="col-3", type=CaseType.PR, repo=repo, base_ref=base, head_ref=a, pr_number=21,
                budget=Budget(max_calls=5, max_tokens=10_000, max_seconds=1),
                meta={"budget_fixed": True, "open_prs": [{"number": 22, "title": "loyalty", "head_sha": b}],
                      "review_comments": [{"id": "c1", "author": "bot[bot]", "body": "`total([1])` returns 1"}]})
    trace = ListTrace()
    v = run_case(case, ScriptedLLM([]), judge=Judge(repo), policy=VerdictPolicy(case, sandbox_enabled=True),
                 trace=trace, traces_dir=str(tmp_path))
    skipped = [e.data["what"] for e in trace.events if e.data.get("tool") == "skipped"]
    assert skipped == ["referee", "collision check"] and not v.collisions and not v.referee
    assert [a_.kind for a_ in v.actions][0] == "post_comment"           # the review comment still goes out


def test_an_up_to_date_pr_is_not_blamed_for_the_other_prs_staleness(tmp_path):
    """Found live (PR #11 vs PR #2): THIS PR is up to date, the OTHER PR is stale. Tests on main that the other
    PR breaks were blamed on the pair; the other PR must also be brought up to date first."""
    import subprocess
    repo, base, a, b = build_collision_repo()
    tip = _commit(repo, {"tests/test_main_moved.py": "from pricing import apply_discount\n\n\n"
                         "def test_half_price():\n    assert apply_discount(200, 50) == 100.0\n"}, "test on main")
    g = lambda *x: subprocess.run(["git", "-C", repo, *x], check=True, capture_output=True, text=True).stdout.strip()
    g("checkout", "-q", "-b", "fresh", tip)
    g("-c", "user.name=t", "-c", "user.email=t@t", "cherry-pick", b)
    fresh = g("rev-parse", "HEAD")
    case = Case(case_id="col-4", type=CaseType.PR, repo=repo, base_ref=tip, head_ref=fresh, pr_number=23,
                meta={"mode": "collision", "base_branch": "main", "base_tip": tip,
                      "open_prs": [{"number": 21, "title": "percent", "head_sha": a}]})
    r = CaseRunner(case, ScriptedLLM([]), judge=Judge(repo), trace=ListTrace(), traces_dir=str(tmp_path))
    rows = {x["number"]: x for x in r._collisions()}
    assert "main" not in rows
    assert rows[21]["status"] == "conflict" and rows[21]["new_failures"] == ["tests.test_loyalty::test_loyalty_price"]
    assert rows[21]["b_up_to_date"] is True
