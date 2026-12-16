# Physical Conveyor Visualisation

This physical simulation supports baseline type routing and execution of a
schedule produced by the CSV optimiser.

In `--mode optimized`, each workpiece passes unassigned sorting stations and is
pushed into exactly the `production_station` selected by CP-SAT. If its route
or assigned station is blocked, it waits instead of entering a different
station. Supplying an older separate `--schedule-file` also selects optimized
mode automatically.

The four stations are arranged as:

```text
conveyor -> sorter -> next conveyor
                |
                v
          20 x 40 queue
                |
                v
          power station
```

Exact model/display dimensions:

- Workpiece: `10 x 10`
- Conveyor: `100 x 20`
- Sorting station: `20 x 20`
- Power-station queue: `20 x 40`

All default workpieces and stations use type 1. The baseline controller fills
station 1 first; when its queue is full, workpieces continue to station 2, then
station 3, and finally station 4. Station powers remain different. Green
controller lights are true; dark red lights are false.

All workpieces are visible in backlog when the simulation starts. The feeder
uses each CSV `release_time` and the interval from `config.json`; blocking can
delay the actual physical release.

## Run

The default parameters are stored in `config.json`: electricity data and start
time, power-station ratings and buffer capacities, number of workpieces, and
the random seed used to reproduce a backlog. The delay between workpiece
releases is set with `workpiece_release_interval_minutes`.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe generate_backlog.py
.\.venv\Scripts\python.exe main.py
```

Backlog generation is separate from the application. `generate_backlog.py`
reads the workpiece count, random seed, and release interval from `config.json`
and writes `backlog.csv`. Override the count and seed when needed:

```powershell
.\.venv\Scripts\python.exe generate_backlog.py --workpieces 20 --seed 123
```

Load another configuration with `--config path\to\config.json`. `main.py` reads
the workpieces from `backlog.csv`; it does not generate or overwrite them.

Electricity prices are loaded from the root `electricity_prices.csv`. Its
`timestamp,c/kWh` values are extracted from `18/08/2026 00:00` by default and
converted to relative simulation minutes. The GUI plots whole-line power, the
active electricity price, and accumulated cost. Closing it writes all readings
to `power_log.csv`.

Use `main.py --backlog-file path\to\backlog.csv` to run another saved backlog,
or `generate_backlog.py --output path\to\backlog.csv` to create one.

Each backlog row supplies that individual workpiece's immutable `type_id` and
`energy_wh`. To execute optimizer assignments and planned times, load both
optimizer outputs:

```powershell
.\.venv\Scripts\python.exe conveyor_optimizer.py
```

This writes `optimized_backlog.csv` and `optimized_summary.json` directly in
the project root; no results directory is created. The optimized backlog is
ordered by planned departure and includes each selected departure time, power
station, production start/finish, and estimated electricity cost. The complete
CP-SAT formulation is documented in `CP_SAT_MODEL.md`.

```powershell
.\.venv\Scripts\python.exe main.py `
  --mode optimized `
  --backlog-file optimized_backlog.csv
```

Controls:

- `Space`: pause or resume
- `N`: advance one step while paused
- `R`: reset all workpieces to backlog
- `+` / `-`: change simulation speed

