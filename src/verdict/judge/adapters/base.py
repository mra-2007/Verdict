"""Language adapter contract (see 02_INTERFACES.md section 4).

An adapter tells the Judge how to install, run and read tests for one language,
and how to make small deliberate bugs (mutants) on given lines.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class TestRun:
    status: str                      # "pass" | "fail" | "error"
    exit_code: int
    ran: int = 0
    passed: int = 0
    failed: int = 0
    errors: int = 0
    tests: dict[str, str] = field(default_factory=dict)          # test id -> pass/fail/error/skip
    failure_messages: dict[str, str] = field(default_factory=dict)
    output: str = ""
    duration_s: float = 0.0
    timed_out: bool = False
    command: str = ""


@dataclass
class Mutant:
    file: str
    line: int
    col_start: int
    col_end: int
    original: str
    replacement: str

    def label(self) -> str:
        return f"{self.file}:{self.line} `{self.original}` -> `{self.replacement}`"


class LanguageAdapter(Protocol):
    name: str
    probe_dir: str

    def detect(self, repo_path: str) -> bool: ...
    def install_cmd(self, repo_path: str) -> list[str] | None: ...
    def test_cmd(self, selector: str | None, report_path: str) -> list[str]: ...
    def parse(self, exit_code: int, output: str, report_path: str) -> TestRun: ...
    def is_test_file(self, path: str) -> bool: ...
    def probe_filename(self, probe_id: str) -> str: ...
    def mutants(self, source: str, file: str, lines: list[int], limit: int) -> list[Mutant]: ...
    def public_api(self, repo_path: str) -> dict[str, str]: ...
