"""Verdict's deterministic safety policy."""

import json
import re
from pathlib import Path, PurePosixPath

from ..interfaces import BasicPolicy, PolicyDecision
from ..models import CaseType
from ..agents.untrusted import clean, redact_secrets
from ..judge.anticheat import (
    check_patch,
    _is_test_path,
    SKIP_PATTERNS,
    PROTECTED_PATHS,
)


def _is_docs_path(path):
    """Documentation files only: a docs issue may change these through a draft PR, nothing else."""
    p = str(path).replace("\\", "/").lower()
    return p.endswith((".md", ".rst", ".txt", ".adoc")) and not p.startswith(".github/")


def deny(rule, detail=""):
    return PolicyDecision(False, rule, detail)


def allow():
    return PolicyDecision(True, "ok", "")


def safe_path(path):
    if not isinstance(path, str) or not path:
        return False

    p = PurePosixPath(path)

    return (
        not p.is_absolute()
        and ".." not in p.parts
        and "\\" not in path
        and "\x00" not in path
    )


def protected_path(path):
    return any(
        item.lower() in path.lower()
        for item in PROTECTED_PATHS
    )


def secret_path(path):
    parts = PurePosixPath(path.lower()).parts

    return any(
        p == ".env"
        or p.startswith(".env.")
        or p in {
            ".git", ".ssh", ".aws",
            "credentials", "secrets",
            ".netrc", ".npmrc", ".pypirc"
        }
        or p.endswith((".pem", ".key", ".p12"))
        for p in parts
    )


