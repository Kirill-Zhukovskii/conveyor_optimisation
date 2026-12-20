"""OPC UA transport for the simulator. The event loop also runs the GUI."""
from contextlib import asynccontextmanager
from math import isfinite

from conveyor_opt.control.opcua_controller import OpcUaController
from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece


DEFAULT_ENDPOINT = "opc.tcp://127.0.0.1:4840/conveyor/"
NAMESPACE = "urn:conveyor-optimisation:simulator"
OUTPUTS = {"ConveyorMove": False, "PistonPush": False}


def _line_values(engine, paused):
    return {
        "TimeMinutes": engine.time,
        "Paused": paused or engine.awaiting_review,
        "Finished": engine.is_finished(),
        "CompletedCount": len(engine.finished.workpieces),
        "RoutingMode": engine.routing_mode.value,
        "OTEnabled": engine.ot_enabled,
    }


def _next_task(engine, config: StationConfig) -> str:
    """Encode the earliest future backlog task accepted by Agent_1.NextTask."""
    candidate: Workpiece | None = None
    for piece in engine.backlog.workpieces:
        if (piece.type_id != config.system_type
                or piece.destination not in (None, config.station_id)
                or piece.release_time <= engine.time
                or not isfinite(piece.release_time) or not isfinite(piece.energy_wh)
                or not piece.id.strip() or len(piece.id) > 32 or "|" in piece.id):
            continue
        # Preserve FIFO order when two release times are equal.
        if candidate is None or piece.release_time < candidate.release_time:
            candidate = piece
    if candidate is None:
        # An empty string would make the EAE agent use its embedded plan.
        return "NONE"
    owner = candidate.destination if candidate.destination is not None else -1
    energy = str(candidate.energy_wh).removesuffix(".0")
    release = str(candidate.release_time).removesuffix(".0")
    return f"{candidate.id}|{candidate.type_id}|{energy}|{release}|{owner}"


def _station_values(engine, station, state):
    machine = station.power_station
    piece = station.sorter.workpiece
    destination = piece.destination if piece else None
    return {
        "StationID": state.station_id,
        "TimeMinutes": state.time_minutes,
        "SystemType": station.config.system_type,
        "PowerW": float(station.config.power_w),
        "SensorActive": state.workpiece_id is not None,
        "WorkpieceID": state.workpiece_id or "",
        "WorkpieceType": state.workpiece_type,
        "AssignedStationID": destination if destination is not None else -1,
        "SystemFull": state.system_full,
        "NextSystemFull": state.next_system_full,
        "IsLastStation": state.is_last_station,
        "TransferBusy": state.transfer_busy,
        "BufferCount": len(machine.queue),
        "BufferCapacity": machine.capacity,
        "ProductionBusy": machine.busy,
        "ProductionPaused": machine.paused,
        "ProcessingID": machine.current.id if machine.current else "",
        "RemainingMinutes": float(machine.remaining_minutes),
        "NextTask": _next_task(engine, station.config),
    }


class OpcUaServer:
    def __init__(self, endpoint: str = DEFAULT_ENDPOINT):
        self.endpoint = endpoint
        self.nodes = {}
        self._published = {}
        self._stations = None

    async def _add_variables(self, parent, prefix, values, writable=False):
        ua = self.ua
        types = {str: ua.VariantType.String, bool: ua.VariantType.Boolean,
                 int: ua.VariantType.Int32, float: ua.VariantType.Double}
        for name, value in values.items():
            key = f"{prefix}.{name}"
            node = await parent.add_variable(
                ua.NodeId(key, self.namespace), ua.QualifiedName(name, self.namespace),
                value, varianttype=types[type(value)])
            if writable:
                await node.set_writable()
            self.nodes[key] = node
            self._published[key] = value

    async def _publish(self, prefix, values):
        for name, value in values.items():
            key = f"{prefix}.{name}"
            if value != self._published[key]:
                kind = self.ua.VariantType.Int32 if type(value) is int else None
                await self.nodes[key].write_value(value, kind)
                self._published[key] = value

    @asynccontextmanager
    async def serve(self, engine, *, paused=True):
        # Built-in control remains usable without the optional OPC UA package.
        from asyncua import Server, ua

        self.ua = ua
        server = Server()
        await server.init()
        server.set_endpoint(self.endpoint)
        server.set_server_name("Conveyor simulator")
        server.set_security_policy([ua.SecurityPolicyType.NoSecurity])
        server.set_identity_tokens([ua.AnonymousIdentityToken])
        ns = self.namespace = await server.register_namespace(NAMESPACE)
        root = await server.nodes.objects.add_object(
            ua.NodeId("Conveyor", ns), ua.QualifiedName("Conveyor", ns))
        await self._add_variables(root, "Conveyor", _line_values(engine, paused))
        for index, station in enumerate(engine.stations):
            if not isinstance(station.controller, OpcUaController):
                raise ValueError("OPC UA mode requires external station controllers")
            name = f"Station{station.config.station_id}"
            prefix = f"Conveyor.{name}"
            folder = await root.add_object(ua.NodeId(prefix, ns), ua.QualifiedName(name, ns))
            following = engine.stations[index + 1] if not station.is_last else None
            state = station.sensors(following, engine.time)
            await self._add_variables(folder, prefix, _station_values(engine, station, state))
            await self._add_variables(folder, prefix, OUTPUTS, writable=True)
        self._stations = engine.stations
        async with server:
            yield self

    async def read_outputs(self, engine):
        """Sample the two actuator levels before advancing the plant."""
        # Reset rebuilds the stations but keeps the OPC UA address space alive.
        reset = engine.stations is not self._stations
        for station in engine.stations:
            prefix = f"Conveyor.Station{station.config.station_id}."
            if reset:
                for name in OUTPUTS:
                    await self.nodes[prefix + name].write_value(False)
            else:
                station.controller.outputs = ActuatorCommand(
                    conveyor_move=await self.nodes[prefix + "ConveyorMove"].read_value(),
                    piston_push=await self.nodes[prefix + "PistonPush"].read_value(),
                )
        self._stations = engine.stations

    async def publish_inputs(self, engine, paused):
        """Publish the line and sensor values after the simulation ticks."""
        await self._publish("Conveyor", _line_values(engine, paused))
        for index, station in enumerate(engine.stations):
            following = engine.stations[index + 1] if not station.is_last else None
            state = station.sensors(following, engine.time)
            await self._publish(f"Conveyor.Station{state.station_id}",
                                _station_values(engine, station, state))

    async def exchange(self, engine, paused):
        """Synchronize both directions for callers stepping the engine directly."""
        await self.read_outputs(engine)
        await self.publish_inputs(engine, paused)
