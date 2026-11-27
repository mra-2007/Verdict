"""Bounded GitHub Actions log downloads."""

import os
from urllib.parse import urlsplit

import httpx

from .logs import MAX_ARCHIVE_BYTES, parse_log_archive


def download_ci_logs(repo_name, run_id, token=None):
    token = token or os.getenv("GITHUB_TOKEN")

    if not token:
        raise ValueError("GitHub token is not configured")

    if type(run_id) is not int or run_id < 1:
        raise ValueError("Invalid workflow run ID")

    import re

    if not re.fullmatch(
        r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
        repo_name
    ):
        raise ValueError("Invalid repository")

    url = (
        f"https://api.github.com/repos/"
        f"{repo_name}/actions/runs/{run_id}/logs"
    )

    with httpx.Client(
        timeout=30,
        follow_redirects=False,
        trust_env=False
    ) as client:

        response = client.get(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            }
        )

        if response.status_code != 302:
            raise RuntimeError(
                f"GitHub log request failed: {response.status_code}"
            )

        location = response.headers.get("Location", "")
        target = urlsplit(location)
        host = target.hostname or ""

        allowed_host = (
            host.endswith(".blob.core.windows.net")
            or host.endswith(".actions.githubusercontent.com")
        )

        if (
            target.scheme != "https"
            or not allowed_host
            or target.username is not None
            or target.password is not None
            or target.port not in (None, 443)
        ):
            raise PermissionError("Untrusted log download URL")

        with client.stream("GET", location) as download:
            if download.status_code != 200:
                raise RuntimeError(
                    f"Log download failed: {download.status_code}"
                )

            data = bytearray()

            for chunk in download.iter_bytes():
                data.extend(chunk)

                if len(data) > MAX_ARCHIVE_BYTES:
                    raise ValueError("Archive exceeds size limit")

    return parse_log_archive(bytes(data))
