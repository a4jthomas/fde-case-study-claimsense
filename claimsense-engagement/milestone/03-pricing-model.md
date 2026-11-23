# Pricing Model

Status: DRAFT. Every number below is an **illustrative assumption** to be replaced once the Client confirms volumes and the model provider is chosen. Nothing here is a quote.

## Structure

Fixed-fee pilot plus a usage pass-through, then an optional run-rate.

| Component | Basis | Illustrative amount |
|---|---|---|
| Pilot fee (5 weeks, fixed) | Team hours x blended rate | $84,000 |
| Model and infrastructure pass-through (pilot) | Actual usage, capped | up to $1,500 |
| Change-request reserve | 10% of pilot fee, billed only if used | up to $8,400 |
| Optional run-rate after acceptance | Support retainer + usage | $9,000 per month plus usage |

## Pilot fee derivation

| Assumption | Value |
|---|---|
| Duration | 5 weeks, 40 hours per person per week |
| Team | 1 forward-deployed engineer lead, 1 engineer, 0.2 FTE engagement manager |
| Hours | (1 + 1 + 0.2) x 40 x 5 = 440 |
| Blended rate | $190 per hour `TO CONFIRM` |
| Pilot fee | 440 x $190 = $83,600, rounded to $84,000 |

## Usage cost model

Model cost per claim = (input tokens x price in) + (output tokens x price out). Routing, coverage and guardrails run as code and cost no tokens.

| Assumption | Value |
|---|---|
| Model calls per claim | 2 (summarize, draft) |
| Tokens per claim | 5,000 input, 800 output |
| Illustrative price | $3 per million input, $15 per million output `TO CONFIRM provider` |
| Cost per claim | 0.005 x $3 + 0.0008 x $15 = about $0.027 |
| Pilot volume | 2,000 claims (labeling, shadow mode, evaluation runs) |
| Pilot model spend | about $54, plus re-runs; capped at $1,500 with infrastructure |
| Steady state | 5,000 claims per month = about $135 per month in model usage |

Model spend is small next to labor; the real cost drivers are integration effort and Client-side labeling time.

## Value assumptions (to validate, not to promise)

| Input | Status |
|---|---|
| Adjuster minutes per claim today | **Unknown.** Needed from the Client |
| Share of claims needing rework | **Unknown** |
| Cost of a wrongly paid or wrongly denied claim | **Unknown** |
| Seed result | 1 of 20 claims (5%) auto-approves, deliberately conservative |

Break-even is `claims per month x minutes saved per claim x loaded adjuster rate`. With the placeholder inputs below, to show the shape only: 5,000 claims, 10 minutes saved on 40% of claims, $45 per loaded hour = 5,000 x 0.4 x (10/60) x $45 = $15,000 per month, against a $9,000 run-rate plus about $135 usage. These are placeholders; no savings figure should be shown to the Client until the baseline exists.

## What is not included

Production hosting, Client-side licensing for the three source systems, legal review, and any work after the five weeks other than the optional run-rate.

## Sensitivities

- Rate or headcount change moves the pilot fee linearly.
- A larger model, or sending full OCR text, raises tokens per claim; recompute with the formula.
- Delayed system access extends the timeline and, if hours are added, the fee (see change control in the SOW).
