# Project corrections

## 2026-12-20 — Keep the OPC UA interface small

I added four unnecessary nodes when the agent only needed the next scheduled task. Keep tolerance and processing parameters in the agent definition. Use existing measurements and expose only the additional live data needed for the requested function.

For this change, add only the read-only `NextTask` string per station. Preserve the existing station interface and keep the node list in sync.

## 2026-12-21 — Give the backlog one reassignment command

I duplicated the reassignment control on every station. The backlog owns the pending workpieces, so all stations share one writable `Conveyor.Backlog.Reassignment` node. The message already identifies the origin and destination. Keep the two physical sorter commands local to each station.
