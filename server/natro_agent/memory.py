"""What Natro remembers about her owner: plain Markdown files in memory/, editable by hand.

    memory/told.md      things the owner asked her to remember
    memory/learned.md   preferences she noticed herself (she says so when she saves one)
    memory/talked.md    what they've talked through, so it doesn't come back as news (kept TALKED_DAYS)

One fact per line: "- Tuxa's sister is Nino. (2026-10-05)". Lines that don't
start with "- " are ignored, so headings and notes can be added by hand.
Everything remembered is in Claude's instructions for each new conversation.
"""
import os
import re
from datetime import date, timedelta

from natro_agent.tools import Tool, ToolError

KINDS = {
    "told": "Things your owner asked you to remember",
    "learned": "Preferences you noticed yourself",
    "talked": "Already talked through with him: don't bring these up as news",
}
# How long a talked-through line is kept: past it, the check-up drops it and her instructions leave it out.
TALKED_DAYS = 30
# A fact older than this is one the check-up asks about.
STALE_DAYS = 180
_DATED = re.compile(r"^(.*) \((\d{4}-\d{2}-\d{2})\)$")


def dated(fact):
    """A fact's words and the day it was saved (None if it has none, as for a line added by hand)."""
    if match := _DATED.match(fact):
        try:
            return match[1], date.fromisoformat(match[2])
        except ValueError:
            pass
    return fact, None


def _words(text):
    return {word for word in re.findall(r"\w+", text.casefold()) if len(word) > 2}


