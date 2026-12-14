"""A copy of GymLog's workout log on this server, for the PC's Gym panel and its heat map (gym_heat.py), so they work
while his phone is off or away. The phone stays the source of truth: every change still goes through it (fitness.py).

The copy follows the phone: GymLog tells Natro's phone app after each burst of changes (a set logged, an edit; its
connect/Changes.kt), which passes {"type": "gym_changed"} on; and whenever the phone connects, in case it changed
while offline. Each time this asks GymLog's connector for "export" with the fingerprint of the copy it has: an
unchanged log answers {"same": true} and nothing is sent. The copy is compact (sessions and sets as rows, each
exercise's muscle credit, his targets; well under 1 MB for years of training) and kept in gym/gymlog.json, which
the nightly backup takes with the rest.
"""
import asyncio
import json
import os
from datetime import datetime

from natro_agent import log
from natro_agent.config import timezone
from natro_agent.fitness import PHONE
from natro_agent.tools import ToolError

CONNECT_DELAY = 5  # seconds after the phone connects, so its tools are in place first


class GymCopy:
    """fitness: fitness.Fitness, which reaches GymLog through the phone. path: where the copy is kept."""

    def __init__(self, fitness, path, now=None):
        self.fitness = fitness
        self.path = path
        self.now = now or (lambda: datetime.now(timezone()))
        self.copy = self._read()
        self._lock = asyncio.Lock()
        self._again = False

    def _read(self):
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def messages(self):
        return {"gym_changed": self._changed}

    def connected(self, device):
        if device.name == PHONE:
            asyncio.get_running_loop().create_task(self.refresh(delay=CONNECT_DELAY))

    def _changed(self, device, data):
        if device.name == PHONE:
            asyncio.get_running_loop().create_task(self.refresh())

    async def refresh(self, delay=0):
        """Asks GymLog for what changed since the copy, and keeps it. One at a time: a change while one runs makes
        one more after it."""
        if delay:
            await asyncio.sleep(delay)
        if self._lock.locked():
            self._again = True
            return
        async with self._lock:
            while True:
                self._again = False
                await self._refresh_once()
                if not self._again:
                    return

    async def _refresh_once(self):
        known = (self.copy or {}).get("fingerprint", "")
        try:
            answer = json.loads(await self.fitness.call("export", {"known": known}))
        except (ToolError, ValueError) as e:
            log.write("gym_copy", error=str(e)[:200])
            return
        if answer.get("same"):
            return
        if not isinstance(answer.get("sets"), list) or not isinstance(answer.get("sessions"), list):
            log.write("gym_copy", error="the export had no sessions or sets")
            return
        answer["kept_at"] = self.now().isoformat(timespec="seconds")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(answer, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, self.path)
        self.copy = answer
        log.write("gym_copy", sessions=len(answer["sessions"]), sets=len(answer["sets"]),
                  bytes=self.path.stat().st_size)
