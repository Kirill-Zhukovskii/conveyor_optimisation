from conveyor_opt.plant.conveyor import CONVEYOR_HEIGHT, CONVEYOR_WIDTH, WORKPIECE_SIZE
from conveyor_opt.plant.power_station import QUEUE_HEIGHT, QUEUE_WIDTH
from conveyor_opt.plant.sorting_station import SORTER_SIZE
from conveyor_opt.plant.transfer_direction import TransferDirection


BACKGROUND = (18, 23, 31)
BELT = (72, 82, 94)
EDGE = (145, 155, 166)
SORTER = (78, 100, 126)
QUEUE = (45, 55, 68)
TEXT = (232, 236, 241)
MUTED = (151, 162, 177)
TRUE_LIGHT = (45, 232, 126)
FALSE_LIGHT = (91, 38, 44)
TYPE_COLOURS = {1: (79, 157, 255), 2: (255, 184, 77),
                3: (184, 105, 255), 4: (255, 91, 111)}


class ConveyorLineRenderer:
    BELT_Y = 125
    FIRST_X = 130
    PITCH = CONVEYOR_WIDTH + SORTER_SIZE

    def __init__(self, pg) -> None:
        self.pg = pg
        self.font = pg.font.SysFont("consolas", 14)
        self.small = pg.font.SysFont("consolas", 10)
        self.title = pg.font.SysFont("consolas", 20, bold=True)

    def draw(self, surface, engine, paused: bool, speed: float) -> None:
        surface.fill(BACKGROUND)
        mode_name = engine.routing_mode.value.capitalize()
        self.text(surface, f"{mode_name} conveyor controller", 18, 14, self.title)
        self.text(surface, f"Time {engine.time:7.1f} min   Speed {speed:g}x   "
                           f"{'PAUSED' if paused else 'RUNNING'}", 18, 44, self.font)
        meter = engine.power_meter
        displayed_price = meter.price_per_kwh * meter.price_schedule.display_multiplier
        self.text(surface, f"Power {meter.current_power_w:5.0f} W", 435, 14, self.font)
        self.text(surface, f"Energy {meter.energy_kwh:.4f} kWh", 435, 34, self.small)
        self.text(surface, f"Price {displayed_price:.3f} {meter.price_schedule.display_unit}",
                  435, 48, self.small)
        self.text(surface, f"Cost {meter.electricity_cost:.5f}", 435, 62, self.small)
        self.text(surface, "SPACE pause/resume   N step   R reset   +/- speed", 18, 66,
                  self.small, MUTED)
        self.draw_backlog(surface, engine)
        for index, station in enumerate(engine.stations):
            self.draw_station(surface, index, station)
        self.draw_finished(surface, engine)
        self.draw_legend(surface)
        self.draw_power_charts(surface, engine)

    def draw_backlog(self, surface, engine) -> None:
        box = self.pg.Rect(18, 98, 82, 200)
        self.pg.draw.rect(surface, QUEUE, box)
        self.pg.draw.rect(surface, EDGE, box, 1)
        self.text(surface, "BACKLOG", 27, 104, self.small)
        for index, wp in enumerate(engine.backlog.workpieces):
            self.workpiece(surface, wp, 24 + index % 5 * 14, 124 + index // 5 * 14)
        self.text(surface, f"stored {len(engine.backlog.workpieces)}", 27, 280, self.small)
        self.pg.draw.line(surface, MUTED, (100, 135), (self.FIRST_X, 135), 1)

    def draw_station(self, surface, index, station) -> None:
        pg = self.pg
        x, y = self.FIRST_X + index * self.PITCH, self.BELT_Y
        belt = pg.Rect(x, y, CONVEYOR_WIDTH, CONVEYOR_HEIGHT)
        sorter = pg.Rect(x + CONVEYOR_WIDTH, y, SORTER_SIZE, SORTER_SIZE)
        queue = pg.Rect(sorter.x, sorter.bottom, QUEUE_WIDTH, QUEUE_HEIGHT)
        power = pg.Rect(sorter.x - 20, queue.bottom, 60, 52)
        pg.draw.rect(surface, BELT, belt); pg.draw.rect(surface, EDGE, belt, 1)
        for roller_x in range(x + 8, x + CONVEYOR_WIDTH, 15):
            pg.draw.line(surface, (51, 59, 69), (roller_x, y + 2), (roller_x, y + 18))
        pg.draw.rect(surface, SORTER, sorter); pg.draw.rect(surface, EDGE, sorter, 1)
        pg.draw.circle(surface, TRUE_LIGHT if station.sorter.sensor_active else FALSE_LIGHT,
                       sorter.center, 3)
        pg.draw.rect(surface, QUEUE, queue); pg.draw.rect(surface, EDGE, queue, 1)
        pg.draw.rect(surface, (40, 112, 91) if station.power_station.busy else (58, 68, 80), power)
        pg.draw.rect(surface, EDGE, power, 1)
        self.text(surface, f"S{station.config.station_id} / TYPE {station.config.system_type}",
                  x, y - 17, self.small)
        self.text(surface, f"{station.config.power_w:.0f} W", power.x + 15, power.y + 5, self.small)

        for item in station.conveyor.items:
            self.workpiece(surface, item.workpiece, x + int(item.x), y + 5)
        self.draw_sorter_workpiece(surface, station, sorter)
        for q_index, wp in enumerate(station.power_station.queue):
            q_y = queue.bottom - WORKPIECE_SIZE - q_index * (WORKPIECE_SIZE + 2)
            self.workpiece(surface, wp, queue.x + 5, q_y)
        if station.power_station.current:
            current = station.power_station.current
            self.workpiece(surface, current, power.centerx - 5, power.y + 16)
            self.text(surface, f"T{current.type_id} {current.energy_wh:g}Wh",
                      power.x + 4, power.y + 30, self.small)
            pg.draw.rect(surface, (28, 35, 43), (power.x + 4, power.bottom - 8, 52, 4))
            pg.draw.rect(surface, TRUE_LIGHT,
                         (power.x + 4, power.bottom - 8,
                          int(52 * station.power_station.progress), 4))
        else:
            self.text(surface, "IDLE", power.x + 18, power.y + 25, self.small, MUTED)
        self.draw_lights(surface, x, 265, station)

    def draw_sorter_workpiece(self, surface, station, sorter) -> None:
        if station.sorter.workpiece is None:
            return
        x, y = sorter.x + 5, sorter.y + 5
        transfer = station.sorter.transfer
        if transfer:
            if transfer.direction == TransferDirection.DOWN:
                y += int(SORTER_SIZE * transfer.progress)
                self.pg.draw.line(surface, (232, 195, 70),
                                  (sorter.centerx, sorter.y - 8), (sorter.centerx, y + 5), 2)
            else:
                x += int(SORTER_SIZE * transfer.progress)
        self.workpiece(surface, station.sorter.workpiece, x, y)

    def draw_lights(self, surface, x, y, station) -> None:
        self.text(surface, f"CONTROLLER {station.config.station_id}", x, y, self.small)
        values = [("sensor_active", station.lights.sensor_active),
                  ("system_full", station.lights.system_full),
                  ("next_system_full", station.lights.next_system_full),
                  ("conveyor_move", station.lights.conveyor_move),
                  ("piston_push", station.lights.piston_push),
                  ("production_busy", station.lights.production_busy)]
        for i, (label, value) in enumerate(values):
            lx, ly = x, y + 18 + i * 16
            self.pg.draw.circle(surface, TRUE_LIGHT if value else FALSE_LIGHT, (lx + 4, ly + 5), 4)
            self.text(surface, label, lx + 11, ly, self.small, TEXT if value else MUTED)

    def draw_finished(self, surface, engine) -> None:
        x = self.FIRST_X + len(engine.stations) * self.PITCH + 25
        box = self.pg.Rect(x, 98, 90, 200)
        self.pg.draw.rect(surface, QUEUE, box); self.pg.draw.rect(surface, EDGE, box, 1)
        self.text(surface, "FINISHED", x + 18, 104, self.small)
        for index, wp in enumerate(engine.finished.workpieces):
            self.workpiece(surface, wp, x + 8 + index % 5 * 14, 124 + index // 5 * 14)
        self.text(surface, str(len(engine.finished.workpieces)), x + 38, 238, self.font)

    def draw_legend(self, surface) -> None:
        y = 420
        self.text(surface, "Workpieces", 18, y, self.font)
        for type_id in (1,):
            x = 120 + (type_id - 1) * 82
            self.pg.draw.rect(surface, TYPE_COLOURS[type_id], (x, y, 10, 10))
            self.text(surface, f"type {type_id}", x + 14, y - 2, self.small)
        self.pg.draw.circle(surface, TRUE_LIGHT, (485, y + 5), 4)
        self.text(surface, "TRUE", 495, y - 2, self.small)
        self.pg.draw.circle(surface, FALSE_LIGHT, (545, y + 5), 4)
        self.text(surface, "FALSE", 555, y - 2, self.small)

    def draw_power_charts(self, surface, engine) -> None:
        panel = self.pg.Rect(780, 12, 325, 430)
        self.pg.draw.rect(surface, (24, 31, 41), panel)
        self.pg.draw.rect(surface, EDGE, panel, 1)
        self.text(surface, "SYSTEM ELECTRICITY", panel.x + 12, panel.y + 10, self.font)
        source_start = engine.power_meter.price_schedule.source_start
        if source_start is not None:
            self.text(surface, f"Start {source_start:%d/%m/%Y %H:%M}",
                      panel.x + 12, panel.y + 30, self.small, MUTED)

        power_rect = self.pg.Rect(panel.x + 42, panel.y + 70, 265, 80)
        price_rect = self.pg.Rect(panel.x + 42, panel.y + 190, 265, 70)
        cost_rect = self.pg.Rect(panel.x + 42, panel.y + 300, 265, 70)
        max_power = max(1.0, sum(station.config.power_w for station in engine.stations))
        readings = engine.power_meter.readings
        self._draw_chart_frame(surface, power_rect, "Power (W)", f"{max_power:.0f}")
        self._draw_series(
            surface, power_rect, readings,
            lambda reading: reading.total_power_w,
            max_power, (67, 201, 255), engine.time,
        )

        multiplier = engine.power_meter.price_schedule.display_multiplier
        observed_prices = [reading.price_per_kwh * multiplier for reading in readings]
        current_display_price = engine.power_meter.price_per_kwh * multiplier
        max_price = max(0.001, max(observed_prices, default=current_display_price) * 1.1)
        min_price = min(0.0, min(observed_prices, default=current_display_price) * 1.1)
        price_label = f"Electricity price ({engine.power_meter.price_schedule.display_unit})"
        self._draw_chart_frame(surface, price_rect, price_label, f"{max_price:.3f}")
        self._draw_series(
            surface, price_rect, readings,
            lambda reading: reading.price_per_kwh * multiplier,
            max_price, (82, 224, 148), engine.time, min_price,
        )

        observed_costs = [reading.cumulative_cost for reading in readings]
        max_cost = max(0.001, max(observed_costs, default=0.0) * 1.1)
        min_cost = min(0.0, min(observed_costs, default=0.0) * 1.1)
        self._draw_chart_frame(surface, cost_rect, "Cumulative cost", f"{max_cost:.4f}")
        self._draw_series(
            surface, cost_rect, readings,
            lambda reading: reading.cumulative_cost,
            max_cost, (255, 193, 74), engine.time, min_cost,
        )
        self.text(surface, "0", power_rect.x - 14, power_rect.bottom - 6, self.small, MUTED)
        self.text(surface, f"{min_price:.2f}", price_rect.x - 38,
                  price_rect.bottom - 6, self.small, MUTED)
        self.text(surface, f"{min_cost:.3f}", cost_rect.x - 38,
                  cost_rect.bottom - 6, self.small, MUTED)
        self.text(surface, f"{engine.time:.1f} min", cost_rect.right - 58,
                  cost_rect.bottom + 8, self.small, MUTED)
        self.text(surface, "Power", panel.x + 42, panel.y + 395,
                  self.small, (67, 201, 255))
        self.text(surface, "Price", panel.x + 100, panel.y + 395,
                  self.small, (82, 224, 148))
        self.text(surface, "Cost", panel.x + 158, panel.y + 395,
                  self.small, (255, 193, 74))

    def _draw_chart_frame(self, surface, rect, label, maximum) -> None:
        self.pg.draw.rect(surface, (15, 20, 27), rect)
        for division in range(1, 4):
            y = rect.y + division * rect.height // 4
            self.pg.draw.line(surface, (43, 52, 64), (rect.x, y), (rect.right, y))
        self.pg.draw.rect(surface, EDGE, rect, 1)
        self.text(surface, label, rect.x, rect.y - 18, self.small)
        self.text(surface, maximum, rect.x - 38, rect.y - 5, self.small, MUTED)

    def _draw_series(self, surface, rect, readings, value_getter, maximum,
                     colour, current_time, minimum=0.0) -> None:
        if not readings or current_time <= 0:
            return
        # At most one point per horizontal pixel keeps long simulations fast.
        stride = max(1, len(readings) // rect.width)
        sampled = readings[::stride]
        if sampled[-1] is not readings[-1]:
            sampled.append(readings[-1])
        points = []
        for reading in sampled:
            x_ratio = reading.time_minute / current_time
            value_range = maximum - minimum
            y_ratio = min(1.0, max(0.0, (value_getter(reading) - minimum) / value_range))
            points.append((
                rect.x + int(x_ratio * (rect.width - 1)),
                rect.bottom - 1 - int(y_ratio * (rect.height - 2)),
            ))
        if len(points) == 1:
            self.pg.draw.circle(surface, colour, points[0], 2)
        else:
            self.pg.draw.lines(surface, colour, False, points, 2)

    def workpiece(self, surface, wp, x, y) -> None:
        rect = self.pg.Rect(x, y, WORKPIECE_SIZE, WORKPIECE_SIZE)
        self.pg.draw.rect(surface, TYPE_COLOURS.get(wp.type_id, TEXT), rect)
        self.pg.draw.rect(surface, (245, 248, 250), rect, 1)

    def text(self, surface, value, x, y, font, colour=TEXT) -> None:
        surface.blit(font.render(value, True, colour), (x, y))

