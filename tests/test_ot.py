import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from conveyor_opt.demo import generate_line
from conveyor_opt.domain.routing_mode import RoutingMode
from conveyor_opt.domain.station_config import StationConfig
from conveyor_opt.domain.workpiece import Workpiece
from conveyor_opt.simulation.baseline_engine import BaselinePhysicalEngine
from conveyor_opt.visualisation.pygame_app import PygameApp
from conveyor_opt.visualisation.renderer import ConveyorLineRenderer, UNASSIGNED


def scenario(count=4):
    # Keep the bid timing in these scenarios independent of demo settings.
    stations = [StationConfig(i, power) for i, power in enumerate((100, 300, 200, 500, 400), 1)]
    line = generate_line(count, station_configs=stations, workpiece_release_interval_minutes=15)
    line.step(7)
    line.toggle_station_pause(0)
    return line


class NegotiationTests(unittest.TestCase):
    def test_baseline_records_destination_without_changing_type(self):
        line = generate_line(75, workpiece_release_interval_minutes=4)
        self.assertIsNone(line.backlog.peek().destination)
        line.step(600)
        self.assertTrue(line.is_finished())
        for station in line.stations:
            self.assertTrue(station.power_station.completed)
            for piece in station.power_station.completed:
                self.assertEqual(piece.destination, station.config.station_id)
                self.assertEqual(piece.type_id, 1)

    @patch.dict(os.environ, {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"})
    def test_workpiece_colour_follows_destination_and_ot_override(self):
        line = generate_line(3)
        pg = PygameApp(line).pg
        pg.init()
        self.addCleanup(pg.quit)
        renderer = ConveyorLineRenderer(pg)
        surface = pg.Surface(renderer.size)
        piece = line.backlog.peek()

        def colour():
            renderer.draw(surface, line, False, 1)
            renderer.workpiece(surface, piece, 0, 0)
            return surface.get_at((5, 5))[:3]

        self.assertEqual(colour(), UNASSIGNED)
        self.assertEqual(len(set(renderer.station_colours.values())), 5)
        piece.assigned_station_id = 1
        self.assertEqual(colour(), renderer.station_colours[1])
        piece.ot_station_id = 3
        self.assertEqual(colour(), renderer.station_colours[3])
        self.assertEqual((piece.type_id, piece.assigned_station_id), (1, 1))

    def test_interruption_freezes_machine_then_review_freezes_line(self):
        line = scenario()
        machine = line.stations[0].power_station
        remaining = machine.remaining_minutes
        energy = line.power_meter.energy_kwh
        line.step(5.9)
        self.assertFalse(line.awaiting_review)
        line.step(100)
        self.assertTrue(line.awaiting_review)
        self.assertAlmostEqual(line.time, 13)
        self.assertEqual(machine.remaining_minutes, remaining)
        self.assertEqual(line.power_meter.energy_kwh, energy)
        line.step(10)
        self.assertAlmostEqual(line.time, 13)
        result = line.negotiations[0]
        self.assertEqual((result.delayed_id, result.target_id), ("WP001", "WP002"))
        self.assertEqual([b.buffered for b in result.proposals], [0, 0, 0, 0])
        self.assertEqual([round(b.eta_minutes, 1) for b in result.proposals],
                         [33.2, 48.3, 35.4, 43.5])
        self.assertEqual(result.winner, 2)
        line.awaiting_review = False
        line.step(40)
        self.assertEqual(len(line.negotiations), 1)
        self.assertEqual(line.stations[1].power_station.completed[0].id, "WP002")
        self.assertEqual(machine.current.id, "WP001")
        line.toggle_station_pause(0)
        line.step(300)
        self.assertTrue(line.is_finished())
        self.assertAlmostEqual(line.power_meter.energy_kwh, 0.4)

    def test_off_keeps_type_routing_and_never_opens_review(self):
        line = scenario(2)
        line.ot_enabled = False
        line.step(30)
        self.assertEqual(line.negotiations, [])
        self.assertEqual(line.stations[0].power_station.queue[0].id, "WP002")
        line.reset()
        self.assertFalse(line.ot_enabled)
        self.assertFalse(line.stations[0].power_station.paused)

    def test_load_changes_winner_and_reset_reverts_award(self):
        line = scenario()
        fast = line.stations[1].power_station
        fast.accept(Workpiece("current", 1, 100))
        fast.accept(Workpiece("queued", 1, 100))
        fast.accept(Workpiece("queued2", 1, 100))
        line.step(7)
        result = line.negotiations[0]
        self.assertEqual(result.proposals[0].buffered, 2)
        self.assertEqual(result.winner, 4)
        self.assertEqual(line.backlog.peek().destination, 4)
        line.reset()
        self.assertFalse(line.awaiting_review)
        self.assertFalse(line.negotiations)
        self.assertTrue(all(wp.destination is None for wp in line.backlog.workpieces))

    def test_optimized_skips_committed_and_unrelated_jobs(self):
        stations = [StationConfig(1, 100), StationConfig(2, 200), StationConfig(3, 400)]
        pieces = [Workpiece("running", 1, 100, assigned_station_id=1),
                  Workpiece("locked", 1, 100, release_time=8, assigned_station_id=1),
                  Workpiece("other", 1, 100, release_time=16, assigned_station_id=2),
                  Workpiece("next", 1, 100, release_time=20, assigned_station_id=1,
                            planned_start_time=80)]
        line = BaselinePhysicalEngine(stations, pieces, feed_interval_minutes=1,
                                      routing_mode=RoutingMode.OPTIMIZED)
        line.step(7)
        line.toggle_station_pause(0)
        line.step(10)
        self.assertTrue(line.stations[0].sorter.is_busy)
        result = line.negotiations[0]
        self.assertEqual(result.target_id, "next")
        self.assertEqual(result.winner, 3)
        self.assertEqual(line.backlog.workpieces[-1].assigned_station_id, 1)
        # Release at 20, travel 15.3 minutes and process for 15 minutes.
        # The original forecast of minute 80 cannot hold up an OT bid.
        self.assertAlmostEqual(result.proposals[1].eta_minutes, 37.3)
        line.awaiting_review = False
        line.toggle_station_pause(0)
        line.step(160)
        self.assertTrue(line.is_finished())
        self.assertEqual([w.id for w in line.stations[0].power_station.completed], ["running", "locked"])
        self.assertEqual(line.stations[2].power_station.completed[0].id, "next")
        start = next(e.time for e in line.events.events
                     if e.workpiece_id == "next" and e.kind == "production_start")
        self.assertAlmostEqual(start, 35.3)

    def test_no_offer_preserves_schedule(self):
        line = BaselinePhysicalEngine(
            [StationConfig(1, 100), StationConfig(2, 200, system_type=2)],
            [Workpiece("a", 1, 100, assigned_station_id=1),
             Workpiece("b", 1, 100, release_time=30, assigned_station_id=1)],
            routing_mode=RoutingMode.OPTIMIZED, ot_tolerance_percent=5)
        line.step(7)
        line.toggle_station_pause(0)
        line.step(10)
        self.assertAlmostEqual(line.time, 10)
        self.assertIsNone(line.negotiations[0].winner)
        self.assertEqual(line.backlog.peek().destination, 1)

    def test_no_target_does_not_move_current_piece(self):
        line = scenario(1)
        line.step(10)
        self.assertIsNone(line.negotiations[0].target_id)
        self.assertIsNone(line.negotiations[0].winner)
        self.assertEqual(line.stations[0].power_station.current.id, "WP001")

    @patch.dict(os.environ, {"SDL_VIDEODRIVER": "dummy", "SDL_AUDIODRIVER": "dummy"})
    def test_pygame_buttons_and_review(self):
        line = generate_line(3, workpiece_release_interval_minutes=15)
        app = PygameApp(line)
        pg = app.pg
        pg.init()
        self.addCleanup(pg.quit)
        renderer = ConveyorLineRenderer(pg)
        screen = pg.display.set_mode(renderer.size)

        def click(control):
            renderer.draw(screen, line, app.paused, 1)
            app.action(renderer.hit_test(renderer.buttons[control].center))

        self.assertTrue(app.paused)
        app.advance(1)
        self.assertEqual(line.time, 0)
        click("ot")
        self.assertFalse(line.ot_enabled)
        click("ot")
        click("resume")
        self.assertFalse(app.paused)
        click("pause")
        self.assertTrue(app.paused)
        click("resume")
        app.advance(7)
        click("station_0")
        app.advance(8)
        self.assertTrue(line.awaiting_review)
        click("resume")
        self.assertFalse(line.awaiting_review)
        self.assertTrue(line.stations[0].power_station.paused)
        click("station_0")
        self.assertTrue(line.stations[0].power_station.producing)
        click("reset")
        self.assertTrue(app.paused)
        app.advance(1)
        self.assertEqual(line.time, 0)
        app.action("toggle_pause")
        app.advance(1)
        app.action("toggle_pause")
        app.advance(1)
        self.assertEqual(line.time, 1)
