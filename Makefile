# ClaimSense: one entry point for everything. `make help` lists targets.
# Needs GNU make and a POSIX shell (Git Bash or WSL on Windows). If you don't have
# make, every target is a one-liner; copy the command from here.
.DEFAULT_GOAL := help
SHELL := /bin/bash
PY    ?= python
CLAIM ?= CLM-2024-1800
PORT  ?= 3200
BRAIN ?= mock

.PHONY: help eval-live observe observe-down dashboard handover-docx handover-bundle agent eval evaluate promptfoo smoke test api keys rbac two-user injection-demo list tripwire brain-check report report-live web web-test db db-down

help: ## show this list
	@grep -hE '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN{FS=":.*?## "}{printf "  %-12s %s\n", $$1, $$2}'

list: ## list the 20 seed claim ids
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent list

agent: ## triage one claim (CLAIM=CLM-2024-1800 BRAIN=mock|bedrock)
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent run --claim $(CLAIM) --brain $(BRAIN)

eval-live: ## the golden gate with a LIVE model required (BRAIN=bedrock|litellm|openai; sends claim text to the provider and costs money)
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent eval --suite golden --min-pass 0.9 --brain $(or $(BRAIN),litellm) --require-model

tripwire: ## show the output guardrail blocking an uncited payment statement
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent run --claim $(CLAIM) --mock --demo-tripwire

eval: ## the full golden gate (214 cases: 20 real, generated, adversarial in labelled families incl. poisoned documents)
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent eval --suite golden --min-pass 0.9 --mock

evaluate: ## score the wording of every recommendation: rule checks + negative controls (JUDGE=litellm adds the LLM judge)
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent evaluate --mock --suite golden $(if $(JUDGE),--judge $(JUDGE),)

observe: ## start Prometheus + Grafana (needs Docker and `docker compose up -d --build` first; one-time setup included)
	$(PY) observability/setup.py
	docker compose --profile observability up -d --build
	@echo "Grafana http://localhost:3300 (user admin, password in observability/secrets/grafana/admin-password); Prometheus http://localhost:9090"

observe-down: ## stop Prometheus, Grafana and the agent exporter (keeps their data volumes)
	docker compose --profile observability stop prometheus grafana agent-exporter

handover-docx: ## rebuild the Word copies of the handover pack (docs/handover/word) from the markdown
	cd docs/handover/tools && npm ci && node md_to_docx.js

handover-bundle: ## zip the whole handover (documents, Word copies, engagement folder, evidence, demo) with a checksum manifest: dist/ClaimSense-Handover-Bundle.zip
	$(PY) docs/handover/tools/build_bundle.py

dashboard: ## rebuild both Grafana dashboards (claimsense.json, claimsense-claims.json) from their builders
	$(PY) observability/build_dashboard.py
	$(PY) observability/build_claims_dashboard.py

promptfoo: ## the second evaluator, built on promptfoo (first use installs about 650 MB; JUDGE=1 grades a live model)
	cd evals/promptfoo && $(PY) gate.py --install $(if $(JUDGE),--judge,)

brain-check: ## ping Bedrock; if reachable, run the golden gate with the live brain (needs boto3 + aws.env)
	$(PY) agent/tools/bedrock_check.py

report: ## measure success criteria A1-A6 (golden set, 500 randomized claims, access matrix, retry storm)
	$(PY) agent/tools/report.py --out evidence/09-criteria-report.txt

report-live: ## the same criteria report with the LIVE Bedrock brain on A1-A4 (needs access; run brain-check first)
	$(PY) agent/tools/report.py --brain bedrock --out evidence/10-criteria-report-live.txt

smoke: ## the 20 real claims only
	cd agent && PYTHONPATH=src $(PY) -m claimsense_agent eval --suite smoke --min-pass 0.9 --mock

test: ## agent + API unit tests
	cd agent && $(PY) -m unittest discover -s tests
	cd platform/api && $(PY) -m unittest discover -s tests

keys: ## mint demo API keys (alice, bob, lead); shown once
	cd platform/api && $(PY) -m claimsense_api.keys --demo

api: ## serve the REST API (port 3200; PORT=3300 to change)
	cd platform/api && $(PY) -m claimsense_api --port $(PORT)

web: ## the adjuster console on :3100 (needs `make api` running; first time: cd platform/web && npm install)
	cd platform/web && npm run dev

web-test: ## browser tests for the console (Playwright; first time: cd platform/web && npm install && npx playwright install chromium)
	cd platform/web && npm run test:e2e

rbac: ## the two-adjuster 200/403 demo, self-contained
	$(PY) labs/rbac_demo.py

injection-demo: ## the same claim clean and with hostile text planted in it: quarantined, never auto-approved
	$(PY) labs/injection_demo.py

two-user: ## record the same claim requested by two users, with both responses and the audit lines
	$(PY) labs/two_user_access_test.py

db: ## optional: Postgres in Docker + schema + CSV load
	cd platform/db && docker compose up -d
	@until (cd platform/db && docker compose exec -T claimsense-db pg_isready -U claimsense >/dev/null 2>&1); do sleep 1; done
	cd platform/db && ./load.sh

db-down: ## stop Postgres
	cd platform/db && docker compose down
