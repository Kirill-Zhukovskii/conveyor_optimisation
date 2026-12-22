# Production station — reconstruction specification

EcoStruxure Automation Expert (EAE) 25.0 · IEC 61499 · five-station conveyor demonstrator

**Rebuild scope.** Sections 1–5 define one station. Section 6 connects all five. Sections 7–8 describe the optional OT agent and a reproducible test. Section 9 lists the commissioning checks and source files.

## What to build

Build one reusable `Main.production_station` CAT and instantiate it five times. Each instance reads a sorter and its machine from the simulator through OPC UA. It decides whether to **push the waiting piece into the local queue, forward it to the next conveyor, or hold it**. It also publishes one set of machine measurements for a separate OT agent.

The simulator owns the physical motion, queue, production clock and workpiece state. EAE owns the two routing commands. The OT agent monitors production and can recommend changing the destination of a future piece. The originating agent submits the decision through a single shared OPC UA backlog writer. The simulator validates it before applying the new destination.

```text
Physical flow at Station n

 Incoming belt ──► Sorter ── ConveyorMove ──► Next belt
                     │
                 PistonPush
                     ▼
             FIFO waiting buffer ──► Machine ──► Completed pieces
                 3 places            1 active

Information flow

 Simulator ── 18 values ──► production_station ── 2 Boolean commands ──► Simulator
                                   │
                              SAMPLE + 11 values
                                   ▼
                            ResourceAgent_n ◄──► Coordination ◄──► Other agents
                                   │
                              DECISION + Reassignment → backlog CAT → BacklogDispatch → Conveyor.Backlog.Reassignment
```

**Example.** Station 1 can be processing WP001 while WP003 waits at its sorter. WP001 is identified by `ProcessingID`. WP003 is identified by `WorkpieceID`. A third piece that has yet to be released can be offered for reassignment through `NextTask`. Keep these three identities separate.

## 1. Plant model

Each machine accepts one workpiece type. The example uses type 1 throughout. Assignment changes the destination only. The buffer count excludes the active piece. A busy machine can still receive work into its buffer. The oldest waiting piece starts as soon as the machine becomes available.

| Instance | Configured ID | Power | Waiting places | Minutes for 100 Wh |
|---|---:|---:|---:|---:|
| Station_1 | 1 | 100 W | 3 | 60 |
| Station_2 | 2 | 150 W | 3 | 40 |
| Station_3 | 3 | 200 W | 3 | 30 |
| Station_4 | 4 | 400 W | 3 | 15 |
| Station_5 | 5 | 300 W | 3 | 20 |

Use the live measurements for calculations. The table gives the default configuration. All process times are simulated minutes. Workpiece energy is in Wh and machine power is in W.

```text
processing duration in minutes = ceil(60 × energyWh / powerW)
```

Pausing one machine freezes its remaining production time while the line clock advances. Pausing the entire simulation freezes the line clock too. Use the first case to demonstrate a production overrun.

## 2. Create the production_station CAT

Create these external events and data ports. Associate the data with events using IEC 61499 WITH connections.

| Event | Direction | Associated data | Function |
|---|---|---|---|
| INIT | In | station_ID, CONNECTION_ID | Build node addresses and initialize the OPC blocks |
| REQ | In | station_ID, CONNECTION_ID | Pass a read request to the reader |
| START | In | station_ID, CONNECTION_ID | Start cyclic reading |
| STOP | In | station_ID, CONNECTION_ID | Stop cyclic reading |
| INITO | Out | None | Reader initialization confirmation |
| Sample.SAMPLE | Adapter | Eleven fields below | Publish a station observation on a reader indication |
| TICK | Out | TimeMin, StationError | Clock the shared backlog from Station 1 |

Set `station_ID` to a `DINT` from 1 to 5 and `CONNECTION_ID` to the `STRING` value `server`. Keep both stable after initialization. The simulator also exposes a StationID node, but this CAT takes its ID from configuration. That is why the reader has 18 channels.

Create the Sample plug of type StationAgentCommunication. Declare the following fields on its SAMPLE event. Fan out FB1.IND to TICK with FB1.VALUE1 and FB1.ERROR as separate clock outputs.

