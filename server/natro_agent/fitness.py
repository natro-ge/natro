"""His training: GymLog, the workout app on his phone (natro-ge/natro-fitness), read and changed through the phone.

GymLog keeps his workouts on the phone, and only there. Its connector (natro-fitness docs/CONNECT.md) answers the phone
app's hidden "gym" tool (PhoneTools.kt, Gym.kt), which passes {"op", "args"} on and its JSON back. So all of this needs
the phone online; with it offline a call says so, and the tools stay listed so the cached prompt holds.

- **The coach** (identity/COACH.md): the financist's loop (financist.py) with its own instructions, on Opus at high
  effort. It reads (summary, history, exercises, live, plan) and makes the changes that are his to ask for and one undo
  away: a day's plan (he starts it in the app), the rest of the workout under way, a limit, what his gym doesn't have.
  Its answer is her reply as it stands (Tool.whole).
- **Fixing what he logged** stays with her, each change asked first: gym_log finds the sets, gym_fix_set,
  gym_add_set and gym_delete_set change them, gym_undo takes any change back (the coach's too).

Nothing here is private (his call, 2026-12-10): no lock check, and the log keeps what ran as for any tool.

Natro to phone (hidden from the model: only this calls it):
  tool_call gym {"op": "summary", "args": {"weeks": 4}}   -> the connector's JSON, or an error
"""
import asyncio
import json
from datetime import datetime

from natro_agent.financist import Financist
from natro_agent.config import SERVER_DIR
from natro_agent.tools import Tool, ToolError

COACH_FILE = SERVER_DIR / "identity" / "COACH.md"
PHONE = "phone"
# The connector answers within 10 s; the phone's link adds a little.
CALL_SECONDS = 20
# The coach reads, thinks and may write a plan: as long as the financist.
COACH_SECONDS = 240


def date_words(stamp):
    """2026-12-08T19:05 or 2026-12-08 as Tue 08 Dec."""
    try:
        return datetime.fromisoformat(stamp[:10]).strftime("%a %d %b")
    except ValueError:
        return stamp


def _text(description):
    return {"type": "string", "description": description}


def _integer(description):
    return {"type": "integer", "description": description}


def _schema(properties=None, required=()):
    schema = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = list(required)
    return schema


_PLANNED = {
    "type": "array",
    "description": "The exercises in order.",
    "items": {"type": "object", "properties": {
        "exercise_id": _text("Its id, as the tools give it."),
        "name": _text("Its name."),
        "sets": _integer("Working sets."),
        "reps_low": _integer("Bottom of the rep range."),
        "reps_high": _integer("Top of the rep range."),
        "rir_target": _text("Reps in reserve to aim for, like 1–2."),
        "weight": {"type": "number", "description": "Working weight, in unit."},
        "unit": {"type": "string", "enum": ["kg", "lb"]},
        "warmups": {"type": "array", "items": {"type": "object", "properties": {
            "weight": {"type": "number"}, "unit": {"type": "string", "enum": ["kg", "lb"]}, "reps": {"type": "integer"}}}},
        "cue": _text("One short sentence on how to do it."),
        "reason": _text("One sentence on why this weight or change, citing his numbers."),
    }, "required": ["exercise_id", "sets", "reps_low", "reps_high", "rir_target", "weight", "unit"]},
}


