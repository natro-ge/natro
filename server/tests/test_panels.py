"""The Money and Gym panels beside the PC's chat (panels.py)."""
import json
from datetime import datetime

from conftest import run
from natro_agent.config import timezone
from natro_agent.panels import Panels
from natro_agent.tools import ToolError

POSITION = {
    "spendable_gel": "1234.50",
    "this_month": {"day": 13, "days_in_month": 31, "spent_gel": "900.00", "typical_month_gel": "2100.00",
                   "income_gel": "3000.00"},
    "salary": {"days_until": 18, "late": False, "typical_gel": "3000.00"},
    "until_pay": {"bills": [{"name": "Internet", "date": "2026-12-20", "gel": "45.00", "late": False}],
                  "free_after_gel": "400.00"},
    "budgets_near_or_over": [{"name": "Food delivery", "percent": 104, "spent_gel": "312.00", "limit_gel": "300.00"}],
}


class Api:
    available = True

    async def read(self, path, **params):
        if path != "/position":
            raise ToolError("no")
        return json.dumps(POSITION)


class Device:
    def __init__(self, name="pc"):
        self.name, self.posted = name, []

    def post(self, **message):
        self.posted.append(message)


class Gym:
    async def call(self, op, args=None):
        if op == "history":
            return json.dumps({"sessions": [
                {"started": "2026-12-08T19:05", "split": "Push", "minutes": 62,
                 "sets": [{"warmup": True}] + [{}] * 18}]})
        return json.dumps({"profile": {"days_per_week": 4}, "muscles": [{"label": "Chest", "recovery": "sore"}],
                           "lifts": [{"exercise": "Bench press", "sessions": 3, "change_pct": 4}]})


def test_money_is_this_months_spending_and_whats_close():
    pc = Device()
    panels = Panels(Api())
    panels_money = Panels.money
    Panels.money = staticmethod(lambda position: panels_money(position, today=datetime(2026, 12, 14).date()))
    try:
        run(panels._get(pc, {"name": "money"}))
    finally:
        Panels.money = staticmethod(panels_money)
    [panel] = pc.posted
    assert panel["title"] == "Money" and panel["summary"] == "Spent 900 ₾ this month"
    [group] = panel["groups"]
    assert group["items"] == [{"title": "Internet", "detail": "Sun 20 Dec, 45 ₾", "alert": False}]  # salary's 18 days off
    phone = Device("phone")
    run(Panels(Api())._get(phone, {"name": "money"}))
    assert phone.posted[0].get("off")  # never to the phone


def test_gym_this_week():
    pc = Device()
    run(Panels(None, Gym(), now=lambda: datetime(2026, 12, 13, 12, tzinfo=timezone()))._get(pc, {"name": "gym"}))
    [panel] = pc.posted
    assert panel["summary"] == "1 of 4 sessions this week"
    groups = {g["title"]: g["items"] for g in panel["groups"]}
    assert groups["This week"] == [{"title": "Tue 08 Dec Push", "detail": "18 working sets, 62 min"}]
    assert groups["Recovering"][0]["title"] == "Chest" and groups["Going up (4 weeks)"][0]["title"] == "Bench press"