| Order | Output | Type | Meaning |
|---:|---|---|---|
| 1 | TimeMin | LREAL | Current simulation minute |
| 2 | SystemType | DINT | Workpiece type accepted here |
| 3 | PowerW | LREAL | Machine power in watts |
| 4 | ProcessingID | STRING | Piece in production, empty when idle |
| 5 | RemainingMin | LREAL | Processing time left, zero when idle |
| 6 | ProductionBusy | BOOL | Machine holds a piece, including when paused |
| 7 | ProductionPaused | BOOL | Local machine pause |
| 8 | BufferCount | DINT | Number of waiting pieces |
| 9 | BufferCapacity | DINT | Maximum number of waiting pieces |
| 10 | ReadError | DINT | Reader's ERROR port, zero for a successful read |
| 11 | NextTask | STRING[120] | Earliest eligible future backlog task or NONE |

The actuator commands are internal wires to the OPC writer.

### Internal blocks

| Instance | Type | Settings |
|---|---|---|
| FB1 | Standard.OPCUAClient OPCUA_READ | CNTX = 18, QI = TRUE, SCAN_RATE = 200, ATTRIB_ID = 13 |
| FB2 | Standard.OPCUAClient OPCUA_WRITE | CNTX = 2, QI = TRUE, ATTRIB_ID = 13 |
| FB3 | Main.conveyor_controller | Basic FB with an ECC and Structured Text algorithms |
| FB4 through FB20 and FB23 | Main.string_converter | One NodeId template per read channel |
| FB21 and FB22 | Main.string_converter | One NodeId template per write channel |

Let EAE generate the generic OPC block types from their channel configuration. The source solution uses `OPCUA_READ_1987ABD97B681A822` and `OPCUA_WRITE_1322467A4CC663E9C`. Keep the channel order below when regenerating them. The separate `production_station_HMI` template is unused in this network. The agent's C# code runs in `resource_agent_HMI`.

## 3. Configure the OPC UA connection and map the channels

The simulator is the OPC UA server. Create one shared application-level `OPCUA_CONNECT` client with CNTX = 1, QI = TRUE, ID = `server` and URI = `opc.tcp://localhost:4840/conveyor/`. This is a local anonymous simulation endpoint. Use one writing client.

The namespace URI is `urn:conveyor-optimisation:simulator`. The current templates assume namespace index 2. Confirm the index on the server before testing. For station 3, the complete NodeId of its time value is `ns=2;s=Conveyor.Station3.TimeMinutes`.

### Address construction

Set each converter's `inString` to `ns=2;s=Conveyor.Station1.` followed by the exact node suffix in the table. Wire `station_ID` to every converter and FB3. Wire `CONNECTION_ID` to FB1 and FB2.

The converter is a Basic FB. On INIT it reads `inString STRING[50]` and `station_ID DINT`, runs this ST algorithm, emits INITO with `outString STRING[50]`, and returns to START.

```iecst
outString := REPLACE(inString, DINT_TO_STRING(station_ID), 1, 24);
```

Character 24 is the digit in `Station1` for the supplied prefix. Changing the prefix or namespace index width requires checking this position again. For example, FB22 on Station 4 must produce `ns=2;s=Conveyor.Station4.PistonPush`.

### Reader FB1

For row n, wire the converter output to `FB1.NODE_IDn`. Wire `FB1.VALUEn` to the indicated FB3 input and, where shown, to the matching Sample adapter field. A dash means there is no corresponding SAMPLE output.

