"""OPC UA transport for the simulator. The event loop also runs the GUI."""
from contextlib import asynccontextmanager

from conveyor_opt.control.opcua_controller import OpcUaController
from conveyor_opt.domain.actuator_command import ActuatorCommand


DEFAULT_ENDPOINT = "opc.tcp://127.0.0.1:4840/conveyor/"
NAMESPACE = "urn:conveyor-optimisation:simulator"
COMMANDS = {"ConveyorMove": False, "PistonPush": False, "CommandID": 0}


def _line_values(engine, paused):
    return {
        "TimeMinutes": engine.time,
        "Paused": paused or engine.awaiting_review,
        "Finished": engine.is_finished(),
        "CompletedCount": len(engine.finished.workpieces),
        "RoutingMode": engine.routing_mode.value,
        "OTEnabled": engine.ot_enabled,
    }


def _station_values(station, state, destination):
    machine = station.power_station
    controller = station.controller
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
        "CommandResult": controller.result,
        "AckID": controller.ack_id,
        # Publish this last, once the new input snapshot is available.
        "RequestID": controller.request_id,
    }


class OpcUaServer:
    def __init__(self, endpoint: str = DEFAULT_ENDPOINT):
        self.endpoint = endpoint
        self.nodes = {}
        self._published = {}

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
            await self._add_variables(folder, prefix, _station_values(station, state, None))
            await self._add_variables(folder, prefix, COMMANDS, writable=True)
        async with server:
            await self.exchange(engine, paused)
            yield self

    async def exchange(self, engine, paused):
        """Publish inputs and latch only commands for the current sorter request."""
        line = _line_values(engine, paused)
        await self._publish("Conveyor", line)
        enabled = not line["Paused"] and not line["Finished"]
        for index, station in enumerate(engine.stations):
            following = engine.stations[index + 1] if not station.is_last else None
            state = station.sensors(following, engine.time)
            piece = station.sorter.workpiece
            destination = piece.destination if piece else None
            controller = station.controller
            controller.observe(state, destination, enabled)
            prefix = f"Conveyor.Station{state.station_id}"
            # Clear the old ID before changing any of its inputs.
            old_id = self._published[prefix + ".RequestID"]
            if old_id and old_id != controller.request_id:
                await self._publish(prefix, {"RequestID": 0})
            await self._publish(prefix, _station_values(station, state, destination))
            if controller.request_id:
                command_id = await self.nodes[prefix + ".CommandID"].read_value()
                if command_id == controller.request_id:
                    move = await self.nodes[prefix + ".ConveyorMove"].read_value()
                    push = await self.nodes[prefix + ".PistonPush"].read_value()
                    controller.submit(command_id, ActuatorCommand(move, push))
