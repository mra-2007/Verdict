"""Big-repo navigator (code; optional embeddings): find the right code in a 10,000-file repository.

- Symbol index for many languages: Python through the AST; JavaScript/TypeScript, Go, Java, Kotlin, C#, Rust,
  Ruby and PHP through simple declaration patterns. Each symbol keeps its file, line, signature and nearby words.
- BM25 ranking (the classic search-engine formula) over identifier words (camelCase and snake_case are split),
  boosted for files the change touches and for functions that many others call (PageRank from the code graph).
- Optional semantic re-ranking with a code-embedding model (NVIDIA nv-embedcode, free on the same key): the
  top BM25 hits are re-ordered by meaning, so "where is the discount applied" finds `apply_coupon`.
- A compact repo map (most important files and their main symbols) for the agents' context on big repositories.
- The index is cached on disk per commit, so the second run on the same commit is instant.
Results are leads for the agents (where to look), never facts.
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import re
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".tox", ".verdict", "target",
             "site-packages", ".next", "vendor", ".idea", ".vscode", "coverage", ".verdict_shadow", ".verdict_solver"}
MAX_FILES = 10000
MAX_FILE_BYTES = 400_000
MAX_SYMBOLS = 100000
LANG_BY_EXT = {".py": "python", ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
               ".ts": "typescript", ".tsx": "typescript", ".go": "go", ".java": "java", ".kt": "kotlin",
               ".cs": "csharp", ".rs": "rust", ".rb": "ruby", ".php": "php"}
PATTERNS = {
    "javascript": [r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(",
                   r"^\s*(?:export\s+)?(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:function\b|\([^)]*\)\s*=>|[A-Za-z_$][\w$]*\s*=>)",
                   r"^\s*(?:export\s+)?(?:default\s+)?class\s+([A-Za-z_$][\w$]*)",
                   r"^\s{2,}(?:static\s+)?(?:async\s+)?([A-Za-z_$][\w$]*)\s*\([^)]*\)\s*\{"],
    "go": [r"^func\s+(?:\([^)]*\)\s*)?([A-Za-z_]\w*)\s*\(", r"^type\s+([A-Za-z_]\w*)\s+(?:struct|interface)"],
    "java": [r"^\s*(?:public|private|protected|static|final|abstract|synchronized|\s)+[\w<>\[\],\s]+\s+([a-zA-Z_]\w*)\s*\([^;]*$",
             r"^\s*(?:public|private|protected|abstract|final|\s)*(?:class|interface|enum|record)\s+([A-Za-z_]\w*)"],
    "kotlin": [r"^\s*(?:\w+\s+)*fun\s+(?:<[^>]+>\s*)?(?:[\w.]+\.)?([A-Za-z_]\w*)\s*\(",
               r"^\s*(?:\w+\s+)*(?:class|interface|object)\s+([A-Za-z_]\w*)"],
    "csharp": [r"^\s*(?:public|private|protected|internal|static|virtual|override|async|sealed|\s)+[\w<>\[\],?\s]+\s+([A-Za-z_]\w*)\s*\(",
               r"^\s*(?:public|private|protected|internal|static|sealed|abstract|partial|\s)*(?:class|interface|struct|record)\s+([A-Za-z_]\w*)"],
    "rust": [r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?(?:unsafe\s+)?fn\s+([A-Za-z_]\w*)",
             r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:struct|enum|trait)\s+([A-Za-z_]\w*)"],
    "ruby": [r"^\s*def\s+(?:self\.)?([A-Za-z_]\w*[?!]?)", r"^\s*(?:class|module)\s+([A-Z]\w*)"],
    "php": [r"^\s*(?:public|private|protected|static|final|abstract|\s)*function\s+&?\s*([A-Za-z_]\w*)\s*\(",
            r"^\s*(?:abstract\s+|final\s+)?(?:class|interface|trait)\s+([A-Za-z_]\w*)"],
}
PATTERNS["typescript"] = PATTERNS["javascript"] + [r"^\s*(?:export\s+)?(?:interface|type|enum)\s+([A-Za-z_$][\w$]*)"]
_COMPILED = {k: [re.compile(p) for p in v] for k, v in PATTERNS.items()}
_KEYWORDS = {"if", "for", "while", "switch", "catch", "return", "function", "new", "else", "do", "try", "super", "constructor"}
STOP = {"the", "a", "an", "of", "to", "in", "is", "it", "and", "or", "for", "on", "where", "what", "which", "how", "does",
        "do", "self", "this", "return", "def", "function", "const", "let", "var", "none", "null", "true", "false", "with",
        "from", "import", "be", "are", "that", "by", "as", "at", "get", "set"}
_SPLIT = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def words(text: str) -> list[str]:
    """Identifier-aware tokens: 'applyCoupon_v2' -> ['apply', 'coupon', 'v', '2']."""
    out = []
    for raw in re.findall(r"[A-Za-z_][A-Za-z0-9_]*|\d+", str(text)):
        for w in _SPLIT.findall(raw.replace("_", " ")) or [raw]:
            w = w.lower()
            if len(w) > 1 and w not in STOP:
                out.append(w)
    return out


@dataclass
class Symbol:
    name: str
    kind: str
    file: str
    line: int
    lang: str
    signature: str
    text: str            # words used for search (signature, docstring, nearby identifiers)


@dataclass
class Index:
    symbols: list[Symbol] = field(default_factory=list)
    files: int = 0
    langs: dict[str, int] = field(default_factory=dict)
    df: dict[str, int] = field(default_factory=dict)
    tf: list[dict[str, int]] = field(default_factory=list)
    lengths: list[int] = field(default_factory=list)
    avg_len: float = 1.0
    rank: dict[str, float] = field(default_factory=dict)       # optional PageRank by "file::name"
    _embeds: dict[int, list[float]] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------------ search
    def bm25(self, query: str, k: int = 8, boost_files: set[str] | None = None) -> list[tuple[int, float]]:
        q = words(query)
        if not q or not self.symbols:
            return []
        n = len(self.symbols)
        scores: dict[int, float] = defaultdict(float)
        postings = self._postings()
        for w in set(q):
            df = self.df.get(w, 0)
            if not df:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i in postings.get(w, ()):
                tf = self.tf[i][w]
                norm = tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * self.lengths[i] / self.avg_len))
                scores[i] += idf * norm
        wants_tests = any(w.startswith("test") for w in q)
        for i in list(scores):
            s = self.symbols[i]
            if not wants_tests and _testish(s.file):
                scores[i] *= 0.5          # source code first, unless the question is about tests
            if boost_files and s.file in boost_files:
                scores[i] *= 1.5
            r = self.rank.get(f"{s.file}::{s.name}")
            if r:
                scores[i] *= 1 + min(0.5, r * 20)
        return sorted(scores.items(), key=lambda kv: -kv[1])[:k]

    def _postings(self) -> dict[str, list[int]]:
        if not hasattr(self, "_post"):
            post: dict[str, list[int]] = defaultdict(list)
            for i, tf in enumerate(self.tf):
                for w in tf:
                    post[w].append(i)
            self._post = post
        return self._post

    def search(self, query: str, k: int = 8, embed=None, boost_files: set[str] | None = None) -> dict:
        """BM25 first; if `embed(texts, input_type)` is given, re-rank the top 40 by meaning."""
        hits = self.bm25(query, k=40 if embed else k, boost_files=boost_files)
        mode = "bm25"
        if embed and hits:
            try:
                need = [i for i, _ in hits if i not in self._embeds]
                if need:
                    vecs = embed([self._doc(i) for i in need], "passage")
                    self._embeds.update(dict(zip(need, vecs)))
                qv = embed([query], "query")[0]
                top = max(s for _, s in hits) or 1.0
                hits = sorted(((i, 0.4 * s / top + 0.6 * _cos(qv, self._embeds[i])) for i, s in hits),
                              key=lambda kv: -kv[1])
                mode = "bm25+embeddings"
            except Exception as exc:          # embeddings are optional: fall back to BM25
                mode = f"bm25 (embeddings unavailable: {str(exc)[:80]})"
        out = []
        for i, score in hits[:k]:
            s = self.symbols[i]
            out.append({"symbol": s.name, "kind": s.kind, "file": s.file, "line": s.line, "lang": s.lang,
                        "signature": s.signature[:160], "score": round(score, 3)})
        return {"query": query, "mode": mode, "results": out, "symbols_indexed": len(self.symbols), "files": self.files}

    def _doc(self, i: int) -> str:
        s = self.symbols[i]
        return f"{s.file} {s.kind} {s.name}\n{s.signature}\n{s.text[:600]}"

    def repo_map(self, changed_files: list[str] | None = None, max_chars: int = 1800) -> str:
        """Most important files (changed first, then by symbol importance) with their main symbols."""
        by_file: dict[str, list[Symbol]] = defaultdict(list)
        for s in self.symbols:
            by_file[s.file].append(s)

        def weight(f: str) -> float:
            return sum(self.rank.get(f"{f}::{s.name}", 0.0) for s in by_file[f]) * 100 + len(by_file[f]) * 0.01
        order = [f for f in (changed_files or []) if f in by_file]
        order += sorted((f for f in by_file if f not in order and not _testish(f)), key=weight, reverse=True)
        lines, size = [], 0
        for f in order:
            syms = sorted(by_file[f], key=lambda s: -self.rank.get(f"{s.file}::{s.name}", 0.0))[:6]
            line = f"{f}: " + ", ".join(s.name.split(".")[-1] for s in syms)
            if size + len(line) > max_chars:
                break
            lines.append(line)
            size += len(line) + 1
        langs = ", ".join(f"{k} {v}" for k, v in sorted(self.langs.items(), key=lambda kv: -kv[1]))
        return (f"REPO MAP (code; {self.files} source files: {langs}; {len(self.symbols)} symbols; leads, not facts):\n"
                + "\n".join(lines))


def _testish(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1].lower()
    return ("/test" in "/" + rel.lower() and ("/tests/" in "/" + rel.lower() or "/test/" in "/" + rel.lower())) or \
        base.startswith("test_") or base.endswith(("_test.py", ".test.js", ".test.ts", ".spec.ts", ".spec.js", "_test.go"))


def _cos(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _python_symbols(rel: str, text: str) -> list[Symbol]:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")      # third-party code with old escape sequences
            tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    module = rel[:-3].replace("/", ".").removesuffix(".__init__")
    out: list[Symbol] = []
    lines = text.splitlines()

    def visit(node, prefix: str):
        for child in getattr(node, "body", []):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = f"{prefix}{child.name}"
                kind = "class" if isinstance(child, ast.ClassDef) else ("method" if prefix != f"{module}." else "function")
                sig = lines[child.lineno - 1].strip() if child.lineno - 1 < len(lines) else child.name
                doc = ast.get_docstring(child) or ""
                end = getattr(child, "end_lineno", child.lineno) or child.lineno
                body = " ".join(lines[child.lineno:min(end, child.lineno + 25)])
                out.append(Symbol(name, kind, rel, child.lineno, "python", sig, f"{sig} {doc} {body}"))
                if isinstance(child, ast.ClassDef):
                    visit(child, f"{name}.")
    visit(tree, f"{module}.")
    return out


def _pattern_symbols(rel: str, text: str, lang: str) -> list[Symbol]:
    out: list[Symbol] = []
    lines = text.splitlines()
    for n, line in enumerate(lines, 1):
        if len(line) > 400:
            continue
        for pat in _COMPILED.get(lang, []):
            m = pat.match(line)
            if m and m.group(1) not in _KEYWORDS:
                near = " ".join(lines[max(0, n - 3):n + 12])
                kind = "class" if re.search(r"\b(class|interface|struct|enum|trait|type|record|object|module)\b",
                                            line[:m.start(1)]) else "function"
                out.append(Symbol(m.group(1), kind, rel, n, lang, line.strip(), f"{line} {near}"))
                break
    return out


def build(repo_path: str, rank: dict[str, float] | None = None) -> Index:
    idx = Index(rank=dict(rank or {}))
    langs: Counter = Counter()
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".verdict"))
        for f in sorted(files):
            lang = LANG_BY_EXT.get(os.path.splitext(f)[1].lower())
            if not lang:
                continue
            path = os.path.join(root, f)
            rel = os.path.relpath(path, repo_path).replace(os.sep, "/")
            try:
                if os.path.getsize(path) > MAX_FILE_BYTES:
                    continue
                with open(path, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            idx.files += 1
            langs[lang] += 1
            syms = _python_symbols(rel, text) if lang == "python" else _pattern_symbols(rel, text, lang)
            idx.symbols.extend(syms)
            if idx.files >= MAX_FILES or len(idx.symbols) >= MAX_SYMBOLS:
                break
        if idx.files >= MAX_FILES or len(idx.symbols) >= MAX_SYMBOLS:
            break
    idx.langs = dict(langs)
    _finish(idx)
    return idx


def _finish(idx: Index) -> None:
    df: Counter = Counter()
    idx.tf, idx.lengths = [], []
    for s in idx.symbols:
        toks = words(s.name) * 3 + words(s.file) * 2 + words(s.text)
        tf = Counter(toks)
        idx.tf.append(dict(tf))
        idx.lengths.append(len(toks) or 1)
        df.update(tf.keys())
    idx.df = dict(df)
    idx.avg_len = (sum(idx.lengths) / len(idx.lengths)) if idx.lengths else 1.0


# ------------------------------------------------------------------ disk cache (per commit)
def cache_path(cache_dir: str, repo_key: str, sha: str) -> str:
    h = hashlib.sha256(f"{repo_key}:{sha}".encode()).hexdigest()[:24]
    return os.path.join(cache_dir, f"navindex-{h}.json")


def save(idx: Index, path: str) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    data = {"files": idx.files, "langs": idx.langs, "rank": idx.rank,
            "symbols": [[s.name, s.kind, s.file, s.line, s.lang, s.signature, s.text[:800]] for s in idx.symbols]}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


def load(path: str) -> Index | None:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    idx = Index(symbols=[Symbol(*row) for row in data.get("symbols", [])], files=data.get("files", 0),
                langs=data.get("langs", {}), rank=data.get("rank", {}))
    _finish(idx)
    return idx
