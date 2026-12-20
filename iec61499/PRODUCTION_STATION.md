# Production station — reconstruction specification

EcoStruxure Automation Expert (EAE) 25.0 · IEC 61499 · five-station conveyor demonstrator

**Rebuild scope.** Sections 1–5 define one station. Section 6 connects all five. Sections 7–8 describe the optional OT agent and a reproducible test. Section 9 lists the commissioning checks and source files.

## What to build

Build one reusable `Main.production_station` CAT and instantiate it five times. Each instance reads a sorter and its machine from the simulator through OPC UA. It decides whether to **push the waiting piece into the local queue, forward it to the next conveyor, or hold it**. It also publishes one set of machine measurements for a separate OT agent.

The simulator owns the physical motion, queue, production clock and workpiece state. EAE owns the two routing commands. The OT agent monitors production and can recommend changing the destination of a future piece. The recommendation ends at a string output in this version.

```text
Physical flow at Station n

 Incoming belt ──► Sorter ── ConveyorMove ──► Next belt
                     │
                 PistonPush
                     ▼
             FIFO waiting buffer ──► Machine ──► Completed pieces
                 3 places            1 active

Information flow

 Simulator ── 17 values ──► production_station ── 2 Boolean commands ──► Simulator
                                   │
                              SAMPLE + 10 values
                                   ▼
 Schedule ── NextTask ─────► ResourceAgent_n ◄──► Coordination ◄──► Other agents
                                   │
                              DECISION + Reassignment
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
| CNF | Out | None | Reader request confirmation |
| SAMPLE | Out | Ten outputs below | Publish a station observation on a reader indication |

Set `station_ID` to a `DINT` from 1 to 5 and `CONNECTION_ID` to the `STRING` value `server`. Keep both stable after initialization. The simulator also exposes a StationID node, but this CAT takes its ID from configuration. That is why the reader has 17 channels.

Declare the following SAMPLE outputs in this order.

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

The actuator commands are internal wires to the OPC writer.

### Internal blocks

| Instance | Type | Settings |
|---|---|---|
| FB1 | Standard.OPCUAClient OPCUA_READ | CNTX = 17, QI = TRUE, SCAN_RATE = 200, ATTRIB_ID = 13 |
| FB2 | Standard.OPCUAClient OPCUA_WRITE | CNTX = 2, QI = TRUE, ATTRIB_ID = 13 |
| FB3 | Main.conveyor_controller | Basic FB with an ECC and Structured Text algorithms |
| FB4 through FB20 | Main.string_converter | One NodeId template per read channel |
| FB21 and FB22 | Main.string_converter | One NodeId template per write channel |

Let EAE generate the generic OPC block types from their channel configuration. The source solution uses `OPCUA_READ_275471156869027A` and `OPCUA_WRITE_1322467A4CC663E9C`. Keep the channel order below when regenerating them. The separate `production_station_HMI` template is unused in this network. The agent's C# code runs in `Agent_1_HMI`.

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

For row n, wire the converter output to `FB1.NODE_IDn`. Wire `FB1.VALUEn` to the indicated FB3 input and, where shown, directly to the CAT output. A dash means there is no corresponding SAMPLE output.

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
INIT       → FB4.INIT through FB22.INIT, FB2.INIT, FB1.INIT
REQ        → FB1.REQ
START      → FB1.START
STOP       → FB1.STOP
FB1.INITO  → FB3.INIT, INITO
FB1.CNF    → CNF
FB1.IND    → FB3.REQ, SAMPLE
FB3.CNF    → FB2.REQ
```

**The control cycle starts on FB1.IND.** The controller computes both outputs from the latest observation. Its confirmation triggers the write. The agent receives the same observation independently. Station CNF confirms the reader request only. It cannot confirm actuator motion or a completed write.

The source connects INIT directly to converters and OPC blocks. It has no separate event waiting for all converters to finish. Check all NodeIds before the first read. STOP stops polling only. It does not issue a final write to clear commands.

## 5. Implement conveyor_controller

Create a Basic FB with the 17 inputs shown above plus `station_ID DINT`. Associate all 18 inputs with both INIT and REQ. Associate `conveyor_move BOOL` and `piston_push BOOL` with both INITO and CNF.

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

