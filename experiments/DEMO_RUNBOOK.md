# Invariant demo runbook

Run all commands from the repository root unless the section says otherwise.

## Before the presentation

Prepare the execution records once. Do not capture executions during the presentation.

```bash
uv run python experiments/static_usage_demo/prepare_demo.py
```

The script creates three training pairs, one held-out pair, and shell variable files under the
ignored `experiments/static_usage_demo/.invariant/` workspace. It refuses to overwrite an existing
workspace.

Verify both demo paths before presenting:

```bash
uv run pytest -q tests/experiments/test_static_usage_demo.py
uv run pytest -q tests/experiments/test_verified_migration_demo.py
```

## 1. Inference and held-out validation

```bash
cd experiments/static_usage_demo
source .invariant/demo-env.sh
```

PowerShell equivalent:

```powershell
Set-Location experiments/static_usage_demo
. .\.invariant\demo-env.ps1
```

First show `source/app.py` and `target/app.py`, focusing on these statements:

```python
wallet["available_cents"] -= payment_cents
account["spendable_eur"] = account["spendable_eur"] - payment_eur
```

Say:

> They represent the same conceptual state differently: different name, different unit and
> different implementation syntax.

Run inference in Bash:

```bash
uv run invariant contract infer \
  --pair "$S1:$T1" \
  --pair "$S2:$T2" \
  --pair "$S3:$T3" \
  --source-code source/app.py \
  --target-code target/app.py
CONTRACT=$(ls -t .invariant/contracts/*.candidate.yaml | head -1)
```

PowerShell equivalent:

```powershell
uv run invariant contract infer `
  --pair "${S1}:${T1}" `
  --pair "${S2}:${T2}" `
  --pair "${S3}:${T3}" `
  --source-code source/app.py `
  --target-code target/app.py
$CONTRACT = (Get-ChildItem .invariant/contracts/*.candidate.yaml |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
```

Point out only these lines:

```text
Candidate correspondences: 1
source/wallet.json#available_cents
  <->
target/account.json#spendable_eur
  dynamic evidence: 3/3
  static evidence: read, subtract, write
```

Say:

> The runtime relation suggests target = source × 0.01. Static analysis independently sees that
> both values participate in read → subtract → write behaviour. Neither is treated as proof by
> itself.

Validate against the prepared held-out pair:

```bash
uv run invariant contract validate \
  "$CONTRACT" \
  --pair "$HELD_OUT_SOURCE:$HELD_OUT_TARGET"
```

PowerShell equivalent:

```powershell
uv run invariant contract validate `
  "$CONTRACT" `
  --pair "${HELD_OUT_SOURCE}:${HELD_OUT_TARGET}"
```

Show `Contract validation: PASS`, then say:

> The important part is that the pair used here was not used to discover the relation.

## 2. Behavior versus architecture — maximum two minutes

Return to the repository root and open `experiments/verified_migration_demo/`.

```bash
cd ../..
```

Show the three directories and the matrix:

| Implementation | Behavior | Architecture |
| --- | --- | --- |
| `target/` | PASS | PASS |
| `target_bad_arch/` | PASS | FAIL |
| `target_bad_behavior/` | FAIL | PASS |

Show only `experiments/verified_migration_demo/invariant.arch.yaml`:

```yaml
rules:
  - id: payment-no-direct-state-write
    kind: forbid_state_write
    component: payment-service
  - id: persistence-owns-account
    kind: state_write_owner
    component: persistence
    state: [account.remaining_eur]
  - id: payment-must-use-persistence
    kind: require_dependency
    from: payment-service
    to: persistence
```

Optional proof command—run only if asked:

```bash
uv run pytest -q tests/experiments/test_verified_migration_demo.py
```

Say:

> A rewrite can be behaviorally correct and still be the wrong implementation for the target
> system. That is one of the distinctions I want Invariant to make explicitly.

Close with: losing source behaviour and preserving source behaviour through a target-inappropriate
implementation are two different failure modes.
