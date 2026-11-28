"""GitHub event -> Case.

Supported events (see .github/workflows/verdict.yml):
- pull_request / pull_request_target (opened, synchronize, reopened, ready_for_review) -> PR case
- workflow_run (completed with conclusion failure)                                      -> build_failure case
- issues (opened / labeled); label `incident` makes it an incident case                  -> issue / incident case
- repository_dispatch with event_type `verdict-alert` (monitoring webhook)               -> incident case
- issue_comment starting with "@verdict" by an owner/member/collaborator on a PR        -> PR case, ask mode
Event text (titles, bodies, logs) is untrusted data and is only stored on the Case, never obeyed.
"""
from __future__ import annotations

import json
import re
from typing import Any

from .models import Alert, Case, CaseSource, CaseType

PR_ACTIONS = {"opened", "synchronize", "reopened", "ready_for_review"}


class IgnoredEvent(Exception):
    """The event is valid but Verdict has nothing to do (e.g. a successful CI run)."""


def _linked_issue(reader, body: str) -> dict[str, Any] | None:
    m = re.search(r"(?i)\b(?:fix(?:es|ed)?|close[sd]?|resolve[sd]?)\s+#(\d+)", body or "")
    if not m or reader is None:
        return None
    try:
        issue = reader.get_issue(int(m.group(1)))
        return {"issue_number": int(m.group(1)), "title": issue.get("title", ""), "body": issue.get("body", "")}
    except Exception:
        return None


def _last_green_sha(client, run: dict[str, Any]) -> str | None:
    """Head commit of the newest successful run of the same workflow on the same branch."""
    if client is None:
        return None
    try:
        wf = client.repo.get_workflow(run["workflow_id"])
        for r in wf.get_runs(branch=run.get("head_branch"), status="success"):
            if r.head_sha != run.get("head_sha"):
                return r.head_sha
    except Exception:
        return None
    return None


ASK_PREFIX = re.compile(r"^\s*@verdict\b[\s,:]*", re.I)
ASK_ALLOWED = {"OWNER", "MEMBER", "COLLABORATOR"}


def _question_case(payload: dict[str, Any], repo: str, client, reader) -> Case:
    """A maintainer's '@verdict <question>' comment on a pull request -> a PR case in 'ask' mode."""
    if payload.get("action") != "created":
        raise IgnoredEvent("only new comments are answered")
    issue, comment = payload.get("issue") or {}, payload.get("comment") or {}
    if not issue.get("pull_request"):
        raise IgnoredEvent("comment is not on a pull request")
    body = comment.get("body") or ""
    if not ASK_PREFIX.match(body):
        raise IgnoredEvent("comment does not start with @verdict")
    user = comment.get("user") or {}
    if user.get("type") == "Bot" or str(user.get("login", "")).endswith("[bot]"):
        raise IgnoredEvent("comments by bots are ignored")
    if str(comment.get("author_association", "")).upper() not in ASK_ALLOWED:
        raise IgnoredEvent("only repository owners, members and collaborators can ask Verdict")
    question = ASK_PREFIX.sub("", body, count=1).strip()[:1000]
    if not question:
        raise IgnoredEvent("empty question")
    number = int(issue["number"])
    if client is None:
        raise IgnoredEvent("answering needs GitHub access to read the pull request")
    pr = client.repo.get_pull(number)
    meta: dict[str, Any] = {"author": pr.user.login if pr.user else "", "event": "issue_comment", "mode": "ask",
                            "question": question, "question_by": user.get("login", ""),
                            "comment_id": comment.get("id")}
    linked = _linked_issue(reader, pr.body or "")
    if linked:
        meta["linked_issue"] = linked
    return Case(case_id=f"ask-{number}-{comment.get('id')}", type=CaseType.PR, repo=repo, source=CaseSource.GITHUB,
                base_ref=pr.base.sha, head_ref=pr.head.sha, pr_number=number, title=pr.title or "",
                body=pr.body or "", meta=meta)


