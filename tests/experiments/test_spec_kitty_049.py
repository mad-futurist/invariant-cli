"""Protect experiment validity: wrong or disputed test oracles cannot enter scoring."""

import pytest
from experiments.spec_kitty_049.benchmark import manual_suite, oracle, validate_case


def test_generated_assertion_cannot_override_public_target_precedence() -> None:
    case = dict(manual_suite()["cases"][2])
    case["expect_target"] = "2.x"
    assert any("expect_target" in issue for issue in validate_case(case))


def test_disputed_inferred_feature_case_is_not_scored_as_a_defect() -> None:
    case = dict(manual_suite()["cases"][0])
    case.update(feature_flag=False, current_branch="049-fixture")
    with pytest.raises(ValueError, match="disputed"):
        oracle(case)


def test_nonexistent_target_requires_an_error_assertion() -> None:
    case = dict(manual_suite()["cases"][7])
    case["error_contains"] = None
    assert any("must assert" in issue for issue in validate_case(case))


def test_option_like_branch_is_rejected_before_fixture_execution() -> None:
    case = dict(manual_suite()["cases"][0])
    case["local_branches"] = ["--invalid-option"]
    assert any("Unsupported branch" in issue for issue in validate_case(case))
