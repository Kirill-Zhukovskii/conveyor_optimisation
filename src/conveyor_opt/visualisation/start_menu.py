"""Launch a CSV backlog with either local routing or an OPC UA server."""
from pathlib import Path
import textwrap

from .renderer import BACKGROUND, EDGE, MUTED, QUEUE, TEXT, TRUE_LIGHT


class StartMenu:
    size = (740, 410)

    def __init__(self, root: Path, endpoint: str):
        self.root = root
        self.endpoint = endpoint
        self.backlog = root / "backlog.csv"
        self.external = False
        self.buttons = {}
        self.error = ""

    def _browse(self):
        try:
            import tkinter as tk
            from tkinter import filedialog

            window = tk.Tk()
            window.withdraw()
            try:
                path = filedialog.askopenfilename(
                    parent=window, title="Select backlog", initialdir=self.backlog.parent,
                    filetypes=[("CSV backlog", "*.csv")])
            finally:
                window.destroy()
            if path:
                self.backlog = Path(path)
        except (ImportError, RuntimeError):
            self.error = "File picker unavailable. Drop a CSV file onto this window."

    def select(self, action):
        self.error = ""
        if action in ("baseline", "optimized"):
            self.backlog = self.root / ("backlog.csv" if action == "baseline" else "optimized_backlog.csv")
        elif action == "browse":
            self._browse()
        elif action in ("builtin", "opcua"):
            self.external = action == "opcua"
        elif action == "start":
            if self.backlog.is_file():
                return True
            self.error = f"Cannot find {self.backlog.name}. Browse to an existing backlog."
        return False

    def draw(self, pg, screen):
        screen.fill(BACKGROUND)
        accent = (79, 157, 255)

        def label(value, x, y, colour=TEXT, font=None):
            screen.blit((font or self.font).render(value, True, colour), (x, y))

        def button(key, title, x, y, width, selected=False):
            rect = self.buttons[key] = pg.Rect(x, y, width, 38)
            pg.draw.rect(screen, (32, 63, 94) if selected else QUEUE, rect)
            border = TEXT if rect.collidepoint(pg.mouse.get_pos()) else accent if selected else EDGE
            pg.draw.rect(screen, border, rect, 2 if selected else 1)
            label(title, rect.centerx - self.font.size(title)[0] // 2, y + 9)

        label("Physical Conveyor Simulation", 24, 19, font=self.title)
        label("BACKLOG", 24, 73, MUTED)
        button("baseline", "backlog.csv", 24, 98, 198, self.backlog == self.root / "backlog.csv")
        button("optimized", "optimized_backlog.csv", 234, 98, 282,
               self.backlog == self.root / "optimized_backlog.csv")
        button("browse", "Browse CSV...", 528, 98, 188)
        path = str(self.backlog)
        label(path if len(path) <= 88 else "..." + path[-85:], 24, 146, MUTED, self.small)
        label("ROUTING CONTROLLER", 24, 188, MUTED)
        button("builtin", "Built-in Python", 24, 213, 340, not self.external)
        button("opcua", "External OPC UA", 376, 213, 340, self.external)
        if self.external:
            label(self.endpoint, 24, 264, TRUE_LIGHT)
            label("External client controls each sorter. Simulation speed is adjustable.", 24, 291,
                  MUTED, self.small)
        else:
            label("Python controls each sorter. Simulation speed is adjustable.", 24, 264)
            label("The simulator detects station assignments in the selected CSV.", 24, 291,
                  MUTED, self.small)
        button("start", "Start simulation", 490, 346, 226, True)
        if self.error:
            for i, line in enumerate(textwrap.wrap(self.error, 62)[:4]):
                label(line, 24, 329 + i * 18, (255, 142, 128), self.small)
        else:
            label("The line opens paused. Press Space to resume.", 24, 344, TEXT, self.small)
            label("Enter   Start       Esc   Quit", 24, 366, MUTED, self.small)

    def choose(self):
        import pygame as pg

        pg.init()
        screen = pg.display.set_mode(self.size)
        pg.display.set_caption("Physical Conveyor Simulation")
        self.title = pg.font.SysFont("consolas", 24, bold=True)
        self.font = pg.font.SysFont("consolas", 16)
        self.small = pg.font.SysFont("consolas", 13)
        clock = pg.time.Clock()
        try:
            while True:
                self.draw(pg, screen)
                pg.display.flip()
                for event in pg.event.get():
                    if event.type == pg.QUIT or (event.type == pg.KEYDOWN and event.key == pg.K_ESCAPE):
                        return False
                    if event.type == pg.DROPFILE:
                        self.backlog, self.error = Path(event.file), ""
                    if event.type == pg.KEYDOWN and event.key == pg.K_RETURN and self.select("start"):
                        return True
                    if event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                        for name, rect in self.buttons.items():
                            if rect.collidepoint(event.pos) and self.select(name):
                                return True
                clock.tick(30)
        finally:
            pg.quit()
