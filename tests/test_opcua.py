import asyncio
import csv
import os
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from asyncua import Client, ua

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from conveyor_opt.app import build_engine
from conveyor_opt.control.opcua_controller import OpcUaController
from conveyor_opt.control.routing_controller import RoutingController
from conveyor_opt.demo import create_line
from conveyor_opt.domain.actuator_command import ActuatorCommand
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.sensor_state import SensorState
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.opcua_server import (
    DEFAULT_ENDPOINT, NAMESPACE, OpcUaServer, _apply_reassignment, _next_task,
)
from conveyor_opt.visualisation.pygame_app import PygameApp
from conveyor_opt.visualisation.renderer import ConveyorLineRenderer
from conveyor_opt.visualisation.start_menu import StartMenu


class ControllerTests(unittest.TestCase):
    def test_controller_receives_time_at_sorter_arrival(self):
        engine = create_line([Workpiece("wp", 1, 100)], [StationConfig(1, 100)])
        controller = engine.stations[0].controller
        with patch.object(controller, "decide", wraps=controller.decide) as decide:
            engine.step(5.5)
        self.assertEqual(decide.call_args.args[0].time_minutes, 5.5)

    def test_controller_selection_is_independent_of_schedule(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "custom.csv"
            path.write_text(
                "backlog_position,workpiece_id,type_id,energy_wh,release_time,deadline,"
                "status,planned_feed_time,production_station\n"
                "1,wp1,1,100,1,1440,backlog,15,2\n", encoding="utf-8")
            for external, cls in [(False, RoutingController), (True, OpcUaController)]:
                raw = build_engine(ROOT / "config.json", ROOT / "backlog.csv", external=external)
                scheduled = build_engine(ROOT / "config.json", path, external=external)
                self.assertEqual(raw.routing_mode, RoutingMode.BASELINE)
                self.assertEqual(scheduled.routing_mode, RoutingMode.OPTIMIZED)
                self.assertEqual(scheduled.backlog.peek().destination, 2)
                for engine in (raw, scheduled):
                    self.assertTrue(all(isinstance(s.controller, cls) for s in engine.stations))

    def test_commands_cannot_override_physical_or_assignment_constraints(self):
        move = ActuatorCommand(conveyor_move=True)
        push = ActuatorCommand(piston_push=True)
        for full, blocked, last, destination, command in [
            (True, False, False, None, push),
            (False, True, False, None, move),
            (False, False, True, None, move),
            (False, False, False, 2, push),
            (False, False, False, 1, move),
            (False, False, False, None, ActuatorCommand(True, True)),
        ]:
            with self.subTest(command=command, destination=destination, last=last):
                controller = OpcUaController(StationConfig(1, 100))
                state = SensorState(1, 1, full, blocked, last, "wp")
                controller.outputs = command
                self.assertEqual(controller.decide(state, destination), ActuatorCommand())

    def test_external_levels_follow_current_conditions_without_resubmission(self):
        controller = OpcUaController(StationConfig(1, 100))
        state = SensorState(1, 1, False, False, False, "wp")
        push = ActuatorCommand(piston_push=True)
        controller.outputs = push
        self.assertEqual(controller.decide(state, 2), ActuatorCommand())
        self.assertEqual(controller.decide(state, 1), push)
        self.assertEqual(controller.decide(SensorState(1, 1, True, False, False, "wp")), ActuatorCommand())
        self.assertEqual(controller.decide(state), push)
        controller.outputs = ActuatorCommand()
        self.assertEqual(controller.decide(state), ActuatorCommand())

    def test_held_output_applies_to_successive_workpieces(self):
        engine = create_line(
            [Workpiece("wp1", 1, 100), Workpiece("wp2", 1, 100)], [StationConfig(1, 100)],
            controller_factory=OpcUaController)
        station = engine.stations[0]
        station.controller.outputs = ActuatorCommand(piston_push=True)
        engine.step(20)
        self.assertEqual(station.power_station.current.id, "wp1")
        self.assertEqual([wp.id for wp in station.power_station.queue], ["wp2"])

    @patch.dict(os.environ, {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"})
    def test_menu_selects_opcua_and_optimized_backlog(self):
        import pygame as pg
        menu = StartMenu(ROOT, DEFAULT_ENDPOINT)
        with tempfile.TemporaryDirectory() as folder:
            menu.root = Path(folder)
            (menu.root / "optimized_backlog.csv").touch()

            def events():
                return [pg.event.Event(pg.MOUSEBUTTONDOWN, button=1, pos=menu.buttons[key].center)
                        for key in ("optimized", "opcua", "start")]

            with patch.object(pg.event, "get", events):
                self.assertTrue(menu.choose())
            self.assertTrue(menu.external)
            self.assertEqual(menu.backlog, menu.root / "optimized_backlog.csv")

    @patch.dict(os.environ, {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"})
    def test_external_display_with_waiting_workpiece(self):
        engine = create_line([Workpiece("wp1", 1, 100)], [StationConfig(1, 100)],
                             controller_factory=OpcUaController)
        pg = PygameApp(engine).pg
        pg.init()
        self.addCleanup(pg.quit)
        renderer = ConveyorLineRenderer(pg, len(engine.stations), DEFAULT_ENDPOINT)
        screen = pg.display.set_mode(renderer.size)
        engine.step(6)
        renderer.draw(screen, engine, False, 5)
        self.assertTrue(engine.stations[0].sorter.sensor_active)
        self.assertIn("pause", renderer.buttons)

    def test_next_task_follows_release_type_and_effective_assignment(self):
        pieces = [
            Workpiece("Later", 1, 100, 25, assigned_station_id=1),
            Workpiece("OtherType", 2, 100, 10, assigned_station_id=1),
            Workpiece("First", 1, 75.5, 16.25, assigned_station_id=1),
            Workpiece("Second", 1, 100, 16.25, assigned_station_id=1),
        ]
        stations = [StationConfig(1, 100), StationConfig(2, 300)]
        engine = create_line(pieces, stations, routing_mode=RoutingMode.OPTIMIZED,
                             controller_factory=OpcUaController)
        self.assertEqual(_next_task(engine, stations[0]), "First|1|75.5|16.25|1")
        self.assertEqual(_next_task(engine, stations[1]), "NONE")
        _apply_reassignment(engine, "REASSIGN|First|1|2|50")
        self.assertEqual(engine.backlog.workpieces[2].assigned_station_id, 1)
        self.assertEqual(_next_task(engine, stations[0]), "Second|1|100|16.25|1")
        self.assertEqual(_next_task(engine, stations[1]), "First|1|75.5|16.25|2")
        engine.step(16.25)  # The head blocks feeding, but the scheduled releases have passed.
        self.assertEqual(_next_task(engine, stations[0]), "Later|1|100|25|1")
        self.assertEqual(_next_task(engine, stations[1]), "NONE")

    def test_reassignment_rejects_invalid_or_stale_decisions(self):
        stations = [StationConfig(1, 100), StationConfig(2, 300),
                    StationConfig(3, 200, system_type=2)]
        engine = create_line([Workpiece("WP", 1, 100, 16, assigned_station_id=1)],
                             stations, routing_mode=RoutingMode.OPTIMIZED,
                             controller_factory=OpcUaController)
        piece = engine.backlog.peek()
        for invalid in ("bad", "REASSIGN|WP|1|2", "REASSIGN|WP|1|2|nan",
                        "REASSIGN|missing|1|2|51", "REASSIGN|WP|2|1|51",
                        "REASSIGN|WP|1|3|51", "REASSIGN|WP|1|99|51", "REASSIGN|WP|99|2|51"):
            _apply_reassignment(engine, invalid)
        self.assertIsNone(piece.ot_station_id)
        self.assertFalse(engine.events.events)
        _apply_reassignment(engine, "REASSIGN|WP|1|2|51")
        _apply_reassignment(engine, "REASSIGN|WP|1|2|51")
        self.assertEqual(len(engine.events.events), 1)
        self.assertEqual((piece.destination, piece.assigned_station_id, piece.type_id), (2, 1, 1))
        engine.time = 16  # A blocked feeder can still have this piece in its backlog.
        _apply_reassignment(engine, "REASSIGN|WP|2|1|89")
        self.assertEqual(piece.destination, 2)

    def test_opcua_next_task_and_node_list(self):
        asyncio.run(self.next_task_and_node_list())

    async def next_task_and_node_list(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = OpcUaServer(f"opc.tcp://127.0.0.1:{port}/conveyor/")
        engine = create_line(
            [Workpiece("WP001", 1, 100, 1), Workpiece("WP002", 1, 100, 16)],
            [StationConfig(i, power) for i, power in enumerate([100, 150, 200, 400, 300], 1)],
            controller_factory=OpcUaController)
        async with server.serve(engine):
            async with Client(server.endpoint) as client:
                ns = await client.get_namespace_index(NAMESPACE)
                with (ROOT / "OPC_UA_IO.csv").open(newline="", encoding="utf-8") as file:
                    rows = list(csv.DictReader(file))
                ids = [row["NodeId"].split(";s=")[1] for row in rows]
                self.assertCountEqual(ids, server.nodes.keys())
                nodes = [client.get_node(ua.NodeId(key, ns)) for key in ids]
                types = await client.read_attributes(nodes, ua.AttributeIds.DataType)
                access = await client.read_attributes(nodes, ua.AttributeIds.UserAccessLevel)
                for row, dtype, permissions in zip(rows, types, access, strict=True):
                    self.assertEqual(dtype.Value.Value, ua.NodeId(getattr(ua.ObjectIds, row["OPC UA type"])),
                                     row["NodeId"])
                    self.assertEqual(permissions.Value.Value, 3 if row["ClientAccess"] == "Read/Write" else 1,
                                     row["NodeId"])

                def node(station, key):
                    return client.get_node(ua.NodeId(f"Conveyor.Station{station}.{key}", ns))

                for station in range(1, 6):
                    self.assertEqual(await node(station, "NextTask").read_value(), "WP001|1|100|1|-1")
                with self.assertRaises(ua.UaStatusCodeError):
                    await node(1, "NextTask").write_value("NONE")
                await node(1, "PistonPush").write_value(True)
                await server.read_outputs(engine)
                engine.step(7)
                await server.publish_inputs(engine, False)
                self.assertEqual(await node(1, "WorkpieceID").read_value(), "")
                self.assertEqual(await node(1, "ProcessingID").read_value(), "WP001")
                self.assertEqual(await node(4, "NextTask").read_value(), "WP002|1|100|16|-1")
                self.assertEqual([key for key in ids if key.endswith(".Reassignment")],
                                 ["Conveyor.Backlog.Reassignment"])
                backlog = client.get_node(ua.NodeId("Conveyor.Backlog", ns))
                command = await backlog.get_child([f"{ns}:Reassignment"])
                self.assertEqual(await command.read_value(), "")
                await command.write_value("REASSIGN|WP002|1|4|51.4")
                await server.exchange(engine, True)
                self.assertEqual(await command.read_value(), "")
                self.assertEqual(await node(1, "NextTask").read_value(), "NONE")
                self.assertEqual(await node(4, "NextTask").read_value(), "WP002|1|100|16|4")
                await command.write_value("REASSIGN|WP002|4|2|66.2")
                await server.exchange(engine, True)
                self.assertEqual(await node(2, "NextTask").read_value(), "WP002|1|100|16|2")
                engine.step(9)
                await server.publish_inputs(engine, False)
                self.assertEqual(await node(2, "NextTask").read_value(), "NONE")
                await command.write_value("REASSIGN|WP002|2|4|51.4")
                await server.exchange(engine, False)
                engine.step(5)
                await server.publish_inputs(engine, False)
                self.assertEqual(await node(1, "WorkpieceID").read_value(), "WP002")
                self.assertEqual(await node(1, "AssignedStationID").read_value(), 2)
                self.assertFalse(await node(1, "TransferBusy").read_value())
                await command.write_value("REASSIGN|WP001|1|4|51.4")
                engine.reset()
                await server.exchange(engine, True)
                self.assertEqual(await command.read_value(), "")
                self.assertEqual(await node(4, "NextTask").read_value(), "WP001|1|100|1|-1")

    def test_real_opcua_client_drives_two_sorters(self):
        asyncio.run(self.client_round_trip())

    async def client_round_trip(self):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        server = OpcUaServer(f"opc.tcp://127.0.0.1:{port}/conveyor/")
        engine = create_line(
            [Workpiece("wp1", 1, 100)], [StationConfig(1, 100), StationConfig(2, 300)],
            controller_factory=OpcUaController)
        async with server.serve(engine):
            async with Client(server.endpoint) as client:
                ns = await client.get_namespace_index(NAMESPACE)

                def node(station, key):
                    return client.get_node(ua.NodeId(f"Conveyor.Station{station}.{key}", ns))

                async def set_outputs(station, move=False, push=False):
                    await node(station, "ConveyorMove").write_value(move)
                    await node(station, "PistonPush").write_value(push)
                    await app.advance_frame(0.01)

                folder = client.get_node(ua.NodeId("Conveyor.Station1", ns))
                variables = await folder.get_variables()
                self.assertEqual(len(variables), 21)
                writable = {var.nodeid.Identifier for var in variables
                            if ua.AccessLevel.CurrentWrite in await var.get_user_access_level()}
                self.assertEqual(writable, {"Conveyor.Station1.ConveyorMove", "Conveyor.Station1.PistonPush"})

                line_time = client.get_node(ua.NodeId("Conveyor.TimeMinutes", ns))
                paused = client.get_node(ua.NodeId("Conveyor.Paused", ns))
                self.assertTrue(await paused.read_value())
                app = PygameApp(engine, server=server)
                local = PygameApp(create_line([Workpiece("wp1", 1, 100)], [StationConfig(1, 100)]))
                for session in (local, app):
                    await session.advance_frame(0.1)
                    self.assertTrue(session.paused)
                    self.assertEqual(session.engine.time, 0.0)
                    session.action("resume")
                    for _ in range(10):
                        await session.advance_frame(0.1)
                    self.assertEqual(session.engine.time, 5.0)
                    session.action("faster")
                    await session.advance_frame(0.1)
                    self.assertEqual(session.engine.time, 6.0)
                    session.action("pause")
                    await session.advance_frame(0.1)
                    self.assertEqual(session.engine.time, 6.0)
                    session.action("step")
                    await session.advance_frame(0.1)
                    self.assertEqual(session.engine.time, 6.1)
                    session.action("slower")
                    session.action("resume")
                    await session.advance_frame(0.1)
                    self.assertEqual(session.engine.time, 6.6)
                self.assertFalse(await paused.read_value())
                self.assertEqual(await line_time.read_value(), 6.6)
                self.assertEqual(await node(2, "TimeMinutes").read_value(), 6.6)
                with self.assertRaises(ua.UaStatusCodeError):
                    await node(1, "TimeMinutes").write_value(100.0)
                self.assertEqual(await node(1, "WorkpieceID").read_value(), "wp1")
                with self.assertRaises(ua.UaStatusCodeError):
                    await node(1, "SensorActive").write_value(False)
                await app.advance_frame(0.08)
                self.assertEqual(await node(1, "TimeMinutes").read_value(), 7.0)
                self.assertFalse(await node(1, "TransferBusy").read_value())
                await set_outputs(1, move=True, push=True)
                self.assertFalse(await node(1, "TransferBusy").read_value())
                # A paused line can receive new outputs without moving.
                app.action("pause")
                await set_outputs(1, push=True)
                self.assertFalse(await node(1, "TransferBusy").read_value())
                await node(1, "PistonPush").write_value(False)
                app.action("step")
                await app.advance_frame(0.01)
                self.assertFalse(await node(1, "TransferBusy").read_value())
                app.action("resume")
                await app.advance_frame(0.01)
                self.assertFalse(await node(1, "TransferBusy").read_value())
                # Bypass a compatible station using only the move signal.
                await set_outputs(1, move=True)
                self.assertTrue(await node(1, "TransferBusy").read_value())
                await set_outputs(1)
                engine.step(6)
                await server.exchange(engine, False)
                self.assertTrue(await node(2, "SensorActive").read_value())
                await set_outputs(2, push=True)
                self.assertTrue(await node(2, "TransferBusy").read_value())
                engine.step(1)
                await server.exchange(engine, False)
                self.assertEqual(await node(2, "ProcessingID").read_value(), "wp1")
                await set_outputs(1, move=True)
                app.action("reset")
                await app.advance_frame(0.1)
                self.assertTrue(await paused.read_value())
                self.assertEqual(await line_time.read_value(), 0.0)
                self.assertEqual(await node(1, "TimeMinutes").read_value(), 0.0)
                self.assertFalse(await node(1, "ConveyorMove").read_value())
                self.assertFalse(await node(2, "PistonPush").read_value())
                app.action("resume")
                engine.step(7)
                await server.exchange(engine, False)
                engine.step(1)
                self.assertTrue(engine.stations[0].sorter.sensor_active)
                self.assertFalse(engine.stations[0].sorter.is_busy)
                self.assertIsInstance(engine.stations[0].controller, OpcUaController)
        # Verify shutdown releases the listening port.
        with self.assertRaises(OSError):
            await asyncio.open_connection("127.0.0.1", port)