| n | Converter | OPC UA node suffix | EAE type | FB3 input | SAMPLE output |
|---:|---|---|---|---|---|
| 1 | FB4 | TimeMinutes | LREAL | time_minutes | TimeMin |
| 2 | FB5 | SystemType | DINT | system_type | SystemType |
| 3 | FB6 | PowerW | LREAL | powerW | PowerW |
| 4 | FB7 | SensorActive | BOOL | sensor_active | — |
| 5 | FB8 | WorkpieceID | STRING | workpiece_ID | — |
| 6 | FB9 | WorkpieceType | DINT | workpiece_type | — |
| 7 | FB10 | AssignedStationID | DINT | assigned_station | — |
| 8 | FB11 | SystemFull | BOOL | system_full | — |
| 9 | FB12 | NextSystemFull | BOOL | next_system_full | — |
| 10 | FB13 | IsLastStation | BOOL | is_last_station | — |
| 11 | FB14 | TransferBusy | BOOL | transfer_busy | — |
| 12 | FB15 | BufferCount | DINT | buffer_count | BufferCount |
| 13 | FB16 | BufferCapacity | DINT | buffer_capcity | BufferCapacity |
| 14 | FB17 | ProductionBusy | BOOL | production_busy | ProductionBusy |
| 15 | FB18 | ProductionPaused | BOOL | production_paused | ProductionPaused |
| 16 | FB19 | ProcessingID | STRING | processing_ID | ProcessingID |
| 17 | FB20 | RemainingMinutes | LREAL | remaining_minutes | RemainingMin |
| 18 | FB23 | NextTask | STRING | — | NextTask |

Retain the existing spelling `buffer_capcity` for compatibility. Both buffer channels use DINT. The OPC UA, IEC and C# mappings are Double → LREAL → double, Int32 → DINT → int, Boolean → BOOL → bool and String → STRING → string. A signed assignment of −1 means unassigned.

### Writer FB2

| n | Converter to NODE_IDn | OPC UA node suffix | Source for VALUEn | Type |
|---:|---|---|---|---|
| 1 | FB21 | ConveyorMove | FB3.conveyor_move | BOOL |
| 2 | FB22 | PistonPush | FB3.piston_push | BOOL |

Check that the two addresses differ. A duplicated ConveyorMove address can cause a commanded push to forward the piece instead.

## 4. Wire the events

The following list is the complete event network inside one station. Names without an instance prefix denote the CAT boundary.

```text
INIT       → FB4.INIT through FB23.INIT, FB2.INIT, FB1.INIT
REQ        → FB1.REQ
START      → FB1.START
STOP       → FB1.STOP
FB1.INITO  → FB3.INIT, INITO
FB1.IND    → FB3.REQ, Sample.SAMPLE, TICK
FB3.CNF    → FB2.REQ
```

**The control cycle starts on FB1.IND.** The controller computes both outputs from the latest observation. Its confirmation triggers the write. The agent receives the same observation independently.

The source connects INIT directly to converters and OPC blocks. It has no separate event waiting for all converters to finish. Check all NodeIds before the first read. STOP stops polling only. It does not issue a final write to clear commands.

## 5. Implement conveyor_controller

Create a Basic FB with the first 17 reader values plus `station_ID DINT`. Associate all 18 inputs with both INIT and REQ. Associate `conveyor_move BOOL` and `piston_push BOOL` with both INITO and CNF.

The ECC starts in START. An INIT event enters INIT, runs the initialization algorithm, emits INITO and returns unconditionally to START. A REQ event enters REQ, runs the following algorithm, emits CNF and returns unconditionally to START. Initialization sets both outputs to FALSE.

Use the same REQ algorithm for baseline, optimized and reassigned work.

```iecst
conveyor_move := FALSE;
piston_push := FALSE;

IF sensor_active AND NOT transfer_busy THEN
    IF ((assigned_station = -1) OR (assigned_station = station_ID))
        AND (workpiece_type = system_type)
        AND NOT system_full THEN
        piston_push := TRUE;
    ELSIF assigned_station <> station_ID THEN
        conveyor_move := NOT is_last_station AND NOT next_system_full;
    END_IF;
END_IF;
```

`SystemFull` describes the local waiting buffer. `NextSystemFull` describes the next belt's ability to accept a piece. The agent observes `ProductionBusy`. The simulator still supplies `ProductionPaused` for station diagnostics. The agent has no pause input. Neither flag alone blocks a push into an available waiting place.

### Routing acceptance tests

Unless a row says otherwise, use Station 2, system type 1, a type 1 piece at an active sensor, no transfer underway, space in both directions and a downstream conveyor. Apply each row independently and fire FB3.REQ.