`SystemFull` describes the local waiting buffer. `NextSystemFull` describes the next belt's ability to accept a piece. `ProductionBusy` and `ProductionPaused` are observations for the agent. Neither alone blocks a push into an available waiting place.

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
4. Connect each `Station_n.INITO` to `ResourceAgent_n.INIT` and `Station_n.SAMPLE` to `ResourceAgent_n.REQ`. Connect all ten SAMPLE outputs to the agent inputs of the same name. Configure `TolerancePct = 10.0`.
5. Add one `Coordination` instance of `OTMessageBus`. Connect agent n's TX and response to RXn and Messagen. For example, agent 4 uses RX4 and Message4. On receipt the bus sets SenderID to n, copies Messagen to MessageOut and emits TX. Broadcast these three outputs to every agent's PeerID, response_from_other_agent and RX respectively. Ignore self-originated messages.
6. Bind one active `sDefault` HMI symbol to each agent CAT. Each symbol owns its own C# state. The saved source requires an active canvas for these callbacks. The station's ST routing path operates independently.

## 7. Rebuild the OT agent interface

The separate `Agent_1` CAT has two internal instances. `Supervisor` is the Basic FB `anomally_detection` (existing spelling). Its ECC selects operations. `IThis` is `Agent_1_HMI` with QI = TRUE. Its C# symbol executes the functions in `Agent_1_sDefault.cnv.cs`. All agents can request assistance and answer peers.

| CAT input event | Associated data |
|---|---|
| INIT | None |
| REQ | StationID, the ten SAMPLE fields in order, TolerancePct, NextTask |
| RX | PeerID, response_from_other_agent |

| CAT output event | Associated data |
|---|---|
| INITO | None |
| CNF | BehaviourViolated, StateCode, StartedAt, ExpectedFinish, DelayMinutes |
| TX | response |
| DECISION | Reassignment |

Use DINT for IDs and operation codes, LREAL for times and tolerance, and BOOL for flags. At the CAT boundary use STRING[120] for NextTask, STRING[240] for both peer messages, STRING[48] for StateCode and STRING[160] for Reassignment. Use plain STRING in the HMI service interface and matching symbol mapping. Preserve the following event field order in the C# bindings.

```text
IThis.REQ   Command, StationID, TimeMin, SystemType, PowerW, ProcessingID,
            RemainingMin, ProductionBusy, ProductionPaused, BufferCount,
            BufferCapacity, ReadError, TolerancePct, NextTask, PeerID,
            response_from_other_agent

IThis.CNF   CompletedOp, DeviationActive, InitiateCall, TxMessage,
            DecisionText, AgentStatus, StartMin, ExpectedMin, DelayMin
```

CAT INIT initializes IThis. IThis.INITO initializes Supervisor. Route CAT REQ and RX to Supervisor. For each operation, Supervisor sets Command and emits EVAL_REQ to IThis.REQ. IThis returns one CNF with CompletedOp equal to Command. Feed this into Supervisor.EVAL_CNF.

| Command | C# operation | Expected behaviour |
|---:|---|---|
| 0 | Reset | Clear measurements, pending negotiation and remembered allocations |
| 1 | ObserveSystem | Validate the sample and update the estimated process state |
| 2 | EvaluateBehaviour | Check the delay threshold and report whether to initiate a call |
| 3 | IssueCall | Select an eligible future task and emit a call for proposals |
| 4 | Receive | Assess a peer request, record a reply or remember an accepted assignment |
| 5 | SelectProvider | Compare valid offers with the local forecast and publish any improvement |

On initialization issue 0. For every sample run 1, then 2, then 3 if InitiateCall is TRUE, otherwise 5. On RX run 4. On each confirmation copy the violation, status and three times to the corresponding CAT outputs. Emit TX for a nonempty message from operations 3, 4 or 5. After TX, emit DECISION for a nonempty decision from operation 5. Finish with CNF. A later command can overwrite a transient status. Consume a retained Reassignment value only when DECISION fires.

### Detection and the next task

Reject invalid observations, including a nonzero ReadError, invalid station ID, nonpositive power or capacity, negative time or remaining duration, an impossible buffer count, or disagreement between ProductionBusy and a nonempty ProcessingID. Operation 2 reports INVALID_SAMPLE. A backwards clock or changed station ID resets the model.

For a newly observed running piece, find its energy in the embedded plan. Use its calculated processing duration as nominal duration. If the piece is unknown, use its first remaining duration. Store the expected finish once per piece. Recalculating that baseline every cycle would hide a delay.

