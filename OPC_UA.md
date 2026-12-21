# Connecting a routing controller

Start `main.py`, select **backlog.csv**, select **External OPC UA**, and click
**Start simulation**. The simulator hosts the server. Your other application
acts as the client. No separate Python server process is needed.

| Setting | Value |
|---|---|
| Endpoint | `opc.tcp://127.0.0.1:4840/conveyor/` |
| Connection | Anonymous, security policy None, no encryption |
| Namespace URI | `urn:conveyor-optimisation:simulator` |
| Browse path | Objects → Conveyor → Backlog and Station1 through Station5 |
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

1. Start with both outputs false at every station. Monitor
   `Station1.SensorActive`. When true, check that `WorkpieceID` is WP001.
2. Set `Station1.ConveyorMove` true to forward WP001. Clear it when
   `TransferBusy` becomes true or the workpiece leaves the sensor.
3. When `Station2.SensorActive` is true, set `Station2.PistonPush` true.
   Clear it once the transfer starts or the workpiece leaves the sensor.
4. Verify that WP001 appears in `Station2.ProcessingID`.

For a quick automated test, run the following command from the project root.
The test uses a separate local server and a real OPC UA client. It advances
the simulation clock directly so you do not have to wait for the belts.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_opcua.py
```

## Controller scan

Each station has two Boolean outputs. The external controller reads the
sensors, chooses the route and controls how long each output stays on.

| Action | ConveyorMove | PistonPush |
|---|---|---|
| Wait | false | false |
| Forward to the next belt | true | false |
| Push into the local station | false | true |
| Conflicting signals, no new transfer | true | true |

On each scan, check `SensorActive` and `TransferBusy`. Clear both outputs
when the sorter is empty or already transferring. For a waiting workpiece,
check its type, assigned station and available space before setting one output.
A transfer runs to completion once started. At the default speed it lasts
about 120 ms, so a client may miss the busy signal. Check the sensor and
workpiece as well.

The simulator samples both levels before advancing each frame. A short pulse
between frames can be missed. **An output left true can move the next piece**,
including after a pause or client disconnect. Pausing freezes the line and
leaves the outputs writable. Reset clears both outputs at every station.

The simulator holds the piece if the requested transfer violates a fixed
destination, the local buffer is full for a push, the type is incompatible
for a push, or the next belt is absent or blocked for a forward transfer.
It evaluates the same outputs again on the next tick. Only the external
controller chooses a direction.

## Node reference

[Full I/O list with all 112 NodeIds](OPC_UA_IO.csv) for the five-station
configuration. Each row gives the signal, NodeId, OPC UA type, client access
and meaning. The CSV uses namespace index `2`. Resolve the namespace URI on
connection and replace `ns=2` if your server reports a different index.

Directions are from the external controller's perspective. **Inputs** are
values the controller reads. **Outputs** are commands it writes.

| Scope | Controller inputs | Controller outputs | Example NodeId |
|---|---:|---:|---|
| Line | 6 | 0 | `ns=2;s=Conveyor.Paused` |
| Backlog | 0 | 1 | `ns=2;s=Conveyor.Backlog.Reassignment` |
| Each station | 19 | 2 | `ns=2;s=Conveyor.Station1.SensorActive` |
| Total for five stations | 101 | 11 | |

### Station outputs

Replace `Station1` with `Station2` through `Station5` for the other sorters.

| NodeId | OPC UA type | Meaning |
|---|---|---|
| `ns=2;s=Conveyor.Station1.ConveyorMove` | Boolean | Forward to the next belt |
| `ns=2;s=Conveyor.Station1.PistonPush` | Boolean | Push into the local station |

### Shared backlog output

All stations use one writable String node, `ns=2;s=Conveyor.Backlog.Reassignment`.
Write `REASSIGN|workpieceID|originStation|targetStation|finishMin` once per decision.
For example, before minute 16 in the default backlog, write the following string.

```text
REASSIGN|WP002|1|4|51.4
```

Station 4 becomes the effective destination. The forecast of 51.4 minutes
is informational. The original schedule, release time and piece type stay
unchanged. Check `NextTask` while WP002 is the next eligible piece, then
`AssignedStationID` when it reaches a sorter. Continue using the two
Boolean commands to move the piece.

The simulator processes the latest string on the next scan, even when
paused. Send one command at a time to avoid overwriting a pending command.
The simulator clears the node after reading a valid or invalid command.
An empty node means the command was consumed. Confirm the outcome through
the workpiece data. Reset discards pending commands and restores the backlog.

The origin station in the message must either own the piece or be eligible for
an unassigned piece. The target must be a different configured station of
the same type. The piece must still be in the backlog with a release time
strictly in the future. Invalid or late commands leave the assignment unchanged.

### Station inputs

Use the prefix `ns=2;s=Conveyor.Station<N>.` for each station.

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
| NextTask | String | Earliest eligible future workpiece for this station, or `NONE` |

### Reading the next task

Read `ns=2;s=Conveyor.Station1.NextTask` for the scheduling input to Agent_1.
The five fields use the order `workpieceID|type|energyWh|releaseMin|owner`.
At minute 12, an unassigned WP002 due at minute 16 appears as
`WP002|1|100|16|-1`. Every compatible station can see the same unassigned
candidate. If the task is assigned to Station 4, only that station can
receive it as its next task and the last field is `4`.

The server checks the current backlog on each update. It selects by earliest
release time, breaking ties in FIFO order, and honors OT overrides before IT
assignments. A candidate must match the station type and have a scheduled
release strictly after the simulation clock, even if the feeder is blocked.
Use nonblank IDs of up to 32 characters without a pipe. Unencodable tasks
are skipped. The explicit value `NONE` prevents fallback to the agent's
embedded plan. Reading a task does not reserve it or change its assignment.

`NextTask` is read-only. Tolerance and processing parameters stay in the agent definition.

### Line inputs

Use the prefix `ns=2;s=Conveyor.`. Pause, Resume and Reset are local simulator
controls. The controller can read the pause state through `Conveyor.Paused`.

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
`RoutingController` computes it in Python. `OpcUaController` reads the current
output levels supplied by `opcua_server.py`. The network server runs only in external mode.

External control covers the sorter outputs and destination overrides. The simulator retains
feeding, belt travel, FIFO buffers, automatic production, fault injection,
the optional OT layer, and the display. Switch **OT level** off to test an
external controller without simulated agent reassignments. Reset creates
fresh controllers, and leaving the run closes the server.
