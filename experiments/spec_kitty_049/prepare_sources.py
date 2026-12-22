"""Restore the pinned source archive and exact isolated experimental environment."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
WORK = ROOT / ".invariant" / "spec-kitty-049"


def main() -> None:
    lock = json.loads((HERE / "archive.lock.json").read_text(encoding="utf-8"))
    WORK.mkdir(parents=True, exist_ok=True)
    archive = WORK / f"{lock['commit']}.zip"
    if not archive.exists():
        url = f"https://codeload.github.com/spec-kitty/spec-kitty/zip/{lock['commit']}"
        with urllib.request.urlopen(url, timeout=90) as response:
            archive.write_bytes(response.read())
    if hashlib.sha256(archive.read_bytes()).hexdigest() != lock["archive_sha256"]:
        raise SystemExit("Pinned archive SHA-256 mismatch; refusing extraction.")
    destination = (WORK / "upstream").resolve()
    if not destination.exists():
        with zipfile.ZipFile(archive) as source:
            for item in source.infolist():
                if item.is_dir():
                    continue
                target = destination.joinpath(*Path(item.filename).parts[1:]).resolve()
                if not target.is_relative_to(destination):
                    raise SystemExit("Unsafe archive path")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read(item))
    hashes = json.loads((HERE / "results" / "source_hashes.json").read_text(encoding="utf-8"))
    for relative, expected in hashes["files"].items():
        if hashlib.sha256((destination / relative).read_bytes()).hexdigest() != expected:
            raise SystemExit(f"Existing upstream file differs from pin: {relative}")
    venv = WORK / "venv"
    if not venv.exists():
        subprocess.run(["uv", "venv", str(venv), "--python", "3.12"], check=True)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--python",
            str(python),
            "-r",
            str(HERE / "environment.requirements.txt"),
        ],
        check=True,
    )
    subprocess.run(
        ["uv", "pip", "install", "--python", str(python), "--no-deps", "-e", str(destination)],
        check=True,
    )
    print("Pinned sources verified and isolated environment ready.")


if __name__ == "__main__":
    main()
