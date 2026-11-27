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
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

POLL_S = 0.2


def _watch(proc: subprocess.Popen, timeout_s: int, stop_check: Optional[Callable[[], bool]],
           on_stop: Optional[Callable[[], None]] = None) -> tuple[str, bool, bool]:
    """Wait for a process while polling the kill switch. Returns (output, timed_out, stopped)."""
    start = time.monotonic()
    chunks: list[str] = []
    while True:
        try:
            out, _ = proc.communicate(timeout=POLL_S)
            chunks.append(out or "")
            return "".join(chunks), False, False
        except subprocess.TimeoutExpired:
            pass
        if stop_check is not None and stop_check():
            if on_stop:
                on_stop()
            proc.kill()
            out, _ = proc.communicate()
            return (out or "") + "\n[verdict] STOPPED by kill switch", False, True
        if time.monotonic() - start > timeout_s:
            proc.kill()
            out, _ = proc.communicate()
            return (out or "") + "\n[verdict] TIMEOUT", True, False

SAFE_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "SYSTEMROOT", "COMSPEC", "PATHEXT", "TEMP", "TMP")


@dataclass
class RunResult:
    exit_code: int
    output: str
    duration_s: float
    timed_out: bool = False
    command: str = ""
    stopped: bool = False


@dataclass
class LocalSandbox:
    timeout_s: int = 120
    extra_env: dict[str, str] = field(default_factory=dict)
    stop_check: Optional[Callable[[], bool]] = None   # kill switch: polled while a command runs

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
        if self.stop_check is not None and self.stop_check():
            return RunResult(130, "[verdict] STOPPED by kill switch", 0.0, False, " ".join(cmd), stopped=True)
        try:
            proc = subprocess.Popen(cmd, cwd=cwd, env=self.clean_env(env), stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors="replace")
            out, timed_out, stopped = _watch(proc, timeout_s or self.timeout_s, self.stop_check)
            code = 130 if stopped else 124 if timed_out else proc.returncode
            return RunResult(code, out, time.monotonic() - start, timed_out, " ".join(cmd), stopped=stopped)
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
    stop_check: Optional[Callable[[], bool]] = None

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
        name = f"verdict-{uuid.uuid4().hex[:12]}"
        docker_cmd = ["docker", "run", "--rm", "--name", name, "--memory", self.memory, "--cpus", self.cpus,
                      "--network", "bridge" if network else "none",
                      "-v", f"{os.path.abspath(cwd)}:/w", "-w", "/w"]
        for k, v in envs.items():
            docker_cmd += ["-e", f"{k}={v}"]
        docker_cmd += [self.image, *cmd]
        start = time.monotonic()
        if self.stop_check is not None and self.stop_check():
            return RunResult(130, "[verdict] STOPPED by kill switch", 0.0, False, " ".join(cmd), stopped=True)
        kill = lambda: subprocess.run(["docker", "kill", name], capture_output=True, timeout=15)
        proc = subprocess.Popen(docker_cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                errors="replace")
        out, timed_out, stopped = _watch(proc, timeout_s or self.timeout_s, self.stop_check, on_stop=kill)
        if timed_out:
            kill()
        code = 130 if stopped else 124 if timed_out else proc.returncode
        return RunResult(code, out, time.monotonic() - start, timed_out, " ".join(cmd), stopped=stopped)
