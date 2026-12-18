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
UNASSIGNED = (160, 169, 180)
STATION_COLOURS = ((79, 157, 255), (255, 184, 77), (184, 105, 255),
                   (255, 91, 111), (50, 222, 192))


class ConveyorLineRenderer:
    BELT_Y = 125
    FIRST_X = 130
    PITCH = CONVEYOR_WIDTH + SORTER_SIZE

    def __init__(self, pg, station_count=5, endpoint=None) -> None:
        self.pg = pg
        self.endpoint = endpoint
        # Keep the physical dimensions and leave room for the finished bin.
        self.chart_x = max(780, self.FIRST_X + station_count * self.PITCH + 158)
        self.size = (self.chart_x + 340, 460)
        self.font = pg.font.SysFont("consolas", 14)
        self.small = pg.font.SysFont("consolas", 10)
        self.title = pg.font.SysFont("consolas", 20, bold=True)
        self.control_font = pg.font.SysFont("consolas", 16, bold=True)
        self.buttons = {}
        self.station_colours = {}

    def hit_test(self, position):
        return next((name for name, rect in self.buttons.items() if rect.collidepoint(position)), "")

    def button(self, surface, name, label, x, y, width, enabled=True):
        rect = self.pg.Rect(x, y, width, 20)
        if enabled:
            self.buttons[name] = rect
        self.pg.draw.rect(surface, QUEUE if enabled else BACKGROUND, rect)
        self.pg.draw.rect(surface, EDGE if enabled else QUEUE, rect, 1)
        self.text(surface, label, rect.centerx - self.small.size(label)[0] // 2,
                  y + 4, self.small, TEXT if enabled else MUTED)

    def line_button(self, surface, name, rect):
        pg = self.pg
        self.buttons[name] = rect
        hover = rect.collidepoint(pg.mouse.get_pos())
        pg.draw.rect(surface, QUEUE, rect, border_radius=5)
        pg.draw.rect(surface, TEXT if hover else EDGE, rect, 2 if hover else 1, border_radius=5)
        label = self.control_font.render(name.capitalize(), True, TEXT)
        pos = label.get_rect(center=rect.center)
        if name != "reset":
            pos.x += 10
            x, y = pos.left - 19, rect.centery
            if name == "resume":
                pg.draw.polygon(surface, TEXT, [(x, y - 7), (x + 11, y), (x, y + 7)])
            else:
                for dx in (0, 7):
                    pg.draw.rect(surface, TEXT, (x + dx, y - 7, 4, 14))
        surface.blit(label, pos)

    def draw_controls(self, surface, engine, paused):
        left = 580
        box = self.pg.Rect(left, 16, 14, 14)
        self.pg.draw.rect(surface, EDGE, box, 1)
        if engine.ot_enabled:
            self.pg.draw.lines(surface, TRUE_LIGHT, False,
                               [(left + 3, 23), (left + 6, 26), (left + 11, 19)], 2)
        self.text(surface, "OT level", left + 21, 15, self.font)
        if not engine.awaiting_review:
            self.buttons["ot"] = self.pg.Rect(left, 14, 94, 20)
        width = min(280, self.chart_x - left - 16)
        primary = self.pg.Rect(left, 40, width * 55 // 100, 40)
        reset = self.pg.Rect(primary.right + 8, 40, width - primary.width - 8, 40)
        action = "resume" if paused or engine.awaiting_review else "pause"
        self.line_button(surface, action, primary)
        self.line_button(surface, "reset", reset)
        for index, station in enumerate(engine.stations):
            machine = station.power_station
            x = self.FIRST_X + index * self.PITCH + CONVEYOR_WIDTH + SORTER_SIZE // 2
            self.button(surface, f"station_{index}",
                        "Resume station" if machine.paused else "Pause station",
                        x - 49, 241, 98, machine.busy and not engine.awaiting_review)
        if engine.awaiting_review:
            self.draw_negotiation(surface, engine.negotiations[-1])

    def draw_negotiation(self, surface, negotiation):
        # Cover the controller lights only while the line is stopped for review.
        n = negotiation
        top = 302 if len(n.proposals) <= 2 else 264
        panel = self.pg.Rect(114, top, 648, 416 - top)
        self.pg.draw.rect(surface, BACKGROUND, panel)
        self.pg.draw.rect(surface, EDGE, panel, 1)
        self.text(surface, f"Agent {n.source} detected a malfunction. {n.delayed_id} is running "
                  f"{n.delay_minutes:.1f} min late.", 126, top + 5, self.font, (255, 193, 74))
        question = (f"Who can help with {n.target_id}?" if n.target_id
                    else "No eligible workpiece before the first sorter.")
        self.text(surface, question, 126, top + 22, self.font)
        for index, bid in enumerate(n.proposals):
            unit = "piece" if bid.buffered == 1 else "pieces"
            reply = bid.reason or f"I can finish {n.target_id} in about {bid.eta_minutes:.1f} min."
            self.text(surface, f"Agent {bid.station_id}  I have {bid.buffered} {unit} in my buffer. {reply}",
                      126, top + 40 + index * 17, self.font)
        result = (f"{n.target_id} assigned to Station {n.winner} (fastest offer)."
                  if n.winner is not None else "No available alternative. Keep the existing route.")
        self.text(surface, result, 126, 378, self.font, TRUE_LIGHT if n.winner is not None else MUTED)
        self.text(surface, "Click Resume or press SPACE to continue. Resume the paused station separately.",
                  126, 399, self.small, MUTED)

    def draw(self, surface, engine, paused: bool, speed: float) -> None:
        self.buttons.clear()
        self.station_colours = {
            station.config.station_id: STATION_COLOURS[i % len(STATION_COLOURS)]
            for i, station in enumerate(engine.stations)
        }
        surface.fill(BACKGROUND)
        mode_name = engine.routing_mode.value.capitalize()
        self.text(surface, f"{mode_name} conveyor controller", 18, 14, self.title)
        self.text(surface, f"Time {engine.time:7.2f} min   Speed {speed:g} min/s   "
                           f"{'PAUSED' if paused or engine.awaiting_review else 'RUNNING'}", 18, 44, self.font)
        meter = engine.power_meter
        displayed_price = meter.price_per_kwh * meter.price_schedule.display_multiplier
        self.text(surface, f"Power {meter.current_power_w:5.0f} W", 435, 14, self.font)
        self.text(surface, f"Energy {meter.energy_kwh:.4f} kWh", 435, 34, self.small)
        self.text(surface, f"Price {displayed_price:.3f} {meter.price_schedule.display_unit}",
                  435, 48, self.small)
        self.text(surface, f"Cost {meter.electricity_cost:.5f}", 435, 62, self.small)
        controls = "SPACE pause/resume   R reset   ESC exit run   N step   +/- speed"
        if self.endpoint:
            self.text(surface, f"OPC UA   {self.endpoint}", 18, 82,
                      self.small, TRUE_LIGHT)
        self.text(surface, controls, 18, 66, self.small, MUTED)
        self.draw_backlog(surface, engine)
        for index, station in enumerate(engine.stations):
            self.draw_station(surface, index, station)
        self.draw_finished(surface, engine)
        self.draw_legend(surface)
        self.draw_power_charts(surface, engine)
        self.draw_controls(surface, engine, paused)

    def draw_backlog(self, surface, engine) -> None:
        box = self.pg.Rect(18, 98, 82, 200)
        self.pg.draw.rect(surface, QUEUE, box)
        self.pg.draw.rect(surface, EDGE, box, 1)
        self.text(surface, "BACKLOG", 27, 104, self.small)
        self.draw_storage(surface, engine.backlog.workpieces, box)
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
        colour = (40, 112, 91) if station.power_station.busy else (58, 68, 80)
        pg.draw.rect(surface, FALSE_LIGHT if station.power_station.paused else colour, power)
        pg.draw.rect(surface, EDGE, power, 1)
        pg.draw.rect(surface, self.station_colours[station.config.station_id], (x, y - 16, 10, 10))
        self.text(surface, f"S{station.config.station_id} / TYPE {station.config.system_type}",
                  x + 14, y - 17, self.small)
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
        if self.endpoint and station.controller.request_id:
            self.text(surface, f"Request {station.controller.request_id}", x, 384, self.small,
                      (255, 193, 74))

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
        x = self.FIRST_X + len(engine.stations) * self.PITCH + 48
        box = self.pg.Rect(x, 98, 90, 200)
        self.pg.draw.rect(surface, QUEUE, box); self.pg.draw.rect(surface, EDGE, box, 1)
        self.text(surface, "FINISHED", x + 18, 104, self.small)
        self.draw_storage(surface, engine.finished.workpieces, box)
        self.text(surface, str(len(engine.finished.workpieces)), x + 38, 280, self.font)

    def draw_storage(self, surface, pieces, box):
        # Six columns keep all 75 demo pieces above the count in the original boxes.
        for index, wp in enumerate(pieces):
            if index >= 6 * 13:
                break
            self.workpiece(surface, wp, box.centerx - 35 + index % 6 * 12, 124 + index // 6 * 12)

    def draw_legend(self, surface) -> None:
        y = 420
        self.text(surface, "Workpieces", 18, y, self.font)
        self.pg.draw.rect(surface, UNASSIGNED, (120, y, 10, 10))
        self.text(surface, "Unassigned", 134, y - 2, self.small)
        for i, (station_id, colour) in enumerate(self.station_colours.items()):
            x = 210 + i * 82
            self.pg.draw.rect(surface, colour, (x, y, 10, 10))
            self.text(surface, f"Station {station_id}", x + 14, y - 2, self.small)
        self.pg.draw.circle(surface, TRUE_LIGHT, (645, y + 5), 4)
        self.text(surface, "TRUE", 655, y - 2, self.small)
        self.pg.draw.circle(surface, FALSE_LIGHT, (705, y + 5), 4)
        self.text(surface, "FALSE", 715, y - 2, self.small)

    def draw_power_charts(self, surface, engine) -> None:
        panel = self.pg.Rect(self.chart_x, 12, 325, 430)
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
        # Bound both axis calculations and drawing by the graph's pixel width.
        history = engine.power_meter.readings
        readings = history[::max(1, len(history) // power_rect.width)]
        if readings and readings[-1] is not history[-1]:
            readings.append(history[-1])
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
        self.text(surface, f"{engine.time:.2f} min", cost_rect.right - 72,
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
        points = []
        for reading in readings:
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
        colour = self.station_colours.get(wp.destination, UNASSIGNED)
        self.pg.draw.rect(surface, colour, rect)
        self.pg.draw.rect(surface, (245, 248, 250), rect, 1)

    def text(self, surface, value, x, y, font, colour=TEXT) -> None:
        surface.blit(font.render(value, True, colour), (x, y))