class Fitness:
    """memory: what Natro remembers about him (for the coach). devices: name -> device, while connected (the agent's,
    set once it exists). client: Claude's (likewise)."""

    def __init__(self, memory=None):
        self.memory = memory
        self.devices = {}
        self.client = None

    async def call(self, op, args=None):
        """One connector operation on the phone: its answer as compact JSON text."""
        phone = self.devices.get(PHONE)
        if phone is None:
            raise ToolError("His phone is offline, and his workouts are only on it: ask again when it's back.")
        if not any(spec.get("name") == "gym" for spec in getattr(phone, "specs", [])):
            raise ToolError("His phone's Natro app is too old to reach GymLog: it needs updating.")
        try:
            said = await asyncio.wait_for(phone.call_tool("gym", {"op": op, "args": args or {}}), CALL_SECONDS)
        except asyncio.TimeoutError:
            raise ToolError("GymLog on his phone didn't answer in time.")
        text = str(said)
        try:  # compact: the connector's JSON is pretty enough for a model without its spaces
            return json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
        except ValueError:
            return text

    def _op(self, op, *names):
        """A tool's run that passes its named arguments to op."""
        async def run(args):
            return await self.call(op, {name: args[name] for name in names if name in args and args[name] is not None})
        return run

    # ------------------------------------------------------------------ the week in review (planning.py)

    async def week(self, first, last):
        """The gym part of week_review, from first to last (dates): sessions, volume against targets over the last 4
        weeks, recovery now, lifts moving or stalled, PRs, limits. With the phone offline, a line saying so."""
        try:
            history = json.loads(await self.call("history", {"from": first.isoformat(), "to": last.isoformat(),
                                                             "limit": 30}))
            summary = json.loads(await self.call("summary", {"weeks": 4}))
        except ToolError as e:
            return f"Gym: couldn't read GymLog ({e})"
        except ValueError:
            return "Gym: GymLog's answer couldn't be read."
        lines = ["Gym (GymLog on his phone):"]
        sessions = sorted(history.get("sessions", []), key=lambda s: s.get("started", ""))
        done = []
        for s in sessions:
            working = [x for x in s.get("sets", []) if not x.get("warmup")]
            if not working:
                continue
            day = date_words(s.get("started", ""))
            done.append(f"{day} {s.get('split', '')} ({len(working)} working sets, {s.get('minutes', 0)} min)")
        lines.append("Sessions: " + ("; ".join(done) + "." if done else "none.") +
                     f" His plan is {summary.get('profile', {}).get('days_per_week', '?')} a week.")
        muscles = summary.get("muscles", [])
        under = sorted((m for m in muscles if m.get("volume") == "under"),
                       key=lambda m: m["hard_sets_per_week"] / max(m["target_low"], 0.1))
        if under:
            lines.append("Under target, hard sets a week over the last 4 weeks (target): " + ", ".join(
                f"{m['label']} {m['hard_sets_per_week']:g} ({m['target_low']:g}–{m['target_high']:g})" for m in under[:6]))
        tired = [m for m in muscles if m.get("recovery") != "ready"]
        if tired:
            lines.append("Not recovered yet: " + ", ".join(f"{m['label']} ({m['recovery']})" for m in tired))
        lifts = [x for x in summary.get("lifts", []) if x.get("sessions", 0) >= 2]
        up = [x for x in lifts if x.get("change_pct", 0) >= 2.5]
        flat = [x for x in lifts if x.get("change_pct", 0) < 2.5]
        if up:
            lines.append("Lifts going up (estimated 1RM, 4 weeks): " + ", ".join(
                f"{x['exercise']} {x['change_pct']:+g}%" for x in sorted(up, key=lambda x: -x["change_pct"])[:5]))
        if flat:
            lines.append("Flat or down: " + ", ".join(
                f"{x['exercise']} {x['change_pct']:+g}%" for x in sorted(flat, key=lambda x: x["change_pct"])[:5]))
        prs = [p for p in summary.get("prs", []) if first.isoformat() <= p.get("date", "") <= last.isoformat()]
        if prs:
            lines.append("PRs: " + ", ".join(f"{p['exercise']} {p['set']} ({date_words(p['date'])})" for p in prs))
        limits = summary.get("limits", [])
        if limits:
            lines.append("Limits in force: " + "; ".join(
                l["text"] + (f" (until {date_words(l['until'])})" if l.get("until") else "") for l in limits))
        return "\n".join(lines)

    # ------------------------------------------------------------------ the coach's tools

    def coach_tools(self):
        def tool(name, description, properties, op, required=()):
            return Tool(name, description, _schema(properties, required), self._op(op, *properties), "gym")

        return [
            tool("summary", "His training in a stretch of weeks, by the app's own sums: each muscle's hard sets a week "
                 "against his target and its recovery now; each lift's estimated 1RM first and last; PRs; effort; "
                 "sessions a week; bodyweight; his profile, limits, gym, what it lacks; the workout under way.",
                 {"weeks": _integer("1 to 52 (default 4).")}, "summary"),
            tool("history", "His sessions, newest first, each with its sets.",
                 {"from": _text("From this date, 2026-12-01 (optional)."), "to": _text("To this date (optional)."),
                  "exercise_id": _text("Only this exercise (optional)."), "limit": _integer("How many sessions, up to 60 (default 10).")},
                 "history"),
            tool("exercises", "The exercise catalog: find alternatives by muscle or equipment, with his last sets on each "
                 "and whether his gym lacks it.",
                 {"query": _text("Words in the name (optional)."), "muscle": _text("chest, lats, quadriceps, hamstrings, "
                  "glutes, shoulders, biceps, triceps, middle back, lower back, calves, abdominals... (optional)."),
                  "equipment": _text("barbell, dumbbell, cable, machine, body only... (optional)."),
                  "limit": _integer("Up to 60 (default 20).")}, "exercises"),
            tool("live", "The workout under way: each exercise in order, not started, started or done, with its sets and "
                 "target.", {}, "live"),
            tool("plan", "The saved plan for a day (Push, Pull or Legs), as his app shows it; and which day is next.",
                 {"split": _text("The day (default: the next one).")}, "plan"),
            tool("plan_day", "Save a day's plan in his app, replacing the one there: he starts it from the app.",
                 {"split": _text("The day: Push, Pull or Legs."), "exercises": _PLANNED,
                  "note": _text("One or two sentences on the day's focus and what you changed."),
                  "asked": _text("What he asked for, in his words.")}, "plan_day", required=("split", "exercises")),
            tool("replace_rest", "Replace the exercises he hasn't started in the workout under way; what he's started "
                 "stays.", {"exercises": _PLANNED, "missing_here": {"type": "array", "items": {"type": "string"},
                            "description": "Ids of exercises he said this gym doesn't have."},
                            "note": _text("What he said.")}, "replace_rest", required=("exercises",)),
            tool("add_limit", "Something to plan around until a date: an injury, a muscle to rest.",
                 {"text": _text("The limit, like: left knee hurts, no deep knee bends."),
                  "days": _integer("How many days it lasts (leave out: until he removes it).")}, "add_limit",
                 required=("text",)),
            tool("remove_limit", "Remove a limit that's over.", {"id": _integer("Its id, from summary.")}, "remove_limit",
                 required=("id",)),
            tool("set_missing", "Mark an exercise as not available at his gym (or available again).",
                 {"exercise_id": _text("Its id."), "missing": {"type": "boolean", "description": "Default true."},
                  "note": _text("Why, briefly (optional).")}, "set_missing", required=("exercise_id",)),
        ]

    # ------------------------------------------------------------------ Natro's own

    def tools(self):
        async def coach(args):
            question = " ".join(str(args.get("question") or "").split())
            if not question:
                raise ToolError("Say what he asked.")
            if self.client is None:
                raise ToolError("The coach isn't ready yet.")
            return await Financist(self.coach_tools(), self.client, self.memory, instructions=COACH_FILE,
                                   step="coach").answer(question)

        set_fields = {
            "weight": {"type": "number", "description": "The weight."},
            "unit": {"type": "string", "enum": ["kg", "lb"]},
            "reps": _integer("Reps."),
            "rir": _integer("Reps in reserve, 0 to 3 (3: 3 or more)."),
            "warmup": {"type": "boolean", "description": "A warm-up set."},
            "exercise_id": _text("The exercise's id."),
            "note": _text("A note on the set."),
        }
        return [
            Tool("gym_coach",
                 "His strength coach, a specialist who goes through his real workouts in GymLog (the gym app on his "
                 "phone), thinks, and answers; it can save a day's plan in the app and change the workout he's doing. "
                 "For anything about his training: which muscles are behind, how he's progressing, planning a workout "
                 "(\"plan legs, my knee hurts\", \"I haven't rested chest\"), a machine that isn't there or something "
                 "that hurts mid-workout (it swaps exercises in the app), an injury or a muscle to rest for a while. It "
                 "takes a minute or so, and its answer reaches him as it is, with no more from you. Not for fixing a "
                 "set he logged wrong: that's gym_log then gym_fix_set.",
                 _schema({"question": _text(
                     "What he asked, in his words, with everything that matters from the conversation: the day, what "
                     "hurts and since when, the machine that's missing, and for a follow-up what the coach already said.")},
                     ("question",)),
                 coach, "natro", whole=True, seconds=COACH_SECONDS),
            Tool("gym_log",
                 "His logged gym sessions from GymLog on his phone, newest first, each set with its id: to find a set he "
                 "logged wrong before fixing it, or to answer a quick question about what he did.",
                 _schema({"from": _text("From this date, 2026-12-01 (optional)."), "to": _text("To this date (optional)."),
                          "exercise_id": _text("Only this exercise (optional; find ids in a first look)."),
                          "limit": _integer("How many sessions, up to 60 (default 10).")}),
                 self._op("history", "from", "to", "exercise_id", "limit"), "natro"),
            Tool("gym_fix_set",
                 "Change a set he logged in GymLog (a wrong weight, reps, unit, effort or exercise): only what he said is "
                 "wrong. Find the set's id with gym_log first.",
                 _schema({"set_id": _integer("The set's id."), **set_fields}, ("set_id",)),
                 self._op("edit_set", "set_id", *set_fields), "natro", confirm=True, changes=True),
            Tool("gym_add_set",
                 "Add a set he forgot to log to a session in GymLog. Find the session's id with gym_log first.",
                 _schema({"session_id": _integer("The session's id."), **set_fields,
                          "at": _text("When, 2026-12-10T18:30 (optional: after the session's last set).")},
                         ("session_id", "exercise_id", "weight", "unit", "reps")),
                 self._op("add_set", "session_id", *set_fields, "at"), "natro", confirm=True, changes=True),
            Tool("gym_delete_set",
                 "Delete a set from GymLog (logged twice, or by mistake). Find its id with gym_log first.",
                 _schema({"set_id": _integer("The set's id.")}, ("set_id",)),
                 self._op("delete_set", "set_id"), "natro", confirm=True, changes=True),
            Tool("gym_undo",
                 "Undo a change made in GymLog: the latest one (a fixed set, a plan or a workout the coach changed, a "
                 "limit, a machine marked missing), or the one with this undo number.",
                 _schema({"token": _integer("Its undo number (leave out: the latest change).")}),
                 self._op("undo", "token"), "natro", changes=True),
        ]
