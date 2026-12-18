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
        self.paused = False
        self.pending_minutes = 0.0

    def action(self, name: str) -> None:
        if self.server and name in ("step", "faster", "slower"):
            return
        if name == "reset":
            self.engine.reset()
            self.paused = False
            self.pending_minutes = 0.0
        elif name in ("pause", "continue"):
            if self.engine.awaiting_review:
                self.engine.awaiting_review = False
            else:
                self.paused = not self.paused
        elif name == "ot" and not self.engine.awaiting_review:
            self.engine.ot_enabled = not self.engine.ot_enabled
        elif name.startswith("station_"):
            self.engine.toggle_station_pause(int(name.split("_")[1]))
        elif name == "step" and self.paused and not self.engine.is_finished():
            self.engine.step(0.1)
        elif name == "faster":
            self.speed_index = min(len(self.SPEEDS) - 1, self.speed_index + 1)
        elif name == "slower":
            self.speed_index = max(0, self.speed_index - 1)

    def advance(self, minutes: float) -> None:
        """Use whole simulation ticks regardless of the display frame rate."""
        if self.paused or self.engine.awaiting_review or self.engine.is_finished():
            return
        tick = 0.005 if self.server else self.engine.MAX_STEP_MINUTES
        self.pending_minutes += minutes
        while self.pending_minutes + 1e-9 >= tick:
            self.engine.step(tick)
            self.pending_minutes -= tick
            if self.engine.awaiting_review or self.engine.is_finished():
                self.pending_minutes = 0.0
                break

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
        keys = {pg.K_SPACE: "pause", pg.K_r: "reset", pg.K_n: "step",
                pg.K_PLUS: "faster", pg.K_EQUALS: "faster", pg.K_KP_PLUS: "faster",
                pg.K_MINUS: "slower", pg.K_KP_MINUS: "slower"}
        previous = monotonic()
        next_scan = previous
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
            speed = 1.0 if self.server else self.SPEEDS[self.speed_index]
            self.advance(elapsed / 60 if self.server else min(elapsed, 0.1) * speed)
            if self.server and now >= next_scan:
                await self.server.exchange(self.engine, self.paused)
                next_scan = now + 0.05
            renderer.draw(screen, self.engine, self.paused, speed)
            pg.display.flip()
            # Yield to the OPC UA server on the same thread as the plant.
            await asyncio.sleep(max(0, 1 / 60 - (monotonic() - now)))
