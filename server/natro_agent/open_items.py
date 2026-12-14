"""What's open, in one place: "what's open?", "what do I have going on?".

Nothing new is kept: his to-dos stay in Google Tasks, and the rest stays where it lives (reminders.py, jobs.py,
watchers.py, pending.py). whats_open reads them all and groups them:

- Waiting on you: tasks past their day, jobs a restart cut short, requests kept for an offline device.
- Working: background jobs and routines' runs going now.
- Coming up: his other open tasks, and the next reminders.
- Watching: what the watchers look out for.

Its first line counts them, and is the spoken reply when that's all he asked (final); the groups follow for the
screen. It reads only, so it never asks first (guard.READS).
"""
import time
from datetime import datetime

from natro_agent.config import timezone
from natro_agent.google_tools import task_due
from natro_agent.jobs import short
from natro_agent.reminders import when_words
from natro_agent.tools import Tool
from natro_agent.watchers import describe as watcher_words

MOST = 8  # lines a group shows
RECENT_HOURS = 24  # interrupted jobs that long ago still wait on him


def count(number, one, many=None):
    return f"{number} {one if number == 1 else many or one + 's'}"


class OpenItems:
    """Each source may be None (not set up): google (google_tools.Google), reminders, jobs, watchers, pending."""

    def __init__(self, google=None, reminders=None, jobs=None, watchers=None, pending=None, now=None):
        self.google = google
        self.reminders = reminders
        self.jobs = jobs
        self.watchers = watchers
        self.pending = pending
        self.now = now or (lambda: datetime.now(timezone()))

    def tools(self):
        return [Tool("whats_open",
                     "Everything he has open, in one place: tasks past their day, jobs and routines running or cut "
                     "short, requests waiting for a device, his open tasks, the next reminders and what you're "
                     "watching for. For \"what's open?\", \"what do I have going on?\", \"what's on my plate?\". "
                     "Its first line is the answer to say; the groups are for the screen.",
                     {"type": "object", "properties": {}}, self.list, "natro", final=True)]

    def messages(self):
        return {"open_get": self._get}

    async def _get(self, device, data):
        """A device's "What's open" panel asks; it gets the groups as items to show."""
        found = await self.gather()
        device.post(type="open", summary=found["summary"], notes=found["notes"],
                    groups=[{"title": title, "items": [{"title": item["title"], "detail": item["detail"]}
                                                       for item in group]}
                            for title, group in found["groups"]])

    async def list(self, args=None):
        found = await self.gather()
        lines = [found["summary"]]
        for title, group in found["groups"]:
            lines.append(f"{title}:")
            lines += [f"- {item['line']}" for item in group[:MOST]]
            if len(group) > MOST:
                lines.append(f"- and {len(group) - MOST} more")
        return "\n".join(lines + found["notes"])

    async def gather(self):
        """{summary, groups: [(title, [{line, title, detail}])], notes}: line is how her reply words an item,
        title and detail how a panel shows it."""
        now = self.now()
        waiting, working, coming, watching, notes = [], [], [], [], []

        def item(line, title, detail):
            return {"line": line, "title": title, "detail": detail}

        tasks = []
        if self.google is not None:
            try:
                tasks = await self.google.task_items()
            except Exception as e:  # the rest still answers
                notes.append(f"(Google Tasks couldn't be read: {short(str(e), 80)})")
        late = [task for task in tasks if task_due(task) and task_due(task) < now.date()]
        for task in sorted(late, key=task_due):
            title = task.get("title", "")
            waiting.append(item(f"task \"{title}\", due {task_due(task):%a %d %b}", title,
                                f"Task, due {task_due(task):%a %d %b}"))
        rest = [task for task in tasks if task not in late]
        rest.sort(key=lambda task: (task_due(task) is None, task_due(task) or now.date()))
        for task in rest:
            title = task.get("title", "")
            due = f", due {task_due(task):%a %d %b}" if task_due(task) else ""
            coming.append(item(f"task \"{title}\"{due}", title, f"Task{due}"))

        if self.jobs is not None:
            oldest = time.time() - RECENT_HOURS * 3600
            for job in self.jobs.items:
                title = job.title if job.routine else short(job.task, 80)
                name = f"the routine \"{title}\"" if job.routine else f"\"{title}\""
                kind = "Routine" if job.routine else "Job"
                if job.state == "running":
                    doing = f", now: {job.step}" if job.step else ""
                    working.append(item(f"{name} ({job.id}, {job.minutes()} min so far{doing})", title,
                                        f"{kind}, {job.minutes()} min so far{doing}"))
                elif job.state == "interrupted" and job.finished >= oldest:
                    waiting.append(item(f"{name} didn't finish: Natro was restarted ({job.id})", title,
                                        f"{kind} cut short by a restart: ask again"))

        if self.pending is not None:
            for kept in self.pending.items:
                text = short(kept["text"], 80)
                waiting.append(item(f"\"{text}\", kept for the {kept['device']} until it's back", text,
                                    f"Kept for the {kept['device']} until it's back"))

        reminders = 0
        if self.reminders is not None:
            due = sorted((kept for kept in self.reminders.items if kept.get("next")), key=lambda kept: kept["next"])
            reminders = len(due)
            for kept in due:
                when = when_words(datetime.fromisoformat(kept["next"]), now)
                coming.append(item(f"reminder {when}: \"{kept['text']}\"", kept["text"], f"Reminder, {when}"))

        if self.watchers is not None:
            for kept in self.watchers.items:
                words = watcher_words(kept)
                watching.append(item(words, words[:1].upper() + words[1:], ""))

        summary = []
        if waiting:
            summary.append(f"{count(len(waiting), 'thing')} waiting on you")
        if working:
            summary.append(f"{count(len(working), 'job')} running")
        if rest:
            summary.append(f"{count(len(rest), 'other open task')}")
        if reminders:
            summary.append(f"{count(reminders, 'reminder')} coming")
        if watching:
            summary.append(f"watching for {count(len(watching), 'thing')}")
        if not summary:
            first = "Nothing's open: no tasks, reminders, jobs or watches."
        else:
            first = (", ".join(summary[:-1]) + " and " + summary[-1] if len(summary) > 1 else summary[0]
                     ).capitalize() + "."
        groups = [(title, group) for title, group in (("Waiting on you", waiting), ("Working", working),
                                                      ("Coming up", coming), ("Watching", watching)) if group]
        return {"summary": first, "groups": groups, "notes": notes}
