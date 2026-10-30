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

    def run(self) -> None:
        pg = self.pg
        pg.init()
        screen = pg.display.set_mode((1120, 460))
        pg.display.set_caption("Physical Conveyor Simulation")
        clock = pg.time.Clock()
        renderer = ConveyorLineRenderer(pg)
        running = True
        while running:
            elapsed = min(clock.tick(60) / 1000.0, 0.1)
            single_step = False
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    running = False
                elif event.type == pg.KEYDOWN:
                    if event.key == pg.K_SPACE: self.paused = not self.paused
                    elif event.key == pg.K_r: self.engine.reset(); self.paused = False
                    elif event.key == pg.K_n: single_step = True
                    elif event.key in (pg.K_PLUS, pg.K_EQUALS, pg.K_KP_PLUS):
                        self.speed_index = min(len(self.SPEEDS) - 1, self.speed_index + 1)
                    elif event.key in (pg.K_MINUS, pg.K_KP_MINUS):
                        self.speed_index = max(0, self.speed_index - 1)
            speed = self.SPEEDS[self.speed_index]
            if not self.paused and not self.engine.is_finished():
                self.engine.step(elapsed * speed)
            elif single_step and not self.engine.is_finished():
                self.engine.step(0.1)
            renderer.draw(screen, self.engine, self.paused, speed)
            pg.display.flip()
        self.engine.power_meter.export_csv(self.power_log_path)
        pg.quit()

