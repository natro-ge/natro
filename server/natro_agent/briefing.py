"""The briefing: his day in one tool call, when he asks ("brief me", "what's my day like?").

briefing gathers at once: the weather where he lives (weather.py), what's left in his calendar today and
what's on tomorrow, tasks overdue or due today or tomorrow, and reminders still to come today. A part that
fails says so and the rest still come. Natro words it (NATRO.md, "Your briefing"). Personal: Claude only.

No email (his call, 2026-12-10): he reads it himself; gmail_search is there when he asks.
"""
import asyncio
from datetime import datetime, time, timedelta

from natro_agent import log
from natro_agent.config import timezone
from natro_agent.google_tools import task_due
from natro_agent.tools import Tool

MOST_TASKS = 15
MOST_REMINDERS = 10


class Briefing:
    """google: a google_tools.Google (None: not signed in). weather: a weather.Weather.
    reminders: a reminders.Reminders (None: no reminders, as in the typed chat). leaving: async (now) -> when to leave
    for today's first meeting at a place, in a line (watchers.Watchers's first_leaving; None: not said)."""

    def __init__(self, google=None, weather=None, reminders=None, leaving=None):
        self.google = google
        self.weather = weather
        self.reminders = reminders
        self.leaving = leaving
        self.now = lambda: datetime.now(timezone())

    def tools(self):
        return [Tool(
            "briefing",
            "His briefing, all at once: the weather where he lives, his calendar for the rest of today and "
            "tomorrow, tasks overdue or due today or tomorrow, and reminders still to come today. For \"brief me\", \"what's my day like?\", \"what's "
            "on today?\".",
            {"type": "object", "properties": {}}, self.run, "natro")]

    async def run(self, args=None):
        now = self.now()
        parts = await asyncio.gather(self._weather(), self._calendar(now), self._tasks(now), self._reminders(now),
                                     return_exceptions=True)
        lines = [f"Briefing for {now:%A %d %B}, {now:%H:%M}."]
        for title, part in zip(("Weather", "Calendar", "Tasks", "Reminders"), parts):
            if isinstance(part, BaseException):
                log.write("error", step="briefing", part=title, error=repr(part))
                part = f"{title}: couldn't get it ({part})."
            lines.append(part)
        return "\n\n".join(line for line in lines if line)

    # The parts

    async def _weather(self):
        if not self.weather:
            return ""
        return f"Weather:\n{await self.weather.report(days=2)}"

    async def _calendar(self, now):
        if not self.google:
            return "Calendar and tasks: Google isn't signed in."
        tomorrow = now.date() + timedelta(days=1)
        rest, next_day = await asyncio.gather(
            self.google.events(start=now.isoformat(timespec="minutes"),
                               end=datetime.combine(now.date(), time(23, 59), tzinfo=now.tzinfo).isoformat()),
            self.google.events(start=tomorrow.isoformat()))
        rest = "Nothing more today." if rest == "No events then." else rest
        next_day = "Nothing." if next_day == "No events then." else next_day
        try:
            leave = await self.leaving(now) if self.leaving else ""
        except Exception as e:  # the calendar is worth having without it
            log.write("error", step="briefing", part="leaving", error=repr(e))
            leave = ""
        leave = f"\n{leave}" if leave else ""
        return f"Calendar, the rest of today:\n{rest}{leave}\nCalendar, tomorrow:\n{next_day}"

    async def _tasks(self, now):
        if not self.google:
            return ""
        today, tomorrow = now.date(), now.date() + timedelta(days=1)
        groups = {"Overdue": [], "Due today": [], "Due tomorrow": []}
        others = 0
        for task in await self.google.task_items():
            due = task_due(task)
            if due is None or due > tomorrow:
                others += 1
                continue
            group = "Overdue" if due < today else "Due today" if due == today else "Due tomorrow"
            when = f" (was due {due:%a %d %b})" if group == "Overdue" else ""
            groups[group].append(f"- {task.get('title', '(no title)')}{when}")
        lines = []
        for group, found in groups.items():
            if found:
                lines += [f"{group}:", *found[:MOST_TASKS]]
                if len(found) > MOST_TASKS:
                    lines.append(f"- and {len(found) - MOST_TASKS} more")
        if not lines:
            lines.append("Nothing due today or tomorrow, nothing overdue.")
        lines.append(f"Other open tasks (no date, or due later): {others}.")
        return "Tasks:\n" + "\n".join(lines)

    async def _reminders(self, now):
        if not self.reminders:
            return ""
        end = datetime.combine(now.date(), time(23, 59, 59), tzinfo=now.tzinfo)
        timed, on_return = self.reminders.coming(end)
        lines = [f"- {moment:%H:%M}: \"{text}\"" for moment, text in timed[:MOST_REMINDERS]]
        if len(timed) > MOST_REMINDERS:
            lines.append(f"- and {len(timed) - MOST_REMINDERS} more today")
        lines += [f"- When his {device} is back: \"{text}\"" for device, text in on_return]
        return "Reminders still to come today:\n" + ("\n".join(lines) or "None.")
