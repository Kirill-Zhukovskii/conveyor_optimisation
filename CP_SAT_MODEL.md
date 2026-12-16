# CP-SAT backlog scheduling model

The input `release_time` is treated as a workpiece's **earliest allowed
departure** from backlog. The solver chooses its actual departure and its power
station. All times are integer slots of `slot_minutes`.

## Sets and parameters

- \(i \in I\): workpieces in FIFO backlog order.
- \(j \in J\): power stations.
- \(r_i\): earliest departure slot of workpiece \(i\).
- \(D_i\): deadline slot.
- \(q_i\): detected workpiece type.
- \(Q_j\): type accepted by station \(j\).
- \(E_i\): energy required by workpiece \(i\), in Wh.
- \(P_j\): station power, in W.
- \(B_j\): station waiting-buffer capacity.
- \(\tau_j\): deterministic travel time from backlog to station \(j\).
- \(g\): minimum spacing between consecutive conveyor departures.
- \(p_{ij}=\lceil 60E_i/(P_j\Delta)\rceil\): processing slots, where
  \(\Delta\) is the slot length in minutes.
- \(c_{ijt}\): electricity cost if workpiece \(i\) starts at station \(j\)
  in slot \(t\), calculated from the price CSV. A partially used final slot is
  charged only for the energy actually consumed.

Only compatible pairs \((i,j)\) with \(q_i=Q_j\) are created. This represents
the automatic type detector and sorter.

## Decision variables

- \(x_{ij}\in\{0,1\}\): 1 when workpiece \(i\) is assigned to station \(j\).
- \(d_i\): selected backlog departure slot.
- \(s_{ij}\): production start slot when assigned to station \(j\).
- \(w_{ij}=s_{ij}-(d_i+\tau_j)\): time spent waiting in station \(j\)'s queue.

## Constraints

Every workpiece receives exactly one compatible station:

\[
\sum_{j:Q_j=q_i}x_{ij}=1 \qquad \forall i.
\]

Departure cannot precede the input time, and FIFO spacing is preserved:

\[
d_i\ge r_i, \qquad d_{i+1}\ge d_i+g.
\]

Production starts after travel and finishes by the deadline:

\[
s_{ij}\ge d_i+\tau_j, \qquad s_{ij}+p_{ij}\le D_i
\quad\text{when }x_{ij}=1.
\]

The conveyor and each station queue are FIFO. Therefore two workpieces assigned
to the same station must retain backlog order:

\[
s_{ij}+p_{ij}\le s_{kj}
\quad \forall i<k,\quad\text{when }x_{ij}=x_{kj}=1.
\]

This constraint is essential for transportation feasibility: an earlier piece
cannot remain in a station queue while a later piece at that station starts
first. Preventing that inversion also stops a full upstream queue/sorter from
unexpectedly blocking workpieces travelling to downstream stations.

Optional processing intervals use `NoOverlap` for each station, so a station
processes at most one workpiece at a time. Optional waiting intervals
\([d_i+\tau_j,s_{ij})\) use `Cumulative` with capacity \(B_j\), so the station
queue cannot exceed its physical capacity.

## Objective

The primary objective minimizes total electricity cost:

\[
\min \sum_i\sum_j x_{ij}c_{ij,s_{ij}}.
\]

CP-SAT requires integer coefficients, so costs are stored in millionths of the
currency unit. A bounded secondary term minimizes departure times and the last
departure, breaking equal-cost ties without changing the primary cost choice.

## Output

`optimized_backlog.csv` contains the selected `departure_time`,
`production_station`, `production_start`, and `production_finish`. It also
contains compatibility aliases (`release_time` and `planned_feed_time`), so the
same file can be passed as both the simulator backlog and schedule.