def case_from_event(event_name: str, payload: dict[str, Any], client=None, reader=None,
                    ci_log_fetcher=None) -> Case:
    repo = (payload.get("repository") or {}).get("full_name", "")
    if event_name in ("pull_request", "pull_request_target"):
        if payload.get("action") not in PR_ACTIONS:
            raise IgnoredEvent(f"pull request action '{payload.get('action')}' is ignored")
        pr = payload["pull_request"]
        if pr.get("draft") and payload.get("action") != "ready_for_review":
            raise IgnoredEvent("draft pull request")
        body = pr.get("body") or ""
        meta: dict[str, Any] = {"author": (pr.get("user") or {}).get("login", ""), "event": event_name}
        linked = _linked_issue(reader, body)
        if linked:
            meta["linked_issue"] = linked
        return Case(case_id=f"pr-{pr['number']}-{pr['head']['sha'][:7]}", type=CaseType.PR, repo=repo,
                    source=CaseSource.GITHUB, base_ref=pr["base"]["sha"], head_ref=pr["head"]["sha"],
                    pr_number=int(pr["number"]), title=pr.get("title") or "", body=body, meta=meta)

    if event_name == "issue_comment":
        return _question_case(payload, repo, client, reader)

    if event_name == "workflow_run":
        run = payload["workflow_run"]
        if run.get("conclusion") != "failure":
            raise IgnoredEvent(f"workflow run concluded '{run.get('conclusion')}'")
        if (run.get("name") or "").lower().startswith("verdict"):
            raise IgnoredEvent("Verdict does not investigate its own runs")
        log = ci_log_fetcher(run["id"]) if ci_log_fetcher else None
        meta = {"workflow": run.get("name"), "branch": run.get("head_branch"), "event": event_name}
        green = _last_green_sha(client, run)
        if green:
            meta["last_green"] = green
        prs = run.get("pull_requests") or []
        return Case(case_id=f"build-{run['id']}", type=CaseType.BUILD_FAILURE, repo=repo, source=CaseSource.GITHUB,
                    head_ref=run["head_sha"], run_id=str(run["id"]),
                    pr_number=int(prs[0]["number"]) if prs else None,
                    title=f"CI failed: {run.get('name', '')} on {run.get('head_branch', '')}",
                    ci_log=log, meta=meta)

    if event_name == "issues":
        issue = payload["issue"]
        if issue.get("pull_request"):
            raise IgnoredEvent("issue event for a pull request")
        labels = {str(l.get("name", "")).lower() for l in issue.get("labels", [])}
        if payload.get("action") == "labeled" and (payload.get("label") or {}).get("name", "").lower() != "incident":
            raise IgnoredEvent("only the 'incident' label triggers on labeled events")
        is_incident = "incident" in labels
        head = None
        if is_incident and client is not None:
            try:
                head = client.repo.get_branch(client.repo.default_branch).commit.sha
            except Exception:
                head = None
        return Case(case_id=f"{'inc' if is_incident else 'issue'}-{issue['number']}",
                    type=CaseType.INCIDENT if is_incident else CaseType.ISSUE, repo=repo,
                    source=CaseSource.GITHUB, issue_number=int(issue["number"]), head_ref=head,
                    title=issue.get("title") or "", body=issue.get("body") or "",
                    alert=_alert_from_text(issue.get("body") or "") if is_incident else None,
                    meta={"event": event_name, "labels": sorted(labels)})

    if event_name == "repository_dispatch":
        if payload.get("action") != "verdict-alert":
            raise IgnoredEvent(f"dispatch '{payload.get('action')}' is not a Verdict alert")
        cp = payload.get("client_payload") or {}
        alert = Alert(**{k: cp[k] for k in ("service", "severity", "error_type", "message", "stack", "first_seen",
                                             "count_5m") if k in cp})
        head = cp.get("head_sha")
        if not head and client is not None:
            try:
                head = client.repo.get_branch(client.repo.default_branch).commit.sha
            except Exception:
                head = None
        meta = {"event": event_name}
        if cp.get("last_good_sha"):
            meta["last_green"] = cp["last_good_sha"]
        return Case(case_id=f"inc-{(alert.service or 'alert')[:20]}-{(cp.get('id') or alert.first_seen or 'x')}"
                    .replace(":", "").replace(" ", "")[:60],
                    type=CaseType.INCIDENT, repo=repo, source=CaseSource.GITHUB, head_ref=head, alert=alert,
                    title=f"Alert: {alert.service} {alert.error_type}", body=alert.message, meta=meta)

    raise IgnoredEvent(f"event '{event_name}' is not handled")


def _alert_from_text(text: str) -> Alert:
    """Best-effort alert fields from an incident issue body (a stack trace pasted by a human)."""
    err = re.search(r"\b([A-Z][A-Za-z]*(?:Error|Exception))\b:?\s*([^\n]{0,200})", text)
    frames = re.findall(r"([\w./-]+\.(?:py|ts|js|go|java|rb)[:\", line ]+\d+[^\n]{0,60})", text)
    return Alert(error_type=err.group(1) if err else "", message=(err.group(2) if err else "")[:300],
                 stack=frames[:10])


def load_event(path: str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
