"""Sandboxes that run commands for the Judge.

LocalSandbox  - subprocess with a *rebuilt* environment (no inherited secrets).
                Used for our own trusted demo repos and tests.
DockerSandbox - PR code in a container: no secrets, `--network none` for tests,
                registry-only network for installs, package scripts disabled.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field

SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP")


@dataclass
class RunResult:
    exit_code: int
    output: str
    duration_s: float
    timed_out: bool = False
    command: str = ""


@dataclass
class LocalSandbox:
    timeout_s: int = 120
    extra_env: dict[str, str] = field(default_factory=dict)

    def clean_env(self, env: dict[str, str] | None = None) -> dict[str, str]:
        base = {k: os.environ[k] for k in SAFE_ENV_KEYS if k in os.environ}
        base.setdefault("LANG", "C.UTF-8")
        base["PYTHONDONTWRITEBYTECODE"] = "1"
        base["HOME"] = tempfile.gettempdir()
        base["CI"] = "true"
        base.update(self.extra_env)
        if env:
            base.update(env)
        return base

    def run(self, cmd: list[str], cwd: str, env: dict[str, str] | None = None,
            timeout_s: int | None = None, network: bool = False) -> RunResult:
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=cwd, env=self.clean_env(env), capture_output=True,
                                  text=True, errors="replace", timeout=timeout_s or self.timeout_s)
            out = (proc.stdout or "") + (proc.stderr or "")
            return RunResult(proc.returncode, out, time.monotonic() - start, False, " ".join(cmd))
        except subprocess.TimeoutExpired as exc:
            out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
            return RunResult(124, out + "\n[verdict] TIMEOUT", time.monotonic() - start, True, " ".join(cmd))
        except FileNotFoundError as exc:
            return RunResult(127, f"[verdict] command not found: {exc}", time.monotonic() - start, False, " ".join(cmd))


@dataclass
class DockerSandbox:
    """Runs commands inside a throwaway container. Secrets are never passed in."""
    image: str = "python:3.12-slim"
    timeout_s: int = 120
    memory: str = "1g"
    cpus: str = "2"
    extra_env: dict[str, str] = field(default_factory=dict)

    @staticmethod
    def available() -> bool:
        """True only if the docker CLI exists AND the daemon answers."""
        if shutil.which("docker") is None:
            return False
        try:
            return subprocess.run(["docker", "info"], capture_output=True, timeout=15).returncode == 0
        except (subprocess.TimeoutExpired, OSError):
            return False

    def run(self, cmd: list[str], cwd: str, env: dict[str, str] | None = None,
            timeout_s: int | None = None, network: bool = False) -> RunResult:
        envs = {"CI": "true", "PYTHONDONTWRITEBYTECODE": "1", **self.extra_env, **(env or {})}
        docker_cmd = ["docker", "run", "--rm", "--memory", self.memory, "--cpus", self.cpus,
                      "--network", "bridge" if network else "none",
                      "-v", f"{os.path.abspath(cwd)}:/w", "-w", "/w"]
        for k, v in envs.items():
            docker_cmd += ["-e", f"{k}={v}"]
        docker_cmd += [self.image, *cmd]
        start = time.monotonic()
        try:
            proc = subprocess.run(docker_cmd, capture_output=True, text=True, errors="replace",
                                  timeout=timeout_s or self.timeout_s)
            return RunResult(proc.returncode, (proc.stdout or "") + (proc.stderr or ""),
                             time.monotonic() - start, False, " ".join(cmd))
        except subprocess.TimeoutExpired:
            return RunResult(124, "[verdict] TIMEOUT", time.monotonic() - start, True, " ".join(cmd))
