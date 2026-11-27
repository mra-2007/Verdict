import os
import sys

import pytest

from verdict.judge import DockerSandbox, Judge, LocalSandbox


def test_local_sandbox_does_not_leak_secrets(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "should-never-appear")
    res = LocalSandbox().run([sys.executable, "-c", "import os; print(sorted(os.environ))"], cwd=str(tmp_path))
    assert "GEMINI_API_KEY" not in res.output and res.exit_code == 0


def test_local_sandbox_timeout(tmp_path):
    res = LocalSandbox(timeout_s=1).run([sys.executable, "-c", "import time; time.sleep(5)"], cwd=str(tmp_path))
    assert res.timed_out


def test_docker_command_has_no_network_and_no_secrets(monkeypatch, tmp_path):
    captured = {}

    class FakePopen:
        def __init__(self, cmd, **kw):
            captured["cmd"] = cmd
            self.returncode = 0

        def communicate(self, timeout=None):
            return "", None
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_secretsecret")
    monkeypatch.setattr("verdict.judge.sandbox.subprocess.Popen", FakePopen)
    DockerSandbox().run(["python", "-m", "pytest"], cwd=str(tmp_path))
    cmd = " ".join(captured["cmd"])
    assert "--network none" in cmd and "ghp_" not in cmd and "GITHUB_TOKEN" not in cmd


@pytest.mark.skipif(not DockerSandbox.available(), reason="Docker daemon not available")
def test_judge_in_docker(mini_repo):
    repo, s = mini_repo
    j = Judge(repo, sandbox=DockerSandbox())
    ev = j.compare_before_after("tests/test_calc.py::test_average_empty", s["c1"], s["c3"])
    assert ev.result["transition"] == "pass->fail"
