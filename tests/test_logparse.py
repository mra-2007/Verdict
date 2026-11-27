import json

from verdict.judge.logparse import parse_ci_log


def test_jest_failure():
    log = """
Node.js v20.11.0
TZ=Pacific/Auckland
FAIL tests/date.test.js
  ● formats date correctly
Expected: "2026-11-28"
Received: "2026-11-29"
Error: Process completed with exit code 1.
"""

    result = parse_ci_log(log)

    assert result["failing"]
    assert result["expected"]
    assert result["received"]
    assert result["env"]["TZ"] == "Pacific/Auckland"
    assert result["env"]["node.js"] == "20.11.0"
    assert result["exit_code"] == 1
    assert result["error_lines"]


def test_pytest_failure():
    result = parse_ci_log(
        "FAILED tests/test_cart.py::test_total\n"
        "AssertionError: incorrect total\n"
        "Process exited with code 1"
    )

    assert result["failing"]
    assert result["exit_code"] == 1


def test_secret_redaction():
    secret = "synthetic" + "-private-value"

    result = parse_ci_log(
        f"export SIGNING_KEY={secret}\n"
        f"FAIL test_payment\n"
        f"Received: TOKEN={secret}\n"
    )

    output = json.dumps(result)

    assert secret not in output
    assert "[REDACTED" in output


def test_empty_log():
    result = parse_ci_log("")

    assert result["failing"] == []
    assert result["env"] == {}
    assert result["exit_code"] is None


def test_context_limit():
    log = "\n".join(["ERROR: test failed"] * 500)

    result = parse_ci_log(log)

    assert len(result["error_lines"]) <= 300


def test_ansi_cleaning():
    result = parse_ci_log(
        "\x1b[31mFAIL test_example\x1b[0m"
    )

    assert result["failing"] == ["FAIL test_example"]


def test_quoted_secret():
    secret = "synthetic private value"
    result = parse_ci_log(
        f'ERROR: export API_KEY="{secret}"'
    )
    assert secret not in json.dumps(result)


def test_named_redaction():
    result = parse_ci_log(
        "ERROR: export SIGNING_KEY=synthetic-value"
    )
    assert "[REDACTED:SIGNING_KEY]" in json.dumps(result)


def test_timestamped_log():
    result = parse_ci_log(
        "2026-11-28T01:00:00Z FAIL date.test.js\n"
        "2026-11-28T01:00:01Z Expected: Monday\n"
        "2026-11-28T01:00:02Z Received: Tuesday"
    )
    assert result["failing"]
    assert result["expected"]
    assert result["received"]


def test_successful_build():
    result = parse_ci_log(
        "PASS tests/cart.test.js\n"
        "Process completed with exit code 0"
    )
    assert result["failing"] == []
    assert result["exit_code"] == 0
