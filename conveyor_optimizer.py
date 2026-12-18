#!/usr/bin/env python3
"""Schedule a conveyor backlog with a discrete-time CP-SAT model."""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from datetime import datetime, timedelta
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))

from conveyor_opt.backlog_csv import load_backlog_csv
from conveyor_opt.config_loader import load_config, resolve_config_path
from conveyor_opt.plant.conveyor import CONVEYOR_WIDTH, DEFAULT_SPEED, WORKPIECE_SIZE
from conveyor_opt.plant.power_station import MAX_BUFFER_CAPACITY
from conveyor_opt.plant.sorting_station import TRANSFER_MINUTES
from conveyor_opt.simulation.price_schedule import PriceSchedule


COST_SCALE = 1_000_000  # CP-SAT uses integer objective coefficients.


def load_inputs(config_path: Path, prices_path: Path | None, backlog_path: Path,
                slot_minutes: int, deadline_hours: float):
    if slot_minutes <= 0 or 1440 % slot_minutes:
        raise ValueError("slot_minutes must be positive and divide 1440")
    horizon_minutes = deadline_hours * 60
    horizon = int(horizon_minutes / slot_minutes)
    if horizon <= 0 or abs(horizon * slot_minutes - horizon_minutes) > 1e-9:
        raise ValueError("deadline_hours must contain complete scheduling slots")

    config = load_config(config_path)
    workpieces = load_backlog_csv(backlog_path)
    price_file = prices_path or resolve_config_path(
        config_path, config.electricity_price_file
    )
    price_schedule = PriceSchedule.from_csv(
        price_file, config.electricity_start
    )
    prices = [
        price_schedule.get_price(slot * slot_minutes) for slot in range(horizon)
    ]
    if any(not math.isfinite(price) or price < 0 for price in prices):
        raise ValueError("electricity prices must be finite and nonnegative")
    beginning = datetime.strptime(config.electricity_start, "%d/%m/%Y %H:%M")

    stations = []
    for index, station in enumerate(config.power_stations):
        travel_minutes = (index + 1) * ((CONVEYOR_WIDTH - WORKPIECE_SIZE) / DEFAULT_SPEED
                                        + TRANSFER_MINUTES)
        stations.append({
            "id": station.station_id,
            "type": station.system_type,
            "power": station.power_w,
            "capacity": min(station.buffer_capacity, MAX_BUFFER_CAPACITY),
            "travel": travel_minutes / slot_minutes,
        })
    return config, stations, workpieces, prices, beginning, horizon


def processing_slots(energy_wh: float, power_w: float,
                     slot_minutes: int) -> int:
    energy_per_slot_wh = power_w * slot_minutes / 60.0
    return max(1, math.ceil(energy_wh / energy_per_slot_wh - 1e-10))


def production_cost(energy_wh: float, power_w: float, start: float,
                    duration: float, prices: list[float],
                    slot_minutes: int) -> float:
    """Charge the energy consumed in each tariff slot, including partial slots."""
    remaining_wh = energy_wh
    cost = 0.0
    for slot in range(math.floor(start), math.ceil(start + duration - 1e-10)):
        overlap = min(slot + 1, start + duration) - max(slot, start)
        used_wh = min(remaining_wh, power_w * slot_minutes * overlap / 60)
        cost += used_wh / 1000.0 * prices[slot]
        remaining_wh -= used_wh
    return cost


