"""Two-adjuster RBAC demo: the same request with two identities.

Starts the API on a free port with throwaway keys, then shows:
  1. alice's agent triages alice's claim over the API           -> allowed
  2. bob's agent asks for the same claim                        -> 403
  3. the lead reads everything                                  -> allowed
  4. the audit log with the allow/deny decisions

    python labs/rbac_demo.py
"""
import contextlib
import io
import json
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent" / "src"))
sys.path.insert(0, str(ROOT / "platform" / "api"))

from claimsense_agent.data import ApiRepo  # noqa: E402
from claimsense_agent.pipeline import run_pipeline  # noqa: E402
from claimsense_agent.trace import Tracer  # noqa: E402
from claimsense_api.keys import mint  # noqa: E402
from claimsense_api.server import make_server  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CLAIM = "CLM-2024-1800"  # assigned to alice

with tempfile.TemporaryDirectory() as tmp:
    keys, audit = Path(tmp) / "keys.json", Path(tmp) / "audit.jsonl"
    k_alice, k_bob, k_lead = mint("alice", "adjuster", keys), mint("bob", "adjuster", keys), mint("lead", "lead", keys)
    srv = make_server(0, keys_path=keys, audit_path=audit)
    base = f"http://127.0.0.1:{srv.server_address[1]}/api/v1"
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    print(f"API up at {base}\n")

    print(f"1. alice's agent triages {CLAIM} (assigned to alice)")
    with contextlib.redirect_stdout(io.StringIO()):
        sc = run_pipeline(ApiRepo(base, k_alice), CLAIM, tracer=Tracer())
    print(f"   -> allowed: queue={sc.queue}, payable=${sc.payable_usd:,}\n")

    print(f"2. bob's agent asks for the same claim")
    try:
        ApiRepo(base, k_bob).get_claim_bundle(CLAIM)
        print("   -> UNEXPECTED: allowed")
    except PermissionError as e:
        print(f"   -> denied: {e}\n")

    n = len(ApiRepo(base, k_lead).available_claims())
    print(f"3. lead lists claims -> sees {n}; alice sees {len(ApiRepo(base, k_alice).available_claims())}, "
          f"bob sees {len(ApiRepo(base, k_bob).available_claims())}\n")

    print("4. audit log (identity, path, status, decision)")
    for line in audit.read_text().splitlines():
        e = json.loads(line)
        if e["path"].startswith("/api/v1/claims/CLM"):
            print(f"   {e['adjuster']:<6} {e['path']:<44} {e['status']} {e['decision']}")
    srv.shutdown()
    srv.server_close()
