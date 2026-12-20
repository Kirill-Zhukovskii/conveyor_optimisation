# Project corrections

## 2026-12-20 — Keep the OPC UA interface small

I added four unnecessary nodes when the agent only needed the next scheduled task. Keep tolerance and processing parameters in the agent definition. Use existing measurements and expose only the additional live data needed for the requested function.

For this change, add only the read-only `NextTask` string per station. Preserve the existing station interface and keep the node list in sync.
