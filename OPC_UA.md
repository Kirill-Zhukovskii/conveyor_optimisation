# Connecting a routing controller

Start `main.py`, select **backlog.csv**, select **External OPC UA**, and click
**Start simulation**. The simulator hosts the server. Your other application
acts as the client. No separate Python server process is needed.

| Setting | Value |
|---|---|
| Endpoint | `opc.tcp://127.0.0.1:4840/conveyor/` |
| Connection | Anonymous, security policy None, no encryption |
| Namespace URI | `urn:conveyor-optimisation:simulator` |
| Browse path | Objects → Conveyor → Station1 through Station5 |
| Example string identifier | `Conveyor.Station1.SensorActive` |

Resolve the namespace URI on connection. The console also prints the namespace
index at startup. For example, if it is 2, the NodeId is
`ns=2;s=Conveyor.Station1.SensorActive`. The number in each folder name comes
from `station_id` in the configuration.

The default endpoint accepts connections on this computer only. It is intended
for simulation. Anyone who can reach the endpoint can issue commands. Use a
single writing client and keep this unauthenticated endpoint off untrusted
networks. No certificates, user accounts or connection to physical machinery
are configured by this project.

## First test

The server opens with `Conveyor.Paused` true and `Conveyor.TimeMinutes` at zero.
Connect your client, then click **Resume** or press **Space**. The default
speed is **5 simulated minutes per wall-clock second**.
With the supplied raw backlog the first piece leaves at minute 1 and reaches
the first sorter at minute 5.5, about 1.1 seconds after starting. An optimized
schedule can release its first piece later. A waiting sorter holds its piece
until the external controller replies, so you can also connect after arrival.

Use **+** or **-** to adjust the speed between 1 and 20 min/s. Read elapsed
simulation minutes from `Conveyor.TimeMinutes` or `Conveyor.Station1.TimeMinutes`
through `Conveyor.Station5.TimeMinutes`. These read-only Double values track
the same clock as `SensorState.time_minutes` in Python. Pausing the line
freezes the clock. **N** steps it by 0.1 minute while paused. **Reset** or
**R** restores the plant and pauses the clock at zero while the server stays
connected. A station-only pause lets the clock and other stations continue.

1. Monitor `Station1.RequestID`. Wait for a positive value. Check that
   `WorkpieceID` is WP001 and `SensorActive` is true.
2. To bypass the first station, write **false** to `PistonPush` and **true**
   to `ConveyorMove`. Write the observed request number to `CommandID` **last**,
   as an Int32. Use the same station folder for all three writes.
3. Wait for `AckID` to equal the submitted ID and inspect `CommandResult`.
   An accepted command starts a transfer. It takes 0.6 simulated minute
   (about 120 ms at 5 min/s). `TransferBusy` goes false on completion.
4. When Station2 has a positive request, write **false** to `ConveyorMove`,
   **true** to `PistonPush`, and the new Station2 request number to
   `Station2.CommandID`. Verify that WP001 appears in `ProcessingID`.

For a quick automated test, run the following command from the project root.
The test uses a separate local server and a real OPC UA client. It advances
the simulation clock directly so you do not have to wait for the belts.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_opcua.py
```

## Controller scan

Read `RequestID`, read the inputs, and check that the ID is still the same
positive number before replying. Set both Boolean outputs for each command.
Keep them stable until acknowledgment. To wait, leave `CommandID` unchanged.
The server exchanges data once per display frame. The plant advances in
0.05-minute ticks and may take multiple ticks between scans. Check `AckID`
and `CommandResult` because a short transfer can finish between client polls.
Clock updates alone do not change a pending `RequestID`.

| Action | ConveyorMove | PistonPush |
|---|---|---|
| Forward to the next belt | true | false |
| Push into the local station | false | true |

A request represents one waiting piece and the current routing conditions.
The server invalidates it when those conditions change, the line pauses, or
the simulator resets. If the ID changes before acknowledgment, read the new
inputs and decide again. Stale IDs are ignored. Both outputs true or both
false with a matching ID produce a rejection. A rejected request receives
an acknowledgment and an explanation, and the waiting piece receives a
fresh request. Read `CommandResult` with its corresponding `AckID`.

A fixed destination must be honored. A station cannot push into a full buffer,
accept an incompatible type, forward a piece assigned locally, forward at the
last sorter, or forward onto a blocked belt. A started transfer runs to
completion. The simulator never substitutes a Python routing decision when
a client disconnects. Pending sorters wait and the rest of the line continues
until blocked. A submitted valid command can still take effect.

## Node reference

All nodes are read-only to the client except the three command inputs. Use
the prefix `Conveyor.Station<N>.` for each station.

| Node | OPC UA type | Meaning |
|---|---|---|
| StationID, SystemType | Int32 | Physical station number and accepted type |
| TimeMinutes | Double | Elapsed simulation minutes at this scan |
| SensorActive, TransferBusy | Boolean | Presence at sorter and active transfer |
| WorkpieceID, WorkpieceType | String, Int32 | Sorter piece, empty string and zero when absent |
| AssignedStationID | Int32 | Effective OT or IT destination, −1 when unassigned |
| SystemFull, NextSystemFull, IsLastStation | Boolean | Local buffer full, downstream blocked or absent, end of line |
| BufferCount, BufferCapacity | Int32 | Waiting pieces and available physical capacity |
| ProductionBusy, ProductionPaused | Boolean | Machine holds a piece, production interrupted |
| ProcessingID | String | Piece in production, empty when idle |
| PowerW, RemainingMinutes | Double | Rated power and remaining production time |
| RequestID | Int32 | Positive when a decision is requested, zero otherwise |
| ConveyorMove, PistonPush | Boolean, writable | Sorter actuator requests |
| CommandID | Int32, writable | Echo the current request ID after setting the outputs |
| AckID, CommandResult | Int32, String | Last processed ID and either Accepted or a rejection reason |

Line-wide nodes use the prefix `Conveyor.`.

| Node | OPC UA type | Meaning |
|---|---|---|
| TimeMinutes | Double | Elapsed simulation time |
| Paused, Finished, OTEnabled | Boolean | Line paused or under review, completed, OT checkbox state |
| CompletedCount | Int32 | Finished pieces |
| RoutingMode | String | baseline or optimized |

## Where to change control logic

The plant uses the `Controller` protocol in `src/conveyor_opt/control/controller.py`.
Each station receives one controller from the engine. A controller implements
`decide(state, assigned_station_id)` and returns an `ActuatorCommand`.
`RoutingController` computes it in Python. `OpcUaController` consumes a matching
command from `opcua_server.py`. The network server runs only in external mode.

External control covers the existing sorter outputs. The simulator retains
feeding, belt travel, FIFO buffers, automatic production, fault injection,
the optional OT layer, and the display. Switch **OT level** off to test an
external controller without simulated agent reassignments. Reset creates
fresh controllers, and leaving the run closes the server.
