# Conveyor lab

The default simulation runs 75 Type 1 workpieces of 100 Wh through five conveyors.
Each sorter feeds a three-place FIFO buffer and a production station.
The supplied backlog makes a new piece available every four minutes. The
feeder also enforces the minimum spacing in `config.json`, currently 10 minutes.

| Station | Power | Processing time per piece | Color |
|---|---:|---:|---|
| 1 | 100 W | 60 min | Blue |
| 2 | 150 W | 40 min | Orange |
| 3 | 200 W | 30 min | Purple |
| 4 | 400 W | 15 min | Red |
| 5 | 300 W | 20 min | Turquoise |

The default `station_power_seed` in `config.json` is `null`, which keeps the
listed order. Set it to an integer to shuffle the five ratings reproducibly.
Change that number to try another order. Regenerate the IT schedule after
changing the seed so planning and simulation use the same ratings.

## Run the demo

From the project directory in PowerShell, with the virtual environment installed, run

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

The startup menu lets you select the original backlog, the optimized backlog,
or a custom CSV by browsing or dropping the file. The simulator detects the
assignment columns automatically. Choose a controller and click **Start simulation**.
Both modes open paused at minute zero. Click **Resume** or press **Space** to start.
Press **Esc** during a run to return to the menu. Closing the window exits.

- **Built-in Python** runs the existing routing controller at adjustable speed.
  The baseline sends each piece to the first matching station with space.
  The same `RoutingController.decide` method honors IT and OT assignments.
- **External OPC UA** uses the same minute-based clock as built-in Python.
  Python hosts the server at `opc.tcp://127.0.0.1:4840/conveyor/`.
  The external controller drives each sorter through two Boolean outputs,
  `ConveyorMove` and `PistonPush`. Clear them to hold the next workpiece.
  All stations share one writable string, `Conveyor.Backlog.Reassignment`,
  to change a future workpiece's destination before release.
  Read the [OPC UA connection guide](OPC_UA.md) for node names, types and a test.

To skip the menu, pass `--controller builtin` or `--controller opcua`.
Existing commands with `--mode`, `--schedule-file` or `--backlog-file` also
launch directly. To use a different local port, pass
`--endpoint opc.tcp://127.0.0.1:4841/conveyor/` to `main.py`.

Workpiece colors follow the current destination. Unassigned pieces are gray until a sorter
commits to a station or an agent assigns one. An OT reassignment changes the
color immediately. The workpiece keeps its original type throughout.

## Try a malfunction

Use **backlog.csv** and **Built-in Python** for this walkthrough.

1. Leave **OT level** checked. Click **Resume** and wait until Station 1 starts WP001.
2. Click **Pause station** on Station 1. Its processing and power use stop.
   The rest of the line and the simulation clock keep running.
3. At six minutes of lost processing time, the projected delay reaches 10%
   of WP001's nominal duration. The simulation freezes for review. The
   agents show their buffer loads, estimated time to completion and award.
4. Click **Resume** to follow the workpiece in the winning station's
   color. Click **Resume station** separately to finish WP001.
5. Uncheck **OT level**, click **Reset**, then **Resume** and try the same pause again.
   There will be no bidding or automatic pause. Reset clears previous
   awards and restores the original backlog while preserving the checkbox.

The default speed is 5 simulated minutes per wall-clock second. Use **+** and
**-** to select 1, 2, 5, 10 or 20 min/s. **Space** switches between **Pause**
and **Resume**. **N** advances 0.1 simulated minute while paused. **Reset**
or **R** restores the plant and pauses the clock at zero.
The current elapsed time is available to controllers as
`SensorState.time_minutes` and over OPC UA as `Conveyor.TimeMinutes` and
`Conveyor.Station<N>.TimeMinutes`. Exiting a run writes the power readings
to `power_log.csv`.

### How bids work

The simulation models agents in Python. No external runtime is needed.
Each workpiece can trigger one review when its accumulated pause reaches
`ot_tolerance_percent` of its processing time. A review leaves the workpiece
in production and all queued work in place. Once the first sorter begins a
transfer, that workpiece's route is locked.

In baseline mode, agents bid on the next compatible unassigned piece.
With an IT plan, they bid on the next eligible piece destined for the
delayed station. A bidder must be compatible, running or idle, and have
buffer space. Its estimate includes release time, nominal travel, current
work, queued work and earlier assigned arrivals. A station starts the next
piece as soon as it arrives and the machine is free, even after reassignment.
Future blockages can change actual completion times.

The shortest estimated time wins, with lower station ID breaking ties.
Without an eligible piece or an available bidder, the existing route stays
in effect. OT overrides are separate from IT assignments. Switching OT off
stops new negotiations and preserves completed decisions until reset.

## Run with an IT schedule

Generate a fresh schedule after changing stations, prices or backlog.
Run the following commands in order.

```powershell
.\.venv\Scripts\python.exe conveyor_optimizer.py
.\.venv\Scripts\python.exe main.py --mode optimized --backlog-file optimized_backlog.csv
```

The optimizer writes `optimized_backlog.csv` and `optimized_summary.json`.
It chooses the release time and destination of each piece. The station
starts its FIFO head immediately when free. To shift processing to a
cheaper tariff, the optimizer must adjust releases or assignments.
`production_start` and `production_finish` are forecasts for comparison.
The simulator can also load a schedule without those two columns.
See [the CP-SAT model](CP_SAT_MODEL.md) for the formulation. A separate
`--schedule-file` is also supported. Uncheck **OT level** to execute the
IT schedule without agent intervention.

## Configuration and prices

Both programs read `config.json` and `backlog.csv` by default. The synthetic
tariff in `data/demo_prices.csv` changes every three hours, starting at
midnight. Prices in cents per kWh are 6, 42, 4, 30, 3, 38, 5 and 2.
The final price stays in effect beyond 24 hours. The optimizer uses a
15-minute grid for departures and price samples by default. Predicted
transport and processing can end between slots. The original `electricity_prices.csv` is
available by setting `electricity.price_file` in the configuration.

Use `--config` to select another configuration. Backlog generation is
separate. Run `generate_backlog.py` to regenerate the default CSV, or
`generate_backlog.py --workpieces 20 --seed 123 --output sample.csv`
for a separate file. Pass it to the simulator with `--backlog-file`
and to the optimizer with `--backlog`.

## Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests
```
