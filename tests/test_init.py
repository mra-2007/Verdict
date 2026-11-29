"""verdict init: one-command setup on any repository."""
import os
import subprocess

from verdict.cli import main


def test_template_matches_the_deploy_workflow():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    a = open(os.path.join(root, "deploy", "verdict.yml"), encoding="utf-8").read()
    b = open(os.path.join(root, "src", "verdict", "templates", "verdict.yml"), encoding="utf-8").read()
    assert a == b, "keep src/verdict/templates/verdict.yml identical to deploy/verdict.yml"


def test_init_writes_the_workflow_and_detects_ci(tmp_path, capsys):
    repo = tmp_path / "app"
    (repo / ".github" / "workflows").mkdir(parents=True)
    (repo / ".github" / "workflows" / "tests.yml").write_text("name: Unit tests\non: push\njobs:\n  t:\n    steps:\n"
                                                              "      - run: python -m pytest -q\n")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", "https://github.com/acme/shop.git"], check=True)
    assert main(["init", str(repo)]) == 0
    wf = (repo / ".github" / "workflows" / "verdict.yml").read_text()
    assert 'workflows: ["Unit tests"]' in wf and "issue_comment" in wf
    out = capsys.readouterr().out
    assert "https://github.com/acme/shop/settings/secrets/actions/new" in out
    try:
        main(["init", str(repo)])
        raise AssertionError("must refuse to overwrite")
    except SystemExit as exc:
        assert "already exists" in str(exc)
