from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WORKSPACE = ROOT / ".invariant"
STATE_PATHS = (ROOT / "source" / "wallet.json", ROOT / "target" / "account.json")
EXECUTION_PATTERN = re.compile(r"^Execution: (?P<id>\S+)$", re.MULTILINE)


def run(*command: str) -> str:
    result = subprocess.run(
        command,
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout


def capture(app: str, amount: str) -> str:
    output = run("uv", "run", "invariant", "capture", "--", sys.executable, app, amount)
    match = EXECUTION_PATTERN.search(output)
    if match is None:
        raise RuntimeError(f"Could not read execution ID from output:\n{output}")
    return match.group("id")


def reset(balance_cents: int) -> None:
    run(sys.executable, "reset.py", str(balance_cents))


def main() -> None:
    if WORKSPACE.exists():
        raise SystemExit(
            f"{WORKSPACE} already exists. Move or remove it before preparing a new demo."
        )

    original_states = {path: path.read_bytes() for path in STATE_PATHS}
    try:
        run("uv", "run", "invariant", "init", "--name", "static-usage-demo")

        training: list[tuple[str, str]] = []
        for balance_cents, payment_cents in [
            (10_000, 3_000),
            (10_000, 6_000),
            (25_000, 6_000),
        ]:
            reset(balance_cents)
            source_id = capture("source/app.py", str(payment_cents))
            target_id = capture("target/app.py", f"{payment_cents / 100:g}")
            training.append((source_id, target_id))

        reset(30_000)
        held_out_source = capture("source/app.py", "7500")
        held_out_target = capture("target/app.py", "75")
    finally:
        for path, content in original_states.items():
            path.write_bytes(content)

    values = {
        "S1": training[0][0],
        "T1": training[0][1],
        "S2": training[1][0],
        "T2": training[1][1],
        "S3": training[2][0],
        "T3": training[2][1],
        "HELD_OUT_SOURCE": held_out_source,
        "HELD_OUT_TARGET": held_out_target,
    }
    shell_lines = [f"export {name}='{value}'" for name, value in values.items()]
    powershell_lines = [f"${name} = '{value}'" for name, value in values.items()]
    (WORKSPACE / "demo-env.sh").write_text("\n".join(shell_lines) + "\n", encoding="utf-8")
    (WORKSPACE / "demo-env.ps1").write_text("\n".join(powershell_lines) + "\n", encoding="utf-8")

    print("Prepared training and held-out execution IDs.")
    print("Bash:       source .invariant/demo-env.sh")
    print(r"PowerShell: . .\.invariant\demo-env.ps1")
    for name, value in values.items():
        print(f"{name}={value}")


if __name__ == "__main__":
    main()
