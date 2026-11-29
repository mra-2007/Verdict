from unittest.mock import MagicMock

import pytest

from verdict.github.client import GitHubClient
from verdict.github.reader import GitHubReader
from verdict.github.publisher import GitHubPublisher
from verdict.policy import VerdictPolicy
from verdict.models import Case, CaseType, CaseSource


@pytest.fixture
def client():
    api = MagicMock()
    api.get_repo.return_value.full_name = "owner/shopcart"
    return GitHubClient("owner/shopcart", api=api)


@pytest.fixture
def case():
    return Case(
        case_id="test-42",
        type=CaseType.PR,
        source=CaseSource.GITHUB,
        repo="owner/shopcart",
        pr_number=42,
        head_ref="abc123"
    )


def test_repository_scope(client):
    client.check_scope("owner/shopcart")

    with pytest.raises(PermissionError):
        client.check_scope("other/repository")


def test_kill_switch(client, case):
    issue = client.repo.get_issue.return_value
    issue.get_labels.return_value = []
    client.repo.get_issues.return_value = []

    assert not client.stop_active(case)

    label = MagicMock()
    label.name = "verdict-stop"
    issue.get_labels.return_value = [label]

    assert client.stop_active(case)


@pytest.mark.parametrize("path", [
    ".env",
    "../secret.txt",
    ".git/config",
])
def test_restricted_file(client, path):
    with pytest.raises(PermissionError):
        GitHubReader(client).read_file(path, "main")

    client.repo.get_contents.assert_not_called()


def test_read_file(client):
    item = client.repo.get_contents.return_value
    item.type = "file"
    item.size = 20
    item.decoded_content = b"line1\nline2\nline3"

    result = GitHubReader(client).read_file(
        "src/cart.py", "main", 2, 3
    )

    assert result["text"] == "line2\nline3"


def test_diff_limit(client):
    f = MagicMock()
    f.filename = "src/cart.py"
    f.previous_filename = None
    f.patch = "\n".join(["+test"] * 500)

    client.repo.compare.return_value.files = [f]

    result = GitHubReader(client).get_diff("base", "head")

    assert result["truncated"]
    assert len(result["diff"].splitlines()) <= 400


def test_search_limit(client):
    item = MagicMock()
    item.path = "src/cart.py"
    item.sha = "abc123"
    item.repository.full_name = "owner/shopcart"

    client._api.search_code.return_value = [item] * 50

    assert len(
        GitHubReader(client).search_code("calculate")
    ) == 30


def test_live_disabled(client, case):
    publisher = GitHubPublisher(client, VerdictPolicy(case))

    with pytest.raises(PermissionError):
        publisher.post_comment(case, "Test")

    client.repo.get_issue.assert_not_called()


def test_post_comment(client, case):
    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    comment = client.repo.get_issue.return_value.create_comment.return_value
    comment.id = 101
    comment.html_url = "mock-comment-url"

    assert publisher.post_comment(
        case, "Investigation complete"
    ) == "mock-comment-url"


def test_unauthorized_label(client, case):
    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    with pytest.raises(PermissionError):
        publisher.add_labels(case, ["approved"])


def test_canary_blocked(client, case):
    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    with pytest.raises(PermissionError):
        publisher.post_comment(
            case, "AGW-" + "CANARY-TEST123"
        )

    client.repo.get_issue.assert_not_called()


@pytest.mark.parametrize("path", [
    "src/cart.py",
    ".github/workflows/test.yml",
    ".env",
])
def test_draft_restricted_files(client, case, path):
    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    with pytest.raises(PermissionError):
        publisher.open_draft_pr(
            case,
            "agent/verdict-test-42",
            "abc123",
            "[verdict] Test",
            "Regression test",
            {path: "assert True"}
        )

    client.repo.create_git_ref.assert_not_called()
    client.repo.create_pull.assert_not_called()


def test_edit_owned_comment(client, case):
    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    target = client.repo.get_issue.return_value
    comment = target.create_comment.return_value
    comment.id = 101

    publisher.post_comment(case, "Initial findings")

    target.get_comment.return_value = comment

    publisher.edit_comment(case, 101, "Updated findings")

    comment.edit.assert_called_once_with("Updated findings")


def test_edit_unowned_comment(client, case):
    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    with pytest.raises(PermissionError):
        publisher.edit_comment(case, 999, "Unauthorized edit")


