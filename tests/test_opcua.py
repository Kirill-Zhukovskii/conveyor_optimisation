import asyncio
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
from conveyor_opt.opcua_server import DEFAULT_ENDPOINT, NAMESPACE, OpcUaServer
from conveyor_opt.visualisation.pygame_app import PygameApp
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
                controller.observe(state, destination, True)
                controller.submit(controller.request_id, command)
                self.assertEqual(controller.decide(state, destination), ActuatorCommand())
                self.assertNotEqual(controller.result, "Accepted")

    def test_pending_decision_cancelled_by_pause_or_reassignment(self):
        controller = OpcUaController(StationConfig(1, 100))
        state = SensorState(1, 1, False, False, False, "wp")
        controller.observe(state, None, True)
        request = controller.request_id
        controller.submit(request, ActuatorCommand(piston_push=True))
        controller.observe(state, None, False)
        self.assertEqual(controller.decide(state), ActuatorCommand())
        self.assertNotEqual(controller.request_id, request)
        controller.submit(controller.request_id, ActuatorCommand(piston_push=True))
        self.assertEqual(controller.decide(state, 2), ActuatorCommand())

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

                async def submit(station, request, move=False, push=False):
                    await node(station, "ConveyorMove").write_value(move)
                    await node(station, "PistonPush").write_value(push)
                    await node(station, "CommandID").write_value(request, ua.VariantType.Int32)
                    await server.exchange(engine, False)
                    engine.step(0.05)
                    await server.exchange(engine, False)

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
                first = await node(1, "RequestID").read_value()
                self.assertGreater(first, 0)
                await app.advance_frame(0.08)
                self.assertEqual(await node(1, "TimeMinutes").read_value(), 7.0)
                self.assertEqual(await node(1, "RequestID").read_value(), first)
                await submit(1, first, move=True, push=True)
                self.assertFalse(engine.stations[0].sorter.is_busy)
                self.assertEqual(await node(1, "AckID").read_value(), first)
                second = await node(1, "RequestID").read_value()
                self.assertNotEqual(second, first)
                await submit(1, first, push=True)
                self.assertFalse(engine.stations[0].sorter.is_busy)
                # Same type at both stations. Only the external command
                # should make this piece bypass the available first station.
                await submit(1, second, move=True)
                self.assertTrue(await node(1, "TransferBusy").read_value())
                self.assertEqual(await node(1, "CommandResult").read_value(), "Accepted")
                engine.step(6)
                await server.exchange(engine, False)
                self.assertTrue(await node(2, "SensorActive").read_value())
                request = await node(2, "RequestID").read_value()
                await submit(2, request, push=True)
                engine.step(1)
                await server.exchange(engine, False)
                self.assertEqual(await node(2, "ProcessingID").read_value(), "wp1")
                app.action("reset")
                await app.advance_frame(0.1)
                self.assertTrue(await paused.read_value())
                self.assertEqual(await line_time.read_value(), 0.0)
                self.assertEqual(await node(1, "TimeMinutes").read_value(), 0.0)
                app.action("resume")
                engine.step(7)
                await server.exchange(engine, False)
                engine.step(1)
                self.assertTrue(engine.stations[0].sorter.sensor_active)
                self.assertFalse(engine.stations[0].sorter.is_busy)
                self.assertNotEqual(await node(1, "RequestID").read_value(), second)
                self.assertEqual(await node(1, "AckID").read_value(), 0)
                self.assertIsInstance(engine.stations[0].controller, OpcUaController)
        # Verify shutdown releases the listening port.
        with self.assertRaises(OSError):
            await asyncio.open_connection("127.0.0.1", port)
