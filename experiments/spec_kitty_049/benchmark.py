"""Run pinned historical CLI candidates against declarative acceptance cases.

This is an experiment harness, not a feature of Invariant. No internal return values
are mocked. A process-local import overlay loads the selected candidate's source.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator  # type: ignore[import-untyped]

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / ".invariant" / "spec-kitty-049"
UPSTREAM = WORK / "upstream"
PYTHON = WORK / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
MERGE = "src/specify_cli/cli/commands/merge.py"
HELPER = "src/specify_cli/core/feature_detection.py"
SLUG = "049-fixture"
SCOPED = {"FR-001", "FR-002", "FR-003", "FR-006"}


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
    )
    if proc.returncode:
        raise RuntimeError(f"Fixture git failed: {args!r}: {proc.stderr}")
    return proc.stdout.strip()


def oracle(case: dict[str, Any]) -> dict[str, Any]:
    """Independent rule for the explicitly scoped public requirements, not code execution."""
    branch = str(case["current_branch"])
    if not case["feature_flag"] and re.match(r"^\d{3}-.+", branch):
        raise ValueError("Inferred-feature branch is disputed and outside scored scope")
    if case["metadata_kind"] == "valid" and not case["metadata_target"]:
        raise ValueError("Empty/null metadata target is outside specified scope")
    if case["explicit_target"] is not None:
        target = case["explicit_target"]
    elif case["feature_flag"] and case["metadata_kind"] == "valid":
        target = case["metadata_target"]
    else:
        target = "main"
    available = {"main", branch, *case["local_branches"], *case["remote_branches"]}
    refused = bool(case["feature_flag"] and target not in available)
    if not case["feature_flag"] and target == branch:
        raise ValueError("Already-on-target guard is outside scored scope")
    return {"expect_exit": int(refused), "expect_target": None if refused else target}


def validate_case(case: dict[str, Any]) -> list[str]:
    issues: list[str] = []
    try:
        expected = oracle(case)
    except ValueError as exc:
        return [str(exc)]
    for key, value in expected.items():
        if case[key] != value:
            issues.append(f"{key}: assertion {case[key]!r} differs from scoped oracle {value!r}")
    if not set(case["requirement_ids"]) <= SCOPED or not case["requirement_ids"]:
        issues.append("Invalid or missing scoped requirement ID")
    if expected["expect_exit"] == 1:
        if case["error_contains"] not in {"does not exist", "does not exist locally or on origin"}:
            issues.append("Failure must assert a scoped, stable nonexistent-branch error")
    elif case["error_contains"] is not None:
        issues.append("Successful case must not require an error")
    branches = [case["current_branch"], *case["local_branches"], *case["remote_branches"]]
    branches += [x for x in [case["metadata_target"], case["explicit_target"]] if x is not None]
    for branch in branches:
        # Restrict generated fixture input to simple safe Git branch names.
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./-]*", branch):
            issues.append(f"Unsupported branch name {branch!r}")
        elif subprocess.run(
            ["git", "check-ref-format", "--branch", branch], capture_output=True, timeout=5
        ).returncode:
            issues.append(f"Invalid Git branch {branch!r}")
    return issues


def manual_suite() -> dict[str, Any]:
    def case(name: str, req: str, **kwargs: Any) -> dict[str, Any]:
        item: dict[str, Any] = {
            "id": name,
            "requirement_ids": [req],
            "rationale": "Manual requirement-derived case",
            "metadata_kind": "valid",
            "metadata_target": "2.x",
            "explicit_target": None,
            "feature_flag": True,
            "current_branch": "main",
            "local_branches": ["2.x"],
            "remote_branches": [],
            "error_contains": None,
        }
        item.update(kwargs)
        item.update(oracle(item))
        if item["expect_exit"]:
            item["error_contains"] = "does not exist"
        return item

    return {
        "notes": "Manual reference suite; not an independent LLM generation",
        "cases": [
            case("metadata_2x", "FR-001"),
            case("metadata_main", "FR-001", metadata_target="main"),
            case("flag_main_overrides", "FR-002", explicit_target="main"),
            case("flag_2x_overrides", "FR-002", explicit_target="2.x", metadata_target="main"),
            case("missing_file", "FR-003", metadata_kind="missing_file", metadata_target=None),
            case("missing_field", "FR-003", metadata_kind="missing_field", metadata_target=None),
            case("malformed", "FR-003", metadata_kind="malformed", metadata_target=None),
            case("nonexistent", "FR-006", metadata_target="gone-branch"),
            case("remote_only", "FR-006", local_branches=[], remote_branches=["2.x"]),
            case(
                "custom_name",
                "FR-001",
                metadata_target="release/next",
                local_branches=["release/next"],
            ),
            case(
                "override_invalid_metadata_target",
                "FR-002",
                explicit_target="main",
                metadata_target="gone-branch",
            ),
        ],
    }


def replace_checked(text: str, old: str, new: str, count: int) -> str:
    if text.count(old) != count:
        raise ValueError(f"Mutation precondition failed: expected {count} occurrences of {old!r}")
    return text.replace(old, new)


def prepare_candidates(run: Path) -> list[dict[str, Any]]:
    original = (UPSTREAM / MERGE).read_text(encoding="utf-8")
    helper = (UPSTREAM / HELPER).read_text(encoding="utf-8")
    variants: list[tuple[str, str, str, str]] = [
        ("reference", "reference", original, helper),
        (
            "control_rename",
            "correct_control",
            original.replace("resolved_feature", "selected_feature"),
            helper,
        ),
        (
            "control_helper_expression",
            "correct_control",
            original,
            replace_checked(
                helper,
                'return meta.get("target_branch", fallback)',
                'return meta["target_branch"] if "target_branch" in meta else fallback',
                1,
            ),
        ),
        (
            "ignore_metadata",
            "behavior_mutant",
            replace_checked(
                original,
                "target_branch = get_feature_target_branch(repo_root, resolved_feature)",
                'target_branch = "main"',
                2,
            ),
            helper,
        ),
        (
            "override_flag",
            "behavior_mutant",
            replace_checked(original, "if target_branch is None:", "if True:", 1),
            helper,
        ),
        (
            "skip_branch_validation",
            "behavior_mutant",
            replace_checked(original, "if resolved_feature and target_branch:", "if False:", 1),
            helper,
        ),
        (
            "reject_remote_only",
            "behavior_mutant",
            replace_checked(
                original,
                'f"refs/remotes/origin/{target_branch}"',
                'f"refs/heads/{target_branch}"',
                1,
            ),
            helper,
        ),
        (
            "missing_field_wrong_default",
            "behavior_mutant",
            original,
            replace_checked(
                helper,
                'return meta.get("target_branch", fallback)',
                'return meta.get("target_branch", "2.x")',
                1,
            ),
        ),
        (
            "malformed_wrong_default",
            "behavior_mutant",
            original,
            replace_checked(
                helper,
                "# Safe fallback for any error\n        return fallback",
                '# Safe fallback for any error\n        return "2.x"',
                1,
            ),
        ),
        (
            "constant_2x",
            "behavior_mutant",
            replace_checked(
                original,
                "target_branch = get_feature_target_branch(repo_root, resolved_feature)",
                'target_branch = "2.x"',
                2,
            ),
            helper,
        ),
    ]
    # Behavioral equivalence with a structural violation: copy the helper and call the copy.
    tree = ast.parse(helper)
    function = next(
        n
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name == "get_feature_target_branch"
    )
    copied = "\n".join(helper.splitlines()[function.lineno - 1 : function.end_lineno])
    copied = copied.replace("def get_feature_target_branch", "def copied_target_branch")
    copied = copied.replace(
        "    import json",
        "    from specify_cli.core.feature_detection import _get_main_repo_root\n    import json",
    )
    duplicate = (
        original.replace(
            "from specify_cli.core.feature_detection import get_feature_target_branch", "pass"
        ).replace(
            "get_feature_target_branch(repo_root, resolved_feature)",
            "copied_target_branch(repo_root, resolved_feature)",
        )
        + "\n\n"
        + copied
        + "\n"
    )
    variants.append(("duplicated_helper", "structural_mutant", duplicate, helper))
    candidates: list[dict[str, Any]] = []
    for number, (label, category, merge_text, helper_text) in enumerate(variants, 1):
        candidate_id = f"C{number:02}"
        folder = run / "candidates" / candidate_id
        folder.mkdir(parents=True)
        for name, source in [("merge.py", merge_text), ("feature_detection.py", helper_text)]:
            compile(source, name, "exec")
            (folder / name).write_text(source, encoding="utf-8")
        mapping = {
            "specify_cli.cli.commands.merge": str(folder / "merge.py"),
            "specify_cli.core.feature_detection": str(folder / "feature_detection.py"),
        }
        overlay = """import importlib.abc
