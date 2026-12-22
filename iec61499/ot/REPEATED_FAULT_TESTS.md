# Successive fault tests for the five EAE agents

Run from the repository root with EAE Buildtime 25.0 installed.

```powershell
powershell.exe -NoProfile -File .\iec61499\ot\Verify.ps1
```

The [network replay](NetworkChecks.cs) keeps five HMI function instances, five supervisors, one OTMessageBus and one BacklogDispatch alive across faults. The verifier translates the ECC and ST from the project and compiles the HMI C# against EAE assemblies. It simulates station samples, adapter callbacks and OPC UA confirmations. A replay write means the dispatcher raised WRITE_REQ with the expected payload. Check the simulator's `ot_assignment` event during a live run to verify acceptance.

## Verify the sequential bus

1. Issue a request from Station 1. Observe a single CAPABILITY_IND at Station 2. Repeating TICK without advancing time must leave Provider at 2.
2. Send a reply from Station 3 before Station 2 replies. It must have no effect. Send a refusal from Station 2. Expect PROPOSAL_IND at Station 1 before CAPABILITY_IND at Station 3. Repeat with Stations 3, 4 and 5. Expect exactly four PROCESS_REPLY commands.
3. Publish separate tasks from Stations 4 and 3 while Station 1 is active. Station 4 receives the next turn. When a provider stays silent, advance beyond the deadline. The caller retains its plan and Coordination admits the oldest unexpired request.
4. Publish the same free task from Station 5 first and Station 1 second. Only Station 5 may write. Repeat in reverse order. Verify one negotiation and one submission per run.

## Station 2 at minute 177.85

The paused run showed WP006 in production, power 150 W, remaining time 29.4 minutes, three buffered jobs, a latched finish of 127.55 and a delay of 79.70. Both OPC UA and the EAE NextTask input contained `WP013|1|100|181|-1`. WP008 was the last transmitted ID. The updated canvas binds the Next task row to NextTask.

1. In a fresh replay establish WP006 at 87.55 with 40 minutes remaining. Advance to 177.85 with the values above. Give Station 1 a full queue and leave Stations 3–5 idle. Expect a deadline of 180.00 and exactly one `REASSIGN|WP013|2|4|216.4` when all four peers respond in time.
2. In a separate replay observe WP013 at 166.2, prepare at 167.5 and issue at 169.1. Expect IssuedMin 169.1 and DeadlineMin 179.1. Deliver four responses at 172.1. The same decision should reach SUBMIT2. These injected callback times exercise the race and are not a recorded live event trace.
3. If ISSUE_CFP runs at or after 180.00, keep the plan. A new task can trigger another call. If publication fails, the same eligible task may retry on a changed sample.

Rebuilding the HMI does not replace code inside a running symbol. Start a fresh HMI and initialize the agents before a new simulator run to establish the initial finish times.

## Diagnose WP003 online

Watch the **second origin's** IThis and its station's VALUE18. Compare TimeMin, ProcessingID, NextTask, AgentStatus and LastResult. Count a new decision only on DECISION. TxTaskID can show the last offer sent to another station. DecisionText and the backlog payload can still display an earlier write.

| What you see | Meaning and next check |
|---|---|
| PEER_NEGOTIATING | Another origin is negotiating this free task. Advance simulation time beyond its TxDeadlineMin. |
| ALREADY_ATTEMPTED | This processing job has already tried this target. Check LastResult and LastReplyCount. A new job or different eligible target can negotiate again. |
| DELAY_HANDLED | The agent observed the target leave before release. It suppresses additional awards for that delayed job. |
| TARGET_RELEASED | NextTask still contains a task whose release time has passed. Compare VALUE18 with the originating station's OPC UA NextTask and check ReadError. |
| INCOMPLETE_REPLIES in LastResult | Fewer than four distinct replies arrived on time. Inspect each peer's SUBMIT_OFFER, including refusals. |
| PLAN_RETAINED in LastResult | All four responded. No available offer improved the local forecast. |

## Reproduce the stale claim

Use an isolated five-agent test network. Keep the line clock running and hold the specified remaining times constant. Set type 1, capacity 3, tolerance 10%, valid reads and station powers 100, 150, 200, 400 and 300 W. Use `WP003|1|100|31|-1` for NextTask. Leave the agents initialized between steps.

| Simulation minute | Input | Expected result |
|---:|---|---|
| 6 | Station 1 busy with FIRST, remaining 60. Other stations have full buffers. | Station 1 latches the expected finish at 66. |
| 12 | Keep FIRST at 60 remaining. | Four refusals. Station 1 retains the plan. No write. |
| 13 | Clear the buffers. | Station 1 cannot repeat the same request for FIRST. |
| 17 | Station 2 starts SECOND with 60 remaining. FIRST is still delayed. | Station 2 observes the same free WP003. |
| 23 | Hold SECOND at 60. | Station 2 initiates. Station 1 declines. Station 4 wins with finish 66.4. Expect `REASSIGN|WP003|2|4|66.4` through SUBMIT2. |
| 24 | Set NextTask to NONE at the origin. | TARGET_REMOVED, DecisionPending FALSE. |

Before the claim fix, Station 2 reported NO_ELIGIBLE_TASK at minute 23. With the current timing settings, the first request expires at minute 22.

## Test the winning provider as the next origin

1. Start Station 1 at minute 6 with WP001 and 60 minutes remaining. Keep all other queues empty. Use `WP002|1|100|16|-1`. Hold remaining time at 60 until minute 12. Expect `REASSIGN|WP002|1|4|51.4`.
2. Before minute 16, show WP002 owned by Station 4 on that station and WP003 released at minute 31 as the next future task at Station 1. At minute 31 advance to `WP004|1|100|46|-1`.
3. Start WP002 at Station 4 at 36.4 with 15 minutes remaining. Hold it there until 37.9. The 1.5-minute delay reaches tolerance. Station 4 must request WP004 because WP003 has already been released.
4. With an empty queue, Station 4 forecasts 81.4 and retains the plan. Repeat with two buffered jobs at Station 4. Expect `REASSIGN|WP004|4|3|91.3` through SUBMIT4.

## Automated coverage

| Scenario | Required outcome |
|---|---|
| 25 ordered origin pairs with successive targets | Two distinct submissions per pair, including five cases with a new job at the same origin. |
| 25 ordered pairs with WP003 retained first | Every later origin can negotiate WP003 after the old claim expires. |
| 20 overlapping pairs | Wait through minute 22, then allow the second origin at 22.05. |
| 10 simultaneous pairs plus reversed arrival order | First origin admitted by the bus wins. Exactly one write. |
| Stale WP003 at minute 31 | Reject the released task and initiate for WP004 at 31.05. |
| Ten faults without reset | Each station initiates twice and replies eight times. |
| Stations 2 and 5 with different owned tasks | Both calls start together. The bus polls providers for one call at a time. One dispatcher writes the two commands sequentially. |