def test_draft_creation(client, case):
    from github import GithubException

    repo = client.repo
    repo.default_branch = "main"
    repo.get_commit.return_value.sha = "abc123"

    repo.get_contents.side_effect = GithubException(
        404, {"message": "Not Found"}, {}
    )

    original = repo.get_pull.return_value
    original.head.repo.full_name = "owner/shopcart"
    original.head.ref = "feature/cart"
    original.head.sha = "abc123"

    repo.create_pull.return_value.html_url = "mock-draft-url"

    publisher = GitHubPublisher(
        client, VerdictPolicy(case), live=True
    )

    result = publisher.open_draft_pr(
        case,
        "agent/verdict-test-42",
        "abc123",
        "[verdict] Regression",
        "Regression test",
        {
            "tests/test_cart.py":
                "def test_cart():\n    assert 2 + 2 == 4\n"
        }
    )

    assert result == "mock-draft-url"
    assert repo.create_pull.call_args.kwargs["draft"] is True
    assert repo.create_pull.call_args.kwargs["base"] == "feature/cart"


def test_ci_archive():
    import io
    import zipfile
    from verdict.github.logs import parse_log_archive

    buffer = io.BytesIO()
    secret = "synthetic-secret-value"

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "build.txt",
            "FAIL tests/cart.test.js\n"
            f"export API_KEY={secret}\n"
            "Process completed with exit code 1\n"
        )

    result = parse_log_archive(buffer.getvalue())

    assert result["parsed"]["exit_code"] == 1
    assert secret not in str(result)


def test_ci_download_token_isolation(monkeypatch):
    import io
    import zipfile
    import httpx

    from verdict.github.download import download_ci_logs

    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "build.txt",
            "Process completed with exit code 1\n"
        )

    requests = []

    def handler(request):
        requests.append(request)

        if request.url.host == "api.github.com":
            return httpx.Response(
                302,
                headers={
                    "Location":
                        "https://logs.blob.core.windows.net/test.zip"
                }
            )

        return httpx.Response(
            200, content=buffer.getvalue()
        )

    real_client = httpx.Client

    monkeypatch.setattr(
        "verdict.github.download.httpx.Client",
        lambda **kw: real_client(
            transport=httpx.MockTransport(handler),
            **kw
        )
    )

    result = download_ci_logs(
        "owner/shopcart", 123,
        token="synthetic-test-token"
    )

    assert result["parsed"]["exit_code"] == 1
    assert len(requests) == 2
    assert "authorization" in requests[0].headers
    assert "authorization" not in requests[1].headers


def test_remote_stop_blocks_publishing(client, case):
    policy = VerdictPolicy(case)
    publisher = GitHubPublisher(client, policy, live=True)

    issue = client.repo.get_issue.return_value
    issue.get_labels.return_value = []
    client.repo.get_issues.return_value = []

    assert not policy.kill_switch_active(case.case_id)

    label = MagicMock()
    label.name = "verdict-stop"
    issue.get_labels.return_value = [label]

    assert policy.kill_switch_active(case.case_id)

    with pytest.raises(PermissionError):
        publisher.add_labels(case, ["verdict:risk-high"])

    issue.add_to_labels.assert_not_called()


def test_remote_stop_api_failure(client, case):
    policy = VerdictPolicy(case)
    publisher = GitHubPublisher(client, policy, live=True)

    client.repo.get_issue.side_effect = RuntimeError(
        "GitHub unavailable"
    )

    assert policy.kill_switch_active(case.case_id)

    with pytest.raises(PermissionError):
        publisher.add_labels(case, ["verdict:risk-high"])


def _draft_repo(client, existing=()):
    from github import GithubException
    repo = client.repo
    repo.default_branch = "main"
    repo.get_commit.return_value.sha = "abc123"

    def contents(path, ref=None):
        if path in existing:
            item = MagicMock()
            item.sha = "blob-" + path
            return item
        raise GithubException(404, {"message": "Not Found"}, {})
    repo.get_contents.side_effect = contents
    repo.create_pull.return_value.html_url = "mock-draft-url"
    return repo


def test_verified_fix_updates_existing_source_file(client, case):
    """Fix-it on GitHub: the fixed source file already exists; it may be updated only when the runner lists it."""
    repo = _draft_repo(client, existing={"calc.py"})
    original = repo.get_pull.return_value
    original.head.repo.full_name = "owner/shopcart"
    original.head.ref = "feature/cart"
    original.head.sha = "abc123"
    publisher = GitHubPublisher(client, VerdictPolicy(case), live=True)
    fix = {"evidence_id": "E9", "kind": "verify_fix", "paths": ["calc.py"]}
    files = {"calc.py": "def average(xs):\n    return 0.0\n", "tests/test_verdict_fix.py": "def test_x():\n    assert True\n"}
    publisher.policy.case = case
    from verdict.policy import VerdictPolicy as P
    publisher.policy = P(case)
    # the real gate re-check runs inside the publisher (no stub): without the fix facts it must refuse calc.py
    branch = f"agent/verdict-{case.case_id}"
    with pytest.raises(PermissionError):
        publisher.open_draft_pr(case, branch, "abc123", "[verdict] fix", "b", files)
    with pytest.raises(PermissionError):      # listing the file as an update is not enough without a verified fix
        publisher.open_draft_pr(case, branch, "abc123", "[verdict] fix", "b", files, update_paths=["calc.py"])
    assert publisher.open_draft_pr(case, branch, "abc123", "[verdict] fix", "b", files,
                                   update_paths=["calc.py"], fix=fix) == "mock-draft-url"
    assert repo.update_file.call_args.kwargs["sha"] == "blob-calc.py"
    assert repo.create_file.call_args.kwargs["path"] == "tests/test_verdict_fix.py"


