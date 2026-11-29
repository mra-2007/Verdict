"""Policy-protected GitHub publishing."""

from ..policy import VerdictPolicy
from ..agents.untrusted import redact_secrets


class GitHubPublisher:
    def __init__(self, client, policy, live=False):
        if not isinstance(policy, VerdictPolicy):
            raise TypeError("VerdictPolicy is required")

        self.client = client
        self.repo = client.repo
        self.policy = policy
        if self.policy.repo_stop_check is None:
            self.policy.repo_stop_check = client.stop_active
        self.live = live
        self._owned_comments = {}

    def _authorize(self, case, kind, payload):
        if self.live is not True:
            raise PermissionError("Live publishing disabled")

        source = getattr(case.source, "value", case.source)

        if source != "github":
            raise PermissionError("Use FileOutbox for non-GitHub cases")

        self.client.check_scope(case.repo)

        if case != self.policy.case:
            raise PermissionError("Case scope mismatch")

        decision = self.policy.check_output(kind, payload)

        if not decision.allowed:
            raise PermissionError(decision.rule)

    def _target(self, case):
        number = case.pr_number or case.issue_number

        if not number:
            raise ValueError("No PR or issue target")

        return self.repo.get_issue(number)

    def reply_review_comment(self, case, comment_id, body):
        """The referee's verdict, posted in the thread of the reviewer's inline comment it checked."""
        self._authorize(case, "reply_review_comment", {"comment_id": comment_id, "body": body})
        pr = self.repo.get_pull(int(case.pr_number))
        reply = pr.create_review_comment_reply(int(comment_id), body)
        self._owned_comments[str(reply.id)] = case.case_id
        self.policy.owned_comment_ids.add(str(reply.id))
        return reply.html_url

    def post_comment(self, case, body):
        self._authorize(
            case, "post_comment", {"body": body}
        )

        comment = self._target(case).create_comment(body)

        comment_id = str(comment.id)

        self._owned_comments[comment_id] = case.case_id
        self.policy.owned_comment_ids.add(comment_id)

        return comment.html_url

    def edit_comment(self, case, comment_id, body):
        comment_id = str(comment_id)

        self._authorize(
            case, "edit_comment",
            {"comment_id": comment_id, "body": body}
        )

        if self._owned_comments.get(comment_id) != case.case_id:
            raise PermissionError("Comment ownership not verified")

        comment = self._target(case).get_comment(int(comment_id))

        comment.edit(body)

        return comment.html_url

    def add_labels(self, case, labels):
        self._authorize(
            case, "add_labels", {"labels": labels}
        )

        target = self._target(case)

        if labels:
            target.add_to_labels(*labels)

        return target.html_url

    def set_status(self, case, sha, state, description, context):
        payload = {"sha": sha, "state": state, "description": description, "context": context}
        self._authorize(case, "set_status", payload)
        status = self.repo.get_commit(sha).create_status(state=state, description=description, context=context)
        return getattr(status, "url", "") or f"status:{state}"

    def open_issue(self, case, title, body):
        self._authorize(
            case, "open_issue",
            {"title": title, "body": body}
        )

        issue = self.repo.create_issue(
            title=title,
            body=body
        )
        if not (case.pr_number or case.issue_number):
            case.issue_number = issue.number      # labels (and edits) go to the issue Verdict just opened
        return issue.html_url

    def open_draft_pr(self, case, branch, base, title, body, files, update_paths=None, fix=None, docs_only=False):
        """Draft PR on an agent/verdict-* branch. New files: tests (anti-cheat checked). Existing files may be
        changed only when listed in update_paths, which the runner sets only for a fix that code verified
        (verify_fix / verify_patch / verify_revert) or a maintainer's docs request; the policy gate checks it too."""
        import re
        from github import GithubException
        from ..judge.anticheat import check_patch

        update_paths = set(update_paths or [])
        payload = {"branch": branch, "base": base, "title": title, "body": body, "files": files, "draft": True}
        # the gate re-checks here with the same facts it saw in apply_actions: a code-verified fix may change the
        # files it lists, a maintainer's docs request may change docs files; everything else must be a new test
        if fix:
            payload["fix"] = fix
            update_paths &= set(fix.get("paths") or [])
        if docs_only:
            payload["docs_only"] = True      # the gate allows only docs paths in a docs-only draft
        if not fix and not docs_only:
            update_paths = set()             # a tests-only draft never changes an existing file
        self._authorize(case, "open_draft_pr", payload)

        if not case.head_ref:
            raise ValueError("Missing case head reference")
        if base != case.head_ref:
            raise PermissionError("Base reference mismatch")
        if not re.fullmatch(r"agent/verdict-[A-Za-z0-9_-]+", branch):
            raise PermissionError("Invalid agent branch")
        if branch == self.repo.default_branch:
            raise PermissionError("Default branch is protected")
        if len(files) > 10:
            raise ValueError("Too many files")

        commit = self.repo.get_commit(base)
        existing = {}
        for path, content in files.items():
            if not re.fullmatch(r"[A-Za-z0-9_./-]+", path) or ".." in path or path.startswith((".github/", "/")):
                raise PermissionError("Invalid path")
            if len(content.encode("utf-8")) > 50000:
                raise ValueError("File too large")
            try:
                existing[path] = self.repo.get_contents(path, ref=commit.sha)
            except GithubException as exc:
                if exc.status != 404:
                    raise
            if path in existing:
                if path not in update_paths:
                    raise PermissionError("Existing files cannot be overwritten")
                continue
            patch = (f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
                     + "\n".join("+" + line for line in content.splitlines()))
            if check_patch(patch):
                raise PermissionError("Anti-cheat check failed")

        if case.pr_number:
            original = self.repo.get_pull(case.pr_number)
            if original.head.repo.full_name.lower() != self.client.repo_name.lower():
                raise PermissionError("Fork publishing is disabled")
            if original.head.sha != commit.sha:
                raise PermissionError("Original PR has changed")
            target_branch = original.head.ref
        else:
            # build failure on a branch push, incident or issue: the draft targets that branch (default: main)
            target_branch = str((case.meta or {}).get("branch") or self.repo.default_branch)
            if target_branch.startswith("agent/"):
                raise PermissionError("Verdict does not target its own branches")

        self._authorize(case, "open_draft_pr", payload)
        # a re-run of the same case finds its earlier branch: use the next free agent/verdict-<case>-N name
        for attempt in range(1, 6):
            candidate = branch if attempt == 1 else f"{branch}-{attempt}"
            try:
                self.repo.create_git_ref(ref=f"refs/heads/{candidate}", sha=commit.sha)
            except GithubException as exc:
                if exc.status == 422 and attempt < 5:
                    continue
                raise
            branch = candidate
            break

        for path, content in files.items():
            self._authorize(case, "open_draft_pr", payload)
            if path in existing:
                self.repo.update_file(path=path, message="[verdict] Apply the fix verified by Verdict",
                                      content=content, sha=existing[path].sha, branch=branch)
            else:
                self.repo.create_file(path=path, message="[verdict] Add verified regression test",
                                      content=content, branch=branch)

        self._authorize(case, "open_draft_pr", payload)
        pr = self.repo.create_pull(title=title, body=body, head=branch, base=target_branch, draft=True)
        return pr.html_url
