# Agent_1 • EAE 25.0 commissioning notes

The [CAT](../../EAE_solution/IEC61499/Agent_1/Agent_1.fbt) uses an [ECC](../../EAE_solution/IEC61499/anomally_detection.fbt) to dispatch operations to [Agent_1_sDefault.cnv.cs](../../EAE_solution/HMI/Agent_1/Agent_1_sDefault.cnv.cs). All five agents use this one type. Each C# instance owns its measurements, process model, pending negotiation and proposal table. The decision is advisory. There is no assignment write to the simulator.

## Run the demonstration

Use `OT-Agent-EAE-OPC-Types.sln.zip` for the updated OPC UA and HMI interfaces. In the Agent_1_HMI editor, NextTask, response_from_other_agent, TxMessage, DecisionText and AgentStatus must use plain `STRING`. The corresponding symbol mapping uses the same types. Retain the sized storage in the CAT, supervisor and message bus. When commissioning, compare the complete CFP and proposal strings at the sending and receiving CATs, including the final field, before enabling any consumption of decisions.

1. Use the supplied solution copy in a separate EAE 25.0 workspace. It is derived from the December 19 archive. Keep the existing working solution separate. Verify and rebuild from source instead of using an archived deployment snapshot.
2. Verify that the application and RES0 each show ResourceAgent_1 through ResourceAgent_5 and Coordination. Each station supplies its own cyclic SAMPLE event and measurements to the corresponding agent. The existing reads drive the agent cycle.
3. Keep exactly one active HMI symbol instance bound to each agent CAT. The source solution has no preconfigured operator canvas. Place the five sDefault symbols on an active test canvas and monitor the CAT ports in EAE. A closed HMI or unloaded symbol cannot run the C# callbacks. The station control path is independent of those callbacks.
4. Test with simulated inputs only. The current production_station maps FB21 to ConveyorMove and FB22 to PistonPush. The agent adds read-only observation outputs to production_station without changing actuator wiring.
5. Disable competing OT decisions in the simulator for this test. Use the original 75-piece baseline work list. Observe WP001 in production at Station 1, then pause only that station for six simulated minutes. Keep the line clock running. Monitor BehaviourViolated, TX, response, StateCode, DECISION and Reassignment.

### OPC UA data types

The station template serves all five instances. StationID is a configured DINT parameter. The reader starts with TimeMinutes.

| OPC UA | EAE | C# | OPCUA_READ ports |
|---|---|---|---|
| Double | LREAL | double | 1, 3, 17 |
| Int32 | DINT | int | 2, 6, 7, 12, 13 |
| Boolean | BOOL | bool | 4, 8, 9, 10, 11, 14, 15 |
| String | STRING | string | 5, 16 |

VALUE12 is BufferCount and VALUE13 is BufferCapacity. Both OPCUA_WRITE values are BOOL. The HMI event inputs use nullable numeric types to distinguish missing measurements from zero. The archive excludes cached deployment snapshots. Verify and rebuild before testing.

### Event path

```text
Station.SAMPLE -> Agent_1.REQ -> Supervisor.REQ
Supervisor.EVAL_REQ -> IThis.REQ -> C# REQ_Fired
C# FireEvent_CNF -> IThis.CNF -> Supervisor.EVAL_CNF
Agent_1.TX -> Coordination.RXn -> Coordination.TX -> all agents.RX
Agent_1.DECISION -> Reassignment (string only)
```

The ECC sends one DINT command per event to avoid ambiguous simultaneous Boolean triggers. Each completed operation returns its code. Peer messages can be handled during a local call. The message bus supplies the sender's station number from the physical input port. Each agent ignores its own broadcasts.

| Code | ECC operation | C# function |
|---|---|---|
| 0 | Initialize | Reset per-instance state |
| 1 | Observe | ObserveSystem validates the sample and latches the expected finish |
| 2 | Check limits | EvaluateBehaviour checks the projected delay against TolerancePct |
| 3 | Issue call | IssueCall selects a future workpiece and broadcasts a CFP |
| 4 | Process peer message | Receive and AssessCapability evaluate a CFP, collect offers or record an award |
| 5 | Select provider | SelectProvider compares offers and emits at most one decision per delayed workpiece |

### Profile and inputs

- TimeMin and RemainingMin use simulated minutes. PowerW is station power in watts. The nominal processing duration is the ceiling of 60 times energy in Wh divided by power in W. The first valid observation sets ExpectedFinish to TimeMin plus RemainingMin. StartedAt is estimated from nominal duration. Delays before the first observation cannot be recovered exactly.
- TolerancePct defaults to 10. Reset the instance with INIT before a new test. A backwards simulation clock also clears its in-memory state.
- The HMI assembly embeds [AgentPlan.txt](../../EAE_solution/HMI/Agent_1/AgentPlan.txt) as Agent_1.Plan. This is a fixed copy of the baseline backlog. To change it, update the resource and rebuild or supply a live NextTask string on REQ. An empty NextTask selects the embedded plan. NONE disables selection. A specific task overrides the plan.
- Each task has five pipe-separated fields in order. Use workpiece ID, type, energy in Wh, release minute and assigned station. For example, `WP002|1|100|16|-1` is unassigned. A positive assignment must identify the requesting station. Only a different, unreleased piece may be proposed. The calculation assumes the configured release times are accurate.
- A forecast includes 5.1 minutes per conveyor stage, remaining production time, the FIFO buffer and target processing time. Queued pieces are estimated at the target recipe's energy. A paused or full station or one with an incompatible type refuses the request.

### Message and decision formats

```text
CFP|context|issuedMin|deadlineMin|taskID|type|energyWh|releaseMin|owner
PROPOSE|context|taskID|finishMin
REFUSE|context|taskID|reason
ACCEPT_PROPOSAL|context|taskID|provider
REASSIGN|taskID|originator|provider|finishMin
```

The context groups replies for a single call. A call closes when all four peers respond or two simulated minutes elapse, whichever comes first. The next valid sample triggers selection. A stopped clock suspends the deadline. The original forecast is the comparison baseline. An equal or slower alternative preserves the current plan. Equal improving bids favor the lower station number. The final field is an absolute predicted completion time.

For example, `REASSIGN|WP002|1|4|51.4` recommends Station 4 for WP002 at Station 1's request. WP001 remains in production. Consume the string only on DECISION. The port retains the previous decision between events.

### Verification

Run `Verify.ps1` from this directory on a machine with EAE Buildtime 25.0 and .NET Framework 4.8. It compiles the HMI C# against the installed Schneider assemblies, runs the five-agent tests, checks all 17 reads and both writes against OPC_UA_IO.csv, checks event bindings and validates the application and resource connections. This does not deploy to a controller. Native solution verification, HMI symbol activation, communications timing and execution in the EAE runtime require a separate commissioning test.