| AssignedStationID | Change from default | ConveyorMove | PistonPush | Reason |
|---:|---|---|---|---|
| −1 | None | FALSE | TRUE | First suitable station takes an unassigned piece |
| −1 | SystemFull = TRUE | TRUE | FALSE | Unassigned piece can continue |
| 2 | SystemFull = TRUE | FALSE | FALSE | Fixed destination waits for space |
| 2 | ProductionBusy = TRUE | FALSE | TRUE | Waiting buffer has space |
| 2 | WorkpieceType = 2 | FALSE | FALSE | Local destination cannot process this type |
| 4 | None | TRUE | FALSE | Destination is downstream |
| 4 | NextSystemFull = TRUE | FALSE | FALSE | Downstream belt blocked |
| −1 | WorkpieceType = 2, IsLastStation = TRUE | FALSE | FALSE | No compatible local route or downstream belt |
| 2 | TransferBusy = TRUE | FALSE | FALSE | Transfer already underway |
| 2 | SensorActive = FALSE | FALSE | FALSE | Clear stale commands |

The simulator samples both commands as levels. Leave the selected command active while the same piece waits. Clear it on the next indication showing a busy transfer or an empty sensor. Both TRUE is an invalid combination. The simulator completes an initiated transfer independently.

**End-to-end example.** WP007 has type 1 and destination 4. At stations 1, 2 and 3, request forward whenever the next belt is available. At Station 4, wait if its queue is full. Push when a place opens. The type stays 1. The machine may still be processing a different piece.

## 6. Assemble the five-station application

Use the same station and agent types for every instance. Set the numeric suffix n, `station_ID` and the agent's `StationID` to the same value. Map the application to RES0. The FB numbers in this section are application-level names, independent of the numbers inside each CAT.

1. Connect the resource's START.COLD and START.WARM events to the shared OPCUA_CONNECT.INIT. Connect its INITO to all five station INIT inputs.
2. The saved application uses two E_SPLIT blocks. FB2 distributes REQ and FB3 distributes START. For each splitter, EO2 goes to Stations 1 and 2, and EO1 goes to Stations 3 through 5.
3. **Check the start trigger.** The saved application and resource show no incoming connection to either splitter's EI. For a manual test, trigger the START splitter after initialization and verify recurring FB1.IND inside each station. For unattended startup, provide an explicit trigger once the stations are initialized. Treat that trigger as an addition to the saved network.
4. Connect each `Station_n.INITO` to `ResourceAgent_n.INIT`. Connect `Station_n.Sample` to the matching agent's Sample socket. Configure StationID and TolerancePct on each agent. Wire Station_1.TICK, TimeMin and StationError to both Coordination and the backlog CAT in the application and resource.
5. Connect each agent's `Communication` adapter to the matching socket on `Coordination` (type `OTMessageBus`). Use Station1 through Station5 in numerical order. Repeat the adapter links in the resource mapping.
6. Connect each agent's DECISION event and Reassignment string to SUBMITn and Decisionn of the single `backlog` CAT. The bus only forwards peer events. The origin chooses a provider. The dispatch block serializes access to one OPC UA variable.
7. Keep the existing five `sDefault` symbols active on Canvas1. Preserve each application's agent ID when editing the network, as the symbols use those IDs for TagName. An inactive symbol cannot execute the C# callbacks. The ST sorter path runs independently.

## 7. Rebuild the OT agent

### Interface and model

Use the same resource_agent CAT for initiators and responders. Include exactly two instances. Supervisor is the generic anomally_detection Basic FB. IThis is the resource_agent_HMI service with QI set TRUE. Implement domain functions, buffering and data exchange in resource_agent_sDefault.cnv.cs. Each active symbol has its own process model and queue.

| Source | Inputs | Configuration |
|---|---|---|
| Local configuration | StationID, TolerancePct | DINT station index and LREAL tolerance, normally 10 percent |
| Station SAMPLE | SystemType, BufferCapacity, PowerW | DINT, DINT, LREAL in W |
| Station SAMPLE | TimeMin, RemainingMin | LREAL, simulated minutes |
| Station SAMPLE | ProcessingID, NextTask | Plain STRING at the reader. NextTask uses STRING[120] on the adapter and plain STRING at the HMI service |
| Station SAMPLE | ProductionBusy, BufferCount, ReadError | BOOL, DINT, DINT respectively |

