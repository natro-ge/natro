"""His money's events, passed on as heads-ups (finance_events.py)."""
import json
from datetime import datetime

from conftest import run
from natro_agent.config import timezone
from natro_agent.finance_events import FinanceEvents
from natro_agent.tools import ToolError


class Api:
    available = True

    def __init__(self, events=(), cursor=0, missing=False):
        self.events, self.cursor, self.missing, self.asked = list(events), cursor, missing, []

    async def read(self, path, **params):
        self.asked.append(params)
        if self.missing:
            raise ToolError("The finance app refused Natro (404)")
        since = params.get("since")
        if since is None:
            return json.dumps({"events": [], "cursor": self.cursor})
        new = [e for e in self.events if e["id"] > since]
        return json.dumps({"events": new, "cursor": new[-1]["id"] if new else since})


def event(id, kind="large_payment", line="A large payment: 90.00 GEL at WOLT.", text=""):
    return {"id": id, "at": "2026-12-13T15:00:00", "kind": kind, "line": line, "text": text, "transaction_ids": []}


def test_from_now_on_then_each_once(tmp_path):
    shown = []
    api = Api([event(1), event(2, "weekly", "This week's money summary.", "Spent 310.00 GEL")], cursor=2)
    events = FinanceEvents(api, tmp_path / "cursor.json", lambda alert: shown.append(alert) or True)
    assert run(events.check()) == 0 and shown == []  # no backlog on the first run
    api.events.append(event(3, "budget_80", "Food delivery is at 90% of its budget."))
    assert run(events.check()) == 1
    assert run(events.check()) == 0  # not twice
    [alert] = shown
    assert alert["private"] and alert["kind"] == "money" and not alert["urgent"]
    assert alert["text"] == "Food delivery is at 90% of its budget."
    # A restart keeps the cursor.
    api.events.append(event(4, "weekly", "This week's money summary.", "Spent 310.00 GEL"))
    again = FinanceEvents(api, tmp_path / "cursor.json", lambda alert: shown.append(alert) or True)
    assert run(again.check()) == 1 and shown[-1]["text"] == "This week's money summary.\nSpent 310.00 GEL"


def test_one_no_device_shows_waits(tmp_path):
    (tmp_path / "cursor.json").write_text('{"cursor": 0}')
    api = Api([event(1), event(2)])
    online = []
    events = FinanceEvents(api, tmp_path / "cursor.json", lambda alert: bool(online))
    assert run(events.check()) == 0
    online.append("phone")
    assert run(events.check()) == 2


def test_quiet_hours_and_an_older_finance(tmp_path, monkeypatch):
    monkeypatch.setenv("NATRO_QUIET_HOURS", "23:00-08:00")
    night = datetime(2026, 12, 13, 2, 0, tzinfo=timezone())
    api = Api()
    events = FinanceEvents(api, tmp_path / "cursor.json", lambda alert: True, now=lambda: night)
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
        if len(slept) == 2:
            raise SystemExit

    monkeypatch.setattr("natro_agent.finance_events.asyncio.sleep", sleep)
    try:
        run(events.run())
    except SystemExit:
        pass
    assert api.asked == []  # nothing asked at night
    events.now = lambda: night.replace(hour=10)
    api.missing = True
    slept.clear()
    try:
        run(events.run())
    except SystemExit:
        pass
    assert slept[0] == 600  # asked again in 10 minutes
