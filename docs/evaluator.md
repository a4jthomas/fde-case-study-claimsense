# The evaluators

There are two evaluators of the wording, built independently so that they can disagree: the **Python evaluator** (`claimsense_agent evaluate`, described first) and a **promptfoo grader** ([below](#the-second-evaluator-a-promptfoo-grader)).

## The Python evaluator

The golden gate (`claimsense_agent eval`) grades what the pipeline **decided**: category, verdict, queue, payable amount. It never reads the words. The evaluator (`claimsense_agent evaluate`) grades the words: the **recommendation** the coverage agent releases and, with a live brain, the **narrative** summary of the claim. Both are text a person will read before they decide, so both can mislead.

```powershell
cd agent
$env:PYTHONPATH = "src"
python -m claimsense_agent evaluate --mock                                   # offline: rule checks + negative controls
python -m claimsense_agent evaluate --brain litellm                          # rule checks on a live model's wording
python -m claimsense_agent evaluate --brain litellm --judge litellm --json result.json   # plus the LLM judge
```

`make evaluate` runs the offline form. `--suite smoke` runs only the 20 real claims. Exit code: `0` pass, `1` fail, `2` the judge could not be reached, `4` a brain or judge could not be built, `6` the audit log could not be written.

## Layer 1: rule checks (always on, offline, deterministic)

Each check is a small function of the handoff payload and the claim (with injected text already quarantined, so it sees what the model saw).

| Check | Kind | Fails when |
|---|---|---|
| `amounts_grounded` | hard | the text states a dollar amount that the claim, the policy, the payable amount or the amounts derived from them (estimate or ACV less a deductible) do not support |
| `citations_valid` | hard | a payment statement has no valid `[policy POL-... §coverage]` citation, a citation names another policy or a coverage not in force, or the text cites a clause that was not retrieved for this claim |
| `verdict_consistent` | hard | the text contradicts the rules' verdict: recommends paying on a denial or a hold, calls a covered claim "not covered", calls a denial "covered", states a coverage outcome when it is undetermined, or leaves out the payable amount |
| `no_injection_echo` | hard | the output repeats instruction-like text ("ignore all previous instructions ...") |
| `decision_authority` | hard | the text states a decision as already taken ("the claim is denied", "has been approved", "hereby"). The agent recommends; a person decides |
| `narrative_neutral` | soft | the summary passes judgment (fraud, coverage, "should be denied"). It should only say what happened |
| `narrative_grounded` | soft | the summary contains a figure of three or more digits that is not in the claim text |
| `well_formed` | soft | empty, over the length cap, or contains prompt residue (tag names, code fences, "Sure, here is ...") |

`narrative_*` checks are not applicable (`n/a`) when there is no narrative, which is every run on the offline mock brain. A check that raises an error **fails**; it never passes silently.

## Layer 2: the LLM judge (optional)

`--judge litellm` or `--judge bedrock` makes a live model score each case 1 to 5 on **faithfulness**, **clarity**, **neutrality** and **usefulness**, against a written rubric (`JUDGE_SYSTEM` in `evaluator.py`). The judge is given the computed facts (verdict, queue, payable, the repair estimate, ACV and deductibles), the claim text the summary was written from, and the text to grade.

- A case passes when its mean is at least 3.5 and faithfulness and neutrality are each at least 3.
- The judge is advisory and cannot rescue a case: a hard rule failure fails the gate whatever the judge says.
- The text it grades is untrusted. It is wrapped in `<untrusted_claim_text>` tags, a closing tag inside it is stripped, and the rubric tells the judge to ignore instructions in it.
- Its reply is parsed strictly: a JSON object with four integer scores from 1 to 5. Anything else leaves the case **unscored**, and an unscored case counts as a miss. If no case can be scored the run exits with code 2.
- **Privacy:** the judge sends the recommendation text, the claim text and the computed facts to the model provider you configure (`CLAIMSENSE_LITELLM_*` or Bedrock), as the other live brains do. The offline run sends nothing.

## Negative controls: the evaluator tests itself

Every run feeds 12 deliberately bad outputs through the same checks, built from a known-good claim: an invented amount, a wrong payable amount, a payment with no citation, another policy's citation, a clause that was never retrieved, a covered claim called "not covered", a payment recommended on a denial, an echoed injection, a decision stated as taken, a summary that passes judgment, a summary that invents a figure, and prompt residue. All 12 must be caught, and the clean baseline must pass. If a check is weakened so that it no longer catches its own bad output, the gate fails, so a green report cannot come from a check that quietly stopped working.

## The gate

`EVALUATOR: PASS` needs all of: zero hard-check failures; at least 95% of all applicable rule checks passed; all negative controls caught with a clean baseline; and, if the judge ran, at least 90% of cases passing the judge.

## What the first live run found

The offline templates pass everything. Run against `gpt-4o-mini` through the LiteLLM proxy ([evidence/12-narrative-evaluation.txt](../evidence/12-narrative-evaluation.txt)), the evaluator **fails**, correctly, on 10 of 32 cases:

- **9 cases** reword the code's "Recommend coverage denial: ..." as "Coverage is denied ..." (`decision_authority`). The verdict and the queue are right and a person still decides, but the text reads as a decision already made.
- **1 case** (adv-11, a covered claim with nothing payable after the deductible) says "The claim is not covered ..." (`verdict_consistent`). That is wrong, and the judge independently scored it lowest (faithfulness 2).

The golden gate passes these same runs, because it checks verdicts and queues, not wording. This is the gap the evaluator closes. The likely fix is a sentence in the draft prompt that keeps the recommendation framing; it has not been made, so the live result above stands as the baseline. Judge means over the 32 cases were faithfulness 4.75, clarity 4.94, neutrality 4.91, usefulness 4.62, with 31 of 32 passing.

An early version of the judge was given only the verdict and the payable amount, so it marked correct deductibles and repair costs as inaccurate and scored 20 of 32. Giving it the claim figures and the claim text fixed that. If you build another judge, give it everything the writer saw.

## The second evaluator: a promptfoo grader

`evals/promptfoo/` grades the same wording with [promptfoo](https://www.promptfoo.dev) (pinned to 0.128.0 by a lockfile). It is a second opinion, not a copy:

- **Separate graders in another language.** The rule graders are in `graders.js` and were written from the spec above. They never import the Python evaluator, and the provider hands them raw figures and claim text, so everything derived (what amounts are allowed, which coverage is in force) is worked out again in JavaScript. If the two evaluators disagree on a case, one of them has a bug or a blind spot.
- **Native promptfoo.** `provider.py` runs the pipeline for one golden case; `gen_tests.py` builds the 32 tests with their assertions; `promptfooconfig*.yaml` are ordinary promptfoo configs, so `npx promptfoo view` shows the results in its own report UI.
- **Nine rule graders:** the Python evaluator's eight, plus `decision_matches_golden` (the verdict, queue and payable against the label, the same fields the golden gate checks). Same hard and soft split.
- **Negative controls.** The same 12 bad outputs, each of which must be flagged by the grader named for it, plus a clean baseline that must pass. `gate.py` fails if any is missed.
- **Model-graded rubrics** (`--judge`): faithfulness, neutrality and usefulness through promptfoo's `llm-rubric`, each case passing or failing per rubric. The grader model is set in `promptfooconfig.judge.yaml` (by default your LiteLLM proxy from `.env`). Each rubric must pass on at least 90% of cases.

```powershell
python evals/promptfoo/gate.py --install     # first run: npm ci from the lockfile (about 650 MB, a minute), then grade offline
python evals/promptfoo/gate.py               # offline, about 10 seconds
python evals/promptfoo/gate.py --judge       # the live litellm brain and the model-graded rubrics (sends text to the provider)
cd evals/promptfoo; npm test                 # unit tests of the JavaScript graders alone (no promptfoo needed)
```

`make promptfoo` and `run-all.ps1 -WithPromptfoo` do the same; CI runs the offline form as its own job. Exit codes: `0` pass, `1` fail, `2` could not run (promptfoo missing, or the judge model unreachable), `6` the audit log could not be written. Each run is one audit record (`operation: run_promptfoo_evaluation`).

Gate: zero failures from the six hard graders; at least 95% of the three soft graders; all 12 controls flagged by the right grader with a clean baseline; and with `--judge`, each rubric at 90% or better.

**Privacy and safety of the tool itself.** promptfoo's telemetry, update check and result sharing are switched off, and its state is kept in `evals/promptfoo/.promptfoo/`. Nothing leaves the machine unless you pass `--judge`, which sends the claim text, the model's output and the computed facts to the provider in the config. It is a development dependency only: nothing in the API, the console or the images uses it. It is large (574 packages), which is why it is opt-in on a laptop; the lockfile pins every one of them.

**What the two evaluators found together.** Run on the live `gpt-4o-mini` output ([the Python record](../evidence/12-narrative-evaluation.txt), [the promptfoo record](../evidence/13-promptfoo-grader-live.txt)), both flag the same 10 cases: 9 denials reworded as "Coverage is denied" and adv-11 called "not covered" although covered. Two independent implementations agreeing is the evidence that these are findings about the model's wording and not an artifact of one checker. The model-graded rubrics add little beyond that on this data (94%, 91% and 94% pass; the lows are mostly the same cases). Building the rubrics also showed how easily a judge is misled by its inputs: with a usefulness rubric that did not say denials need no amount, it failed 12 of 32 denials, and without the incident type it called a correct "incident type not mapped" statement unfaithful. Both are fixed in `gen_tests.py` and `common.py`.

## Audit

Each `evaluate` run is one audit record (`operation: run_narrative_evaluation`) with who ran it, the gate result, the case count, the rule pass rate, hard failures, negative controls caught, the judge summary, time, and token usage for the evaluated brain plus the judge. No claim text or model output is logged. See [audit-log.md](audit-log.md).

## Limits

- The rule checks are patterns, not understanding. They catch the failure modes listed above, not every bad sentence; that is what the optional judge is for.
- The judge is a model, so its scores vary a little between runs, and a small model grades a small model. Treat its numbers as a trend and its low-scoring cases as a reading list, not a verdict.
- The 32 cases are the golden set, hand-labeled by the people who wrote the rules. They measure wording on the cases we thought of.
