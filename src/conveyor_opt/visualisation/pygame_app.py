import asyncio
from pathlib import Path
from time import monotonic

from .renderer import ConveyorLineRenderer


class PygameApp:
    SPEEDS = (1.0, 2.0, 5.0, 10.0, 20.0)

    def __init__(self, engine, power_log_path: str | Path = "power_log.csv", server=None) -> None:
        try:
            import pygame
        except ImportError as exc:
            raise RuntimeError("Install Pygame with: python -m pip install pygame") from exc
        self.pg = pygame
        self.engine = engine
        self.server = server
        self.power_log_path = Path(power_log_path)
        self.speed_index = 2
        self.paused = True
        self.pending_minutes = 0.0
        self.manual_steps = 0

    def action(self, name: str) -> None:
        if name == "toggle_pause":
            name = "resume" if self.paused or self.engine.awaiting_review else "pause"
        if name == "reset":
            self.engine.reset()
            self.paused = True
            self.pending_minutes = 0.0
            self.manual_steps = 0
        elif name == "pause":
            self.paused = True
        elif name == "resume":
            self.engine.awaiting_review = False
            self.paused = False
        elif name == "ot" and not self.engine.awaiting_review:
            self.engine.ot_enabled = not self.engine.ot_enabled
        elif name.startswith("station_"):
            self.engine.toggle_station_pause(int(name.split("_")[1]))
        elif name == "step" and self.paused and not self.engine.awaiting_review and not self.engine.is_finished():
            # Sample external outputs before stepping, just like a running frame.
            self.manual_steps += 1
        elif name == "faster":
            self.speed_index = min(len(self.SPEEDS) - 1, self.speed_index + 1)
        elif name == "slower":
            self.speed_index = max(0, self.speed_index - 1)

    def advance(self, minutes: float) -> None:
        """Use whole simulation ticks regardless of the display frame rate."""
        if self.paused or self.engine.awaiting_review or self.engine.is_finished():
            return
        tick = self.engine.MAX_STEP_MINUTES
        self.pending_minutes += minutes
        while self.pending_minutes + 1e-9 >= tick:
            self.engine.step(tick)
            self.pending_minutes -= tick
            if self.engine.awaiting_review or self.engine.is_finished():
                self.pending_minutes = 0.0
                break

    async def advance_frame(self, elapsed_seconds: float) -> None:
        """Both controller types use the same simulated minutes per second."""
        if self.server:
            await self.server.read_outputs(self.engine)
        if self.manual_steps:
            self.engine.step(0.1 * self.manual_steps)
            self.manual_steps = 0
        self.advance(min(elapsed_seconds, 0.1) * self.SPEEDS[self.speed_index])
        if self.server:
            await self.server.publish_inputs(self.engine, self.paused)

    async def run(self) -> bool:
        """Return True when the operator requests the startup menu."""
        pg = self.pg
        pg.init()
        try:
            return await self._loop()
        finally:
            pg.quit()
            if self.engine.power_meter.readings:
                self.engine.power_meter.export_csv(self.power_log_path)

    async def _loop(self) -> bool:
        pg = self.pg
        renderer = ConveyorLineRenderer(pg, len(self.engine.stations),
                                        self.server.endpoint if self.server else None)
        screen = pg.display.set_mode(renderer.size)
        pg.display.set_caption("Physical Conveyor Simulation")
        keys = {pg.K_SPACE: "toggle_pause", pg.K_r: "reset", pg.K_n: "step",
                pg.K_PLUS: "faster", pg.K_EQUALS: "faster", pg.K_KP_PLUS: "faster",
                pg.K_MINUS: "slower", pg.K_KP_MINUS: "slower"}
        renderer.draw(screen, self.engine, self.paused, self.SPEEDS[self.speed_index])
        pg.display.flip()
        previous = monotonic()
        while True:
            now = monotonic()
            elapsed = now - previous
            previous = now
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    return False
                elif event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE:
                    return True
                elif event.type == pg.KEYDOWN:
                    self.action(keys.get(event.key, ""))
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    self.action(renderer.hit_test(event.pos))
            await self.advance_frame(elapsed)
            renderer.draw(screen, self.engine, self.paused, self.SPEEDS[self.speed_index])
            pg.display.flip()
            # Yield to the OPC UA server on the same thread as the plant.
            await asyncio.sleep(max(0, 1 / 60 - (monotonic() - now)))
