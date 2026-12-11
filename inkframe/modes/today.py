"""Day at a glance: today's weather by part of the day, and today's events.

Meant to be left up all day. It checks the weather and calendars every few
minutes but only redraws the screen for a new day, a changed calendar, or
weather news: the temperature moving a long way from what the screen says,
rain starting or stopping, or the forecast for the rest of the day changing.
"""
import logging
import time as _time
from collections import Counter
from datetime import date, datetime, time, timedelta

from PIL import ImageDraw

from ..display import BLACK, BLUE, ORANGE, RED, WHITE, new_canvas
from ..fonts import font
from ..scene import draw_scene
from .calendar_mode import CalendarMode, _fit
from .weather import CODES, KIND_COLOUR, WeatherMode, _clock, draw_icon

log = logging.getLogger(__name__)

# (label, first hour, hour after the last, days after today)
PARTS = [("Morning", 6, 12, 0), ("Afternoon", 12, 18, 0), ("Evening", 18, 24, 0),
         ("Overnight", 0, 6, 1)]
SEVERITY = ["clear", "partly", "cloudy", "fog", "rain", "snow", "storm"]
WET = {"rain": "rain", "snow": "snow", "storm": "storms"}
NOW_WET = {"rain": "Raining now", "snow": "Snowing now", "storms": "Thunderstorm now"}
STOPPED = {"rain": "Rain stopped", "snow": "Snow stopped", "storms": "Storm passed"}


