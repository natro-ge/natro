"""What happened to his money, told as it happens: Finance Planner's events (its docs/CONNECT.md, /events), shown on
his devices as heads-ups. Finance decides what's worth telling (a large payment, salary, a budget at 80%, a bill due,
the weekly summary); this only passes each one on, once.

The cursor (the last event shown) is kept on disk, so a restart neither repeats nor loses one; the first run starts
from now, with no backlog. Nothing is polled in quiet hours: what happens then waits for the morning. An event no
device could show waits too. They're private: on a locked phone the notification says only "A money notice", and
none of it goes into her memory or the log. A Finance without /events yet (404) is asked again every 10 minutes."""
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path

from natro_agent import log, quiet
from natro_agent.config import timezone
from natro_agent.tools import ToolError

POLL_SECONDS = 60
NOT_YET_SECONDS = 600  # an older Finance without /events, or one that's down
MOST_CHARS = 1500  # a summary's text, as a heads-up shows it


class FinanceEvents:
    """api: finance.FinanceAPI. path: where the cursor is kept. alert: delivery.Delivery.alert."""

    def __init__(self, api, path, alert, now=None):
        self.api = api
        self.path = Path(path)
        self.alert = alert
        self.now = now or (lambda: datetime.now(timezone()))

    def _cursor(self):
        try:
            return int(json.loads(self.path.read_text(encoding="utf-8"))["cursor"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _keep(self, cursor):
        self.path.write_text(json.dumps({"cursor": cursor}), encoding="utf-8")

    async def check(self):
        """Show what's new; returns how many were shown."""
        cursor = self._cursor()
        if cursor is None:
            self._keep(json.loads(await self.api.read("/events"))["cursor"])  # from now on
            return 0
        answer = json.loads(await self.api.read("/events", since=cursor))
        shown = 0
        for event in answer.get("events", []):
            text = event["line"]
            if event.get("text"):
                text += "\n" + event["text"][:MOST_CHARS]
            now = int(time.time() * 1000)
            if not self.alert({"id": f"fe{event['id']}", "kind": "money", "text": text, "urgent": False, "due": now,
                               "until": now + 12 * 3600 * 1000, "private": True}):
                break  # no device to show it: it waits
            cursor = event["id"]
            shown += 1
            log.write("finance", event="shown", what=event["kind"], id=event["id"])
        else:
            cursor = answer.get("cursor", cursor)
        self._keep(cursor)
        return shown

    async def run(self):
        if not self.api.available:
            return
        while True:
            wait = POLL_SECONDS
            if quiet.until(self.now()) is None:
                try:
                    await self.check()
                except (ToolError, ValueError, KeyError) as e:
                    log.write("finance", event="events_failed", error=str(e)[:200])
                    wait = NOT_YET_SECONDS
            await asyncio.sleep(wait)
