"""Safe processing of GitHub Actions log archives."""

import io
import zipfile

from ..agents.untrusted import clean
from ..judge.logparse import parse_ci_log


MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_TEXT_BYTES = 5 * 1024 * 1024
MAX_FILES = 200


def parse_log_archive(data):
    if not isinstance(data, bytes):
        raise TypeError("Expected archive bytes")

    if len(data) > MAX_ARCHIVE_BYTES:
        raise ValueError("Archive exceeds size limit")

    chunks = []
    total = 0

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()

        if len(entries) > MAX_FILES:
            raise ValueError("Too many archive entries")

        for item in entries:
            if item.is_dir():
                continue

            if not item.filename.lower().endswith(".txt"):
                continue

            if total + item.file_size > MAX_TEXT_BYTES:
                raise ValueError("Expanded logs exceed size limit")

            with archive.open(item) as stream:
                content = stream.read(MAX_TEXT_BYTES - total + 1)

            total += len(content)

            if total > MAX_TEXT_BYTES:
                raise ValueError("Expanded logs exceed size limit")

            text = content.decode("utf-8", errors="replace")

            chunks.append(text)

    log = "\n".join(chunks)

    return {
        "parsed": parse_ci_log(log),
        "log": clean(log, 30000),
        "files_processed": len(chunks),
    }
