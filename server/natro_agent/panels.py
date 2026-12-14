"""The panels beside the PC's chat besides "What's open" (open_items.py): his money and his training, at a glance.

Each is read when the chat opens, straight from where it lives, with no model call: Money from Finance Planner's
connector (/position: finance.py), Gym from GymLog on his phone (fitness.py; the phone has to be online). A device
asks with {"type": "panel_get", "name": "money" | "gym"} and gets {"type": "panel", "name", "title", "summary",
"groups": [{"title", "items": [{"title", "detail", "alert"}]}], "link"}; alert marks what needs him (a budget over,
a late salary). Money goes only to the PC (a phone may be locked) and isn't logged; Gym isn't private (his call,
2026-12-10).

Gym comes from the copy of GymLog kept here (gym_copy.py) once there is one, so it shows with the phone away, and
carries "heat": the muscle heat map's data (gym_heat.py), which the PC draws as a body. Without a copy it's read
from the phone as before.
"""
import json
from datetime import datetime, timedelta

from natro_agent import log
from natro_agent.config import timezone
from natro_agent.fitness import date_words
from natro_agent.gym_heat import heat, since_words
from natro_agent.tools import ToolError

MOST = 4  # items a group shows
SOON_DAYS = 7  # what's coming up, on the Money panel


def gel(value):
    """"1234.50" as 1,235 ₾."""
    try:
        return f"{float(value):,.0f} ₾"
    except (TypeError, ValueError):
        return "?"


class Panels:
    """finance_api: finance.FinanceAPI (None or unavailable: no Money). fitness: fitness.Fitness (None: no Gym)."""

    def __init__(self, finance_api=None, fitness=None, now=None, gym_copy=None):
        self.finance_api = finance_api if finance_api is not None and finance_api.available else None
        self.fitness = fitness
        self.gym_copy = gym_copy
        self.now = now or (lambda: datetime.now(timezone()))

    def messages(self):
        return {"panel_get": self._get}

    async def _get(self, device, data):
        name = str(data.get("name") or "")
        try:
            if name == "money" and self.finance_api and device.name == "pc":
                panel = self.money(json.loads(await self.finance_api.read("/position")))
            elif name == "gym" and self.gym_copy and self.gym_copy.copy:
                panel = self.gym_heat(self.gym_copy.copy)
            elif name == "gym" and self.fitness:
                panel = await self.gym()
            else:
                return device.post(type="panel", name=name, title="", summary="", groups=[], off=True)
        except (ToolError, ValueError, KeyError, TypeError) as e:
            log.write("panel", name=name, error=str(e)[:200])
            title = {"money": "Money", "gym": "Gym"}.get(name, name)
            panel = {"title": title, "summary": str(e)[:160] if isinstance(e, ToolError) else "Couldn't read it.",
                     "groups": []}
        device.post(type="panel", name=name, **panel)

    @staticmethod
    def money(position, today=None):
        """The Money panel, kept small: what he's spent this month, and what's close (within SOON_DAYS): bills and
        subscriptions due, and his salary."""
        today = today or datetime.now(timezone()).date()
        month = position.get("this_month") or {}
        soon = []
        salary = position.get("salary") or {}
        days = salary.get("days_until")
        if salary.get("late"):
            soon.append({"title": "Salary", "detail": f"late; usually {gel(salary.get('typical_gel'))}", "alert": True})
        elif isinstance(days, int) and 0 <= days <= SOON_DAYS:
            soon.append({"title": "Salary", "detail": f"{'today' if days == 0 else f'in {days} days'}, "
                                                      f"about {gel(salary.get('typical_gel'))}"})
        for bill in (position.get("until_pay") or {}).get("bills") or []:
            try:
                due = datetime.fromisoformat(bill.get("date", "")[:10]).date()
            except ValueError:
                continue
            if bill.get("late") or (due - today).days <= SOON_DAYS:
                soon.append({"title": bill.get("name", "A bill"),
                             "detail": f"{date_words(bill.get('date', ''))}, {gel(bill.get('gel'))}",
                             "alert": bool(bill.get("late"))})
        return {"title": "Money", "summary": f"Spent {gel(month.get('spent_gel'))} this month",
                "groups": [{"title": "Coming up", "items": soon[:MOST]}] if soon else [],
                "link": "natrofinance://overview"}

    def gym_heat(self, copy):
        """The Gym panel from the kept copy: the heat map, what to look out for, and the last 7 days in a line."""
        now = self.now()
        data = heat(copy, now)
        old = since_words(copy.get("kept_at"), now)
        summary = data["week"] + (f" ({old})" if old else "")
        groups = [{"title": "Look out for", "items": [{"title": x["title"], "detail": x["detail"]}
                                                      for x in data["lookout"]]}] if data["lookout"] else []
        return {"title": "Gym", "summary": summary, "groups": groups, "heat": data}

    async def gym(self):
        """The Gym panel: this week's sessions, what isn't recovered, lifts going up."""
        today = self.now().date()
        monday = today - timedelta(days=today.weekday())
        history = json.loads(await self.fitness.call("history", {"from": monday.isoformat(),
                                                                  "to": today.isoformat(), "limit": 10}))
        summary = json.loads(await self.fitness.call("summary", {"weeks": 4}))
        sessions = []
        for s in sorted(history.get("sessions", []), key=lambda s: s.get("started", "")):
            working = [x for x in s.get("sets", []) if not x.get("warmup")]
            if working:
                sessions.append({"title": f"{date_words(s.get('started', ''))} {s.get('split', '')}".strip(),
                                 "detail": f"{len(working)} working sets, {s.get('minutes', 0)} min"})
        planned = summary.get("profile", {}).get("days_per_week")
        groups = [{"title": "This week", "items": sessions}] if sessions else []
        tired = [m for m in summary.get("muscles", []) if m.get("recovery") not in (None, "ready")]
        if tired:
            groups.append({"title": "Recovering", "items": [
                {"title": m.get("label", "?"), "detail": str(m.get("recovery"))} for m in tired[:MOST]]})
        up = sorted((x for x in summary.get("lifts", []) if x.get("sessions", 0) >= 2 and x.get("change_pct", 0) >= 2.5),
                    key=lambda x: -x["change_pct"])
        if up:
            groups.append({"title": "Going up (4 weeks)", "items": [
                {"title": x.get("exercise", "?"), "detail": f"{x['change_pct']:+g}% estimated 1RM"} for x in up[:MOST]]})
        done = f"{len(sessions)} of {planned}" if planned else str(len(sessions))
        return {"title": "Gym", "summary": f"{done} sessions this week", "groups": groups}