Power and buffer capacity follow the station sample. ProductionPaused remains a station field and is excluded from agent observation.

The CAT accepts INIT and Sample.SAMPLE. INITO confirms initialization. CNF carries BehaviourViolated, StateCode, StartedAt, ExpectedFinish and DelayMinutes. DECISION carries Reassignment. Use the event to distinguish a new decision from a retained port value.

The production station supplies the following five-field STRING from Python through VALUE18.

```text
workpieceID|type|energyWh|releaseMin|owner
WP002|1|100|16|1
```

The owner is the source station ID or −1 for an unassigned task. Four fields without owner are also accepted as an unassigned task. Use NONE for no eligible work. The renamed project has no embedded plan. Use live NextTask. Empty input prevents solicitation and a malformed value produces INVALID_NEXT_TASK during an unhandled deviation.

**Energy belongs to the individual job.** Type is the capability check. Jobs with identical type can have different energy requirements. Remember observed job energy from a valid upcoming task or a request the station can process. Use the first remaining duration as an estimate when the running job's energy was never observed.

### Observation and behaviour

Check sample validity before acting. A read error, impossible queue count, nonpositive capacity or power, negative time, or inconsistent ProcessingID and ProductionBusy invalidates the observation. On a backwards clock or changed station ID, reset the local model. On a new piece, latch the initial completion estimate once.

```text
nominal duration = ceil(60 × job energy in Wh / PowerW)
ExpectedFinish   = first TimeMin + min(nominal duration, first RemainingMin)
StartedAt        = max(0, ExpectedFinish − nominal duration)
DelayMinutes     = max(0, TimeMin + RemainingMin − ExpectedFinish)
threshold        = nominal duration × TolerancePct / 100
```

Use ProcessingID to identify a new job, even when both pieces have identical types. Cache energy by ID from previous NextTask observations and capability calls. If the running job was never observed in the plan, use the initial RemainingMin as its nominal duration. For a job already in progress, only the remaining part contributes to the initial forecast. Keep ExpectedFinish fixed for that ID. A normal decrease in remaining time offsets the increase in TimeMin.

A valid busy station with positive delay at or above the threshold declares PROCESS_OVERRUN. The comparison allows 0.0001 minute of rounding. The agent infers progress loss without a disturbance flag. Until a fault is detectable through progress, the station may still offer capacity.

### ECC sequence

Wire CAT INIT to IThis.INIT and IThis.INITO to Supervisor.INIT. Wire Sample.SAMPLE to IThis.SAMPLE with the ten live fields and two configured inputs. Connect Communication.CAPABILITY_IND and PROPOSAL_IND to IThis.RECEIVE_CALL and RECEIVE_REPLY. Wire REQUEST_CAPABILITY and SUBMIT_OFFER on IThis to the plug’s REQUEST_CAPABILITY and SUBMIT_PROPOSAL respectively. IThis.DECISION and DecisionText connect directly to CAT DECISION and Reassignment.

Connect each command output on Supervisor to the matching IThis event. Connect functional confirmations back by name. Keep only CallActive, DeviationActive and HasProvider as supervisor inputs. Pair VIOLATION with DeviationActive, CALL_PREPARED, WAIT_FOR_REPLY and COLLECTION_COMPLETE with CallActive, and PROVIDER_SELECTED with HasProvider. NO_IMPROVEMENT carries HasProvider FALSE. Use the same event order and WITH lists in the service, mapping and C#.

