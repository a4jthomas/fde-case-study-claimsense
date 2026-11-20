"""In-memory store loaded from the seed CSVs."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "db" / "seed" / "data"

_INT = {
    "claims": ["vehicle_year", "vehicle_acv_usd", "repair_estimate_usd", "prior_claims_12mo"],
    "policies": ["vehicle_year", "vehicle_acv_usd", "medpay_limit_usd"],
    "documents": ["page_count"],
}
_BOOL = {
    "claims": ["injuries_reported", "police_report_filed"],
    "policies": ["collision_coverage", "comprehensive_coverage"],
    "documents": [],
}
_MONEY_OR_NONE = {"policies": ["collision_deductible_usd", "comprehensive_deductible_usd"]}


def _typed(kind: str, row: dict[str, str]) -> dict[str, Any]:
    out: dict[str, Any] = dict(row)
    for k in _INT[kind]:
        out[k] = int(float(row[k]))
    for k in _BOOL[kind]:
        out[k] = row[k].strip().lower() in {"yes", "true", "1"}
    for k in _MONEY_OR_NONE.get(kind, []):
        out[k] = None if row[k].strip() in {"", "N/A"} else int(float(row[k]))
    if kind == "claims":
        out["fraud_risk_score"] = float(row["fraud_risk_score"])
    return out


def _read(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class Store:
    def __init__(self, data_dir: str | Path | None = None):
        d = Path(data_dir or DEFAULT_DATA_DIR)
        self.claims = {r["claim_id"]: _typed("claims", r) for r in _read(d / "claimsense_claims.csv")}
        self.policies = {r["policy_id"]: _typed("policies", r) for r in _read(d / "claimsense_policies.csv")}
        self.documents: dict[str, list[dict[str, Any]]] = {}
        for r in _read(d / "claimsense_documents.csv"):
            self.documents.setdefault(r["claim_id"], []).append(_typed("documents", r))
