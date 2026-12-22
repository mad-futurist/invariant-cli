"""Download the researched migration datasets, preserving provenance and checksums.

Run with Python 3.12+: python datasets/download_datasets.py [--only java-kotlin]
Archives are data only; downloaded code is never executed.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
HEADERS = {"User-Agent": "invariant-migration-dataset-download/1.0"}
LOCK = threading.RLock()
ZENODO_LOCK = threading.Lock()
ZENODO_NEXT_REQUEST = 0.0
MANIFEST_PATH = ROOT / "manifest.json"
MANIFEST = (
    json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if MANIFEST_PATH.exists()
    else {"catalog_date": "2026-12-11", "datasets": {}, "files": {}, "errors": []}
)


def get_json(url):
    for attempt in range(6):
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=HEADERS), timeout=60
            ) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            if attempt == 5 or error.code not in (429, 500, 502, 503, 504):
                raise
            wait = float(error.headers.get("Retry-After", "10"))
            print(f"Metadata HTTP {error.code}; retrying after {wait:.0f}s", flush=True)
            time.sleep(wait + 1)


def save_manifest():
    with LOCK:
        temporary = ROOT / "manifest.json.tmp"
        temporary.write_text(
            json.dumps(MANIFEST, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        os.replace(temporary, MANIFEST_PATH)


def digest(path):
    sha, md5 = hashlib.sha256(), hashlib.md5()
    with path.open("rb") as stream:
        while chunk := stream.read(4 * 1024 * 1024):
            sha.update(chunk)
            md5.update(chunk)
    return sha.hexdigest(), md5.hexdigest()


def pace_zenodo():
    global ZENODO_NEXT_REQUEST
    with ZENODO_LOCK:
        time.sleep(max(0, ZENODO_NEXT_REQUEST - time.monotonic()))
        ZENODO_NEXT_REQUEST = time.monotonic() + 0.55


def segmented_transfer(task, partial):
    """Resume the existing prefix, fetch eight disjoint ranges, then append in order."""
    global ZENODO_NEXT_REQUEST
    total = task["bytes"]
    prefix = partial.stat().st_size if partial.exists() else 0
    if prefix == total:
        return
    if prefix > total:
        raise RuntimeError("Partial file is larger than its expected size")
    directory = partial.with_name(partial.name + ".segments")
    directory.mkdir(exist_ok=True)
    chunk_size = (total - prefix + 7) // 8
    ranges = [
        (start, min(total - 1, start + chunk_size - 1))
        for start in range(prefix, total, chunk_size)
    ]

    def fetch_range(bounds):
        global ZENODO_NEXT_REQUEST
        start, end = bounds
        destination = directory / f"{start}-{end}.part"
        expected = end - start + 1
        for attempt in range(6):
            offset = destination.stat().st_size if destination.exists() else 0
            if offset == expected:
                return destination
            if offset > expected:
                raise RuntimeError("Segment is larger than its expected size")
            try:
                headers = dict(HEADERS, Range=f"bytes={start + offset}-{end}")
                pace_zenodo()
                with urllib.request.urlopen(
                    urllib.request.Request(task["url"], headers=headers), timeout=60
                ) as response:
                    if response.status != 206 or not response.headers.get(
                        "Content-Range", ""
                    ).startswith(f"bytes {start + offset}-{end}/"):
                        raise RuntimeError("Server did not return the requested byte range")
                    with destination.open("ab") as stream:
                        shutil.copyfileobj(response, stream, length=1024 * 1024)
                if destination.stat().st_size != expected:
                    raise RuntimeError("Incomplete byte range")
                return destination
            except Exception as error:
                if attempt == 5:
                    raise
                if isinstance(error, urllib.error.HTTPError) and error.code == 429:
                    with ZENODO_LOCK:
                        ZENODO_NEXT_REQUEST = max(
                            ZENODO_NEXT_REQUEST,
                            time.monotonic() + float(error.headers.get("Retry-After", "60")) + 1,
                        )
                time.sleep(min(2**attempt, 20))

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
        segments = list(executor.map(fetch_range, ranges))
    with partial.open("ab") as output:
        for segment in segments:
            with segment.open("rb") as source:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    # Only remove files generated by this routine, inside this exact directory.
    for segment in directory.iterdir():
        if segment.is_file() and re.fullmatch(r"\d+-\d+\.part", segment.name):
            segment.unlink()
    if not any(directory.iterdir()):
        directory.rmdir()


def download(task):
    global ZENODO_NEXT_REQUEST
    relative, url = task["path"], task["url"]
    target = ROOT / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    expected_size = task.get("bytes")
    expected_md5 = task.get("md5")
    with LOCK:
        old = MANIFEST["files"].get(relative, {})
    if target.exists():
        if (
            old.get("status") == "complete"
            and old.get("url") == url
            and target.stat().st_size == old.get("bytes")
        ):
            return relative, "cached"
        if old.get("url") and old["url"] != url:
            raise RuntimeError(f"Source revision changed; existing file preserved: {relative}")
        sha, md5 = digest(target)
        if (expected_size is None or target.stat().st_size == expected_size) and (
            not expected_md5 or expected_md5 == md5
        ):
            with LOCK:
                MANIFEST["files"][relative] = dict(
                    task, bytes=target.stat().st_size, sha256=sha, md5=md5, status="complete"
                )
            save_manifest()
            return relative, "verified"
        raise RuntimeError(f"Existing file does not match expected download; preserved: {relative}")
    partial = target.with_name(target.name + ".part")
    for attempt in range(6):
        try:
            offset = partial.stat().st_size if partial.exists() else 0
            headers = dict(HEADERS)
            if offset:
                headers["Range"] = f"bytes={offset}-"
            if expected_size is not None and offset == expected_size:
                received_expected = expected_size
            elif task["dataset"] == "java-kotlin" and expected_size and expected_size > 2 * 1024**3:
                segmented_transfer(task, partial)
                received_expected = expected_size
            else:
                request = urllib.request.Request(url, headers=headers)
                if urllib.parse.urlparse(url).hostname == "zenodo.org":
                    pace_zenodo()
                with urllib.request.urlopen(request, timeout=60) as response:
                    append = offset > 0 and response.status == 206
                    if append and not response.headers.get("Content-Range", "").startswith(
                        f"bytes {offset}-"
                    ):
                        raise RuntimeError("Unexpected HTTP range response")
                    length = response.headers.get("Content-Length")
                    received_expected = (
                        (offset if append else 0) + int(length) if length else expected_size
                    )
                    with partial.open("ab" if append else "wb") as stream:
                        shutil.copyfileobj(response, stream, length=1024 * 1024)
            actual = partial.stat().st_size
            if expected_size is not None and actual != expected_size:
                raise RuntimeError(f"Size mismatch: {actual} != {expected_size}")
            if received_expected is not None and actual != received_expected:
                raise RuntimeError(f"Incomplete transfer: {actual} != {received_expected}")
            sha, md5 = digest(partial)
            if expected_md5 and md5 != expected_md5:
                raise RuntimeError(f"MD5 mismatch for {relative}")
            os.replace(partial, target)
            with LOCK:
                MANIFEST["files"][relative] = dict(
                    task, bytes=actual, sha256=sha, md5=md5, status="complete"
                )
            save_manifest()
            return relative, "downloaded"
        except Exception as error:
            if isinstance(error, urllib.error.HTTPError) and error.code == 429:
                wait = float(error.headers.get("Retry-After", "60"))
                with ZENODO_LOCK:
                    ZENODO_NEXT_REQUEST = max(ZENODO_NEXT_REQUEST, time.monotonic() + wait + 1)
            if attempt == 5:
                with LOCK:
                    MANIFEST["files"][relative] = dict(task, status="failed", error=str(error))
                save_manifest()
                return relative, "failed: " + str(error)
            time.sleep(min(2**attempt, 20))


def repo_tasks(slug, repo, tasks):
    meta = get_json(f"https://api.github.com/repos/{repo}")
    commit = MANIFEST["datasets"].get(slug, {}).get("revision")
    if not commit:
        commit = get_json(f"https://api.github.com/repos/{repo}/commits/{meta['default_branch']}")[
            "sha"
        ]
    MANIFEST["datasets"].setdefault(slug, {}).update(
        {
            "source": f"https://github.com/{repo}",
            "revision": commit,
            "license": (meta.get("license") or {}).get("spdx_id", "not specified"),
            "note": (
                "Pinned source snapshot, including dataset and upstream documentation. "
                "No downloaded code executed."
            ),
        }
    )
    tasks.append(
        {
            "dataset": slug,
            "path": f"{slug}/source.zip",
            "url": f"https://codeload.github.com/{repo}/zip/{commit}",
            "extract": f"{slug}/source",
        }
    )


def zenodo_tasks(slug, record_id, tasks):
    metadata_path = ROOT / slug / "UPSTREAM_RECORD.json"
    if metadata_path.exists():
        record = json.loads(metadata_path.read_text(encoding="utf-8"))
    else:
        record = get_json(f"https://zenodo.org/api/records/{record_id}")
        metadata_path.parent.mkdir(parents=True, exist_ok=True)
        metadata_path.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    MANIFEST["datasets"][slug] = {
        "source": f"https://zenodo.org/records/{record_id}",
        "title": record["metadata"]["title"],
        "license": record["metadata"].get("license"),
        "files": len(record["files"]),
        "expected_bytes": sum(file["size"] for file in record["files"]),
        "note": "All files in this Zenodo record; original archives are preserved.",
    }
    for file in record["files"]:
        filename = re.sub(r'[<>:"/\\|?*]', "_", file["key"])
        checksum = file.get("checksum", "")
        tasks.append(
            {
                "dataset": slug,
                "path": f"{slug}/{filename}",
                "url": file["links"]["self"],
                "bytes": file["size"],
                "md5": checksum.removeprefix("md5:") if checksum.startswith("md5:") else None,
            }
        )


def hf_tasks(slug, dataset, subdir, tasks):
    saved = MANIFEST["datasets"].get(slug, {}).get("huggingface", [])
    previous = next((entry for entry in saved if entry["dataset"] == dataset), None)
    revision_path = "/revision/" + previous["revision"] if previous else ""
    metadata = get_json(f"https://huggingface.co/api/datasets/{dataset}{revision_path}")
    revision = metadata["sha"]
    MANIFEST["datasets"].setdefault(slug, {"source": "https://huggingface.co/datasets/" + dataset})
    if not previous:
        MANIFEST["datasets"][slug].setdefault("huggingface", []).append(
            {"dataset": dataset, "revision": revision}
        )
    for file in metadata["siblings"]:
        filename = file["rfilename"]
        if filename == ".gitattributes":
            continue
        tasks.append(
            {
                "dataset": slug,
                "path": f"{slug}/{subdir}{filename}",
                "url": f"https://huggingface.co/datasets/{dataset}/resolve/{revision}/{urllib.parse.quote(filename)}?download=true",
            }
        )


def extract_snapshot(task):
    destination = ROOT / task["extract"]
    marker = destination / ".download-complete"
    if marker.exists():
        return
    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ROOT / task["path"]) as archive:
        for item in archive.infolist():
            relative = Path(*Path(item.filename).parts[1:])
            if str(relative) == ".":
                continue
            target = destination / relative
            if not target.resolve().is_relative_to(destination.resolve()):
                raise RuntimeError(f"Archive member outside destination: {item.filename}")
            if item.is_dir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(item) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output)
    marker.write_text("Source snapshot extracted; no downloaded code executed.\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--only", nargs="*", help="Download selected dataset slugs only")
    parser.add_argument("--workers", type=int, default=8)
    args = parser.parse_args()
    chosen = set(args.only or [])
    tasks = []
    sources = [
        ("pymigbench", repo_tasks, "ualberta-smr/PyMigBench"),
        ("mig4", zenodo_tasks, "17665212"),
        ("js-typescript", zenodo_tasks, "13905691"),
        ("swe-refactor-bench", repo_tasks, "Einsia/SWE-Refactor-Bench"),
        ("timemachine-bench", repo_tasks, "tohoku-nlp/timemachine-bench"),
        ("bump", repo_tasks, "chains-project/bump"),
        ("codemenv", repo_tasks, "xdshen-ai/Benchmark-of-Code-Migration"),
    ]
    for slug, function, source in sources:
        if not chosen or slug in chosen:
            function(slug, source, tasks)
            print("Planned", slug, flush=True)
    if not chosen or "migrationbench" in chosen:
        repo_tasks("migrationbench", "amazon-science/MigrationBench", tasks)
        hf_tasks("migrationbench", "AmazonScience/migration-bench-java-full", "full/", tasks)
        hf_tasks(
            "migrationbench", "AmazonScience/migration-bench-java-selected", "selected/", tasks
        )
    if not chosen or "codeupdatearena" in chosen:
        hf_tasks("codeupdatearena", "leo-liuzy/CodeUpdateArena", "", tasks)
    if not chosen or "cobol-javatrans" in chosen:
        repo = "COBOL-Coder/COBOL-Coder"
        commit = MANIFEST["datasets"].get("cobol-javatrans", {}).get("revision")
        if not commit:
            commit = get_json(f"https://api.github.com/repos/{repo}/commits/main")["sha"]
        MANIFEST["datasets"]["cobol-javatrans"] = {
            "source": f"https://github.com/{repo}",
            "revision": commit,
            "license": "Apache-2.0 (repository)",
            "note": (
                "143 paired COBOL/Java HumanEval-derived programs and tests; "
                "not historical enterprise migrations."
            ),
        }
        for remote, local in [
            ("evaluation/data/COBOL-JavaTrans.jsonl", "COBOL-JavaTrans.jsonl"),
            ("README.md", "UPSTREAM_README.md"),
            ("LICENSE", "LICENSE"),
        ]:
            tasks.append(
                {
                    "dataset": "cobol-javatrans",
                    "path": f"cobol-javatrans/{local}",
                    "url": f"https://raw.githubusercontent.com/{repo}/{commit}/{remote}",
                }
            )
    if not chosen or "java-kotlin" in chosen:
        zenodo_tasks("java-kotlin", "4501622", tasks)
    # Make the compact datasets available first; start the largest Java/Kotlin
    # archives early so their transfer overlaps the remaining requests.
    tasks.sort(key=lambda task: (task["dataset"] == "java-kotlin", -task.get("bytes", 0)))
    MANIFEST["last_run_planned_files"] = len(tasks)
    MANIFEST["status"] = "downloading"
    MANIFEST["errors"] = []
    save_manifest()
    print(f"Starting {len(tasks)} files, {args.workers} workers", flush=True)
    start = time.monotonic()
    failures = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as executor:
        futures = {executor.submit(download, task): task for task in tasks}
        for count, future in enumerate(concurrent.futures.as_completed(futures), 1):
            task = futures[future]
            try:
                relative, status = future.result()
                if status.startswith("failed"):
                    failures.append({"path": relative, "error": status})
                elif task.get("extract"):
                    extract_snapshot(task)
                if count <= 25 or count % 25 == 0 or status.startswith("failed"):
                    print(
                        f"[{count}/{len(tasks)}] {relative}: {status}; "
                        f"elapsed={time.monotonic() - start:.0f}s",
                        flush=True,
                    )
            except Exception as error:
                failures.append({"path": task["path"], "error": str(error)})
                print("ERROR", task["path"], str(error), flush=True)
    MANIFEST["errors"] = failures
    MANIFEST["elapsed_seconds"] = round(time.monotonic() - start, 1)
    MANIFEST["total_payload_files"] = len(MANIFEST["files"])
    MANIFEST["status"] = (
        "complete"
        if not failures and all(file["status"] == "complete" for file in MANIFEST["files"].values())
        else "incomplete"
    )
    save_manifest()
    print("Finished. Failures:", len(failures), flush=True)
    return bool(failures)


if __name__ == "__main__":
    raise SystemExit(main())