```text
ExpectedFinish = first TimeMin + first RemainingMin
StartedAt      = max(0, ExpectedFinish − nominal duration)
DelayMinutes   = max(0, TimeMin + RemainingMin − ExpectedFinish)
Threshold      = nominal duration × TolerancePct / 100
```

For a valid busy sample with positive nominal duration, flag an overrun when the delay is positive and reaches the threshold. The C# comparison allows 0.0001 minute for rounding. A pause alone does not trigger an overrun. Initiate at most one successful call per delayed piece until reset.

`NextTask` is a scheduling input to the agent. The production station does not read it via OPC UA. It describes a future workpiece that can still change destination.

```text
workpieceID|type|energyWh|releaseMin|owner
WP002|1|100|16|1
```

This example means WP002 requires type 1, consumes 100 Wh, is scheduled for release at minute 16 and currently belongs to Station 1. Owner −1 means unassigned. Use an ID of 1–32 characters without a pipe, positive type and energy, and a nonnegative release time. Use a decimal point in messages.

* An explicit task overrides the embedded plan. An invalid or ineligible override gives no candidate.
* An empty string selects the earliest eligible entry from `AgentPlan.txt`, embedded in HMI.csproj as `Agent_1.Plan`. The current application uses this fallback. The five fields above also define one line of that file.
* `NONE` disables task selection. Operation 3 reports NO_ELIGIBLE_TASK if no candidate exists.

Only select a different, unallocated piece of the local type, owned locally or unassigned, with release time strictly later than the current sample. Keep the plan synchronized with the simulator. The agent infers eligibility from scheduled release times and has no independent confirmation of physical release.

### Negotiation rules

Generate a fresh 32-character GUID in N format for each call. The same key accompanies every reply and acceptance. The reply deadline is the earlier of the release minute and the current minute plus two. Use the current simulated clock.

```text
CFP|key|issuedMin|deadlineMin|taskID|type|energyWh|releaseMin|owner
PROPOSE|key|taskID|finishMin
REFUSE|key|taskID|reason
ACCEPT_PROPOSAL|key|taskID|provider
REASSIGN|taskID|originator|provider|finishMin
```

A peer refuses if its sample is invalid, older than the issue time by more than two minutes, past the deadline, paused, in violation, incompatible, full or already committed to that piece. Competing calls for one unassigned task use the lower requesting station ID as priority. A capable peer reports an **absolute completion minute**.

```text
service   = ceil(60 × task energy in Wh / PowerW)
available = TimeMin + RemainingMin + BufferCount × service
arrival   = releaseMin + StationID × 5.1
finishMin = max(available, arrival) + service
```

The forecast assumes 4.5 minutes of travel plus 0.6 minute of transfer per stage. It estimates each queued job at the requested job's energy. A proposal does not reserve capacity.

Count one valid reply per other station. Ignore duplicate, late, mismatched and self-originated replies. Check for completion on operation 5 after four replies or at the deadline. Revalidate the violation and the unchanged, still-unreleased candidate. If either is gone, report STALE_TASK. Only a strictly earlier finish than the local forecast wins. Break equal improving offers by the lower station ID. If none improves the plan, return PLAN_RETAINED with empty DecisionText.

## 8. Worked test from observation to decision

Use these as controlled input values for a manual HMI test. Keep the same symbol instance active. Set QI to TRUE and trigger INIT. For each command below, set the inputs, fire REQ once and wait for CNF. The ECC normally performs these operations automatically.

```text
StationID = 1          SystemType = 1       PowerW = 100
TimeMin = 6            ProcessingID = WP001 RemainingMin = 60
ProductionBusy = TRUE  ProductionPaused = FALSE
BufferCount = 0        BufferCapacity = 3   ReadError = 0
TolerancePct = 10      NextTask = WP002|1|100|16|1
PeerID = 0             response_from_other_agent = empty string
```

| Step | Input change | Commands in order | Expected result |
|---:|---|---|---|
| 1 | Initial values | 0, 1, 2 | StartMin = 6, ExpectedMin = 66, DelayMin = 0, MONITORING |
| 2 | TimeMin = 11, ProductionPaused = TRUE, remaining still 60 | 1, 2 | Five minutes late, MONITORING |
| 3 | TimeMin = 12 | 1, 2 | Six minutes late, PROCESS_OVERRUN, DeviationActive and InitiateCall TRUE |
| 4 | Keep the sample | 3 | COLLECTING, TxMessage contains the CFP below |
| 5 | PeerID = 2, supply the first proposal below | 4 | REPLY_RECORDED |
| 6 | PeerID = 4, supply the second proposal below | 4, 5 | REPLY_RECORDED, then COLLECTING while waiting for the deadline |
| 7 | TimeMin = 14, remaining still 60 | 1, 2, 5 | DelayMin = 8, REASSIGNMENT_PROPOSED, Station 4 wins |

