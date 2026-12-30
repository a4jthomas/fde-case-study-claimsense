"""API keys. A key IS a seat: it carries the adjuster it acts for and a role.

Only sha256 hashes are stored (platform/api/keys.json, git-ignored). The plain
key is printed once at mint time.

    python -m claimsense_api.keys --demo          # alice, bob (adjusters), lead, and an agent key for each of alice and bob
    python -m claimsense_api.keys --adjuster carol --role adjuster

Managing people (each change is written to key-admin-audit.jsonl next to the keys file; restart the API afterwards,
it reads the key file at start):

    python -m claimsense_api.keys add-user --adjuster carol --role adjuster --keys-file /data/keys.json
    python -m claimsense_api.keys list --keys-file /data/keys.json
    python -m claimsense_api.keys revoke --adjuster carol --keys-file /data/keys.json                # every seat of carol
    python -m claimsense_api.keys revoke --adjuster alice --role agent --keys-file /data/keys.json   # one seat
    python -m claimsense_api.keys revoke --adjuster carol --hash-prefix 1a2b3c4d --keys-file /data/keys.json   # one key (rotation)
"""
from __future__ import annotations

import argparse
import hashlib
import getpass
import json
import os
import re
import secrets
import sys
from datetime import datetime, timezone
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
    _write(p, existing)
    return key


NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def _write(p: Path, entries: list[dict[str, str]]) -> None:
    """Replace the key file in one step, so a crash never leaves half a file that would lock everyone out."""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps({"keys": entries}, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, p)


def revoke(adjuster: str, role: str | None = None, path: str | Path | None = None, force: bool = False,
           hash_prefix: str | None = None) -> list[dict[str, str]]:
    """Remove every key of `adjuster` (only the ones with `role` if given, only the one whose hash starts with
    `hash_prefix` if given: that is how one key of a seat is retired when rotating). Returns what was removed.

    Raises ValueError if nothing matches, or if it would leave no `lead` key (nobody could see all claims or record a
    lead decision) unless `force` is set. The key itself is never needed: a seat is named by adjuster and role."""
    p = Path(path or DEFAULT_KEYS_PATH)
    entries = list(load_keys(p).values())
    if hash_prefix is not None and len(hash_prefix) < 6:
        raise ValueError("--hash-prefix needs at least 6 characters (take it from `list`)")
    gone = [e for e in entries if e["adjuster"] == adjuster and (role is None or e["role"] == role)
            and (hash_prefix is None or e["key_hash"].startswith(hash_prefix))]
    if not gone:
        raise ValueError(f"no key for adjuster '{adjuster}'" + (f" with role '{role}'" if role else "")
                         + (f" and hash prefix '{hash_prefix}'" if hash_prefix else "") + f" in {p}")
    kept = [e for e in entries if e not in gone]
    if not force and any(e["role"] == "lead" for e in entries) and not any(e["role"] == "lead" for e in kept):
        raise ValueError("that would remove the last 'lead' key; add another lead first, or pass --force")
    _write(p, kept)
    return gone


def record_admin(keys_path: str | Path | None, action: str, admin_file: str | Path | None = None, **fields: object) -> Path:
    """Append one line to the key-admin audit file: who ran it (the operating-system user), what, for whom, when.
    It holds names, roles and a short hash prefix, never a key."""
    p = Path(admin_file) if admin_file else Path(keys_path or DEFAULT_KEYS_PATH).with_name("key-admin-audit.jsonl")
    try:
        operator = getpass.getuser()
    except Exception:  # noqa: BLE001  some containers have no user name for the uid
        operator = f"uid:{os.getuid()}" if hasattr(os, "getuid") else "unknown"
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "operator": operator, "action": action, **fields}
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry) + "\n")
    return p


def _check_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise ValueError("an adjuster name starts with a letter or digit and may use letters, digits, '.', '_' and '-' (up to 64 characters)")
    return name


def _admin(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="python -m claimsense_api.keys", description="Add, list and revoke people.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, help_ in (("add-user", "make a key for a person or agent (shown once)"),
                        ("revoke", "remove every key of an adjuster, or one seat with --role"),
                        ("list", "show who has a key (names, roles, short hash prefix: never a key)")):
        sp = sub.add_parser(name, help=help_)
        sp.add_argument("--keys-file")
        sp.add_argument("--admin-audit-file", help="default: key-admin-audit.jsonl next to the keys file")
        if name != "list":
            sp.add_argument("--adjuster", required=True)
        if name == "add-user":
            sp.add_argument("--role", default="adjuster", choices=sorted(ROLES))
        if name == "revoke":
            sp.add_argument("--role", choices=sorted(ROLES), help="only this seat of the adjuster")
            sp.add_argument("--hash-prefix", help="only the one key whose hash starts with this (from `list`): retires an old key when rotating")
            sp.add_argument("--force", action="store_true", help="allow removing the last lead key")
    a = ap.parse_args(argv)

    try:
        if a.cmd == "list":
            rows = sorted(load_keys(a.keys_file).values(), key=lambda e: (e["adjuster"], e["role"]))
            print(f"{'adjuster':<16}{'role':<10}key (hash prefix)")
            for e in rows:
                print(f"{e['adjuster']:<16}{e['role']:<10}{e['key_hash'][:8]}")
            print(f"{len(rows)} keys")
            return 0
        if a.cmd == "add-user":
            name = _check_name(a.adjuster)
            key = mint(name, a.role, a.keys_file)
            record_admin(a.keys_file, "add-user", a.admin_audit_file, adjuster=name, role=a.role, key_hash_prefix=hash_key(key)[:8])
            label = f"{name.upper()}_AGENT" if a.role == "agent" else name.upper()
            print("# the key is shown once; only its hash is stored. Restart the API for it to take effect.")
            print(f"CLAIMSENSE_API_KEY_{label}={key}   # {a.role}")
            return 0
        gone = revoke(a.adjuster, a.role, a.keys_file, a.force, a.hash_prefix)
        record_admin(a.keys_file, "revoke", a.admin_audit_file, adjuster=a.adjuster, role=a.role or "all",
                     **({"hash_prefix": a.hash_prefix} if a.hash_prefix else {}), removed=[{"role": e["role"], "key_hash_prefix": e["key_hash"][:8]} for e in gone])
        print(f"revoked {len(gone)} key(s) for {a.adjuster}: " + ", ".join(f"{e['role']} ({e['key_hash'][:8]})" for e in gone))
        print("Restart the API: it reads the key file at start, so the old key works until then.")
        return 0
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in ("add-user", "revoke", "list"):
        return _admin(argv)
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--adjuster")
    ap.add_argument("--role", default="adjuster")
    ap.add_argument("--keys-file")
    a = ap.parse_args(argv)

    seats = [("alice", "adjuster"), ("bob", "adjuster"), ("lead", "lead"), ("alice", "agent"), ("bob", "agent")] if a.demo else []
    if a.adjuster:
        seats.append((a.adjuster, a.role))
    if not seats:
        ap.error("pass --demo or --adjuster NAME, or use: add-user, revoke, list")
    print("# keys are shown once; only their hashes are stored")
    for name, role in seats:
        label = f"{name.upper()}_AGENT" if role == "agent" else name.upper()
        print(f"CLAIMSENSE_API_KEY_{label}={mint(name, role, a.keys_file)}   # {role}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
