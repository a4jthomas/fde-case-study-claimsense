# Architecture

Status: DRAFT. Describes the target design. What exists today: the deterministic pipeline, guardrails, the read-only API and the golden gate. **The model brain is not built; only a deterministic mock brain exists.** The model boundary below is a design commitment, not shipped code.

## Diagram

Solid boxes are deterministic code. Boxes in the **MODEL JUDGMENT** zone are the only places a language model runs. Every arrow carries a flow label (D1 to D16, including D8b to D8d and D14b), defined in the table below.

```mermaid
flowchart LR
  subgraph CLIENT["Client systems (read-only, one write)"]
    CS[(Claims system)]
    PA[(Policy admin)]
    DM[(Document mgmt / OCR)]
  end

  subgraph DET["DETERMINISTIC CODE: decides every outcome"]
    GW["Governed API gateway<br/>key auth, per-adjuster scope, audit log"]
    LB["Load bundle<br/>{claim, policy, documents}"]
    IG["Input guardrail<br/>quarantine instruction-like text"]
    TR["Triage rules<br/>category, total loss, fraud signals"]
    EV["Evidence rules<br/>required vs on-file documents"]
    CV["Coverage rules<br/>verdict and payable math"]
    OG["Output guardrail<br/>payment must cite policy coverage"]
    HO["Handoff router<br/>first-match queue rules"]
    WR["Idempotent write-back"]
    AL[(Audit log)]
  end

  subgraph MODEL["MODEL JUDGMENT: advisory text only, never a decision"]
    NS["Narrative summarizer<br/>reads sanitized free text"]
    DR["Recommendation drafter<br/>wording only, numbers supplied by code"]
  end

  HQ["Human queues<br/>SIU, Coverage, Senior, Adjuster, Auto-approve"]

  AD["Adjuster seat (API key)"] -- "D1 request + key" --> GW
  GW -- "D2 scoped read" --> CS
  GW -- "D3 scoped read" --> PA
  GW -- "D4 metadata + OCR text" --> DM
  CS -- "D5 claim rows" --> LB
  PA -- "D6 policy row" --> LB
  DM -- "D7 document rows" --> LB
  LB -- "D8 bundle" --> IG
  IG -- "D9 sanitized text (quarantined fields withheld)" --> NS
  IG -- "D8b structured fields" --> TR
  TR -- "D8c classification, fraud signals" --> EV
  EV -- "D8d evidence status" --> CV
  NS -- "D10 summary text (untrusted output)" --> DR
  CV -- "D11 verdict, payable, citation (code-computed)" --> DR
  DR -- "D12 draft statement" --> OG
  OG -- "D13 checked statement or BLOCK" --> HO
  HO -- "D14 queue + payload" --> WR
  WR -- "D15 idempotent write via gateway" --> GW
  WR -- "D14b queue + payload" --> HQ
  GW -. "D16 every request" .-> AL
```

## Data flow table

| Flow | From, to | Payload | Boundary notes |
|---|---|---|---|
| D1 | Adjuster seat to gateway | Bearer key, claim id | Identity is the adjuster; agent cannot widen scope |
| D2 | Gateway to claims | Scoped claim read | 403 if not the assigned adjuster |
| D3 | Gateway to policy admin | Policy read, only if one of the caller's claims references it | Holder names fetched only if the source cannot omit them; never passed on |
| D4 | Gateway to document mgmt | Document metadata, OCR status, later OCR text | OCR text is untrusted free text |
| D5 to D7 | Rows returned by the three systems (shown on the same two-way arrows as D2 to D4), then passed by the gateway to the bundle | Claim, policy, document rows | Typed per `04-integration-contracts.md` |
| D8 | Bundle to input guardrail | `{claim, policy or null, documents[]}` | Policy may be missing; agent must cope |
| D8b | Guardrail to triage | Structured fields only (numbers, enums, dates) | **Rules never read free text** |
| D8c | Triage to evidence | Category, total-loss flag, fraud signals | Code to code |
| D8d | Evidence to coverage | Document status per required type, data flags | Code to code |
| D9 | Guardrail to model | Sanitized free text; quarantined fields withheld | Only path free text reaches a model |
| D10 | Model to drafter | Summary text | Untrusted: output is never parsed for decisions |
| D11 | Coverage rules to drafter | Verdict, payable, policy citation | Computed by code; the model cannot change a number |
| D12 | Drafter to output guardrail | Draft statement | Must carry `[policy POL-... §coverage]` |
| D13 | Output guardrail to router | Statement or `BLOCKED` | Blocked output goes to a human, never to the claimant |
| D14 | Router to write-back | Queue, payload, `payment_status` | Anything but `AUTO_APPROVE` is `HELD_FOR_HUMAN_REVIEW` |
| D14b | Write-back to human queues | Queue and handoff payload | What the adjuster or SIU reviewer sees |
| D15 | Write-back to claims, through the gateway | Queue assignment and recommendation | Idempotent; the only write in the system |
| D16 | Gateway to audit log | `ts, adjuster, method, path, status, decision` | Append-only |

## Deterministic vs model: the explicit boundary

| Decision | Owner | Why |
|---|---|---|
| Category, total loss, fraud signals, coverage verdict, payable amount | **Code** | Reproducible, testable, auditable |
| Queue assignment (SIU, coverage, senior, adjuster, auto-approve) | **Code** | Adverse and money-moving outcomes are a human decision; the router only picks which human |
| Access scope and authentication | **Code** | Never delegated to a model |
| Quarantine of instruction-like text | **Code** | A pattern gate before any model sees text |
| Payment citation check | **Code** | Tripwire verifies the model's wording |
| Summarizing narrative and OCR free text for the adjuster | **Model** | Language task; advisory only |
| Wording the recommendation statement | **Model** | Numbers and citation are injected by code |

**Boundary rules:** (1) a model output is never parsed to set a queue, amount, status or scope; (2) the model never receives quarantined fields; (3) any model failure, timeout or blocked output degrades to `ADJUSTER_REVIEW` with a templated statement, not to a guess; (4) the model's role can be removed entirely and the routing is unchanged, which is why the mock brain produces identical queues.
