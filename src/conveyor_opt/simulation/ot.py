"""Simulation-only station bids. No control of motors or transfers here."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.plant.conveyor import CONVEYOR_WIDTH, WORKPIECE_SIZE
from conveyor_opt.plant.conveyor_station import ConveyorStation
from conveyor_opt.plant.sorting_station import TRANSFER_MINUTES

if TYPE_CHECKING:
    from .baseline_engine import BaselinePhysicalEngine


@dataclass(frozen=True)
class Proposal:
    station_id: int
    buffered: int
    eta_minutes: float | None = None
    reason: str = ""


@dataclass(frozen=True)
class Negotiation:
    time: float
    source: int
    delayed_id: str
    delay_minutes: float
    target_id: str | None
    proposals: tuple[Proposal, ...]
    winner: int | None


@dataclass(frozen=True)
class Incoming:
    piece: Workpiece
    # Minutes from now to arrival at this stage's buffer (without blocking).
    stage: int
    arrival: float
    unlocked: bool


def _incoming(line: BaselinePhysicalEngine) -> list[Incoming]:
    """Physical FIFO, front to back. Never move a piece beyond sorter one."""
    incoming = []
    for index in reversed(range(len(line.stations))):
        station = line.stations[index]
        sorter = station.sorter
        if sorter.workpiece:
            transfer = sorter.transfer
            remaining = TRANSFER_MINUTES * (1 - transfer.progress if transfer else 1)
            incoming.append(Incoming(sorter.workpiece, index, remaining,
                                     index == 0 and not transfer))
        for item in sorted(station.conveyor.items, key=lambda item: -item.x):
            travel = (CONVEYOR_WIDTH - WORKPIECE_SIZE - item.x) / station.conveyor.speed
            incoming.append(Incoming(item.workpiece, index, travel + TRANSFER_MINUTES,
                                     index == 0))
    feed = line.feed_ready_in
    for piece in line.backlog.workpieces:
        feed = max(feed, piece.release_time - line.time)
        incoming.append(Incoming(piece, 0, feed + _travel(line.stations[0]), True))
        feed += line.feed_interval_minutes
    return incoming


def _travel(station: ConveyorStation) -> float:
    return (CONVEYOR_WIDTH - WORKPIECE_SIZE) / station.conveyor.speed + TRANSFER_MINUTES


def _bid(line: BaselinePhysicalEngine, index: int, target: Incoming,
         incoming: list[Incoming]) -> Proposal:
    station = line.stations[index]
    machine = station.power_station
    config = station.config
    sid = config.station_id
    buffered = len(machine.queue)
    if machine.paused:
        return Proposal(sid, buffered, reason="My production is paused.")
    if config.system_type != target.piece.type_id:
        return Proposal(sid, buffered, reason="I cannot process this type.")
    if not machine.can_accept():
        return Proposal(sid, buffered, reason="My buffer is full.")

    # Forecast completion in FIFO order, including scheduled starts and
    # earlier pieces already routed to this station but still on the belt.
    ready = line.time + machine.remaining_minutes
    for piece in machine.queue:
        ready = max(ready, piece.planned_start_time or 0) + config.processing_minutes(piece.energy_wh)
    for entry in incoming:
        piece = entry.piece
        if entry is not target and piece.destination != sid:
            continue
        travel = entry.arrival + sum(_travel(s) for s in line.stations[entry.stage + 1:index + 1])
        ready = max(ready, line.time + travel, piece.planned_start_time or 0)
        ready += config.processing_minutes(piece.energy_wh)
        if entry is target:
            break
    return Proposal(sid, buffered, ready - line.time)


def negotiate(line: BaselinePhysicalEngine, source: ConveyorStation) -> Negotiation:
    machine = source.power_station
    sid = source.config.station_id
    incoming = _incoming(line)
    # The baseline has no IT assignments. Offer its next free piece.
    target = next((entry for entry in incoming if entry.unlocked
                   and entry.piece.destination in (None, sid)
                   and entry.piece.type_id == source.config.system_type), None)
    proposals = ()
    winner = None
    if target:
        proposals = tuple(_bid(line, index, target, incoming)
                          for index, station in enumerate(line.stations) if station is not source)
        best = min((bid for bid in proposals if bid.eta_minutes is not None),
                   key=lambda bid: (bid.eta_minutes, bid.station_id), default=None)
        if best:
            winner = best.station_id
            target.piece.ot_station_id = winner
            line.events.record(line.time, "ot_assignment", target.piece.id, winner)
    return Negotiation(line.time, sid, machine.current.id, machine.delay_minutes,
                       target.piece.id if target else None, proposals, winner)
