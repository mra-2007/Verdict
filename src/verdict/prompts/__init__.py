"""Prompt files for every AI role. Edit the .md files to tune behaviour; never hard-code steps in code."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

_DIR = Path(__file__).parent


@lru_cache(maxsize=None)
def load(name: str) -> str:
    return (_DIR / f"{name}.md").read_text(encoding="utf-8").strip()


def system_prompt(role: str, tool_docs: str) -> str:
    return "\n\n".join([load(role), load("safety"), "TOOLS YOU MAY USE:\n" + tool_docs, load("action_format")])
