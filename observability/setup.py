"""One-time setup for the observability stack (Prometheus + Grafana). Standard library only.

    docker compose up -d --build            # the stack must be running first
    python observability/setup.py           # creates the two secrets, then restarts the API so it knows the new key
    docker compose --profile observability up -d

On the AWS server (see deploy/aws/README.md) add --aws, so it talks to deploy/aws/docker-compose.prod.yml:

    python observability/setup.py --aws
    docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env --profile observability up -d --build

It creates, under observability/secrets/ (git-ignored):
  * prometheus/prometheus.key    a read-only "observer" API key. It may read /api/v1/metrics and /api/v1/me and nothing else.
  * grafana/admin-password       a random password for the Grafana admin login.

It never prints either secret. It is safe to run again: existing secrets are kept unless you pass --rotate-key.
"""
from __future__ import annotations

import argparse
import re
import secrets
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRETS = ROOT / "observability" / "secrets"
KEY_RE = re.compile(r"CLAIMSENSE_API_KEY_\w+=(clmsn_[A-Za-z0-9_\-]+)")
LOCAL_COMPOSE = ["docker", "compose"]
AWS_COMPOSE = ["docker", "compose", "-f", "deploy/aws/docker-compose.prod.yml", "--env-file", "deploy/aws/.env"]


def parse_key(output: str) -> str:
    m = KEY_RE.search(output or "")
    if not m:
        raise ValueError("the key command printed no key")
    return m.group(1)


def write_secret(path: Path, value: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value + "\n", encoding="utf-8", newline="\n")
    try:
        path.chmod(0o644)  # Prometheus and Grafana run as other users inside their containers and must read it
    except OSError:
        pass


def ensure_grafana_password(secrets_dir: Path | None = None) -> tuple[Path, bool]:
    path = (secrets_dir or SECRETS) / "grafana" / "admin-password"
    if path.exists() and path.read_text(encoding="utf-8").strip():
        return path, False
    write_secret(path, secrets.token_urlsafe(18))
    return path, True


def mint_observer_key(run=subprocess.run, compose: list[str] | None = None) -> str:
    compose = compose or LOCAL_COMPOSE
    cmd = [*compose, "exec", "-T", "api", "python", "-m", "claimsense_api.keys",
           "--adjuster", "prometheus", "--role", "observer", "--keys-file", "/data/keys.json"]
    r = run(cmd, cwd=ROOT, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"could not mint the key: is the stack running? Start it with `{' '.join(compose)} up -d --build`.\n" + (r.stderr or "")[-400:])
    return parse_key(r.stdout)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rotate-key", action="store_true", help="mint a new observer key even if one exists (the old one stays valid until you retire it: python -m claimsense_api.keys revoke --adjuster prometheus --hash-prefix ...)")
    ap.add_argument("--aws", action="store_true", help="use deploy/aws/docker-compose.prod.yml and deploy/aws/.env (run this on the AWS server)")
    ap.add_argument("--no-restart", action="store_true", help="do not restart the API (it only reads its keys file at start-up)")
    a = ap.parse_args(argv)
    compose = AWS_COMPOSE if a.aws else LOCAL_COMPOSE

    pw, created = ensure_grafana_password()
    print(("created" if created else "kept") + f" the Grafana admin password: {pw.relative_to(ROOT)}  (user: admin)")

    keyfile = SECRETS / "prometheus" / "prometheus.key"
    if keyfile.exists() and keyfile.read_text(encoding="utf-8").strip() and not a.rotate_key:
        print(f"kept the Prometheus observer key: {keyfile.relative_to(ROOT)}")
        return 0
    try:
        key = mint_observer_key(compose=compose)
    except (RuntimeError, OSError, ValueError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    write_secret(keyfile, key)
    print(f"minted the Prometheus observer key: {keyfile.relative_to(ROOT)}")
    if not a.no_restart:
        r = subprocess.run([*compose, "restart", "api"], cwd=ROOT, capture_output=True, text=True)
        if r.returncode != 0:
            print(f"ERROR: could not restart the API; run `{' '.join(compose)} restart api` yourself so it loads the new key.", file=sys.stderr)
            return 2
        print("restarted the API so it knows the new key")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
