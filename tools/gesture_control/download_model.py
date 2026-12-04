#!/usr/bin/env python3
"""Download the MediaPipe gesture recognizer without committing the binary.

The model is stored under tools/gesture_control/models/ and is gitignored. The
download uses a temporary `.part` file so an interrupted transfer cannot leave
a corrupt model in place. The SHA-256 is printed for auditing but is not
enforced unless --sha256 is supplied (model revisions are allowed to change).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from config import DEFAULT_MODEL_PATH, MODEL_URL

CHUNK = 1024 * 256


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(target: Path, force: bool, expected_sha256: str | None) -> int:
    if target.exists() and target.stat().st_size > 0 and not force:
        print(f"Model already present: {target}")
        print(f"  size:   {target.stat().st_size:,} bytes")
        print(f"  sha256: {sha256_of(target)}")
        print("Use --force to replace it.")
        return 0

    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_suffix(target.suffix + ".part")
    part.unlink(missing_ok=True)
    request = urllib.request.Request(
        MODEL_URL,
        headers={"User-Agent": "monkey-sling-cv-model-download/1.0"},
    )
    print(f"Downloading {MODEL_URL}")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            expected_size = response.headers.get("Content-Length")
            total = int(expected_size) if expected_size else None
            received = 0
            digest = hashlib.sha256()
            with part.open("wb") as handle:
                while True:
                    chunk = response.read(CHUNK)
                    if not chunk:
                        break
                    handle.write(chunk)
                    digest.update(chunk)
                    received += len(chunk)
        if total is not None and received != total:
            raise OSError(f"incomplete download: {received} of {total} bytes")
        if received == 0:
            raise OSError("download produced an empty file")
        actual = digest.hexdigest()
        if expected_sha256 and actual.lower() != expected_sha256.lower():
            raise OSError(
                f"SHA-256 mismatch: expected {expected_sha256}, got {actual}"
            )
        os.replace(part, target)
    except (urllib.error.URLError, OSError) as exc:
        part.unlink(missing_ok=True)
        print(f"Download failed: {exc}", file=sys.stderr)
        return 2

    print(f"Saved {target}")
    print(f"  size:   {target.stat().st_size:,} bytes")
    print(f"  sha256: {actual}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true", help="replace an existing model")
    parser.add_argument(
        "--sha256",
        default=None,
        help="optional expected SHA-256; the download fails if it does not match",
    )
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL_PATH)
    args = parser.parse_args(argv)
    return download(args.output, args.force, args.sha256)


if __name__ == "__main__":
    raise SystemExit(main())
