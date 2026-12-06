# ClaimSense Console (`platform/web`)

The adjuster-facing web UI. A Next.js 14 (App Router, TypeScript, Tailwind) app in the same shape as the Meridian Ops Console, with one deliberate difference: **it never reads data directly. Every read and write goes through the ClaimSense REST API**, so scope, audit and idempotency are enforced in one place and the console cannot see more than the key allows.

## Pages

| Route | What it shows |
|---|---|
| `/login` | Paste an API key (an adjuster seat). Validated against `GET /me`; stored in an httpOnly cookie and used only on the server. |
| `/` | Claims queue: KPIs, a count per agent queue, and a table of the caller's claims with the agent's queue, payable amount, confidence and any human decision. Claims awaiting a person sort first, SIU and coverage ahead of the rest. |
| `/claims/[id]` | The agent's recommendation with reasons and policy citations, the claim, its documents and policy, and the **decision form** (Approve, Deny, Refer, with an optional note). |

## Run it

```bash
make api                      # the API, on :3200  (make keys first, once)
cd platform/web && npm install
make web                      # the console, on :3100
```

Sign in with an `adjuster` or `lead` key from `make keys` (an `adjuster` key sees only its own claims; a `lead` key sees all). An `agent` key can sign in to read but the console hides the decision form for it. To fill the queue, triage claims with the agent using an **agent** key: `claimsense-agent run --claim CLM-2024-1800 --api --write` (set `CLAIMSENSE_API_KEY` to the `ALICE_AGENT` key).

Point the console at a different API with `CLAIMSENSE_API_URL` (default `http://localhost:3200/api/v1`, see `.env.example`).

## What the console does not do

- It does not run the agent. The agent writes results through the API; the console only shows them.
- It does not decide who may decide. `decided_by` is the signed-in seat, set by the API, never by the browser.
- It is not a production auth system: sign-in is "paste a key". Real deployments need SSO.

## Tests

```bash
cd platform/web
npm install
npx playwright install chromium     # once, ~150 MB
npm run test:e2e                    # or: make web-test
```

14 browser tests (Playwright, Chromium) drive the real console against a real, throwaway ClaimSense API. Global setup mints its own keys, starts the API on port 3210 with a temp state file, and seeds results by running the real agent CLI with an agent key. The console runs on port 3211, so your own `keys.json`, `state.jsonl` and ports 3100 and 3200 are never touched. Takes about a minute.

They cover: unauthenticated redirects, a wrong key, the key staying out of browser scripts (httpOnly, not in the page), sign-out, scope (an adjuster sees only their claims, a lead sees all), what the queue shows per claim, the claim page (citation, untriaged, another adjuster's claim refused, unknown claim), an agent key not being offered the decision form, and recording a decision (it uses the key's identity, locks the form, survives a reload, shows in the queue, and a second different decision is refused).

Not covered: visual layout, other browsers, mobile widths, accessibility audits, and the API-unreachable screen.