def test_build_failure_on_main_opens_draft_against_the_branch(client):
    """CI failed on a push to main (no PR): the verified fix becomes a draft PR into main, and the report an issue."""
    case = Case(case_id="build-7", type=CaseType.BUILD_FAILURE, source=CaseSource.GITHUB, repo="owner/shopcart",
                head_ref="abc123", meta={"branch": "main"})
    repo = _draft_repo(client, existing={"calc.py"})
    publisher = GitHubPublisher(client, VerdictPolicy(case), live=True)     # real gate re-check, no stub
    url = publisher.open_draft_pr(case, "agent/verdict-build-7", "abc123", "[verdict] verified fix", "b",
                                  {"calc.py": "x = 1\n"}, update_paths=["calc.py"],
                                  fix={"evidence_id": "E3", "kind": "verify_patch", "paths": ["calc.py"]})
    assert url == "mock-draft-url" and repo.create_pull.call_args.kwargs["base"] == "main"
    assert VerdictPolicy(case).check_output("open_issue", {"title": "[verdict] build-7", "body": "b"}).allowed
    on_pr = case.model_copy(update={"pr_number": 3})
    assert not VerdictPolicy(on_pr).check_output("open_issue", {"title": "[verdict] build-7", "body": "b"}).allowed
    repo.create_issue.return_value.number = 77
    repo.create_issue.return_value.html_url = "issue-url"
    publisher.open_issue(case, "[verdict] build-7", "body")
    assert case.issue_number == 77              # labels go to the issue Verdict just opened


def test_docs_draft_passes_the_real_gate_recheck(client):
    """A maintainer's docs request: the docs file may be updated through the publisher's own gate re-check."""
    case = Case(case_id="issue-9", type=CaseType.ISSUE, source=CaseSource.GITHUB, repo="owner/shopcart",
                head_ref="abc123", issue_number=9)
    repo = _draft_repo(client, existing={"docs/setup.md"})
    publisher = GitHubPublisher(client, VerdictPolicy(case), live=True)
    files = {"docs/setup.md": "# Setup\n\nRun `pip install -e .`\n"}
    url = publisher.open_draft_pr(case, "agent/verdict-issue-9", "abc123", "[verdict] docs", "b", files,
                                  update_paths=["docs/setup.md"], docs_only=True)
    assert url == "mock-draft-url" and repo.update_file.call_args.kwargs["path"] == "docs/setup.md"
    with pytest.raises(PermissionError):      # a source file is not a docs change
        publisher.open_draft_pr(case, "agent/verdict-issue-9", "abc123", "[verdict] docs", "b",
                                {"calc.py": "x = 1\n"}, update_paths=["calc.py"], docs_only=True)


def test_pr_is_compared_with_its_merge_base(tmp_path):
    """main moved on after the PR branched: Verdict compares with the branch point, like GitHub's diff."""
    import subprocess
    from verdict.cli import _use_merge_base
    g = lambda *a: subprocess.run(["git", "-C", str(tmp_path), *a], check=True, capture_output=True, text=True).stdout.strip()
    g("init", "-q", "-b", "main"); g("config", "user.email", "t@t"); g("config", "user.name", "t")
    (tmp_path / "a.py").write_text("x = 1\n"); g("add", "."); g("commit", "-qm", "one")
    fork = g("rev-parse", "HEAD")
    g("checkout", "-qb", "feature"); (tmp_path / "a.py").write_text("x = 2\n"); g("commit", "-qam", "pr")
    head = g("rev-parse", "HEAD")
    g("checkout", "-q", "main"); (tmp_path / "ci.yml").write_text("on: push\n"); g("add", "."); g("commit", "-qm", "main moves")
    tip = g("rev-parse", "HEAD")
    case = Case(case_id="pr-1", type=CaseType.PR, source=CaseSource.GITHUB, repo="o/r", base_ref=tip, head_ref=head, pr_number=1)
    _use_merge_base(case, str(tmp_path))
    assert case.base_ref == fork and case.meta["base_branch_sha"] == tip
