# CP-SAT backlog scheduling model

The optimizer chooses **when to release each workpiece** and **which compatible
station receives it**. Each station serves its FIFO queue immediately when free.
Predicted starts and finishes follow from those two decisions.

## Release and assignment

For each piece in backlog order, the solver selects one station whose
`system_type` matches its `type_id`. It chooses a departure on the release
grid, which defaults to 15 minutes. A piece cannot leave before its input
`release_time`, and consecutive departures are separated by at least the
configured feed interval rounded up to whole slots. Pieces cannot overtake.

## Automatic production

Each station starts with `available = 0`. For each piece in departure order,
apply the following calculation at the selected station.

```text
arrival  = departure + travel_to_station
start    = max(arrival, available)
duration = ceil(60 * energy_wh / power_w)
finish   = start + duration
available = finish
```

All other stations keep their previous availability. The maximum is an
equality. A free machine cannot wait for cheaper electricity when a piece
has arrived. If the machine is occupied, the piece waits until the previous
job finishes. This recurrence enforces FIFO processing and prevents overlap.

Travel uses the same belt length, workpiece size, speed and transfer duration
as the simulation. Each stage takes 5.1 minutes without blockage. The
optimizer subtracts that station's fixed travel offset from every arrival
and finish in its internal clock. It uses the greatest common divisor of
the departure slot length and compatible processing durations as the unit
of that clock. This keeps CP-SAT variables integral without rounding starts
or finishes up to release slots.

For example, a 100 Wh piece released at minute 30 to Station 4 reaches it
at 50.4. At 500 W it needs 12 minutes. If free, the station finishes at
62.4. If occupied until minute 55, the same piece finishes at 67.

## Capacity and deadlines

An assigned piece occupies a waiting-buffer place during `[arrival, start)`.
A cumulative constraint limits simultaneous waiting pieces to the smaller
of the configured capacity and the physical three-place buffer. A piece in
production uses the machine and frees its buffer place. Every finish must
fall within the planning horizon and the piece's deadline.

## Objective

Minimize total electricity cost over predicted production intervals. Prices
are sampled on the release grid. Each tariff slot is charged for its share
of the workpiece energy, including partial first and last slots. Integer
costs use millionths of the currency unit. Among equal-cost schedules, a
bounded secondary term favors earlier departures and an earlier last release.

## Execution

`optimized_backlog.csv` retains `earliest_departure_time` and gives the
selected `departure_time` and `production_station`. The aliases `release_time`
and `planned_feed_time` also contain the selected departure. The simulator
and OT bids treat `production_start` and `production_finish` as forecasts
only. A delay, blocked conveyor or OT reassignment can change actual times.
