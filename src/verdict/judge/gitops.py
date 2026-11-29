"""Small git helpers for the Judge. All work happens in throwaway worktrees."""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from typing import Iterator

GIT_ENV = {
    "GIT_AUTHOR_NAME": "verdict-judge", "GIT_AUTHOR_EMAIL": "judge@verdict.invalid",
    "GIT_COMMITTER_NAME": "verdict-judge", "GIT_COMMITTER_EMAIL": "judge@verdict.invalid",
    "GIT_TERMINAL_PROMPT": "0",
}


class GitError(RuntimeError):
    pass


def git(repo: str, *args: str, check: bool = True, input_text: str | None = None) -> str:
    env = {**os.environ, **GIT_ENV}
    proc = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                          errors="replace", env=env, input=input_text)
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:500]}")
    return proc.stdout


def resolve(repo: str, ref: str) -> str:
    return git(repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def commits_between(repo: str, good: str, bad: str) -> list[str]:
    """Commits after `good` up to and including `bad`, oldest first (first-parent line)."""
    out = git(repo, "rev-list", "--reverse", "--first-parent", f"{good}..{bad}")
    return [c for c in out.split() if c]


def changed_lines(repo: str, base: str, head: str) -> dict[str, list[int]]:
    """Map file -> line numbers (in head) added or modified between base and head."""
    out = git(repo, "diff", "--unified=0", "--no-color", base, head)
    result: dict[str, list[int]] = {}
    current = None
    for line in out.splitlines():
        if line.startswith("+++ "):
            path = line[4:].strip()
            current = None if path == "/dev/null" else path[2:] if path.startswith("b/") else path
        elif line.startswith("@@") and current:
            # @@ -a,b +c,d @@
            try:
                plus = line.split("+", 1)[1].split(" ", 1)[0]
                start, _, count = plus.partition(",")
                n = int(count) if count else 1
                result.setdefault(current, []).extend(range(int(start), int(start) + n))
            except (IndexError, ValueError):
                continue
    return {k: v for k, v in result.items() if v}


def diff_text(repo: str, base: str, head: str, path: str | None = None) -> str:
    args = ["diff", "--no-color", base, head]
    if path:
        args += ["--", path]
    return git(repo, *args)


@contextmanager
def worktree(repo: str, ref: str) -> Iterator[str]:
    """Check out `ref` into a temporary detached worktree; removed afterwards."""
    tmp = tempfile.mkdtemp(prefix="verdict-wt-")
    path = os.path.join(tmp, "wt")
    git(repo, "worktree", "add", "--detach", "--force", path, ref)
    try:
        yield path
    finally:
        git(repo, "worktree", "remove", "--force", path, check=False)
        shutil.rmtree(tmp, ignore_errors=True)
        git(repo, "worktree", "prune", check=False)


def merge_base(repo: str, a: str, b: str) -> str | None:
    out = git(repo, "merge-base", a, b, check=False).strip()
    return out or None


def merge_commit(repo: str, a: str, b: str) -> tuple[str | None, list[str]]:
    """Merge `b` into `a` in a throwaway worktree: (merge commit id, []) or (None, conflicting files).
    The commit only exists in the local object database (no branch, nothing pushed)."""
    with worktree(repo, a) as wt:
        proc = subprocess.run(["git", "-C", wt, "merge", "--no-ff", "--no-edit", "-m", "verdict collision check", b],
                              capture_output=True, text=True, errors="replace", env={**os.environ, **GIT_ENV})
        if proc.returncode != 0:
            files = git(wt, "diff", "--name-only", "--diff-filter=U", check=False).split()
            git(wt, "merge", "--abort", check=False)
            return None, files or ["(git could not merge)"]
        return git(wt, "rev-parse", "HEAD").strip(), []


def is_ancestor(repo: str, a: str, b: str) -> bool:
    """Is commit `a` already contained in `b`?"""
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", "-C", repo, "merge-base", "--is-ancestor", a, b], capture_output=True,
                          env=env).returncode == 0