Replace `<key>` with the actual key copied from step 4. Enter proposals in `response_from_other_agent`.

```text
Step 4 TxMessage     CFP|<key>|12|14|WP002|1|100|16|1
Step 5 input         PROPOSE|<key>|WP002|66.2
Step 6 input         PROPOSE|<key>|WP002|51.4
Step 7 TxMessage     ACCEPT_PROPOSAL|<key>|WP002|4
Step 7 DecisionText  REASSIGN|WP002|1|4|51.4
```

**Why Station 4 wins.** At minute 14, Station 1 forecasts a local completion at 14 + 60 + 60 = 134. An idle Station 2 expects arrival at 26.2 and needs 40 minutes. An idle Station 4 expects arrival at 36.4 and needs 15 minutes. Its later arrival still gives the earliest finish, at 51.4. WP001 stays in production. WP002 keeps type 1.

**Test the responder.** Initialize another instance with StationID = 4, PowerW = 400, TimeMin = 12, an empty ProcessingID, RemainingMin = 0, both production flags FALSE, BufferCount = 0 and NextTask = NONE. Retain the other valid settings. Execute 0, 1 and 2. Set PeerID = 1, supply the CFP from step 4 and execute 4. Expect PROPOSAL_SENT and the Station 4 proposal. Set BufferCount = 3, execute 1 and 2, then repeat the request with command 4. Expect `REFUSE|<key>|WP002|BUFFER_FULL`.

**Test preservation.** Start a fresh run, omit steps 5 and 6 and continue at minute 14. Expect PLAN_RETAINED with no DECISION event. In a separate run, advance directly to minute 16 after receiving proposals. WP002 has reached its release time, so expect STALE_TASK.

## 9. Rebuild checklist

1. Generate the converter and controller Basic FBs, then the station CAT. Add the agent CAT, ECC, HMI bindings, embedded plan and message bus. Use matching port IDs in connections, parameter references and WITH associations in both the application and resource.
2. Verify and rebuild from source in EAE 25.0. Start the simulator in External OPC UA mode with the baseline backlog. Leave it paused while checking all five connection IDs, the 19 NodeIds per station and both command values. Use only simulated equipment.
3. Confirm an active polling cycle, recurring SAMPLE events, and ReadError = 0. Check that the first and last station read their own distinct powers. Run the routing table and verify actual motion as well as output values.
4. Check the five agent symbols return CNF. Verify a complete CFP and proposal at both ends including the final field. A truncated key or task prevents reply matching. Disable competing simulator OT decisions while testing the EAE agents.
5. Run the worked test and check the DECISION event. No command IDs, acknowledgement IDs or assignment writes are part of this interface. The demo has no automatic write-error recovery or independent command watchdog.

### Source references in this project

* [Station CAT](../EAE_solution/IEC61499/production_station/production_station.fbt) · [ST controller](../EAE_solution/IEC61499/conveyor_controller.fbt) · [NodeId converter](../EAE_solution/IEC61499/string_converter.fbt)
* [Agent CAT](../EAE_solution/IEC61499/Agent_1/Agent_1.fbt) · [Supervisor ECC](../EAE_solution/IEC61499/anomally_detection.fbt) · [C# implementation](../EAE_solution/HMI/Agent_1/Agent_1_sDefault.cnv.cs) · [Bus](../EAE_solution/IEC61499/OTMessageBus.fbt)
* [OPC UA node list](../OPC_UA_IO.csv) · [Simulator connection guide](../OPC_UA.md) · [Station configuration](../config.json) · [Agent commissioning notes](ot/README.md)
* [Verify.ps1](ot/Verify.ps1) checks the source, C# behaviour and connections. The current HMI designer uses a StationID text symbol. If the standalone check reports a missing `System.HMI` namespace, include `HMIBaseSymbols.dll` and `SE.App2Base.HMI.dll` from the EAE project's `HMI/bin/Windows/Verify` folder in the compiler references and copy them beside the test executable. The check does not exercise live OPC UA or deploy the application.