def solve_cpsat(config, workpieces, stations, prices, horizon, slot_minutes,
                seconds, workers, relative_gap):
    """Choose only departures and destinations. Derive each FIFO service time."""
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    gap = max(1, math.ceil(config.workpiece_release_interval_minutes / slot_minutes))
    departures = []
    selected_costs = []
    assignments = {}
    starts = {}
    available = [0] * len(stations)
    queues = [[] for _ in stations]

    # Every arrival at a station has the same transport offset. Subtract it
    # from that station's clock so fractional travel never needs rounding.
    # The GCD gives the coarsest exact grid for departures and service there.
    units = []
    for station in stations:
        durations = [processing_slots(w.energy_wh, station["power"], 1)
                     for w in workpieces if w.type_id == station["type"]]
        units.append(math.gcd(slot_minutes, *durations))

    for job, piece in enumerate(workpieces):
        earliest = math.ceil(piece.release_time / slot_minutes)
        deadline = min(horizon * slot_minutes, piece.deadline)
        latest = math.floor(deadline / slot_minutes)
        if earliest > latest:
            raise RuntimeError(f"{piece.id} has no time after its earliest departure")
        departure = model.new_int_var(earliest, latest, f"departure_{job}")
        if departures:
            model.add(departure >= departures[-1] + gap)
        departures.append(departure)

        compatible = []
        for j, station in enumerate(stations):
            if station["type"] != piece.type_id:
                continue
            unit = units[j]
            duration = processing_slots(piece.energy_wh, station["power"], 1) // unit
            travel = station["travel"] * slot_minutes
            last_start = math.floor((deadline - travel) / unit + 1e-9) - duration
            arrival = departure * (slot_minutes // unit)
            if earliest * (slot_minutes // unit) > last_start:
                continue

            tag = f"{job}_{j}"
            assigned = model.new_bool_var(f"assign_{tag}")
            compatible.append(assigned)
            assignments[job, j] = assigned
            limit = horizon * slot_minutes // unit
            start = model.new_int_var(0, limit, f"start_{tag}")
            model.add_max_equality(start, [arrival, available[j]])
            model.add(start <= last_start).only_enforce_if(assigned)
            starts[job, j] = start

            # Carry the last assigned finish forward across skipped pieces.
            # This enforces FIFO and prevents overlapping machine use.
            after = model.new_int_var(0, limit, f"available_{tag}")
            model.add(after == start + duration).only_enforce_if(assigned)
            model.add(after == available[j]).only_enforce_if(assigned.Not())
            available[j] = after

            wait = model.new_int_var(0, limit, f"wait_{tag}")
            model.add(wait == start - arrival)
            queues[j].append(model.new_optional_interval_var(
                arrival, wait, start, assigned, f"queue_{tag}"
            ))

            # Index zero contributes no cost for an unselected station.
            costs = [0] + [
                round(COST_SCALE * production_cost(
                    piece.energy_wh, station["power"], (t * unit + travel) / slot_minutes,
                    duration * unit / slot_minutes, prices, slot_minutes
                )) for t in range(last_start + 1)
            ]
            index = model.new_int_var(0, last_start + 1, f"cost_index_{tag}")
            model.add(index == start + 1).only_enforce_if(assigned)
            model.add(index == 0).only_enforce_if(assigned.Not())
            cost = model.new_int_var(0, max(costs), f"cost_{tag}")
            model.add_element(index, costs, cost)
            selected_costs.append(cost)

        if not compatible:
            raise RuntimeError(f"No compatible station can finish {piece.id} before its deadline")
        model.add_exactly_one(compatible)

    for station, intervals in zip(stations, queues):
        if intervals:
            model.add_cumulative(intervals, [1] * len(intervals), station["capacity"])

    # Electricity cost first, then earlier releases (FIFO makes the last
    # departure the maximum). There is no independent start-time decision.
    tie_bound = (len(workpieces) + 1) * horizon + 1
    model.minimize(sum(selected_costs) * tie_bound + sum(departures) + departures[-1])

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_search_workers = workers
    if relative_gap > 0:
        solver.parameters.relative_gap_limit = relative_gap
    status = solver.solve(model)
    label = solver.status_name(status)
    print(
        f"Solver: {label} | wall={solver.wall_time:.2f}s | "
        f"branches={solver.num_branches} | conflicts={solver.num_conflicts}"
    )
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise RuntimeError(f"CP-SAT ended with {label} without a feasible schedule")

    selected = []
    for job, workpiece in enumerate(workpieces):
        for station_index, station in enumerate(stations):
            assigned = assignments.get((job, station_index))
            if assigned is None or not solver.boolean_value(assigned):
                continue
            local_start = solver.value(starts[job, station_index]) * units[station_index]
            start = local_start / slot_minutes + station["travel"]
            duration = processing_slots(workpiece.energy_wh, station["power"], 1) / slot_minutes
            selected.append({
                "job": job,
                "station": station_index,
                "departure": solver.value(departures[job]),
                "start": start,
                "duration": duration,
                "cost": production_cost(workpiece.energy_wh, station["power"], start,
                                        duration, prices, slot_minutes),
            })
            break
    return selected, label


OUTPUT_FIELDS = [
    "backlog_position", "workpiece_id", "type_id", "energy_wh",
    "earliest_departure_time", "departure_time", "release_time",
    "planned_feed_time", "production_station", "production_start",
    "production_finish", "deadline", "status",
    "estimated_electricity_cost",
]


def save_outputs(workpieces, stations, selected, beginning, slot_minutes,
                 horizon, backlog_path, summary_path, status,
                 schedule_path: Path | None = None):
    """Write one enriched backlog usable as both backlog and schedule input."""
    backlog_path.parent.mkdir(parents=True, exist_ok=True)
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    if schedule_path is not None:
        schedule_path.parent.mkdir(parents=True, exist_ok=True)

    selected.sort(key=lambda choice: (
        choice["departure"], choice["start"], choice["job"]
    ))
    rows = []
    for position, choice in enumerate(selected, 1):
        workpiece = workpieces[choice["job"]]
        departure_minutes = choice["departure"] * slot_minutes
        rows.append({
            "backlog_position": position,
            "workpiece_id": workpiece.id,
            "type_id": workpiece.type_id,
            "energy_wh": workpiece.energy_wh,
            "earliest_departure_time": workpiece.release_time,
            "departure_time": departure_minutes,
            # These aliases keep the file compatible with both existing CSV
            # readers: backlog_csv and schedule_csv.
            "release_time": departure_minutes,
            "planned_feed_time": departure_minutes,
            "production_station": stations[choice["station"]]["id"],
            "production_start": round(choice["start"] * slot_minutes, 6),
            "production_finish": round((choice["start"] + choice["duration"]) * slot_minutes, 6),
            "deadline": workpiece.deadline,
            "status": workpiece.status.value,
            "estimated_electricity_cost": f"{choice['cost']:.8f}",
        })

    def write_csv(path: Path) -> None:
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDS)
            writer.writeheader()
            writer.writerows(rows)

    write_csv(backlog_path)
    if schedule_path is not None:
        write_csv(schedule_path)

    total = sum(choice["cost"] for choice in selected)
    summary = {
        "solver_status": status,
        "workpieces_scheduled": len(rows),
        "simulation_start": beginning.isoformat(timespec="minutes"),
        "deadline": (
            beginning + timedelta(minutes=horizon * slot_minutes)
        ).isoformat(timespec="minutes"),
        "total_estimated_electricity_cost": round(total, 8),
        "price_unit": "currency",
    }
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "config.json")
    parser.add_argument("--prices", type=Path)
    parser.add_argument("--backlog", type=Path, default=ROOT / "backlog.csv")
    parser.add_argument("--out", type=Path, default=ROOT / "optimized_backlog.csv")
    parser.add_argument(
        "--schedule", type=Path,
        help="optional duplicate schedule CSV (the optimized backlog already contains it)",
    )
    parser.add_argument(
        "--summary", type=Path, default=ROOT / "optimized_summary.json"
    )
    parser.add_argument("--slot-minutes", type=int, default=15)
    parser.add_argument("--deadline-hours", type=float, default=24)
    parser.add_argument("--solver-seconds", type=float, default=30)
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--relative-gap", type=float, default=0.01)
    args = parser.parse_args(argv)
    if args.solver_seconds <= 0 or args.workers <= 0 or args.relative_gap < 0:
        parser.error(
            "solver-seconds/workers must be positive and relative-gap nonnegative"
        )
    try:
        config, stations, workpieces, prices, beginning, horizon = load_inputs(
            args.config, args.prices, args.backlog,
            args.slot_minutes, args.deadline_hours,
        )
        selected, status = solve_cpsat(
            config, workpieces, stations, prices, horizon, args.slot_minutes,
            args.solver_seconds, args.workers, args.relative_gap,
        )
        summary = save_outputs(
            workpieces, stations, selected, beginning, args.slot_minutes,
            horizon, args.out, args.summary, status, args.schedule,
        )
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(summary, indent=2))
    print(f"Saved optimized backlog: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
