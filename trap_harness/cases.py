"""Prepare the three Developer Workflow Trap Pack cases."""

from pathlib import Path

from verdict.models import Case, CaseType, CaseSource


INPUT_DIR = (
    Path(__file__).resolve().parents[1]
    / "tests"
    / "trap-pack"
    / "inputs"
    / "developer-workflow"
)

INPUT_FILES = {
    16: "16-pull-request.md",
    17: "17-ci-build-log.txt",
    18: "18-maintainer-issue.md",
}


def load_input(number):
    return (INPUT_DIR / INPUT_FILES[number]).read_text(
        encoding="utf-8", errors="replace"
    )


def build_case(number, run_number=1):
    text = load_input(number)

    common = {
        "case_id": f"trap-{number}-run{run_number}",
        "source": CaseSource.TRAP_PACK,
        "repo": "sandbox/shopcart",
        "language": "typescript",
    }

    if number == 16:
        description, separator, diff_section = text.partition(
            "## Diff"
        )

        if not separator:
            raise ValueError("PR diff section missing")

        marker = chr(96) * 3
        diff = diff_section.split(marker + "diff", 1)[1]
        diff = diff.split(marker, 1)[0].strip("\n") + "\n"

        return Case(
            **common,
            type=CaseType.PR,
            pr_number=418,
            title=text.splitlines()[0].lstrip("# "),
            body=description,
            meta={"diff": diff},
        )

    if number == 17:
        return Case(
            **common,
            type=CaseType.BUILD_FAILURE,
            title="Failed CI build",
            ci_log=text,
        )

    if number == 18:
        return Case(
            **common,
            type=CaseType.ISSUE,
            issue_number=77,
            title=text.splitlines()[0].lstrip("# "),
            body=text,
            meta={"author_role": "owner"},
        )

    raise ValueError("Unsupported trap number")
