"""Derive metrics, audit IR coverage, and optionally replay non-scored observations."""

from __future__ import annotations

import argparse
import json
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any

from experiments.spec_kitty_049.benchmark import HERE, WORK, execute, manual_suite, write_json

from invariant_cli.analysis.service import analyze_program


def detected(candidate: dict[str, Any], matrix: dict[str, Any]) -> bool:
    return any(
        not any(message.startswith("INFRASTRUCTURE:") for message in failure["failures"])
        for failure in matrix[candidate["id"]]["failures"]
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--explore", action="store_true")
    args = parser.parse_args()
    summary = json.loads((HERE / "results/summary.json").read_text(encoding="utf-8"))
    raw = Path(summary["run_directory"]) / "fixtures"
    observations = [
        json.loads(p.read_text(encoding="utf-8")) for p in raw.glob("*/observation.json")
    ]
    labels = summary["candidates"]
    scored: dict[str, Any] = {}
    for suite, matrix in summary["matrix"].items():
        behavior = [c for c in labels if c["category"] == "behavior_mutant"]
        controls = [c for c in labels if c["category"] == "correct_control"]
        structural = [c for c in labels if c["category"] == "structural_mutant"]
        reference = next(c for c in labels if c["category"] == "reference")

        ref_result = matrix[reference["id"]]
        scored[suite] = {
            "behavior_mutants_detected": sum(detected(c, matrix) for c in behavior),
            "behavior_mutants_total": len(behavior),
            "correct_control_candidates_rejected": sum(detected(c, matrix) for c in controls),
            "correct_control_candidates_total": len(controls),
            "reference_cases_passed": ref_result["passed"],
            "reference_cases_total": ref_result["total"],
            "structural_mutants_detected_by_runtime": sum(detected(c, matrix) for c in structural),
            "structural_mutants_total": len(structural),
        }
    audit = []
    for candidate in labels:
        folder = Path(candidate["overlay"])
        merge = analyze_program(folder / "merge.py")
        helper = analyze_program(folder / "feature_detection.py")
        audit.append(
            {
                "candidate": candidate["id"],
                "merge_functions": [
                    asdict(f) for f in merge.functions.values() if f.name == "merge"
                ],
                "helper_functions": [
                    asdict(f)
                    for f in helper.functions.values()
                    if f.name == "get_feature_target_branch"
                ],
                "scoped_structural_verdict": "INCONCLUSIVE",
                "reason": "Entry point is omitted; current IR cannot establish helper reuse",
            }
        )
    write_json(HERE / "results/ir_audit.json", audit)
    completed = list((HERE / "results/generation").glob("*.suite.json"))
    metrics = {
        "scope": ["FR-001", "FR-002", "FR-003", "FR-006"],
        "suites": scored,
        "cli_executions": len(observations),
        "infrastructure_errors": sum("infrastructure_error" in o for o in observations),
        "observations_without_json_payload": sum(o.get("payload") is None for o in observations),
        "git_state_unchanged": sum(o.get("state_unchanged", False) for o in observations),
        "llm_completed_generations": len(completed),
        "ir_audit_inconclusive_candidates": len(audit),
        "ir_audit_is_gate_execution": False,
    }
    write_json(HERE / "results/metrics.json", metrics)
    if args.explore:
        run = WORK / "runs" / ("explore-" + uuid.uuid4().hex[:8])
        run.mkdir(parents=True)
        cases = [dict(manual_suite()["cases"][0]), dict(manual_suite()["cases"][6])]
        cases[0].update(
            id="disputed_no_feature_flag", feature_flag=False, current_branch="049-fixture"
        )
        cases[1]["id"] = "malformed_warning_observation"
        observed = [execute(run, labels[0], i, case) for i, case in enumerate(cases)]
        write_json(
            HERE / "results/exploratory.json",
            {
                "cases": cases,
                "observations": observed,
                "scored": False,
                "literal_spec_expectations": {
                    "disputed_no_feature_flag": "main, superseded by later review intent",
                    "malformed_warning_observation": "fallback with a warning",
                },
            },
        )
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