class TodayMode:
    name = "today"

    def __init__(self, cfg, state_dir):
        self.cfg = cfg["today"]
        self.interval = self.cfg["interval_minutes"] * 60
        self.weather = WeatherMode(cfg, state_dir)
        self.calendar = CalendarMode(cfg, state_dir)
        self.has_calendar = bool(cfg["calendar"]["sources"])
        metric = cfg["weather"]["units"] == "metric"
        self.temp_change = self.cfg.get("temp_change") or (5 if metric else 10)
        self._cache = None
        self.shown = None           # snapshot of what the screen says
        self.shown_at = 0.0
        self.why = None             # what prompted the redraw, for the header

    def next(self):
        self._cache = None          # button pressed again: fetch fresh
        self.why = None

    def changed(self):
        """Timed checks only redraw for a new day, a changed calendar or weather news."""
        if self.shown is None:
            return True
        try:
            new = self._snapshot(*self._load())
        except Exception as exc:
            log.warning("today: check failed (%s); leaving the screen as it is", exc)
            return False
        urgent, weather = self._reasons(self.shown, new)
        gap = self.cfg["min_gap_minutes"] * 60
        if not urgent and weather and _time.monotonic() - self.shown_at < gap:
            log.info("today: %s, but redrew under %s minutes ago; waiting",
                     "; ".join(weather), self.cfg["min_gap_minutes"])
            return False
        if not urgent and not weather:
            return False
        log.info("today: redrawing: %s", "; ".join(urgent + weather))
        self.why = weather[0] if weather else None
        return True

    # ---------- data ----------
    def _load(self):
        """Return (weather data, weather is stale, events). Kept for two minutes so that
        changed() and render() share one download."""
        if self._cache and _time.monotonic() - self._cache[0] < 120:
            return self._cache[1:]
        data, stale = self.weather.fetch()
        events = []
        if self.has_calendar:
            try:
                events = self.calendar._load()[0]
            except Exception as exc:
                log.warning("today: calendar unavailable (%s)", exc)
                events = None
        self._cache = (_time.monotonic(), data, stale, events)
        return self._cache[1:]

    def _parts(self, data):
        """Summarise each part of the day: icon kind, temperature range, chance of rain."""
        hourly = data["hourly"]
        now = datetime.fromisoformat(data["current"]["time"])
        codes = hourly.get("weather_code") or [None] * len(hourly["time"])
        out = []
        for label, first, last, offset in PARTS:
            day = now.date() + timedelta(days=offset)
            start = datetime.combine(day, time(first))
            end = start + timedelta(hours=last - first)
            rows = [(hourly["temperature_2m"][i], hourly["precipitation_probability"][i], codes[i])
                    for i, t in enumerate(hourly["time"])
                    if start <= datetime.fromisoformat(t) < end]
            rows = [r for r in rows if r[0] is not None]
            if not rows:
                continue
            kinds = [CODES.get(r[2], ("", "cloudy"))[1] for r in rows if r[2] is not None]
            wet = [k for k in kinds if k in WET]
            if wet:
                kind = max(wet, key=SEVERITY.index)
            elif kinds:
                kind = max(Counter(kinds).items(), key=lambda kv: (kv[1], SEVERITY.index(kv[0])))[0]
            else:
                kind = None
            out.append({"label": label, "kind": kind, "over": end <= now,
                        "night": first >= 18 or last <= 6,
                        "lo": round(min(r[0] for r in rows)), "hi": round(max(r[0] for r in rows)),
                        "pop": max(r[1] or 0 for r in rows)})
        return out

    def _day_index(self, data):
        today = data["current"]["time"][:10]
        return data["daily"]["time"].index(today) if today in data["daily"]["time"] else 0

    def _events_on(self, events, day):
        start = datetime.combine(day, time.min)
        end = start + timedelta(days=1)
        found = [e for e in events or [] if e["start"] < end and e["stop"] > start]
        return sorted(found, key=lambda e: (not e["all_day"], e["start"], e["title"]))

    def _snapshot(self, data, stale, events):
        """The facts on screen that are worth a redraw when they change."""
        cur, daily, i = data["current"], data["daily"], self._day_index(data)
        today = date.today()
        listed = [(e["title"], e["start"].isoformat(), e["stop"].isoformat())
                  for day in (today, today + timedelta(days=1))
                  for e in self._events_on(events, day)]
        return {
            "day": today.isoformat(),
            "events": None if events is None else listed,
            "temp": cur["temperature_2m"],
            "wet": WET.get(CODES.get(cur["weather_code"], ("", "cloudy"))[1]),
            "high": daily["temperature_2m_max"][i],
            "low": daily["temperature_2m_min"][i],
            "parts": {p["label"]: (WET.get(p["kind"]), p["pop"])
                      for p in self._parts(data) if not p["over"]},
        }

    def _reasons(self, old, new):
        """Compare two snapshots. Returns (urgent reasons, weather reasons)."""
        urgent, weather = [], []
        if new["day"] != old["day"]:
            urgent.append("new day")
        # A calendar that couldn't be read (None) is not a change.
        if None not in (old["events"], new["events"]) and new["events"] != old["events"]:
            urgent.append("calendar changed")

        limit = self.temp_change
        diff = new["temp"] - old["temp"]
        if abs(diff) >= limit:
            weather.append(f"Temp {'rose' if diff > 0 else 'fell'} {round(abs(diff))}°")
        if new["wet"] != old["wet"]:
            weather.append(NOW_WET[new["wet"]] if new["wet"] else STOPPED[old["wet"]])
        for label, (wet, pop) in new["parts"].items():
            if label not in old["parts"]:
                continue
            was_wet, was_pop = old["parts"][label]
            if wet != was_wet:
                weather.append(f"{label}: {wet} now forecast" if wet else
                               f"{label}: now dry")
            elif abs(pop - was_pop) >= self.cfg["rain_change"]:
                weather.append(f"{label}: rain chance now {pop}%")
        for key in ("high", "low"):
            if abs(new[key] - old[key]) >= limit:
                weather.append(f"{key.title()} now {round(new[key])}°")
        return urgent, weather

    # ---------- drawing ----------
    def render(self, size):
        data, stale, events = self._load()
        why, self.why = self.why, None
        img = new_canvas(size)
        d = ImageDraw.Draw(img)
        w, h = size
        today = date.today()
        self._header(d, w, today, datetime.fromisoformat(data["current"]["time"]), stale, why)

        if h > w:
            split = min(h - 200, 470)
            self._weather(d, data, 0, w, split - 8)
            d.line((10, split, w - 10, split), fill=BLACK, width=2)
            box = (14, split + 12, w - 12, h - 8)
        else:
            split = int(w * 0.54)
            self._weather(d, data, 0, split, h - 6)
            d.line((split, 46, split, h - 10), fill=BLACK)
            box = (split + 14, 46, w - 12, h - 8)
        if self.has_calendar:
            self._events(d, events, today, *box)
        else:
            self._no_calendar(d, data, *box)

        self.shown = self._snapshot(data, stale, events)
        self.shown_at = _time.monotonic()
        return img

    def _header(self, d, w, today, updated, stale, why):
        d.rectangle((0, 0, w, 36), fill=BLACK)
        title = today.strftime("%A, %B ") + str(today.day)
        d.text((12, 18), title, font=font(20, True), fill=WHITE, anchor="lm")
        room = w - 36 - d.textlength(title, font=font(20, True))
        offline = "OFFLINE - " if stale else ""
        stamp = _clock(updated)
        if updated.date() != today:
            stamp = updated.strftime("%a ") + stamp
        for right in (f"{offline}{why} - {stamp}" if why else None,
                      f"{offline}Updated {stamp}", offline + stamp):
            if right and d.textlength(right, font=font(15)) <= room:
                break
        d.text((w - 12, 18), right, font=font(15), fill=WHITE, anchor="rm")

    def _weather(self, d, data, x0, x1, y1):
        """Now, the parts of the day, then sunrise/sunset and as many coming days as fit."""
        cur, daily, i = data["current"], data["daily"], self._day_index(data)
        label, kind = CODES.get(cur["weather_code"], ("Unknown", "cloudy"))
        night = not cur.get("is_day", 1)
        y = 194
        if self.cfg["art"]:
            # A little landscape behind the block; the figures sit on its ground strip.
            ground = draw_scene(d, kind, night, (x0, 37, x1, y))
            top, plain = 34, ground == WHITE
        else:
            draw_icon(d, kind, x0 + 12, 46, 100, night=night)
            d.line((x0 + 10, y, x1 - 10, y), fill=BLACK)
            top, plain = 40, True
        d.text((x0 + 122, top), f"{round(cur['temperature_2m'])}°", font=font(76, True), fill=BLACK)
        # The white edge keeps the label readable where it crosses the scenery.
        d.text((x0 + 126, top + 87), label, font=font(21 if x1 - x0 >= 400 else 18, True),
               fill=KIND_COLOUR[kind],
               stroke_width=2, stroke_fill=WHITE)
        x = x0 + 16
        for name, value, colour in (
                ("High", f"{round(daily['temperature_2m_max'][i])}°", RED),
                ("Low", f"{round(daily['temperature_2m_min'][i])}°", BLUE),
                ("Rain", f"{daily['precipitation_probability_max'][i] or 0}%", BLUE)):
            d.text((x, 166), name, font=font(16), fill=BLACK if plain else WHITE)
            x += d.textlength(name + " ", font=font(16))
            d.text((x, 165), value, font=font(17, True), fill=colour if plain else WHITE)
            x += d.textlength(value, font=font(17, True)) + 16

        # Parts of the day
        parts = self._parts(data)
        col = (x1 - x0 - 12) / max(len(parts), 1)
        small = col < 90
        for n, p in enumerate(parts):
            cx = x0 + 6 + col * n + col / 2
            d.text((cx, y + 8), p["label"], font=font(12 if small else 14, True), fill=BLACK,
                   anchor="ma")
            if p["kind"]:
                draw_icon(d, p["kind"], cx - 27, y + 26, 54, night=p["night"])
            temps = f"{p['lo']}°" if p["lo"] == p["hi"] else f"{p['lo']}-{p['hi']}°"
            d.text((cx, y + 84), temps, font=font(15 if small else 17, True), fill=BLACK,
                   anchor="ma")
            if p["pop"]:
                d.text((cx, y + 106), f"{p['pop']}%", font=font(14), fill=BLUE, anchor="ma")
            if n:
                d.line((cx - col / 2, y + 10, cx - col / 2, y + 120), fill=BLACK)
        y += 130
        d.line((x0 + 10, y, x1 - 10, y), fill=BLACK)

        sunrise = datetime.fromisoformat(daily["sunrise"][i])
        sunset = datetime.fromisoformat(daily["sunset"][i])
        d.text(((x0 + x1) / 2, y + 8), f"Sunrise {_clock(sunrise)}   Sunset {_clock(sunset)}",
               font=font(15), fill=ORANGE, anchor="ma")
        y += 32

        # Coming days, a row each, as many as fit
        count = min(int((y1 - y) // 44), len(daily["time"]) - 1 - i, 3)
        if count < 1:
            return
        row = min((y1 - y) / count, 56)
        for n in range(1, count + 1):
            j, mid = i + n, y + row * (n - 1) + row / 2
            day = datetime.fromisoformat(daily["time"][j])
            label, k = CODES.get(daily["weather_code"][j], ("", "cloudy"))
            s = min(48, row - 2)
            draw_icon(d, k, x0 + 12, mid - s / 2, s)
            d.text((x0 + 70, mid - 2), "Tomorrow" if n == 1 else day.strftime("%A"),
                   font=font(17, True), fill=BLACK, anchor="ls")
            d.text((x0 + 70, mid + 4), label, font=font(13), fill=KIND_COLOUR[k], anchor="lt")
            pop = daily["precipitation_probability_max"][j]
            if pop:
                d.text((x0 + 78 + d.textlength(label, font=font(13)), mid + 4), f"{pop}%",
                       font=font(13), fill=BLUE, anchor="lt")
            d.text((x1 - 62, mid), f"{round(daily['temperature_2m_max'][j])}°",
                   font=font(20, True), fill=RED, anchor="rm")
            d.text((x1 - 14, mid), f"{round(daily['temperature_2m_min'][j])}°", font=font(17),
                   fill=BLUE, anchor="rm")

    def _events(self, d, events, today, x0, y0, x1, y1):
        if events is None:
            d.text((x0, y0), "Today", font=font(18, True), fill=RED)
            d.line((x0, y0 + 24, x1, y0 + 24), fill=RED)
            d.text((x0, y0 + 34), "Calendar unavailable", font=font(16), fill=BLACK)
            return
        tomorrow = today + timedelta(days=1)
        todays, later = self._events_on(events, today), self._events_on(events, tomorrow)
        head, line = 32, 26

        def height(a, b):
            return head + line * max(len(a), 1) + (8 + head + line * len(b) if b else 0)

        # Short of room: drop what has already finished, then tomorrow.
        if height(todays, later) > y1 - y0:
            now = datetime.now()
            todays = [e for e in todays if e["stop"] > now] or todays[-1:]
        y = y0
        for day, title, colour, evs in ((today, "Today", RED, todays),
                                        (tomorrow, "Tomorrow", BLACK, later)):
            if day == tomorrow and (not evs or y + 8 + head + line > y1):
                break
            if y > y0:
                y += 8
            d.text((x0, y), title, font=font(18, True), fill=colour)
            d.line((x0, y + 24, x1, y + 24), fill=colour)
            y += head
            if not evs:
                d.text((x0, y), "Nothing scheduled", font=font(16), fill=BLACK)
                y += line
            for n, e in enumerate(evs):
                more = len(evs) - n
                if y + line > y1 - (18 if more > 1 else 0):
                    d.text((x1, y1), f"+{more} more", font=font(14, True), fill=BLACK, anchor="rd")
                    return
                d.rectangle((x0, y + 2, x0 + 4, y + 20), fill=e["colour"])
                starts_today = e["start"].date() == day
                when = "All day" if e["all_day"] or not starts_today else _clock(e["start"])
                d.text((x0 + 10, y + 1), when, font=font(15), fill=BLACK)
                text = e["title"]
                last_day = (e["stop"] - timedelta(seconds=1)).date()
                if last_day > day:
                    text += f" (until {last_day.strftime('%a')})"
                d.text((x0 + 94, y), _fit(d, text, font(17, True), x1 - x0 - 94),
                       font=font(17, True), fill=BLACK)
                y += line

    def _no_calendar(self, d, data, x0, y0, x1, y1):
        """No calendar linked: show the next 24 hours instead."""
        now = datetime.fromisoformat(data["current"]["time"])
        bottom = min(y1 - 110, y0 + 240)
        self.weather._chart(d, data["hourly"], now, (x0 + 32, y0 + 24, x1 - 4, bottom))
        d.multiline_text((x0, bottom + 40),
                         "Link a calendar under [calendar] in\nconfig.toml to list today's events here.",
                         font=font(14), fill=BLACK, spacing=5)
