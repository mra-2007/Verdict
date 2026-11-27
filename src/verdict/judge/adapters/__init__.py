"""Language adapters. Python is built here; JS/TS + auto-detect are added by the teammate (js.py)."""
from __future__ import annotations

from .base import LanguageAdapter, Mutant, TestRun
from .python import PythonAdapter

_REGISTRY: dict[str, type] = {"python": PythonAdapter}


def register(name: str, cls: type) -> None:
    _REGISTRY[name] = cls


def get_adapter(language: str | None, repo_path: str | None = None) -> LanguageAdapter:
    if language and language in _REGISTRY:
        return _REGISTRY[language]()
    if repo_path:
        for cls in _REGISTRY.values():
            adapter = cls()
            if adapter.detect(repo_path):
                return adapter
    return PythonAdapter()


try:  # teammate's adapter registers itself if present
    from . import js  # noqa: F401
except Exception:  # pragma: no cover
    pass

__all__ = ["LanguageAdapter", "Mutant", "TestRun", "PythonAdapter", "get_adapter", "register"]
