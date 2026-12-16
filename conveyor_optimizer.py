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
        # One belt plus sorter takes about 5.1 minutes per line stage.
        travel_minutes = (index + 1) * 5.1
        stations.append({
            "id": station.station_id,
            "type": station.system_type,
            "power": station.power_w,
            "capacity": station.buffer_capacity,
            "travel": math.ceil(travel_minutes / slot_minutes),
        })
    return config, stations, workpieces, prices, beginning, horizon


def processing_slots(energy_wh: float, power_w: float,
                     slot_minutes: int) -> int:
    energy_per_slot_wh = power_w * slot_minutes / 60.0
    return max(1, math.ceil(energy_wh / energy_per_slot_wh - 1e-10))


def production_cost(energy_wh: float, power_w: float, start: int,
                    duration: int, prices: list[float],
                    slot_minutes: int) -> float:
    """Cost a job exactly, including a partially used final time slot."""
    remaining_wh = energy_wh
    slot_energy_wh = power_w * slot_minutes / 60.0
    cost = 0.0
    for slot in range(start, start + duration):
        used_wh = min(remaining_wh, slot_energy_wh)
        cost += used_wh / 1000.0 * prices[slot]
        remaining_wh -= used_wh
    return cost


def solve_cpsat(config, workpieces, stations, prices, horizon, slot_minutes,
                seconds, workers, relative_gap):
    """Build and solve the station-assignment and departure-time model."""
    from ortools.sat.python import cp_model

    model = cp_model.CpModel()
    gap = max(1, math.ceil(
        config.workpiece_release_interval_minutes / slot_minutes
    ))

    departures = []
    assignment_vars: dict[tuple[int, int], object] = {}
    start_vars: dict[tuple[int, int], object] = {}
    durations: dict[tuple[int, int], int] = {}
    process_intervals: list[list[object]] = [[] for _ in stations]
    queue_intervals: list[list[object]] = [[] for _ in stations]
    selected_costs = []
    actual_costs: dict[tuple[int, int], list[float]] = {}

    for job, workpiece in enumerate(workpieces):
        earliest = math.ceil(workpiece.release_time / slot_minutes)
        deadline = min(horizon, math.floor(workpiece.deadline / slot_minutes))
        if earliest >= deadline:
            raise RuntimeError(
                f"{workpiece.id} has no time after its earliest departure"
            )
        departure = model.new_int_var(earliest, deadline - 1, f"departure_{job}")
        departures.append(departure)

        compatible = []
        for station_index, station in enumerate(stations):
            # The physical sorter may only send a detected type to a station
            # configured for that same type.
            if station["type"] != workpiece.type_id:
                continue
            duration = processing_slots(
                workpiece.energy_wh, station["power"], slot_minutes
            )
            latest_start = deadline - duration
            if earliest + station["travel"] > latest_start:
                continue

            assigned = model.new_bool_var(f"assign_{job}_{station_index}")
            start = model.new_int_var(
                0, latest_start, f"production_start_{job}_{station_index}"
            )
            wait = model.new_int_var(0, horizon, f"queue_wait_{job}_{station_index}")
            assignment_vars[job, station_index] = assigned
            start_vars[job, station_index] = start
            durations[job, station_index] = duration
            compatible.append(assigned)

            arrival = departure + station["travel"]
            model.add(start >= arrival).only_enforce_if(assigned)
            model.add(wait == start - arrival).only_enforce_if(assigned)

            process_intervals[station_index].append(
                model.new_optional_fixed_size_interval_var(
                    start, duration, assigned,
                    f"processing_{job}_{station_index}",
                )
            )
            queue_intervals[station_index].append(
                model.new_optional_interval_var(
                    arrival, wait, start, assigned,
                    f"queue_{job}_{station_index}",
                )
            )

            costs = [
                production_cost(
                    workpiece.energy_wh, station["power"], time, duration,
                    prices, slot_minutes,
                )
                for time in range(latest_start + 1)
            ]
            scaled_costs = [round(cost * COST_SCALE) for cost in costs]
            lookup_cost = model.new_int_var(
                min(scaled_costs), max(scaled_costs),
                f"price_lookup_{job}_{station_index}",
            )
            model.add_element(start, scaled_costs, lookup_cost)
            selected_cost = model.new_int_var(
                0, max(scaled_costs), f"selected_cost_{job}_{station_index}"
            )
            model.add(selected_cost == lookup_cost).only_enforce_if(assigned)
            model.add(selected_cost == 0).only_enforce_if(assigned.Not())
            selected_costs.append(selected_cost)
            actual_costs[job, station_index] = costs

        if not compatible:
            raise RuntimeError(
                f"No compatible station can finish {workpiece.id} before its deadline"
            )
        model.add_exactly_one(compatible)

    # Workpieces cannot overtake one another on the conveyor or inside a
    # station's FIFO queue. If two backlog pieces use the same station, the
    # earlier piece must finish before the later piece can start. Without this
    # constraint CP-SAT may choose a cheaper but physically impossible reverse
    # processing order; the earlier piece then blocks the real queue/sorter.
    for station_index in range(len(stations)):
        compatible_jobs = [
            job for job in range(len(workpieces))
            if (job, station_index) in assignment_vars
        ]
        for earlier_position, earlier_job in enumerate(compatible_jobs):
            for later_job in compatible_jobs[earlier_position + 1:]:
                model.add(
                    start_vars[earlier_job, station_index]
                    + durations[earlier_job, station_index]
                    <= start_vars[later_job, station_index]
                ).only_enforce_if([
                    assignment_vars[earlier_job, station_index],
                    assignment_vars[later_job, station_index],
                ])

    # FIFO conveyor: preserve backlog order and physical feed spacing.
    for previous, following in zip(departures, departures[1:]):
        model.add(following >= previous + gap)

    # Each station processes one piece at a time. Its waiting queue may contain
    # no more than the configured number of pieces.
    for station_index, station in enumerate(stations):
        if process_intervals[station_index]:
            model.add_no_overlap(process_intervals[station_index])
        if queue_intervals[station_index]:
            model.add_cumulative(
                queue_intervals[station_index],
                [1] * len(queue_intervals[station_index]),
                station["capacity"],
            )

    makespan = model.new_int_var(0, horizon, "last_departure")
    model.add_max_equality(makespan, departures)
    # Electricity cost is primary. Earlier departures/makespan break ties.
    tie_bound = (len(workpieces) + 1) * horizon + 1
    model.minimize(
        sum(selected_costs) * tie_bound + sum(departures) + makespan
    )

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
            assigned = assignment_vars.get((job, station_index))
            if assigned is None or not solver.boolean_value(assigned):
                continue
            start = solver.value(start_vars[job, station_index])
            duration = processing_slots(
                workpiece.energy_wh, station["power"], slot_minutes
            )
            selected.append({
                "job": job,
                "station": station_index,
                "departure": solver.value(departures[job]),
                "start": start,
                "duration": duration,
                "cost": actual_costs[job, station_index][start],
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
            "production_start": choice["start"] * slot_minutes,
            "production_finish": (
                choice["start"] + choice["duration"]
            ) * slot_minutes,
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
