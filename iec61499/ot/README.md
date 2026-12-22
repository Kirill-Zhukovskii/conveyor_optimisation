# Five resource agents in EAE 25.0

Open [OT-Agent-EAE-Sequential.sln.zip](OT-Agent-EAE-Sequential.sln.zip) in a fresh solution directory. Verify and rebuild **IEC61499 and HMI together**. Start a fresh HMI session so it loads the new C# assembly. The station plug and all five Coordination sockets must show `Main.NegotiationPeer`. The OPC UA node list and Python simulator are unchanged.

The [reconstruction specification](../PRODUCTION_STATION.md) records the interface and model. The [test scenarios](REPEATED_FAULT_TESTS.md) cover consecutive faults, queue order and the Station 2 case.

## Start a demonstration

1. Rebuild IEC61499 and HMI in EAE. Use the local simulator with the standard five-station configuration, baseline backlog, **External OPC UA** and the simulator's internal OT level off. Only EAE should propose changes. Use a slow simulation speed during commissioning.
2. Keep the line paused until client initialization finishes. Check `server` at `opc.tcp://localhost:4840/conveyor/`, namespace index 2 and Backlog.Result = READY after initialization of FB3 and FB2 inside the backlog CAT. Use one client with write access.
3. Open Canvas1 in the running HMI. Check ResourceAgent_1 through ResourceAgent_5. Check IThis.PowerW against the running simulator for each station.
4. Trigger the application START splitter (FB3.EI) after initialization. The existing network requires this external trigger. Confirm recurring station SAMPLE events, ReadError = 0 and HMI CNF responses. If initialization occurred before Canvas1 became active, initialize the agent instances again.
5. Check the full VALUE18 string at each station. Start the line. Pause only the machine holding WP001 while simulation minutes continue. The injected disturbance is visible to the agent only through lack of progress.
6. Watch the request on the origin’s Communication plug. One other station at a time should receive CAPABILITY_IND. Each valid response returns by PROPOSAL_IND only to the origin. Watch DECISION, Backlog.Result, Backlog.FB2.ERROR and the destination reported by the simulator. The winning station depends on actual loads and timing.

## Follow one transaction

The agent CAT contains the supervisor and IThis. The supervisor sequences commands. IThis measures the process, builds messages, evaluates proposals and prepares the backlog command. Coordination controls the order of delivery.

| Path | ECC sequence |
|---|---|
| No actionable delay | MONITOR → OBSERVE → MONITOR |
| Delayed with a future task | OBSERVE → INITIATE_CALL → ISSUE_CFP → WAIT_REPLIES |
| Each of the first three valid replies | WAIT_REPLIES → PROCESS_REPLY → WAIT_REPLIES |
| Fourth distinct reply | PROCESS_REPLY → SELECT_PROVIDER → REASSIGN or RETAIN_PLAN → MONITOR |
| Respond to a peer | MONITOR or WAIT_REPLIES → INTERPRET_REQUEST → SUBMIT_PROPOSAL → resume the pending call or return to MONITOR |
| Target withdrawn, publication failure or incomplete round | CALL_CANCELLED → RETAIN_PLAN → MONITOR |

Only MONITOR and WAIT_REPLIES emit READY. A READY grants one notification. STATUS_UPDATE supplies the CAT diagnostics. It has no ECC transition. Use the event trace to see short operations.

### Station 2 example

At minute 87.55 WP006 has 40 minutes remaining. Its expected finish is 127.55. At minute 177.85 the remaining time is 29.4. The estimated finish has moved to 207.25, so the delay is 79.70. Hold the simulation clock at this point for a manual test.

1. Supply `WP013|1|100|181|-1` on NextTask. WP006 stays at Station 2. Station 2's full buffer does not prevent it from requesting assistance.
2. Watch Coordination.Origin = 2 and Provider progress through 1, 3, 4 and 5. Waiting is TRUE between a request and its matching reply. Station 1 declines when full. A refusal counts.
3. Station 4 reports 3 free buffer slots, 400 W, 15 minutes of service and an absolute finish of 216.4. Station 5 still receives its turn.
4. After the fourth reply the expected DECISION is `REASSIGN|WP013|2|4|216.4`. Check the backlog CAT SUBMIT2, READ and WRITE confirmations, then check the simulator's ot_assignment event.

## Debugging

* Watch live NextTask and ProcessingID. TxTaskID and DecisionText can retain previous traffic. NO_FUTURE_TASK indicates NONE or a missing backlog value. INVALID_NEXT_TASK indicates malformed data. TYPE_MISMATCH, FOREIGN_OWNER, ALREADY_PROCESSING, TARGET_RELEASED, TOO_LATE, PEER_NEGOTIATING and ALREADY_ATTEMPTED distinguish the other reasons a job cannot be offered.
* The window starts at ISSUE_CFP and ends at the earlier of ten simulation minutes later and one minute before release. At 5 min/s even a full window lasts only two real seconds. WP013 at 177.85 allows just 0.43 seconds at that speed. Start slowly. A paused simulation clock allows communication to continue without consuming the window.
* Watch CallActive, ReplyCount, LastReplyCount, LastResult and QueueOverflow. For INCOMPLETE_REPLIES inspect the provider that is still outstanding. Four refusals produce PLAN_RETAINED. Neither case publishes a decision.
* AWAITING_REMOVAL means the symbol submitted a command. TARGET_REMOVED means NextTask advanced before release. UNCONFIRMED means the agent could not establish early removal. Check the simulator log for actual acceptance.
* Each delayed processing ID can try a future task once. A changed target can be negotiated after failure. After successful early removal, DELAY_HANDLED suppresses more awards for that processing ID.

## Verification and limits

Run the following command from the project root on a Windows machine with EAE Buildtime 25.0 and .NET Framework installed.

```powershell
powershell.exe -NoProfile -File .\iec61499\ot\Verify.ps1
```


Supply `-Project` with an extracted solution folder. The script compiles the symbol against vendor DLLs, checks the service mapping and wiring, and replays ST/ECC transitions with the C# functional model. It also checks both network schemas and loads nine IEC types using EAE's serializer. Source replay does not run HMI transport or an OPC UA server.

The standalone compiler reported missing snapshot metadata and unresolved adapter and guard expressions. Command-line MSBuild could not initialize EAE engineering services. Use Buildtime’s Verify and Build on the solution. Source checks cannot establish runtime event timing, long-string transport or an actual accepted assignment. Verify these in EAE before using the demonstration. The shared write confirmation covers transport only. If the machine or clock resets during an in-flight write, verify the live backlog before resuming.
