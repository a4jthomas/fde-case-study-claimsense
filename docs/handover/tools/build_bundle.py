"""Builds the ClaimSense handover bundle: one zip holding every engagement and handover artefact, with a manifest.

    python docs/handover/tools/build_bundle.py [--out dist/ClaimSense-Handover-Bundle.zip]     (or: make handover-bundle)

It copies only files from an allowlist of folders, refuses anything that looks like a secret or local state (.env files,
keys, audit logs, the .run folder, rendered IAM policies, observability secrets), writes MANIFEST.md with a SHA-256 for every
file, and checks the result again before it finishes. Run `make handover-docx` first so the Word copies are current.
Standard library only.
"""
from __future__ import annotations

import argparse
import fnmatch
import hashlib
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

# (folder or file in the repo, folder in the bundle). Order is the reading order.
INCLUDE = [
    ("docs/handover/README.md", "01-handover/README.md"),
    ("docs/handover/word", "01-handover/word"),
    ("docs/handover", "01-handover/markdown"),            # only the numbered documents, see ONLY below
    ("claimsense-engagement", "02-engagement"),
    ("evidence", "03-evidence"),
    ("docs/handover/demo", "04-demonstration"),
    ("README.md", "05-reference/README.md"),
    ("README-RUN-AND-TEST.md", "05-reference/README-RUN-AND-TEST.md"),
    ("docs", "05-reference/docs"),
    ("deploy/aws/README.md", "06-deployment/aws-README.md"),
    ("deploy/aws/ADMIN-REQUEST.md", "06-deployment/aws-ADMIN-REQUEST.md"),
    ("deploy/aws/iam/bedrock-invoke-policy.json", "06-deployment/iam/bedrock-invoke-policy.json"),
    ("observability/README.md", "06-deployment/observability-README.md"),
]

# For "docs/handover" -> markdown, take only the numbered documents (not the tools, the word folder or the demo folder).
ONLY = {"docs/handover": "0[0-9]-*.md"}
SKIP_DIRS = {"__pycache__", "node_modules", ".git", "tools", "handover"}   # "handover" stops docs/ from re-adding the pack
DENY = ["*.env", ".env*", "aws.env", "*keys*.json", "*keys*.txt", "*.key", "*.pem", "*password*", "*secret*", "*.rendered.json",
        "*audit*.jsonl", "state.jsonl", "*.log", "~$*", "*.pyc", "*.zip"]
DENY_DIRS = {".run", "audit", "secrets", ".venv", ".promptfoo", "node_modules", "__pycache__"}


# A secret must not get in even under an innocent name: scan the text of every text file.
SECRET_PATTERNS = [re.compile(p) for p in (r"clmsn_[A-Za-z0-9_-]{12,}", r"AKIA[0-9A-Z]{12,}", r"sk-[A-Za-z0-9]{20,}",
                                         r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"aws_secret_access_key\s*=\s*\S{16,}")]
TEXT_SUFFIXES = {".md", ".txt", ".json", ".ps1", ".py", ".yml", ".yaml", ".csv"}


def leaks_secret(path: Path) -> bool:
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return False
    text = path.read_text(encoding="utf-8", errors="ignore")
    return any(p.search(text) for p in SECRET_PATTERNS)


def denied(rel: Path) -> bool:
    if any(part in DENY_DIRS for part in rel.parts):
        return True
    name = rel.name
    return any(fnmatch.fnmatch(name.lower(), pat.lower()) for pat in DENY)


def collect() -> list[tuple[Path, str]]:
    out: dict[str, Path] = {}
    for src, dest in INCLUDE:
        p = ROOT / src
        if not p.exists():
            raise SystemExit(f"missing: {src}")
        if p.is_file():
            files = [p]
        else:
            pattern = ONLY.get(src)
            files = [f for f in sorted(p.rglob("*")) if f.is_file()]
            if pattern:
                files = [f for f in files if f.parent == p and fnmatch.fnmatch(f.name, pattern)]
            else:
                # `docs` must not pull in docs/handover again; the tools folders are build scripts, not artefacts
                files = [f for f in files if not any(part in SKIP_DIRS for part in f.relative_to(p).parts[:-1])]
        for f in files:
            rel = f.relative_to(ROOT)
            if denied(rel):
                continue
            name = f"{dest}/{f.relative_to(p).as_posix()}" if p.is_dir() else dest
            out[name] = f
    return sorted(((f, n) for n, f in out.items()), key=lambda x: x[1])


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def manifest(entries: list[tuple[Path, str]]) -> str:
    lines = ["# ClaimSense handover bundle: manifest", "",
             "Every file in this bundle, with its SHA-256. Start with `01-handover/README.md`. The bundle holds no keys, passwords, "
             "audit logs or `.env` files.", "", "| File | Bytes | SHA-256 |", "|---|---|---|"]
    for f, name in entries:
        lines.append(f"| {name} | {f.stat().st_size} | {sha256(f)} |")
    return "\n".join(lines) + "\n"


def build(out: Path) -> list[str]:
    entries = collect()
    bad = [n for _, n in entries if denied(Path(n))] + [n for f, n in entries if leaks_secret(f)]
    if bad:
        raise SystemExit(f"refusing to bundle (secret-looking name or content): {bad}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("MANIFEST.md", manifest(entries))
        for f, name in entries:
            z.write(f, name)
    with zipfile.ZipFile(out) as z:                       # check what was actually written
        names = z.namelist()
        bad = [n for n in names if n != "MANIFEST.md" and denied(Path(n))]
        if bad or z.testzip() is not None:
            out.unlink()
            raise SystemExit(f"bundle failed its own check: {bad}")
    return names


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "dist" / "ClaimSense-Handover-Bundle.zip"))
    a = ap.parse_args()
    names = build(Path(a.out))
    top: dict[str, int] = {}
    for n in names:
        top[n.split("/")[0]] = top.get(n.split("/")[0], 0) + 1
    print(f"wrote {a.out}: {len(names)} files")
    for k, v in sorted(top.items()):
        print(f"  {k}: {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
