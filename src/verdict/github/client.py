"""Repository-scoped GitHub connection."""

import os
import re

from github import Github, Auth


class GitHubClient:
    def __init__(self, repo_name, token=None, api=None):
        if not isinstance(repo_name, str) or not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
            repo_name
        ):
            raise ValueError("Expected owner/repository")

        self.repo_name = repo_name

        if api is None:
            token = token or os.getenv("GITHUB_TOKEN")

            if not token:
                raise ValueError("GitHub token is not configured")

            api = Github(
                auth=Auth.Token(token),
                timeout=15,
                retry=0,
            )

        self._token = token
        self._api = api
        self.repo = api.get_repo(repo_name)

        if self.repo.full_name.lower() != repo_name.lower():
            raise PermissionError("Repository scope mismatch")

    def check_scope(self, repo_name):
        if repo_name.lower() != self.repo_name.lower():
            raise PermissionError("Cross-repository access denied")

    def stop_active(self, case):
        self.check_scope(case.repo)

        number = case.pr_number or case.issue_number

        if number:
            issue = self.repo.get_issue(number)
            if any(
                label.name == "verdict-stop"
                for label in issue.get_labels()
            ):
                return True

        for issue in self.repo.get_issues(
            state="open",
            labels=["verdict-stop"]
        ):
            return True

        return False