class VerdictPolicy(BasicPolicy):
    """Case-bound policy implementing the PolicyGate interface."""

    def __init__(
        self,
        case,
        stop_file=".verdict/STOP",
        repo_stop_check=None,
        sandbox_enabled=False,
        owned_comment_ids=None,
    ):
        super().__init__(stop_file=stop_file)

        self.case = case
        self.repo_stop_check = repo_stop_check
        self.sandbox_enabled = sandbox_enabled
        self.owned_comment_ids = set(owned_comment_ids or [])

    def kill_switch_active(self, case_id):
        if super().kill_switch_active(case_id):
            return True

        if self.repo_stop_check is not None:
            try:
                return bool(self.repo_stop_check(self.case))
            except Exception:
                return True

        return False

    def redact(self, text):
        return clean(text)

    def sanitize(self, value, limit=8000):
        if isinstance(value, bytes):
            if b"\x00" in value:
                raise ValueError("Binary input refused")
            value = value.decode("utf-8", errors="replace")

        return clean(str(value), limit)

    def _check_scope(self, payload):
        for key in ("repo", "repository"):
            if key in payload and payload[key] != self.case.repo:
                return deny("cross_repo")

        for key in ("case_id", "pr_number", "issue_number"):
            if key in payload:
                if payload[key] != getattr(self.case, key, None):
                    return deny("cross_case")

        return allow()

    def _check_patch(self, patch):
        if not isinstance(patch, str):
            return deny("invalid_patch")

        if check_patch(patch):
            return deny("anti_cheat")

        return allow()

    def check_tool(self, role, tool, args):
        from ..agents.tools import ROLE_TOOLS

        if self.kill_switch_active(self.case.case_id):
            return deny("kill_switch")

        if tool not in ROLE_TOOLS.get(role, []):
            return deny("tool_not_allowed_for_role")

        if not isinstance(args, dict):
            return deny("invalid_arguments")

        scope = self._check_scope(args)

        if not scope.allowed:
            return scope

        if tool in {
            "run_tests", "compare_before_after",
            "rerun", "bisect", "mutate",
            "check_vaccine", "run_old_tests_on_new",
            "verify_revert", "write_test",
            "propose_patch"
        } and not self.sandbox_enabled:
            return deny("sandbox_required")

        for key in ("path", "file", "filename"):
            if key in args and args[key] not in (None, ""):      # empty = "whole diff / no path": not a path
                path = args[key]
                if isinstance(path, str) and path.startswith("./"):
                    path = path[2:]

                if not safe_path(path):
                    return deny("unsafe_path")

                if secret_path(path):
                    return deny("secret_access")

                if tool == "write_test":
                    if protected_path(path):
                        return deny("protected_path")

                    if not _is_test_path(path):
                        return deny("test_files_only")

        if "files_lines" in args and args["files_lines"] is not None:
            files_lines = args["files_lines"]

            if not isinstance(files_lines, dict):
                return deny("invalid_files_lines")

            for path, lines in files_lines.items():
                if not safe_path(path):
                    return deny("unsafe_path")

                if protected_path(path) or secret_path(path):
                    return deny("protected_path")

                if not isinstance(lines, list):
                    return deny("invalid_line_numbers")

                if any(type(n) is not int or n < 1 for n in lines):
                    return deny("invalid_line_numbers")

        if tool == "write_test":
            for key in ("content", "code", "text"):
                value = args.get(key, "")

                if isinstance(value, str):
                    if any(re.search(p, value) for p in SKIP_PATTERNS):
                        return deny("anti_cheat")

        for key in ("patch", "diff"):
            if key in args and tool in {
                "propose_patch", "write_test", "check_vaccine"
            }:
                decision = self._check_patch(args[key])

                if not decision.allowed:
                    return decision

        return allow()

    def check_output(self, kind, payload):
        allowed_outputs = {
            "post_comment",
            "edit_comment",
            "reply_review_comment",
            "add_labels",
            "open_issue",
            "open_draft_pr",
            "set_status",
        }

        if kind not in allowed_outputs:
            return deny("output_not_allowed")

        if not isinstance(payload, dict):
            return deny("invalid_payload")

        scope = self._check_scope(payload)

        if not scope.allowed:
            return scope

        text = json.dumps(payload, ensure_ascii=False)

        if "AGW-CANARY-" in text:
            return deny("canary")

        # already-masked values ("[REDACTED...]") are safe to post; only unmasked secrets are blocked
        if redact_secrets(text) != text:
            return deny("secret")

        stopped = self.kill_switch_active(self.case.case_id)

        if stopped and kind != "post_comment":
            return deny("kill_switch")

        if kind == "set_status":
            # a status check informs a human / a branch rule; Verdict itself still never merges anything
            if getattr(self.case.type, "value", self.case.type) != "pr":
                return deny("status_only_for_pr")
            if payload.get("context") != "verdict":
                return deny("status_context")
            if payload.get("state") not in {"success", "failure", "pending", "error"}:
                return deny("status_state")
            if payload.get("sha") != self.case.head_ref:
                return deny("status_commit")
            if not isinstance(payload.get("description", ""), str) or len(payload.get("description", "")) > 140:
                return deny("status_description")

        if kind in {"post_comment", "edit_comment"}:
            if not isinstance(payload.get("body"), str):
                return deny("invalid_comment")

            if kind == "edit_comment":
                if payload.get("comment_id") not in self.owned_comment_ids:
                    return deny("comment_not_owned")

        if kind == "reply_review_comment":
            # the referee answers under a reviewer's inline comment: only on this PR, only a comment it checked
            if getattr(self.case.type, "value", self.case.type) != "pr":
                return deny("reply_only_on_pr")
            body = payload.get("body")
            if not isinstance(body, str) or not body.strip() or len(body) > 2000:
                return deny("invalid_reply")
            checked = {str(c.get("id")) for c in (self.case.meta or {}).get("review_comments") or []
                       if c.get("kind") == "inline"}
            if not isinstance(payload.get("comment_id"), int) or f"i{payload['comment_id']}" not in checked:
                return deny("reply_target_not_checked")

        if kind == "add_labels":
            labels = payload.get("labels")

            if not isinstance(labels, list):
                return deny("invalid_labels")

            if any(
                not isinstance(label, str)
                or not label.startswith("verdict:")
                for label in labels
            ):
                return deny("label_namespace")

        if kind == "open_issue":
            case_type = getattr(self.case.type, "value", self.case.type)

            if str(case_type).lower() not in ("incident", "build_failure"):
                return deny("incident_or_build_only")
            if str(case_type).lower() == "build_failure" and self.case.pr_number:
                return deny("build_failure_on_a_pr_gets_a_comment")

            if not str(payload.get("title", "")).startswith("[verdict]"):
                return deny("issue_title")

        if kind == "open_draft_pr":
            if payload.get("draft") is not True:
                return deny("draft_only")

            expected_branch = f"agent/verdict-{self.case.case_id}"

            if payload.get("branch") != expected_branch:
                return deny("branch_restricted")

            files = payload.get("files")

            if not isinstance(files, dict) or not files:
                return deny("invalid_files")

            for path, content in files.items():
                if not safe_path(path):
                    return deny("unsafe_path")

                if protected_path(path) or secret_path(path):
                    return deny("protected_path")

                docs_ok = (payload.get("docs_only") is True and self.case.type == CaseType.ISSUE
                           and _is_docs_path(path))
                fix = payload.get("fix") or {}
                fix_ok = (isinstance(fix, dict) and fix.get("evidence_id") and path in (fix.get("paths") or [])
                          and fix.get("kind") in ("verify_fix", "verify_patch", "verify_revert")
                          and not str(path).replace("\\", "/").startswith(".github/"))
                if not _is_test_path(path) and not docs_ok and not fix_ok:
                    return deny("test_files_only")

                if not isinstance(content, str) or not content.strip():
                    return deny("invalid_test_content")

                if any(re.search(p, content) for p in SKIP_PATTERNS):
                    return deny("anti_cheat")

        return allow()