| Current state | Trigger | Next state and operation |
|---|---|---|
| START, MONITOR or WAIT_REPLIES | INIT | RESET_MODEL issues RESET_AGENT |
| RESET_MODEL | RESET_DONE | MONITOR emits READY |
| MONITOR | SAMPLE_READY | OBSERVE updates the model and checks delay and task eligibility |
| OBSERVE | OBSERVED | MONITOR waits for a changed sample or a request |
| OBSERVE | VIOLATION | INITIATE_CALL prepares a request for the future piece |
| INITIATE_CALL | CALL_PREPARED | ISSUE_CFP revalidates the target and publishes REQUEST_CAPABILITY |
| ISSUE_CFP | WAIT_FOR_REPLY | WAIT_REPLIES emits READY |
| WAIT_REPLIES | REPLY_RECEIVED | PROCESS_REPLY records one response |
| PROCESS_REPLY | WAIT_FOR_REPLY | WAIT_REPLIES |
| PROCESS_REPLY | COLLECTION_COMPLETE | SELECT_PROVIDER compares four replies with the local plan |
| SELECT_PROVIDER | PROVIDER_SELECTED or NO_IMPROVEMENT | REASSIGN publishes a valid DECISION or RETAIN_PLAN preserves the schedule |
| ISSUE_CFP or WAIT_REPLIES | CALL_CANCELLED | RETAIN_PLAN |
| REASSIGN or RETAIN_PLAN | FINISHED | MONITOR |
| MONITOR or WAIT_REPLIES | REQUEST_RECEIVED | INTERPRET_REQUEST prepares a proposal or refusal |
| INTERPRET_REQUEST | PROPOSAL_PREPARED | SUBMIT_PROPOSAL publishes SUBMIT_OFFER |
| SUBMIT_PROPOSAL | WAIT_FOR_REPLY or FINISHED | Resume WAIT_REPLIES for a live local call, otherwise MONITOR |

READY releases one notification from a 16-message FIFO or a changed sample. Cache the latest sample while executing a command. During WAIT_REPLIES use it to check validity, release, deadline and recovery. Do not start a new OBSERVE sequence until the current round closes. A full inbox rejects the newest message and latches QueueOverflow until reset. IThis.STATUS_UPDATE drives CAT CNF for diagnostics only.

| AgentState | Meaning |
|---:|---|
| 0 | Resetting |
| 10 | Monitoring |
| 20 | Observing and evaluating |
| 40 | Preparing a call |
| 41 | Issuing a capability request |
| 50 | Waiting for individual proposals |
| 60 | Processing a received proposal |
| 61 | Interpreting a request |
| 62 | Sending a proposal |
| 70 | Selecting a provider |
| 80 | Revalidating and publishing the decision |
| 90 | Retaining the plan |

Preserve the order of service events and WITH fields across the HMI FBT, symbol mapping and resource_agent.event.cs. INIT and INITO are managed by EAE and excluded from the C# event indices. Rebuild both projects together. Keep the corresponding HMI symbols active during operation.

### Typed communication

Create `NegotiationPeer.adp`. Declare Communication as a plug on resource_agent itself. Give all event and data members stable IDs for the CAT’s internal connections. The bus has five sockets. On the plug side use the event pairs below. The same field stems take the prefix Tx when sent and Rx when delivered.

| Outgoing event | Incoming event | WITH fields in order |
|---|---|---|
| REQUEST_CAPABILITY | CAPABILITY_IND | OriginID, TaskID, WorkpieceType, EnergyWh, ReleaseMin, IssuedMin, DeadlineMin, DelayedID |
| SUBMIT_PROPOSAL | PROPOSAL_IND | OriginID, ProviderID, TaskID, IssuedMin, Available, FinishMin, FreeSlots, PowerW, ServiceMin |

Use DINT for station IDs, FreeSlots and WorkpieceType, STRING[32] for TaskID and DelayedID, BOOL for Available, and LREAL for energy, power and times. DelayedID identifies the running piece. TaskID identifies the future piece being offered. The HMI interface uses plain STRING. RECEIVE_CALL and RECEIVE_REPLY use distinct WITH lists. The callback copies every field immediately, before the next adapter event can arrive.

Each socket has a pending slot and an arrival ticket. Coordination chooses the oldest valid ticket, sets Origin and advances Provider in station order, skipping Origin. ASK_n copies the request and sets Waiting before issuing one CAPABILITY_IND. Accept only the expected socket and ProviderID with matching OriginID, TaskID and IssuedMin. Forward PROPOSAL_IND to the origin before asking the next station. A refusal has Available FALSE. A valid TICK after expiry releases the bus and discards expired tickets. A clock rewind clears the bus. A missing reply prevents an award.

