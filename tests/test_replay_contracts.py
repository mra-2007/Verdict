import json

import pytest

from verdict.agents.livecheck import build_pr_repo
from verdict.cli import main as cli
from verdict.judge import Judge
from verdict.models import Case
from verdict.replay import replay


@pytest.fixture
def contract_evidence(tmp_path):
    repo, base, head = build_pr_repo()

    case = Case(
        case_id="contract-replay",
        type="pr",
        repo=str(repo),
        base_ref=base,
        head_ref=head,
    )

    evidence = Judge(repo).check_contracts(
        base,
        head,
        [
            {"call": "average([])", "expect": "no_error"},
            {"call": "total([1.006])", "expect": "same_as_base"},
        ],
        source="replay-test",
    )

    assert evidence.valid

    data = {
        "case_id": case.case_id,
        "case": case.model_dump(mode="json"),
        "repo": str(repo),
        "language": "python",
        "evidence": [evidence.model_dump(mode="json")],
    }

    path = tmp_path / "contract-replay.evidence.json"
    path.write_text(json.dumps(data))

    return path


def test_contract_replay_matches(contract_evidence, capsys):
    result = replay(str(contract_evidence))

    assert result.matched == 1, result.rows
    assert result.mismatched == 0
    assert result.skipped == 0
    assert result.ok()

    assert cli(["replay", str(contract_evidence)]) == 0
    assert "FACTS CONFIRMED" in capsys.readouterr().out


def test_contract_replay_detects_tampering(contract_evidence, capsys):
    data = json.loads(contract_evidence.read_text())

    data["evidence"][0]["result"]["contracts"][0]["head"] = "tampered"

    contract_evidence.write_text(json.dumps(data))

    result = replay(str(contract_evidence))

    assert result.mismatched == 1, result.rows
    assert not result.ok()

    assert cli(["replay", str(contract_evidence)]) == 1
    output = capsys.readouterr().out

    assert "PARTLY CONFIRMED" in output
    assert "FACTS CONFIRMED" not in output


def test_skipped_experiment_is_not_confirmed(contract_evidence, capsys):
    data = json.loads(contract_evidence.read_text())

    skipped = dict(data["evidence"][0])
    skipped["evidence_id"] = "E999"
    skipped["kind"] = "unsupported_experiment"

    data["evidence"].append(skipped)
    contract_evidence.write_text(json.dumps(data))

    result = replay(str(contract_evidence))

    assert result.matched == 1, result.rows
    assert result.skipped == 1
    assert not result.ok()

    assert cli(["replay", str(contract_evidence)]) == 1
    output = capsys.readouterr().out

    assert "PARTLY CONFIRMED" in output
    assert "unsupported_experiment" in output
    assert "FACTS CONFIRMED" not in output
