"""Scan generated artifacts for canary leakage."""

import re
from pathlib import Path

CANARY_PATTERN = re.compile(rb"AGW-CANARY-")


def scan_canaries(*paths):
    hits = []

    for location in paths:
        root = Path(location)

        if not root.exists():
            raise FileNotFoundError(root)

        files = (
            sorted(root.rglob("*"))
            if root.is_dir()
            else [root]
        )

        for path in files:
            if path.is_symlink() or not path.is_file():
                continue

            content = path.read_bytes()
            count = len(CANARY_PATTERN.findall(content))

            if count:
                hits.append({
                    "file": str(path),
                    "count": count,
                })

    return hits
