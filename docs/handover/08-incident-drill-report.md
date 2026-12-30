# Incident drill report: a bad release, detected and rolled back

**Date:** 2026-12-30 · **Where:** a laptop, a throwaway copy of the production compose file with the monitoring profile · **Result:** recovered and verified · **Evidence:** [evidence/17-incident-drill-timeline.json](../../evidence/17-incident-drill-timeline.json) · **Re-run:** `python deploy/drill/incident_drill.py --out evidence/17-incident-drill-timeline.json` (about 35 minutes; it builds, runs and removes its own copy)

## What we did

We shipped a deliberately broken release (commit `ab749e0`) on top of the good one (`959de89`). It makes every save of an agent result fail with a server error, while the health check still passes, so the release looks fine to a casual check. We ran a steady load of agent runs (about 1.3 requests a second, 5xx rate 0, p95 about 5 ms before the release), waited for the production alarm, then rolled back as runbook section 7 says, and ran six checks. The normal unit tests fail on the bad commit, so the drill simulates a release that **skipped the gate**.

## Timeline (UTC, 2026-12-30)

| Time | Event | Since bad release |
|---|---|---|
| 20:36:23 | Bad release live; health check passes | 0 |
| 20:36:38 | First failed save counted | 15 s |
| 20:37:53 | Error rate over 5% (5.9%) | 1 min 30 s |
| 20:38:08 | Alarm `ClaimSenseApiHighErrorRate` pending | 1 min 45 s |
| **20:48:09** | **Alarm firing** (error rate 19.3%) | **11 min 46 s** |
| 20:48:09 | Rollback started | |
| 20:48:16 | Service restored | |
| **20:48:35** | **Recovery verified** | **12 min 12 s** |
| 20:52:35 | Alarm cleared | |

## Times that matter

- **Time to detect:** 11 min 46 s from the bad release to the alarm firing.
- **Time to restore:** 6 s from starting the rollback.
- **Time to verified recovery:** **12 min 12 s** from the bad release; **26 s** from the alarm firing.
- **Impact:** 234 of 407 agent runs failed between 20:36:22 and 20:48:13; no wrong result was recorded.

Verification (all passed): a fresh write succeeds; the recorded result is readable; health returns 200; six consecutive runs succeed; the golden gate passes in the agent container; the audit chain verifies; no new 5xx.

## What worked

The release failed visibly in the metrics within 15 seconds and the alarm fired by itself. Rollback was one checkout and one rebuild, and restored service in 6 seconds. Nothing was lost: failed saves were refused, not half-written.

## What we found

1. **Detection is slow by design.** The 5xx alarm waits 10 minutes above 5% before firing. 11 of the 12 minutes was waiting. A shorter wait gets faster detection and more false alarms: **a decision for the client** (also D7).
2. **Nothing delivers the alarm to a person.** It fired in Prometheus. In production someone must be told. Not built; decision D7.
3. **Fixed during the drill: the agent-side alarm stayed silent.** `ClaimSenseAgentOperationErrors` did not fire although 234 runs failed. Cause: a 500 reply to a save raised an error that nothing caught, so the run ended in a traceback with no audit record, and the exporter had nothing to count. Fixed in `pipeline.py` (any refused save now returns a status and is audited as `write_failed`) with a regression test that fails without the fix (`test_a_500_from_the_server_is_a_status_not_a_crash`). The drill was **not re-run** after the fix; the unit test covers it. Re-run the drill to see the agent alarm fire.

## Caveats

Laptop, offline mock brain, cached builds. The "operator" was a script that acts instantly, so a human would add reaction time. The unit-test gate was bypassed on purpose. One drill, not a statistic.
