#!/usr/bin/env python3
"""Verify SHA256SUMS and ensure it covers every tracked source file."""
from pathlib import Path
import hashlib
import sys

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "SHA256SUMS"

def main() -> int:
    if not MANIFEST.is_file():
        print("MANIFEST_MISSING", file=sys.stderr)
        return 2
    expected = {}
    for number, line in enumerate(MANIFEST.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            digest, rel = line.split("  ", 1)
        except ValueError:
            print(f"MANIFEST_FORMAT_ERROR:{number}", file=sys.stderr)
            return 2
        path = Path(rel)
        if path.is_absolute() or ".." in path.parts or rel in expected:
            print(f"MANIFEST_PATH_ERROR:{number}", file=sys.stderr)
            return 2
        expected[rel] = digest.lower()
    actual = {}
    for path in ROOT.rglob("*"):
        if not path.is_file() or path == MANIFEST or ".git" in path.parts or "__pycache__" in path.parts:
            continue
        actual[path.relative_to(ROOT).as_posix()] = path
    missing = sorted(set(actual) - set(expected))
    extra = sorted(set(expected) - set(actual))
    bad = []
    for rel, digest in expected.items():
        path = actual.get(rel)
        if path is None:
            continue
        got = hashlib.sha256(path.read_bytes()).hexdigest()
        if got != digest:
            bad.append(rel)
    if missing or extra or bad:
        print({"missing_from_manifest": missing, "not_found": extra, "hash_mismatch": bad}, file=sys.stderr)
        return 1
    print(f"MANIFEST_OK files={len(expected)}")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
