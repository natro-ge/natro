"""What's open, in one place (open_items.py)."""
import time
from datetime import datetime
from types import SimpleNamespace

from conftest import run
from natro_agent import quick
from natro_agent.config import timezone
from natro_agent.jobs import Jobs
from natro_agent.open_items import OpenItems

NOW = datetime(2026, 12, 13, 15, 0, tzinfo=timezone())


class Google:
    def __init__(self, tasks=(), fails=False):
        self.items, self.fails = list(tasks), fails

    async def task_items(self):
        if self.fails:
            raise RuntimeError("signed out")
        return self.items


def jobs_with(*states):
    jobs = Jobs()
    jobs.run = lambda job: None
    for i, state in enumerate(states):
        job = jobs.add(f"Job number {i}")
        job.state = state
        job.finished = 0 if state == "running" else time.time()
    return jobs


def test_everything_grouped_with_a_count_first():
    google = Google([{"id": "1", "title": "Pay rent", "due": "2026-12-10T00:00:00.000Z"},
                     {"id": "2", "title": "Buy milk"},
                     {"id": "3", "title": "Call Nino", "due": "2026-12-15T00:00:00.000Z"}])
    reminders = SimpleNamespace(items=[{"next": "2026-12-13T18:00:00+04:00", "text": "Gym"},
                                       {"next": None, "text": "at a place"}])
    watchers = SimpleNamespace(items=[{"kind": "email", "from": "the bank"}])
    pending = SimpleNamespace(items=[{"text": "close Discord", "device": "PC"}])
    items = OpenItems(google, reminders, jobs_with("running", "interrupted", "done"), watchers, pending,
                      now=lambda: NOW)
    text = run(items.list())
    first, *rest = text.splitlines()
    assert first == ("3 things waiting on you, 1 job running, 2 other open tasks, 1 reminder coming and watching "
                     "for 1 thing.")
    assert rest[0] == "Waiting on you:" and "Pay rent" in rest[1]
    assert any("didn't finish" in line for line in rest) and any("close Discord" in line for line in rest)
    coming = rest[rest.index("Coming up:") + 1:]
    assert "Call Nino" in coming[0] and "Buy milk" in coming[1]  # dated first
    assert "Gym" in text and "an email from the bank" in text and "Job number 2" not in text


def test_nothing_open_and_google_down():
    assert run(OpenItems(now=lambda: NOW).list()) == "Nothing's open: no tasks, reminders, jobs or watches."
    text = run(OpenItems(Google(fails=True), now=lambda: NOW).list())
    assert "Google Tasks couldn't be read" in text


def test_whats_open_is_a_quick_command():
    for said in ["what's open", "OK Natro, what do I have going on?", "what's on my plate", "what's left to do"]:
        assert quick.command(said, in_conversation=True) == ("whats_open", {}), said
    assert quick.command("what's open on my PC", in_conversation=False) is None


def test_a_panel_gets_the_groups_as_items():
    posted = []
    device = SimpleNamespace(post=lambda **message: posted.append(message))
    google = Google([{"id": "1", "title": "Pay rent", "due": "2026-12-10T00:00:00.000Z"}])
    run(OpenItems(google, jobs=jobs_with("running"), now=lambda: NOW)._get(device, {}))
    [message] = posted
    assert message["type"] == "open" and message["summary"].startswith("1 thing waiting on you")
    waiting, working = message["groups"]
    assert waiting == {"title": "Waiting on you", "items": [{"title": "Pay rent", "detail": "Task, due Thu 10 Dec"}]}
    assert working["items"][0]["title"] == "Job number 0" and working["items"][0]["detail"].startswith("Job, ")
