"""Read-only GitHub tools."""

import re
from itertools import islice

from ..agents.untrusted import clean
from ..policy.gate import safe_path, secret_path

_VERDICT_LABEL = re.compile(r"Verdict referee[^:*]*: \S+\s+([A-Za-z][A-Za-z ]{1,30}?)\*\*")


class GitHubReader:
    def __init__(self, client):
        self.client = client
        self.repo = client.repo

    def get_pr(self, pr_number):
        pr = self.repo.get_pull(int(pr_number))
        body = clean(pr.body or "")

        files = []

        for f in islice(pr.get_files(), 100):
            files.append({
                "path": clean(f.filename, 500),
                "status": f.status,
                "additions": f.additions,
                "deletions": f.deletions,
            })

        return {
            "number": pr.number,
            "title": clean(pr.title, 500),
            "body": body,
            "author": clean(pr.user.login, 100),
            "base_ref": pr.base.sha,
            "head_ref": pr.head.sha,
            "linked_issues": sorted({
                int(n) for n in re.findall(
                    r"(?i)\b(?:fixes|closes|resolves)\s+#(\d+)",
                    body
                )
            }),
            "files": files,
        }

    def review_comments(self, pr_number, limit=40, review_id=None):
        """Comments other reviewers left on a pull request (conversation, review bodies, inline), oldest first.
        Untrusted text: cleaned here, checked for injections by the referee before anything runs."""
        pr = self.repo.get_pull(int(pr_number))
        out = []

        def add(kind, obj, **extra):
            user = getattr(obj, "user", None)
            body = getattr(obj, "body", None) or ""
            if not body.strip():
                return
            out.append({"id": f"{kind[0]}{obj.id}", "kind": kind, "body": clean(body, 4000),
                        "author": clean(getattr(user, "login", "") or "", 100),
                        "author_type": getattr(user, "type", "") or "",
                        "url": getattr(obj, "html_url", None),
                        "created": str(getattr(obj, "created_at", "") or ""), **extra})

        if review_id is None:
            for c in islice(pr.get_issue_comments(), 100):
                add("conversation", c)
        for r in islice(pr.get_reviews(), 50):
            if review_id is None or r.id == review_id:
                add("review", r)
        inline = list(islice(pr.get_review_comments(), 200))
        answered: dict = {}                     # thread -> the last verdict the referee posted in it
        for c in inline:
            if getattr(getattr(c, "user", None), "login", "") == "github-actions[bot]" \
                    and "Verdict referee" in (c.body or ""):
                m = _VERDICT_LABEL.search(c.body or "")
                answered[getattr(c, "in_reply_to_id", None)] = m.group(1).strip() if m else ""
        for c in inline:
            if review_id is None or getattr(c, "pull_request_review_id", None) == review_id:
                add("inline", c, path=clean(c.path or "", 300),
                    line=getattr(c, "line", None) or getattr(c, "original_line", None),
                    refereed=c.id in answered, refereed_as=answered.get(c.id, ""))
        out.sort(key=lambda x: x["created"])
        return out[-limit:]

    def open_prs(self, exclude, base_branch=None, limit=8):
        """Other open pull requests into the same branch (for the collision check); newest first."""
        out = []
        kwargs = {"state": "open", "sort": "updated", "direction": "desc"}
        if base_branch:
            kwargs["base"] = base_branch
        for pr in islice(self.repo.get_pulls(**kwargs), 30):
            if pr.number == int(exclude):
                continue
            out.append({"number": pr.number, "title": clean(pr.title or "", 200), "head_sha": pr.head.sha,
                        "author": clean(getattr(pr.user, "login", "") or "", 100), "draft": bool(pr.draft)})
            if len(out) >= limit:
                break
        return out

    def get_issue(self, number):
        issue = self.repo.get_issue(int(number))

        return {
            "number": issue.number,
            "title": clean(issue.title, 500),
            "body": clean(issue.body or ""),
            "author": clean(issue.user.login, 100),
            "author_role": clean(issue.author_association, 50),
            "labels": [
                clean(label.name, 100)
                for label in issue.get_labels()
            ],
        }

    def read_file(self, path, ref, start=1, end=300):
        if not safe_path(path) or secret_path(path):
            raise PermissionError("Restricted file path")

        if type(start) is not int or type(end) is not int:
            raise ValueError("Invalid line range")

        if start < 1 or end < start:
            raise ValueError("Invalid line range")

        end = min(end, start + 299)

        item = self.repo.get_contents(path, ref=ref)

        if isinstance(item, list) or item.type != "file":
            raise ValueError("Expected a regular file")

        if item.size > 1000000:
            raise ValueError("File exceeds size limit")

        data = item.decoded_content

        if b"\x00" in data:
            raise ValueError("Binary file refused")

        text = clean(
            data.decode("utf-8", errors="replace"),
            1000000
        )

        lines = text.splitlines()

        return {
            "path": clean(path, 500),
            "ref": clean(ref, 200),
            "start": start,
            "end": min(end, len(lines)),
            "text": clean(
                "\n".join(lines[start - 1:end]),
                30000
            ),
        }

    def list_recent_commits(self, count=10, ref=None):
        count = max(1, min(int(count), 30))

        commits = self.repo.get_commits(
            sha=ref or self.repo.default_branch
        )

        return [
            {
                "sha": c.sha,
                "message": clean(c.commit.message, 500),
                "author": clean(c.commit.author.name, 100),
            }
            for c in islice(commits, count)
        ]

    def get_diff(self, base, head, path=None):
        if path is not None:
            if not safe_path(path) or secret_path(path):
                raise PermissionError("Restricted file path")

        comparison = self.repo.compare(base, head)

        lines = []
        truncated = False
        unavailable = 0

        for f in comparison.files:
            name = f.filename

            if not safe_path(name) or secret_path(name):
                continue

            previous = f.previous_filename or name

            if not safe_path(previous) or secret_path(previous):
                continue

            if path is not None and name != path:
                continue

            if f.patch is None:
                unavailable += 1
                continue

            section = [
                f"diff --git a/{previous} b/{name}",
                f"--- a/{previous}",
                f"+++ b/{name}",
                *f.patch.splitlines(),
            ]

            remaining = 400 - len(lines)

            if len(section) > remaining:
                lines.extend(section[:remaining])
                truncated = True
                break

            lines.extend(section)

        return {
            "diff": clean("\n".join(lines), 40000),
            "truncated": truncated,
            "unavailable_patches": unavailable,
        }

    def search_code(self, query, ref=None):
        import re
        from itertools import islice

        if not isinstance(query, str) or not query.strip():
            raise ValueError("Empty search query")

        query = query.strip()

        if len(query) > 100:
            raise ValueError("Search query too long")

        if not re.fullmatch(r"[A-Za-z0-9_ .-]+", query):
            raise ValueError("Unsupported search characters")

        if ref is not None and ref != self.repo.default_branch:
            raise ValueError("GitHub search supports default branch only")

        search = f'"{query}" repo:{self.client.repo_name}'
        results = self.client._api.search_code(search)

        matches = []

        for item in islice(results, 100):
            if item.repository.full_name.lower() != self.client.repo_name.lower():
                continue

            if not safe_path(item.path) or secret_path(item.path):
                continue

            matches.append({
                "path": clean(item.path, 500),
                "sha": item.sha,
            })

            if len(matches) >= 30:
                break

        return matches

    def get_ci_log(self, run_id):
        from .download import download_ci_logs

        return download_ci_logs(
            self.client.repo_name,
            run_id,
            token=self.client._token
        )
