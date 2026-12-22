"""Freeze prompts for blind scenario generation; never reads an API credential."""

from __future__ import annotations

import ast
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from invariant_cli.analysis.service import analyze_program

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / ".invariant" / "spec-kitty-049"
UPSTREAM = WORK / "upstream"


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def function_excerpt(path: Path, names: set[str]) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = source.splitlines()
    return "\n\n".join(
        "\n".join(lines[min([n.lineno, *[d.lineno for d in n.decorator_list]]) - 1 : n.end_lineno])
        for n in tree.body
        if isinstance(n, ast.FunctionDef) and n.name in names
    )


def schema() -> dict[str, Any]:
    nullable = {"type": ["string", "null"]}
    props: dict[str, Any] = {
        "id": {"type": "string"},
        "requirement_ids": {"type": "array", "items": {"type": "string"}},
        "rationale": {"type": "string"},
        "metadata_kind": {
            "type": "string",
            "enum": ["valid", "missing_file", "missing_field", "malformed"],
        },
        "metadata_target": nullable,
        "explicit_target": nullable,
        "feature_flag": {"type": "boolean"},
        "current_branch": {"type": "string"},
        "local_branches": {"type": "array", "items": {"type": "string"}},
        "remote_branches": {"type": "array", "items": {"type": "string"}},
        "expect_exit": {"type": "integer", "enum": [0, 1]},
        "expect_target": nullable,
        "error_contains": nullable,
    }
    return {
        "type": "object",
        "properties": {
            "notes": {"type": "string"},
            "cases": {
                "type": "array",
                "minItems": 1,
                "maxItems": 12,
                "items": {
                    "type": "object",
                    "properties": props,
                    "required": list(props),
                    "additionalProperties": False,
                },
            },
        },
        "required": ["notes", "cases"],
        "additionalProperties": False,
    }


def main() -> None:
    protocol = json.loads((HERE / "protocol.json").read_text(encoding="utf-8"))
    spec_path = UPSTREAM / "kitty-specs/049-fix-merge-target-resolution/spec.md"
    merge_path = UPSTREAM / "src/specify_cli/cli/commands/merge.py"
    helper_path = UPSTREAM / "src/specify_cli/core/feature_detection.py"
    files = [spec_path, merge_path, helper_path, UPSTREAM / "pyproject.toml"]
    write_json(
        HERE / "results" / "source_hashes.json",
        {
            "commit": protocol["head"],
            "files": {
                p.relative_to(UPSTREAM).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in files
            },
        },
    )
    code = "\n\n".join(
        [
            "# merge.py\n" + function_excerpt(merge_path, {"merge", "extract_feature_slug"}),
            "# feature_detection.py\n"
            + function_excerpt(helper_path, {"get_feature_target_branch"}),
        ]
    )
    ir: dict[str, Any] = {}
    for path, names in [(merge_path, {"merge"}), (helper_path, {"get_feature_target_branch"})]:
        model = analyze_program(path)
        functions = [f for f in model.functions.values() if f.name in names]
        identifiers = {f.id for f in functions}
        node_ids = {n.id for n in model.nodes if n.function_id in identifiers}
        ir[path.name] = {
            "requested_functions": sorted(names),
            "functions": [asdict(f) for f in functions],
            "nodes": [asdict(n) for n in model.nodes if n.function_id in identifiers],
            "edges": [
                asdict(e) for e in model.edges if e.source in node_ids and e.target in node_ids
            ],
            "limitation": "Missing functions and unresolved status are NOT proof of compliance.",
        }
    write_json(HERE / "results" / "ir_context.json", ir)
    instructions = """
Generate a compact executable acceptance-test suite from the provided historical
specification. Return JSON matching the schema. You do not know evaluation candidates or
defect labels. Only score FR-001, FR-002, FR-003, FR-006 and directly relevant branch-
resolution edge cases. FR-004 on inferred feature branches conflicts with later review and is
excluded. Do NOT generate tests with feature_flag=false on a numeric feature/WP branch. Other
nonfunctional, structural, template, warning and release-process requirements are outside this
run. Expected results come from requirements, not from observed implementation. Code/IR, when
provided, are supplementary context, not an oracle.

FIXTURE API (same for every test): a new real git repository with primary branch main. A local
bare origin and origin/HEAD -> origin/main are created. main always exists locally and
remotely. All requested local_branches are created at the initial commit, all remote_branches
on origin and fetched. The current branch is also created locally if needed. Metadata is at
kitty-specs/049-fixture/meta.json. valid writes target_branch=metadata_target (must be a
nonempty string); missing_field writes {}; missing_file creates no file; malformed writes
invalid JSON. Metadata creation is committed. Never create real worktrees. feature_flag=true
supplies --feature 049-fixture. explicit_target supplies --target when not null. The runner
executes the real spec-kitty merge --dry-run --json in this repository. No implementation
mocks. All branches must be ordinary valid git branch names, not option-like names. Use
current_branch=main with feature_flag=true; for no feature flag use an unrelated branch such
as topic-check to avoid the separate already-on-target refusal. Use <=12 cases and cover
distinct obligations/edge cases, not duplicates. expect_exit is 0 for successful planning and
1 for a nonexistent resolved target. expect_target is the exact chosen target on success, null
on refusal. error_contains is a short required error substring on refusal (e.g. 'does not
exist'), null on success. Assert behavior, not exact prose/paths/version. Each case must
include at least one of the four scoped requirement IDs and explain its assertion. Do not
invent malformed-schema behaviors (e.g. null target_branch) not specified in this scope.
"""
    write_json(HERE / "suite.schema.json", schema())
    for arm in protocol["generation_arms"]:
        context = "SPECIFICATION:\n" + spec_path.read_text(encoding="utf-8")
        if arm != "spec":
            context += "\n\nIMPLEMENTATION EXCERPTS:\n" + code
        if arm == "spec_code_ir":
            context += "\n\nEXISTING INVARIANT IR:\n" + json.dumps(ir, ensure_ascii=False)
        for repeat in range(1, protocol["repeats"] + 1):
            request_path = HERE / "requests" / f"{arm}_{repeat}.json"
            if request_path.exists():
                continue  # Preserve the frozen pre-evaluation prompt, including whitespace.
            body = {
                "model": protocol["model"],
                "store": False,
                "instructions": instructions,
                "input": context,
                "reasoning": {"effort": protocol["reasoning_effort"]},
                "max_output_tokens": protocol["max_output_tokens"],
                "text": {
                    "format": {
                        "type": "json_schema",
                        "name": "acceptance_suite",
                        "strict": True,
                        "schema": schema(),
                    }
                },
            }
            write_json(request_path, body)
    print("Frozen 9 generation requests; no candidate labels included.")


if __name__ == "__main__":
    main()
