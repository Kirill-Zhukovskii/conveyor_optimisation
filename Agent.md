# Project corrections

## 2026-12-20 — Keep the OPC UA interface small

I added four unnecessary nodes when the agent only needed the next scheduled task. Keep tolerance and processing parameters in the agent definition. Use existing measurements and expose only the additional live data needed for the requested function.

For this change, add only the read-only `NextTask` string per station. Preserve the existing station interface and keep the node list in sync.

## 2026-12-21 — Give the backlog one reassignment command

I duplicated the reassignment control on every station. The backlog owns the pending workpieces, so all stations share one writable `Conveyor.Backlog.Reassignment` node. The message already identifies the origin and destination. Keep the two physical sorter commands local to each station.

## 2026-12-21 — Keep energy independent of workpiece type

Two jobs of the same type can require different amounts of energy. Carry `EnergyWh` separately in capability requests. Use `WorkpieceType` for compatibility and use energy and station power to estimate production time. Test with two energy values for the same type.

## 2026-12-21 — Trigger agent operations only when needed

The old ECC requested provider selection after every normal evaluation, even on repeated readings during a global pause. Filter unchanged measurements, wait for the pending HMI confirmation and select only when an active negotiation reaches its deadline or receives all replies. Check the command trace as well as the final decision.

## 2026-12-21 — Keep the supervisor reusable and test the entire write path

I coupled the negotiation ECC to station readings and HMI message fields. Keep domain data in the station interface and C# model. Use generic outcomes in the supervisor. When changing adapters or moving OPC blocks into a CAT, trace DECISION all the way to WRITE_REQ, including the clock for retries. Detecting a violation alone does not demonstrate a working backlog path.

## 2026-12-21 — Keep two responsibilities inside the agent CAT

I moved complexity into a second ECC in StationInterface. The functional block should own its data interface, sample handling and message buffering. Keep sequencing in one reusable supervisor ECC. Preserve the external adapters, and verify that the functional block captures each incoming event with its payload before removing the old wiring.

## 2026-12-21 — Version changed adapter identities

I added stable member IDs to an existing adapter without changing its type identity. EAE reused a cached definition missing all 24 IDs. When changing member identity, give the adapter a distinct type name and GUID, update both endpoints together and compare cached member IDs with the source before diagnosing conversion errors.

## 2026-12-21 — Separate attempts from observed outcomes

I marked a delayed workpiece as handled when the agent issued a request. Track attempts per target and keep the last outcome and reply count visible. Check for removal before release and test recovery on the next task. Pair ECC decision events with meaningful BOOL values using WITH, and test the event and flag together.

## 2026-12-22 — Account for queued replies at the deadline

The deadline sample could overtake offers already waiting in the HMI inbox. In replay this selected Station 2 while Station 4's faster offer was queued. Record arrival time, process matching on-time replies before selection and test a burst of four offers followed immediately by the deadline. Distinguish an incomplete round from four responses including refusals.

## 2026-12-22 — Verify successive faults without resetting the agents

Peer claims and local attempts survived their intended rounds. Expire claims after the request deadline and scope attempts to the current processing job. Exercise all five agents together, including the actual bus logic and each origin's backlog slot. Repeat the test with the same eligible target after a retained plan.

## 2026-12-22 — Test elapsed time between ECC commands

I tested the negotiation with instantaneous HMI callbacks. At 5 simulated minutes per second, the original timeout could elapse before transmission. Stamp the request at ISSUE_CFP, record the attempt only after publication succeeds and include delayed callbacks in replay. Compare live NextTask, TxTaskID and the build timestamp when diagnosing an apparent stall.

## 2026-12-22 — Make ECC paths and bus order visible

The resource agent used a common return to MONITOR and the bus sent four requests together. Preserve direct transitions between dependent commands, wait in WAIT_REPLIES and process one response at a time. Give the bus one outstanding provider and test its actual send order, including a refusal, a silent peer, simultaneous callers and a higher-numbered first origin. Report the specific reason a future task is unavailable. Distinguish that check from provider availability. Source replay cannot establish the behavior of a running EAE deployment.
