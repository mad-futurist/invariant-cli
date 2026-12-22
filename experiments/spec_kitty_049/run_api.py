"""Run frozen Responses API requests. Credentials stay in the process environment."""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise SystemExit("Set OPENAI_API_KEY in this process; never pass it as a CLI argument.")
    protocol = json.loads((HERE / "protocol.json").read_text(encoding="utf-8"))
    usage_path = HERE / "results" / "api_usage.json"
    usage = (
        json.loads(usage_path.read_text(encoding="utf-8"))
        if usage_path.exists()
        else {"entries": [], "total_upper_usd": 0.0, "budget_usd": protocol["budget_usd"]}
    )
    folder = HERE / "results" / "generation"
    for path in sorted((HERE / "requests").glob("*.json")):
        if (folder / f"{path.stem}.response.json").exists():
            print(f"Already recorded {path.stem}; skipping")
            continue
        data = path.read_bytes()
        body = json.loads(data)
        if body["model"] != protocol["model"] or body.get("store") is not False:
            raise SystemExit("Request differs from frozen model/storage protocol.")
        # A token cannot exceed the number of input UTF-8 bytes; conservative cost reservation.
        ceiling = (
            len(data) * protocol["input_usd_per_million"]
            + body["max_output_tokens"] * protocol["output_usd_per_million"]
        ) / 1e6
        if usage["total_upper_usd"] + ceiling > protocol["budget_usd"]:
            raise SystemExit("Stopped before request: conservative budget ceiling reached.")
        request = urllib.request.Request(
            "https://api.openai.com/v1/responses",
            data=data,
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        )
        started = time.monotonic()
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.load(response)
        except urllib.error.HTTPError as exc:
            error = json.loads(exc.read()).get("error", {})
            blocked = {
                "status": "blocked",
                "request": path.stem,
                "http_status": exc.code,
                "error_type": error.get("type"),
                "code": error.get("code"),
            }
            write_json(folder / "api_blocked.json", blocked)
            raise SystemExit(f"API blocked: HTTP {exc.code}, {error.get('code')}") from None
        write_json(folder / f"{path.stem}.response.json", result)
        tokens = result.get("usage", {})
        cost = (
            tokens.get("input_tokens", 0) * protocol["input_usd_per_million"]
            + tokens.get("output_tokens", 0) * protocol["output_usd_per_million"]
        ) / 1e6
        usage["total_upper_usd"] += cost
        usage["entries"].append(
            {
                "name": path.stem,
                "model": result.get("model"),
                "status": result.get("status"),
                "usage": tokens,
                "cost_upper_usd": cost,
                "elapsed_seconds": round(time.monotonic() - started, 3),
            }
        )
        write_json(usage_path, usage)
        if result.get("status") != "completed":
            raise SystemExit("API result incomplete/refused; recorded without retry or repair.")
        output = "".join(
            content["text"]
            for item in result.get("output", [])
            for content in item.get("content", [])
            if content.get("type") == "output_text"
        )
        suite = json.loads(output)
        write_json(folder / f"{path.stem}.suite.json", suite)
        print(f"Recorded {path.stem}: {len(suite['cases'])} cases")


if __name__ == "__main__":
    main()