class Memory:
    """folder: where the files are. places: a places.Places, whose places her instructions list too (None: none)."""

    def __init__(self, folder, places=None):
        self.folder = folder
        self.places = places

    def _path(self, kind):
        return self.folder / f"{kind}.md"

    def facts(self, kind):
        path = self._path(kind)
        if not path.exists():
            return []
        lines = path.read_text(encoding="utf-8").splitlines()
        return [line[2:].strip() for line in lines if line.startswith("- ") and line[2:].strip()]

    def prompt_section(self):
        """What Natro remembers, for her instructions."""
        parts = []
        for kind, title in KINDS.items():
            if facts := self.facts(kind) if kind != "talked" else self.talked():
                parts.append(f"{title}:\n" + "\n".join(f"- {fact}" for fact in facts))
        if self.places and (lines := self.places.prompt_lines()):
            parts.append("His places, which the travel tools know by these names:\n"
                         + "\n".join(f"- {line}" for line in lines))
        return "\n\n".join(parts) or "Nothing yet."

    def talked(self, today=None):
        """The talked-through lines of the last TALKED_DAYS."""
        since = (today or date.today()) - timedelta(days=TALKED_DAYS)
        return [fact for fact in self.facts("talked") if (dated(fact)[1] or since) >= since]

    def checkup(self, today=None):
        """What she remembers, gone over for him: each fact's age, the old ones, those that look doubled; and the
        talked-through lines past TALKED_DAYS, dropped. Text, for her to go through with him."""
        today = today or date.today()
        old_talk = [fact for fact in self.facts("talked") if fact not in self.talked(today)]
        for fact in old_talk:
            self._drop("talked", fact)
        facts = [(kind, fact) for kind in ("told", "learned") for fact in self.facts(kind)]
        if not facts:
            return "Nothing remembered yet."
        lines, stale = [], 0
        for kind, fact in facts:
            words, day = dated(fact)
            age = (today - day).days if day else None
            if age is not None and age >= STALE_DAYS:
                stale += 1
            when = f"{age // 30} months ago" if age and age >= 60 else f"{age} days ago" if age is not None else "undated"
            lines.append(f"- [{kind}, {when}{', old' if age and age >= STALE_DAYS else ''}] {words}")
        doubled = []
        for i, (_, first) in enumerate(facts):
            for _, second in facts[i + 1:]:
                a, b = _words(dated(first)[0]), _words(dated(second)[0])
                if a and b and len(a & b) / len(a | b) >= 0.6:
                    doubled.append(f"- \"{dated(first)[0]}\" and \"{dated(second)[0]}\"")
        out = [f"{len(facts)} facts remembered, {stale} older than {STALE_DAYS // 30} months:", *lines]
        if doubled:
            out += ["", "These look like the same fact twice:", *doubled]
        out += ["", "Go through it with him: ask about the old ones and any that contradict each other or what you "
                    "know now, a few at a time; forget only on his yes."]
        if old_talk:
            out.append(f"({len(old_talk)} talked-through lines older than {TALKED_DAYS} days were dropped.)")
        return "\n".join(out)

    def checkup_line(self, today=None):
        """One line for the monthly heads-up, or None when there's nothing worth a look."""
        today = today or date.today()
        facts = [fact for kind in ("told", "learned") for fact in self.facts(kind)]
        stale = sum(1 for fact in facts if (day := dated(fact)[1]) and (today - day).days >= STALE_DAYS)
        if stale == 0:
            return None
        return (f"Memory check-up: {stale} of the {len(facts)} things I remember about you are over "
                f"{STALE_DAYS // 30} months old. Say \"memory check-up\" to go through them.")

    def _drop(self, kind, fact):
        path = self._path(kind)
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        self._write(path, "".join(line for line in lines if not (line.startswith("- ") and line[2:].strip() == fact)))

    def remember(self, fact, kind="told"):
        fact = " ".join(fact.split())
        if kind not in KINDS:
            raise ToolError(f"kind must be one of: {', '.join(KINDS)}")
        if not fact:
            raise ToolError("Nothing to remember: the fact is empty.")
        if any(fact.casefold() == saved.rsplit(" (", 1)[0].casefold() for saved in self.facts(kind)):
            return "Already remembered."
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self._path(kind)
        text = path.read_text(encoding="utf-8") if path.exists() else f"# {KINDS[kind]}\n\n"
        if not text.endswith("\n"):
            text += "\n"
        self._write(path, f"{text}- {fact} ({date.today():%Y-%m-%d})\n")
        return "Remembered."

    def forget(self, text):
        """Remove the one fact containing text (in either file)."""
        wanted = text.casefold().strip()
        if not wanted:
            raise ToolError("Say which fact to forget.")
        matches = [(kind, fact) for kind in KINDS for fact in self.facts(kind) if wanted in fact.casefold()]
        if not matches:
            raise ToolError(f"Nothing remembered contains {text!r}.")
        if len(matches) > 1:
            listed = "; ".join(fact for _, fact in matches)
            raise ToolError(f"More than one fact matches, be more specific: {listed}")
        kind, fact = matches[0]
        self._drop(kind, fact)
        return f"Forgot: {fact}"

    @staticmethod
    def _write(path, text):
        # Write a new file and swap it in, so Syncthing or an editor never sees half a file.
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)

    def tools(self):
        async def remember(args):
            return self.remember(args.get("fact", ""), args.get("kind", "told"))

        async def forget(args):
            return self.forget(args.get("text", ""))

        return [
            Tool(name="remember",
                 description=("Save a lasting fact about your owner or his preferences. kind \"told\" when he asks "
                              "you to remember something; \"learned\" when you noticed a preference yourself "
                              "(then tell him briefly that you'll remember it); \"talked\" for something you've "
                              "now talked through that would otherwise come back as news (a heads-up he's dealt "
                              "with, a plan he's settled), kept a month."),
                 input_schema={"type": "object", "properties": {
                     "fact": {"type": "string", "description": "One short sentence, about him by name."},
                     "kind": {"type": "string", "enum": list(KINDS)}},
                     "required": ["fact", "kind"]},
                 run=remember, source="natro"),
            Tool(name="forget",
                 description="Forget one remembered fact, when your owner asks you to.",
                 input_schema={"type": "object", "properties": {
                     "text": {"type": "string", "description": "Part of the fact, enough to match only it."}},
                     "required": ["text"]},
                 run=forget, source="natro", confirm=True),
            Tool(name="memory_checkup",
                 description=("Go over what you remember about him: each fact with its age, the old ones, and those "
                              "that look doubled. For \"memory check-up\", \"what do you know about me?\", or when "
                              "something he says contradicts what you remember. Then ask him about them, a few at a "
                              "time, and forget only on his yes."),
                 input_schema={"type": "object", "properties": {}},
                 run=lambda args: _now(self.checkup()), source="natro"),
        ]


async def _now(value):
    return value


async def monthly_checkup(memory, tell, path, now, sleep=None):
    """On the 1st, from 10:00 and outside quiet hours, a heads-up when old facts are worth a look (no model call:
    he says "memory check-up" if he wants one). path keeps the month it was told, so once a month.
    tell: delivery.tell, which returns whether a device showed it."""
    import asyncio
    from pathlib import Path

    from natro_agent import quiet
    sleep = sleep or asyncio.sleep
    path = Path(path)
    while True:
        at = now()
        month = f"{at:%Y-%m}"
        told = path.read_text(encoding="utf-8").strip() if path.exists() else ""
        if at.day == 1 and at.hour >= 10 and told != month and quiet.until(at) is None:
            line = memory.checkup_line(at.date())
            if line is None or tell(line):
                path.write_text(month, encoding="utf-8")
        await sleep(3600)