Agents exclude active, released, incompatible and foreign-owned jobs. Respect another origin's live request for the same unassigned piece through its inclusive deadline. For a simultaneous claim the first caller admitted by the bus takes priority. The other caller yields upon receiving that request. On the first valid sample after expiry, remove that claim and evaluate current backlog ownership again. Each initiator attempts a target once per processing job. A provider with a full queue, invalid or stale observation, or active violation declines. Use the following forecast for eligible stations.

```text
service   = ceil(60 × EnergyWh / PowerW)
available = TimeMin + RemainingMin + BufferCount × service
arrival   = ReleaseMin + StationID × 5.1
FinishMin = max(available, arrival) + service
```

The model estimates queued pieces at the offered job's energy. Travel per stage includes 4.5 minutes on the belt and 0.6 minute of transfer. Prepare the payload in INITIATE_CALL. Revalidate it at ISSUE_CFP and stamp IssuedMin from the latest station sample. Set the response deadline to `min(IssuedMin + 10, ReleaseMin - 1)`. Register an attempt only after the HMI publishes REQUEST_CAPABILITY successfully. The one-minute reserve allows time for selection, writing and observation. Skip a new request when the window is zero or negative. Recheck the task, delay and ownership before selection. At or after release, cancel the decision. Retain the local plan unless a proposal is strictly faster. Break equal improving offers by the lower provider ID.

Process exactly one proposal per PROCESS_REPLY. Return to WAIT_REPLIES between replies. Use each reply's original arrival timestamp. Display the NextTask input on the canvas. TxTaskID is shared by requests and offers and can retain the previous round's ID.

### Complete reply collection

Keep the five fixed station IDs and sequential bus. At the HMI callback, stamp each reply with the origin's most recent valid simulation time. Reject replies received during invalid reads. The stamp stays local. Validate origin, task, issue time, distinct provider, arrival within the inclusive window and a plausible finish for available offers. Apply exactly the same checks to the FIFO and to individual replies.

Associate AllRepliesReceived, RepliesPending and DeadlineReached with RESET_DONE, CALL_PREPARED, COLLECTION_COMPLETE and STATUS_UPDATE on IThis. The supervisor still uses its three original control inputs. Four distinct responses may close collection early. When a deadline observation overtakes queued replies, keep processing on-time responses before closing. A deadline alone never authorizes reassignment. With fewer than four valid responses, store INCOMPLETE_REPLIES and retain the plan. With four responses, compare available offers against the local forecast. A refusal contributes to the count and cannot win.

### Recovery and diagnostics

Clear the local attempted target IDs and handled flag when ProcessingID changes, including a transition to idle. Preserve live peer claims across that change. Keep LastReplyCount (DINT) and LastResult (STRING) after each closed round, even when the next round starts. ReplyCount holds the closed count until a fresh round starts at zero. Preserve the outcome through normal observations and peer requests. Clear diagnostics, claims and attempt history on reset. See the [successive fault tests](ot/REPEATED_FAULT_TESTS.md) for role changes and overlapping requests.

On successful publication of DECISION, set DecisionPending and record AWAITING_REMOVAL. Until release, wait for a valid NextTask sample of NONE or another compatible, locally eligible job with a strictly later release. Record TARGET_REMOVED and suppress further calls for the same delayed job. This relies on a stable backlog and cannot establish the exact destination. Verify the simulator's ot_assignment event for that. A sample at or after release cannot distinguish a write from normal release. Record UNCONFIRMED in that case. Also end the wait when the processing job changes. After an unsuccessful or unconfirmed round, allow the same continuing delay to trigger a call for a different eligible task, including one already present on the sample that invalidated the previous call.

### Shared backlog interface

Both the reader and the writer address the same node `ns=2;s=Conveyor.Backlog.Reassignment`. Use one STRING channel each, CONNECTION_ID set to server, QI TRUE and ATTRIB_ID 13. Connect OPCUA_CONNECT.INITO to Backlog.INIT. Inside the CAT initialize FB3 (reader), then FB2 (writer) from reader INITO, then FB1 (BacklogDispatch) from writer INITO. Connect FB1.Result to the CAT Result output on STATUS_IND.

