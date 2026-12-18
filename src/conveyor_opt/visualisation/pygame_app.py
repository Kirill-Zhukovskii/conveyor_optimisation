from pathlib import Path

from .renderer import ConveyorLineRenderer


class PygameApp:
    SPEEDS = (1.0, 2.0, 5.0, 10.0, 20.0)

    def __init__(self, engine, power_log_path: str | Path = "power_log.csv") -> None:
        try:
            import pygame
        except ImportError as exc:
            raise RuntimeError("Install Pygame with: python -m pip install pygame") from exc
        self.pg = pygame
        self.engine = engine
        self.power_log_path = Path(power_log_path)
        self.speed_index = 2
        self.paused = False
        self.pending_minutes = 0.0

    def action(self, name: str) -> None:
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
        tick = self.engine.MAX_STEP_MINUTES
        self.pending_minutes += minutes
        while self.pending_minutes + 1e-9 >= tick:
            self.engine.step(tick)
            self.pending_minutes -= tick
            if self.engine.awaiting_review or self.engine.is_finished():
                self.pending_minutes = 0.0
                break

    def run(self) -> None:
        pg = self.pg
        pg.init()
        renderer = ConveyorLineRenderer(pg, len(self.engine.stations))
        screen = pg.display.set_mode(renderer.size)
        pg.display.set_caption("Physical Conveyor Simulation")
        clock = pg.time.Clock()
        keys = {pg.K_SPACE: "pause", pg.K_r: "reset", pg.K_n: "step",
                pg.K_PLUS: "faster", pg.K_EQUALS: "faster", pg.K_KP_PLUS: "faster",
                pg.K_MINUS: "slower", pg.K_KP_MINUS: "slower"}
        running = True
        while running:
            elapsed = min(clock.tick(60) / 1000.0, 0.1)
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    running = False
                elif event.type == pg.KEYDOWN:
                    self.action(keys.get(event.key, ""))
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    self.action(renderer.hit_test(event.pos))
            speed = self.SPEEDS[self.speed_index]
            self.advance(elapsed * speed)
            renderer.draw(screen, self.engine, self.paused, speed)
            pg.display.flip()
        self.engine.power_meter.export_csv(self.power_log_path)
        pg.quit()
