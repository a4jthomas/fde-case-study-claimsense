"""API keys. A key IS a seat: it carries the adjuster it acts for and a role.

Only sha256 hashes are stored (platform/api/keys.json, git-ignored). The plain
key is printed once at mint time.

    python -m claimsense_api.keys --demo          # alice, bob (adjusters), lead, and an agent key for each of alice and bob
    python -m claimsense_api.keys --adjuster carol --role adjuster
"""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
from pathlib import Path

DEFAULT_KEYS_PATH = Path(__file__).resolve().parents[1] / "keys.json"
# adjuster: a person, sees their own claims, may record a decision.
# lead:     a person, sees all claims, may record a decision.
# agent:    the triage agent acting for one adjuster (same scope as that adjuster). May read and
#           write triage results. May NOT record a decision. People may not write triage results.
# observer: a monitoring system (Prometheus). May read /metrics and /me only: no claim, policy, result or decision.
ROLES = {"adjuster", "lead", "agent", "observer"}


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def load_keys(path: str | Path | None = None) -> dict[str, dict[str, str]]:
    p = Path(path or DEFAULT_KEYS_PATH)
    if not p.exists():
        return {}
    return {k["key_hash"]: k for k in json.loads(p.read_text(encoding="utf-8"))["keys"]}


def mint(adjuster: str, role: str, path: str | Path | None = None) -> str:
    if role not in ROLES:
        raise ValueError(f"role must be one of {sorted(ROLES)}")
    p = Path(path or DEFAULT_KEYS_PATH)
    existing = list(load_keys(p).values())
    key = "clmsn_" + secrets.token_urlsafe(24)
    existing.append({"key_hash": hash_key(key), "adjuster": adjuster, "role": role})
    p.write_text(json.dumps({"keys": existing}, indent=2) + "\n", encoding="utf-8")
    return key


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--adjuster")
    ap.add_argument("--role", default="adjuster")
    ap.add_argument("--keys-file")
    a = ap.parse_args()

    seats = [("alice", "adjuster"), ("bob", "adjuster"), ("lead", "lead"), ("alice", "agent"), ("bob", "agent")] if a.demo else []
    if a.adjuster:
        seats.append((a.adjuster, a.role))
    if not seats:
        ap.error("pass --demo or --adjuster NAME")
    print("# keys are shown once; only their hashes are stored")
    for name, role in seats:
        label = f"{name.upper()}_AGENT" if role == "agent" else name.upper()
        print(f"CLAIMSENSE_API_KEY_{label}={mint(name, role, a.keys_file)}   # {role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