The dispatcher has one pending slot per origin. SUBMITn enqueues the decision and checks for pending work immediately. Station_1.TICK supplies TimeMin and StationError for retries, queued senders and clock resets. Issue one READ_REQ to FB3.REQ. Keep FB3.START disconnected. On READ_CNF, write only when the read succeeded and the shared value is empty. Select one pending slot in station order. WRITE_REQ carries Payload. WRITE_CNF returns WriteError. The next command must again wait for an empty read. A full origin slot rejects another submission. A backwards clock clears pending work. A write error is reported without automatic replay.

```text
REASSIGN|workpieceID|originStation|targetStation|finishMin
```

The simulator accepts a future compatible piece only if its current assignment permits the change. Verify the effect through NextTask or AssignedStationID. WRITE_CONFIRMED means the OPC UA write succeeded. It does not confirm the simulator accepted the assignment. Use one writer. No separate acceptance telegram, publisher ID or acknowledgement node is required.

## 8. Worked test

At minute 6 Station 1 first observes WP001 with 60 minutes left. It expects completion at minute 66. At minute 12 there are still 60 minutes left. The predicted finish is 72 and the delay is six minutes, reaching the 10 percent threshold.

Supply `WP002|1|100|16|1`. Station 1 asks for capability using OriginID 1, DelayedID WP001, TaskID WP002, WorkpieceType 1, EnergyWh 100, ReleaseMin 16, IssuedMin 12 and DeadlineMin 15. With idle stations and empty queues, the expected proposals are as follows.

| Provider | 100 Wh finish | 200 Wh finish, same type |
|---|---:|---:|
| 2 | 66.2 | 106.2 |
| 3 | 61.3 | 91.3 |
| 4 | 51.4 | 66.4 |
| 5 | 61.5 | 81.5 |

Station 4 wins both cases. In the first run the shared write should contain `REASSIGN|WP002|1|4|51.4`. Start a fresh run with `WP002|1|200|16|1` and expect `REASSIGN|WP002|1|4|66.4`. The active WP001 stays in production. WP002 remains type 1.

For a timing test at the HMI inbox boundary, inject the four offers at 14.95, then deliver a 15.05 sample before the ECC finishes processing them. All 24 arrival orders must produce Station 4. Repeat with Station 4 arriving after the 15.05 sample. Expect LastReplyCount 3, INCOMPLETE_REPLIES and no submission to the backlog.

## 9. Rebuild checklist

* Use the [commissioning guide](ot/README.md) for a manual sequence, test limits and acceptance criteria. Build the IEC and HMI projects together in EAE 25.0.
* Confirm polling and activate Canvas1. Verify station powers, simulator clock and all five agent IDs. Check that the final field of NextTask and the entire write string arrive intact.
* Exercise the section 5 routing table separately from the agent. Then test the two energy cases, competing calls, a full buffer, stale replies, an expired task and the absence of an improving offer.
* Run [Verify.ps1](ot/Verify.ps1) to check C# logic, typed links, vendor deserialization, station I/O and both network schemas. Live EAE commissioning is a separate step.

### Source references

* [Station CAT](../EAE_solution/IEC61499/production_station/production_station.fbt) · [ST controller](../EAE_solution/IEC61499/conveyor_controller.fbt) · [NodeId converter](../EAE_solution/IEC61499/string_converter.fbt)
* [Agent CAT](../EAE_solution/IEC61499/resource_agent/resource_agent.fbt) · [Supervisor ECC](../EAE_solution/IEC61499/anomally_detection.fbt) · [C# implementation](../EAE_solution/HMI/resource_agent/resource_agent_sDefault.cnv.cs)
* [Functional service](../EAE_solution/IEC61499/resource_agent/resource_agent_HMI.fbt) · [Station adapter](../EAE_solution/IEC61499/StationAgentCommunication.adp) · [Backlog CAT](../EAE_solution/IEC61499/backlog/backlog.fbt)
* [Adapter](../EAE_solution/IEC61499/NegotiationPeer.adp) · [Bus](../EAE_solution/IEC61499/OTMessageBus.fbt) · [Backlog dispatcher](../EAE_solution/IEC61499/BacklogDispatch.fbt)
* [Node list](../OPC_UA_IO.csv) · [Connection guide](../OPC_UA.md) · [Station configuration](../config.json)
