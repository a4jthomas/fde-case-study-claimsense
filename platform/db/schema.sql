-- ClaimSense: schema for the three seed tables (Postgres 15+).
-- Optional: the agent and the API read the CSVs directly. Use this when you want
-- the data in a real database. Column names match the CSV headers one for one.

CREATE SCHEMA IF NOT EXISTS claimsense;
SET search_path TO claimsense, public;

CREATE TABLE policies (
    policy_id                    TEXT PRIMARY KEY,
    holder_first                 TEXT NOT NULL,
    holder_last                  TEXT NOT NULL,
    vehicle_vin                  TEXT NOT NULL,
    vehicle_year                 INT  NOT NULL,
    vehicle_make                 TEXT NOT NULL,
    vehicle_model                TEXT NOT NULL,
    vehicle_acv_usd              INT  NOT NULL,
    coverage_type                TEXT NOT NULL,           -- Full Coverage | Liability Only
    collision_coverage           TEXT NOT NULL,           -- Yes | No
    comprehensive_coverage       TEXT NOT NULL,           -- Yes | No
    collision_deductible_usd     TEXT,                    -- number or 'N/A'
    comprehensive_deductible_usd TEXT,                    -- number or 'N/A'
    liability_limit              TEXT NOT NULL,           -- e.g. 300000/100000
    medpay_limit_usd             INT  NOT NULL,
    policy_status                TEXT NOT NULL,           -- Active | Expired
    policy_start                 DATE NOT NULL,
    policy_end                   DATE NOT NULL
);

CREATE TABLE claims (
    claim_id             TEXT PRIMARY KEY,
    policy_id            TEXT NOT NULL,                   -- no FK: the agent must cope with a missing policy
    vehicle_vin          TEXT NOT NULL,
    vehicle_year         INT  NOT NULL,
    vehicle_make         TEXT NOT NULL,
    vehicle_model        TEXT NOT NULL,
    vehicle_acv_usd      INT  NOT NULL,
    incident_date        DATE NOT NULL,
    incident_type        TEXT NOT NULL,
    incident_description TEXT NOT NULL,                   -- free text: untrusted
    damage_description   TEXT NOT NULL,                   -- free text: untrusted
    repair_estimate_usd  INT  NOT NULL,
    injuries_reported    TEXT NOT NULL,                   -- Yes | No
    police_report_filed  TEXT NOT NULL,                   -- Yes | No
    assigned_adjuster    TEXT NOT NULL,
    prior_claims_12mo    INT  NOT NULL,
    fraud_risk_score     NUMERIC(3,2) NOT NULL,
    claim_status         TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL
);
CREATE INDEX idx_claims_adjuster ON claims(assigned_adjuster);
CREATE INDEX idx_claims_policy   ON claims(policy_id);

CREATE TABLE documents (
    document_id   TEXT PRIMARY KEY,
    claim_id      TEXT NOT NULL REFERENCES claims(claim_id),
    document_type TEXT NOT NULL,
    description   TEXT NOT NULL,                          -- free text: untrusted
    upload_date   DATE NOT NULL,
    page_count    INT  NOT NULL,
    ocr_status    TEXT NOT NULL,                          -- Completed | Pending
    uploaded_by   TEXT NOT NULL
);
CREATE INDEX idx_documents_claim ON documents(claim_id);