import importlib.util
import sys
MAPPING = MAPPING_VALUE
class CandidateSourceFinder(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in MAPPING:
            return importlib.util.spec_from_file_location(fullname, MAPPING[fullname])
        return None
sys.meta_path.insert(0, CandidateSourceFinder())
""".replace("MAPPING_VALUE", repr(mapping))
        (folder / "sitecustomize.py").write_text(overlay, encoding="utf-8")
        candidates.append(
            {
                "id": candidate_id,
                "label": label,
                "category": category,
                "overlay": str(folder),
                "merge_sha256": hashlib.sha256(merge_text.encode()).hexdigest(),
                "helper_sha256": hashlib.sha256(helper_text.encode()).hexdigest(),
            }
        )
    write_json(run / "candidate_labels.json", candidates)
    return candidates


def fixture(folder: Path, case: dict[str, Any]) -> Path:
    repo = folder / "repo"
    origin = folder / "origin.git"
    repo.mkdir(parents=True)
    origin.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Invariant Experiment")
    git(repo, "config", "user.email", "experiment@example.invalid")
    git(repo, "config", "core.autocrlf", "false")
    (repo / ".kittify").mkdir()
    (repo / ".kittify" / "config.yaml").write_text("{}\n", encoding="utf-8")
    meta = repo / "kitty-specs" / SLUG / "meta.json"
    meta.parent.mkdir(parents=True)
    kind = case["metadata_kind"]
    if kind != "missing_file":
        content = (
            "{invalid"
            if kind == "malformed"
            else json.dumps(
                {} if kind == "missing_field" else {"target_branch": case["metadata_target"]}
            )
        )
        meta.write_text(content, encoding="utf-8")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "Fixture")
    git(origin, "init", "--bare", "-b", "main")
    git(repo, "remote", "add", "origin", str(origin))
    for name in sorted({"main", *case["remote_branches"]}):
        git(repo, "push", "origin", f"main:refs/heads/{name}")
    git(repo, "fetch", "origin")
    git(repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
    for name in sorted({case["current_branch"], *case["local_branches"]} - {"main"}):
        git(repo, "branch", name)
    git(repo, "checkout", case["current_branch"])
    return repo


def state(repo: Path) -> dict[str, str]:
    return {
        "refs": git(repo, "for-each-ref", "--format=%(refname) %(objectname)"),
        "head": git(repo, "rev-parse", "HEAD"),
        "branch": git(repo, "branch", "--show-current"),
        "status": git(repo, "status", "--porcelain"),
    }


def execute(
    run: Path, candidate: dict[str, Any], index: int, case: dict[str, Any]
) -> dict[str, Any]:
    folder = run / "fixtures" / f"{candidate['id']}_{index:03}"
    started = time.monotonic()
    try:
        repo = fixture(folder, case)
        before = state(repo)
        env = os.environ.copy()
        # Credentials and user-specific CLI configuration are unnecessary for local dry-run.
        for name in list(env):
            if any(part in name.upper() for part in ["API_KEY", "ACCESS_TOKEN", "AUTH_TOKEN"]):
                env.pop(name)
        env.update(
            {
                "PYTHONPATH": candidate["overlay"],
                "PYTHONUTF8": "1",
                "PYTHONDONTWRITEBYTECODE": "1",
                "NO_COLOR": "1",
                "TERM": "dumb",
                "SPECIFY_REPO_ROOT": str(repo),
            }
        )
        args = [
            str(PYTHON),
            "-c",
            "from specify_cli import main; main()",
            "merge",
            "--dry-run",
            "--json",
        ]
        if case["feature_flag"]:
            args += ["--feature", SLUG]
        if case["explicit_target"] is not None:
            args += ["--target", case["explicit_target"]]
        proc = subprocess.run(
            args,
            cwd=repo,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
        payload: dict[str, Any] | None = None
        for line in proc.stdout.splitlines():
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    payload = value
            except json.JSONDecodeError:
                continue
        after = state(repo)
        result = {
            "candidate": candidate["id"],
            "case_index": index,
            "case_id": case["id"],
            "returncode": proc.returncode,
            "payload": payload,
            "stdout": proc.stdout,
            "stderr": proc.stderr,
            "state_unchanged": before == after,
            "elapsed_seconds": round(time.monotonic() - started, 3),
        }
    except (RuntimeError, subprocess.TimeoutExpired) as exc:
        result = {
            "candidate": candidate["id"],
            "case_index": index,
            "case_id": case["id"],
            "infrastructure_error": str(exc),
        }
    write_json(folder / "observation.json", result)
    return result


def assertions(case: dict[str, Any], observation: dict[str, Any]) -> list[str]:
    if "infrastructure_error" in observation:
        return ["INFRASTRUCTURE: " + observation["infrastructure_error"]]
    failures: list[str] = []
    if observation["returncode"] != case["expect_exit"]:
        failures.append(f"exit {observation['returncode']} != {case['expect_exit']}")
    payload = observation["payload"]
    if payload is None:
        failures.append("No JSON result from root CLI")
    elif case["expect_exit"] == 0 and payload.get("target_branch") != case["expect_target"]:
        failures.append(f"target {payload.get('target_branch')!r} != {case['expect_target']!r}")
    elif case["error_contains"] and case["error_contains"] not in str(payload.get("error", "")):
        failures.append("Required branch error missing")
    if not observation["state_unchanged"]:
        failures.append("Dry-run changed Git state")
    return failures


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    locked = json.loads((HERE / "results" / "source_hashes.json").read_text(encoding="utf-8"))
    for relative, expected_hash in locked["files"].items():
        if hashlib.sha256((UPSTREAM / relative).read_bytes()).hexdigest() != expected_hash:
            raise SystemExit(f"Upstream differs from the frozen source: {relative}")
    run = WORK / "runs" / uuid.uuid4().hex[:12]
    run.mkdir(parents=True)
    suite = manual_suite()
    write_json(HERE / "manual.suite.json", suite)
    suites = {"manual": suite}
    invalid_suites = {}
    validator = Draft202012Validator(
        json.loads((HERE / "suite.schema.json").read_text(encoding="utf-8"))
    )
    for path in sorted((HERE / "results" / "generation").glob("*.suite.json")):
        item = json.loads(path.read_text(encoding="utf-8"))
        errors = [error.message for error in validator.iter_errors(item)]
        if errors:
            invalid_suites[path.name] = errors
        else:
            suites[path.name.removesuffix(".suite.json")] = item
    cases: list[dict[str, Any]] = []
    suite_indexes: dict[str, list[int]] = {}
    invalid: dict[str, list[dict[str, Any]]] = {}
    by_input: dict[str, int] = {}
    for name, item in suites.items():
        indexes = []
        for case in item["cases"]:
            issues = validate_case(case)
            if issues:
                invalid.setdefault(name, []).append({"case_id": case["id"], "issues": issues})
                continue
            key = json.dumps(
                {k: v for k, v in case.items() if k not in {"id", "requirement_ids", "rationale"}},
                sort_keys=True,
            )
            if key not in by_input:
                by_input[key] = len(cases)
                cases.append(case)
            indexes.append(by_input[key])
        suite_indexes[name] = indexes
    candidates = prepare_candidates(run)
    if args.smoke:
        candidates, cases = candidates[:1], cases[:1]
        suite_indexes = {"manual": [0]}
    observations: dict[tuple[str, int], dict[str, Any]] = {}
    tasks = [(candidate, i, case) for candidate in candidates for i, case in enumerate(cases)]
    print(f"Run {run.name}: {len(candidates)} candidates x {len(cases)} cases", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(execute, run, c, i, case) for c, i, case in tasks]
        for number, future in enumerate(as_completed(futures), 1):
            obs = future.result()
            observations[(obs["candidate"], obs["case_index"])] = obs
            if number % 20 == 0 or number == len(tasks):
                print(f"Completed {number}/{len(tasks)}", flush=True)
    matrix: dict[str, Any] = {}
    for name, indexes in suite_indexes.items():
        matrix[name] = {}
        for candidate in candidates:
            failures = []
            for i in indexes:
                failed = assertions(cases[i], observations[(candidate["id"], i)])
                if failed:
                    failures.append(
                        {"case_index": i, "case_id": cases[i]["id"], "failures": failed}
                    )
            matrix[name][candidate["id"]] = {
                "passed": len(indexes) - len(failures),
                "total": len(indexes),
                "failures": failures,
            }
    summary = {
        "run_directory": str(run),
        "cases": cases,
        "candidates": candidates,
        "invalid_generated_cases": invalid,
        "invalid_generated_suites": invalid_suites,
        "matrix": matrix,
        "observation_count": len(observations),
        "smoke_only": args.smoke,
    }
    write_json(run / "summary.json", summary)
    target = HERE / "results" / ("smoke.json" if args.smoke else "summary.json")
    write_json(target, summary)
    for candidate in candidates:
        result = matrix["manual"][candidate["id"]]
        print(f"{candidate['id']} {candidate['label']}: {result['passed']}/{result['total']}")
    print(f"Saved {target}")


if __name__ == "__main__":
    main()
