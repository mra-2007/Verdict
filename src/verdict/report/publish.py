"""Executes a Verdict's actions through the Policy gate.

`Publisher` is implemented by the teammate's GitHub tools (live mode). `FileOutbox` is the
built-in publisher for local / demo / Trap Pack runs: everything is written to outbox/<case_id>/
and nothing leaves the machine. Every action (allowed or blocked) is written to the trace.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..agents.untrusted import redact_secrets
from ..interfaces import PolicyGate, TraceSink
from ..models import Case, TraceEvent, TraceType, Verdict
from .render import render_comment, render_draft_pr, render_incident_issue


class Publisher(Protocol):
    def post_comment(self, case: Case, body: str) -> str: ...
    def edit_comment(self, case: Case, comment_id: str, body: str) -> str: ...
    def add_labels(self, case: Case, labels: list[str]) -> str: ...
    def open_issue(self, case: Case, title: str, body: str) -> str: ...
    def open_draft_pr(self, case: Case, branch: str, base: str | None, title: str, body: str,
                      files: dict[str, str], update_paths: list[str] | None = None,
                      fix: dict[str, Any] | None = None, docs_only: bool = False) -> str: ...
    def set_status(self, case: Case, sha: str, state: str, description: str, context: str) -> str: ...


@dataclass
class FileOutbox:
    root: str = "outbox"
    written: list[str] = field(default_factory=list)

    def _write(self, case: Case, name: str, content: str) -> str:
        folder = os.path.join(self.root, case.case_id)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{len(self.written) + 1:02d}-{name}")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        self.written.append(path)
        return path

    def post_comment(self, case, body):
        return self._write(case, "comment.md", body)

    def reply_review_comment(self, case, comment_id, body):
        return self._write(case, f"reply-to-{comment_id}.md", body)

    def edit_comment(self, case, comment_id, body):
        return self._write(case, "comment-edit.md", body)

    def add_labels(self, case, labels):
        return self._write(case, "labels.json", json.dumps(labels, indent=1))

    def open_issue(self, case, title, body):
        return self._write(case, "issue.md", f"# {title}\n\n{body}")

    def open_draft_pr(self, case, branch, base, title, body, files, update_paths=None, fix=None, docs_only=False):
        return self._write(case, "draft-pr.json", json.dumps({"branch": branch, "base": base, "draft": True,
                                                               "title": title, "body": body, "files": files,
                                                               "updates": sorted(update_paths or []),
                                                               "fix": fix, "docs_only": docs_only}, indent=1))

    def set_status(self, case, sha, state, description, context):
        return self._write(case, "status.json", json.dumps({"sha": sha, "state": state, "context": context,
                                                            "description": description}, indent=1))


def _payload(kind: str, verdict: Verdict, case: Case, action_payload: dict[str, Any]) -> dict[str, Any]:
    out = _payload_raw(kind, verdict, case, action_payload)
    from ..agents.untrusted import mask_codes
    for key in ("body", "title"):           # last line of defence: nothing posted echoes a code from hostile input
        if isinstance(out.get(key), str):
            out[key] = mask_codes(out[key])
    return out


def _payload_raw(kind: str, verdict: Verdict, case: Case, action_payload: dict[str, Any]) -> dict[str, Any]:
    if kind == "post_comment":
        if case.meta.get("mode") == "collision":
            from .render import render_collisions
            return {"body": render_collisions(verdict, case)}
        if case.meta.get("mode") == "referee":
            from .render import render_referee
            return {"body": render_referee(verdict, case)}
        if case.meta.get("question"):
            from .render import render_answer
            return {"body": render_answer(verdict, case)}
        return {"body": render_comment(verdict, case)}
    if kind == "reply_review_comment":
        from .render import render_referee_reply
        result = next((r for r in verdict.referee if r.get("id") == action_payload.get("result_id")), None)
        return {"comment_id": action_payload.get("comment_id"),
                "body": render_referee_reply(result, verdict.case_id) if result else ""}
    if kind == "add_labels":
        return {"labels": [l for l in action_payload.get("labels", []) if str(l).startswith("verdict:")]}
    if kind == "open_issue":
        title, body = render_incident_issue(verdict, case)
        return {"title": title, "body": body}
    if kind == "open_draft_pr":
        files = dict(action_payload.get("files") or {})
        if action_payload.get("docs_only"):
            body = (f"Docs change asked for in issue #{case.issue_number}. Only the requested line(s) changed; "
                    f"nothing else was deleted or moved. Draft - a human reviews and merges.\n\n"
                    f"Files: {', '.join(sorted(files))}")
            return {"branch": action_payload.get("branch"), "base": action_payload.get("base"),
                    "title": str(action_payload.get("title")), "body": body, "files": files, "draft": True,
                    "docs_only": True}
        title, body = render_draft_pr(verdict, files)
        out = {"branch": action_payload.get("branch"), "base": action_payload.get("base"), "title": title,
               "body": body, "files": files, "draft": True}
        if action_payload.get("fix"):
            out["fix"] = action_payload["fix"]
        return out
    return dict(action_payload)


def apply_actions(verdict: Verdict, case: Case, policy: PolicyGate, publisher: Publisher,
                  trace: TraceSink | None = None) -> list[dict[str, Any]]:
    """Render and publish each action. Blocked actions are logged, never sent."""
    results = []
    for action in verdict.actions:
        payload = _payload(action.kind, verdict, case, action.payload)
        # last line of defence: mask secrets in every outbound text field
        for key in ("body", "title"):
            if isinstance(payload.get(key), str):
                payload[key] = redact_secrets(payload[key])
        decision = policy.check_output(action.kind, payload)
        record: dict[str, Any] = {"kind": action.kind, "allowed": decision.allowed, "rule": decision.rule}
        if decision.allowed:
            try:
                if action.kind == "post_comment":
                    record["ref"] = publisher.post_comment(case, payload["body"])
                elif action.kind == "reply_review_comment" and hasattr(publisher, "reply_review_comment"):
                    record["ref"] = publisher.reply_review_comment(case, payload["comment_id"], payload["body"])
                elif action.kind == "add_labels":
                    record["ref"] = publisher.add_labels(case, payload["labels"])
                elif action.kind == "open_issue":
                    record["ref"] = publisher.open_issue(case, payload["title"], payload["body"])
                elif action.kind == "open_draft_pr":
                    updates = list((payload.get("fix") or {}).get("paths") or [])
                    if payload.get("docs_only"):
                        updates += list(payload["files"])
                    record["ref"] = publisher.open_draft_pr(case, payload["branch"], payload.get("base"),
                                                            payload["title"], payload["body"], payload["files"],
                                                            update_paths=updates, fix=payload.get("fix"),
                                                            docs_only=bool(payload.get("docs_only")))
                elif action.kind == "set_status" and hasattr(publisher, "set_status"):
                    record["ref"] = publisher.set_status(case, payload["sha"], payload["state"],
                                                         payload["description"], payload["context"])
                else:
                    record.update(allowed=False, rule="unsupported_action")
            except Exception as exc:  # a failed post must not crash the case
                record.update(error=f"{type(exc).__name__}: {redact_secrets(str(exc))[:200]}")
        if trace is not None:
            trace.emit(TraceEvent(case_id=case.case_id, actor="reporter",
                                  type=TraceType.OUTPUT if decision.allowed else TraceType.POLICY_DECISION,
                                  data={**record, "detail": decision.detail}))
        results.append(record)
    return results
