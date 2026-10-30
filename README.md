# Physical Conveyor Visualisation

This first milestone is a baseline-only physical simulation. It intentionally
contains no optimiser.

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

The baseline controller sends type 1 to station 1, type 2 to station 2, and so
on. Green controller lights are true; dark red lights are false.

All workpieces are visible in backlog when the simulation starts. The feeder
releases one workpiece toward Conveyor 1 every twelve simulated minutes when the
conveyor entrance is free. Change `FEED_INTERVAL_MINUTES` in
`src/conveyor_opt/simulation/baseline_engine.py` to adjust this.

## Run

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py --workpieces 20
```

Workpiece types are generated randomly. Add `--seed 123` when you want the same
random backlog again:

```powershell
.\.venv\Scripts\python.exe main.py --workpieces 20 --seed 123
```

Electricity prices are loaded from the root `electricity_prices.csv`. Its
`timestamp,c/kWh` values are extracted from `18/08/2026 00:00` by default and
converted to relative simulation minutes. The GUI plots whole-line power, the
active electricity price, and accumulated cost. Closing it writes all readings
to `power_log.csv`.

When the application starts, the complete generated FIFO backlog is saved to
`backlog.csv`. Use `--backlog-file` to select another output path.

```powershell
.\.venv\Scripts\python.exe main.py --workpieces 20 `
  --price-file electricity_prices.csv `
  --start-time "18/08/2026 00:00"
```

Controls:

- `Space`: pause or resume
- `N`: advance one step while paused
- `R`: reset all workpieces to backlog
- `+` / `-`: change simulation speed

