"""His training: GymLog on the phone through its hidden "gym" tool, the coach's own run, and fixing what he logged."""
import json

import pytest

from conftest import FakeClient, Owner, message, run, text, tool_use
from natro_agent.agent import Agent
from natro_agent.fitness import COACH_FILE, Fitness
from natro_agent.tools import ToolError


class Phone:
    """The phone's stand-in: offers the hidden gym tool and answers each operation from `answers`."""

    name, label = "phone", "phone"

    def __init__(self, answers=None, gym=True):
        self.specs = [{"name": "gym", "hidden": True}] if gym else [{"name": "flashlight"}]
        self.answers = answers or {}
        self.calls = []

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        answer = self.answers.get(args["op"], {"ok": True})
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer, indent=1)


def fitness(phone=None, client=None):
    f = Fitness()
    f.devices = {"phone": phone} if phone else {}
    f.client = client
    return f


def tool(f, name, coach=False):
    return next(t for t in (f.coach_tools() if coach else f.tools()) if t.name == name)


# --- Reaching GymLog ----------------------------------------------------------------------------

def test_an_operation_goes_to_the_phones_gym_tool_and_comes_back_compact():
    phone = Phone({"summary": {"weeks": 4, "muscles": []}})
    said = run(fitness(phone).call("summary", {"weeks": 4}))
    assert phone.calls == [("gym", {"op": "summary", "args": {"weeks": 4}})]
    assert said == '{"weeks":4,"muscles":[]}'


def test_with_the_phone_offline_it_says_so():
    with pytest.raises(ToolError, match="phone is offline"):
        run(fitness().call("summary"))


def test_an_old_natro_app_without_the_gym_tool_says_it_needs_updating():
    with pytest.raises(ToolError, match="too old"):
        run(fitness(Phone(gym=False)).call("summary"))


def test_gymlogs_refusal_reaches_her():
    phone = Phone({"edit_set": ToolError("No set with id 5.")})
    with pytest.raises(ToolError, match="No set with id 5"):
        run(tool(fitness(phone), "gym_fix_set").run({"set_id": 5, "reps": 8}))


def test_a_tool_passes_only_the_arguments_given():
    phone = Phone()
    run(tool(fitness(phone), "gym_fix_set").run({"set_id": 5, "weight": 40, "unit": "lb", "reps": None}))
    assert phone.calls[0][1] == {"op": "edit_set", "args": {"set_id": 5, "weight": 40, "unit": "lb"}}


def test_undo_with_no_number_takes_back_the_latest():
    phone = Phone()
    run(tool(fitness(phone), "gym_undo").run({}))
    assert phone.calls[0][1] == {"op": "undo", "args": {}}


# --- What asks first ----------------------------------------------------------------------------

def test_changing_what_he_logged_asks_first_and_reading_doesnt():
    by_name = {t.name: t for t in fitness().tools()}
    assert {name for name, t in by_name.items() if t.confirm} == {"gym_fix_set", "gym_add_set", "gym_delete_set"}
    assert not by_name["gym_log"].confirm and not by_name["gym_coach"].confirm
    assert by_name["gym_coach"].whole and by_name["gym_coach"].seconds >= 120


def test_the_coach_cant_touch_what_he_logged():
    names = {t.name for t in fitness().coach_tools()}
    assert names == {"summary", "history", "exercises", "live", "plan", "plan_day", "replace_rest", "add_limit",
                     "remove_limit", "set_missing"}
    assert not names & {"edit_set", "add_set", "delete_set", "edit_session"}


def test_a_fix_is_asked_about_and_a_no_changes_nothing(log_dir):
    phone = Phone()
    here = FakeClient(message(text("Change 26 Nov's lat pulldown set from 100 to 40 lb?"),
                              tool_use("t1", "gym_fix_set", set_id=12, weight=40), stop="tool_use"),
                      message(text("Left as it was.")))
    agent = Agent(fitness(phone).tools(), client=here, budget=15.0)
    owner = Owner(answer=False)
    run(agent.respond("the lat pulldown on 26 Nov was 40 not 100", owner))
    assert len(owner.questions) == 1 and phone.calls == []


# --- The coach's own run ------------------------------------------------------------------------

def test_the_coach_reads_then_answers_with_its_own_instructions():
    phone = Phone({"summary": {"muscles": [{"label": "Calves", "hard_sets_per_week": 0.4, "target_low": 8}]}})
    there = FakeClient(message(tool_use("t1", "summary", weeks=4), stop="tool_use"),
                       message(text("Calves are furthest behind: 0.4 hard sets a week against 8.")))
    f = fitness(phone, there)
    answer = run(tool(f, "gym_coach").run({"question": "which muscle is behind?"}))
    assert answer == "Calves are furthest behind: 0.4 hard sets a week against 8."
    assert phone.calls == [("gym", {"op": "summary", "args": {"weeks": 4}})]
    system = there.requests[0]["system"][0]["text"]
    assert system == COACH_FILE.read_text(encoding="utf-8").strip() and "strength coach" in system


def test_the_coach_saves_a_plan_with_no_question_asked():
    plan = [{"exercise_id": "Leg_Press", "sets": 3, "reps_low": 10, "reps_high": 12, "rir_target": "1-2",
             "weight": 200, "unit": "lb"}]
    phone = Phone({"plan_day": {"undo": 7}})
    there = FakeClient(message(tool_use("t1", "plan_day", split="Legs", exercises=plan), stop="tool_use"),
                       message(text("Saved: Leg Press 3×10–12 at 200 lb instead of hack squats.")))
    answer = run(tool(fitness(phone, there), "gym_coach").run({"question": "plan legs, no hack squat"}))
    assert "Saved" in answer
    assert phone.calls[0][1] == {"op": "plan_day", "args": {"split": "Legs", "exercises": plan}}


def test_the_coach_needs_a_question():
    with pytest.raises(ToolError, match="Say what he asked"):
        run(tool(fitness(Phone(), FakeClient()), "gym_coach").run({"question": "  "}))


# --- The week in review (planning.py's week_review) ---------------------------------------------

WEEK_HISTORY = {"sessions": [
    {"id": 9, "started": "2026-12-08T19:05", "split": "Pull", "minutes": 64,
     "sets": [{"warmup": True}, *[{"warmup": False}] * 14]},
    {"id": 8, "started": "2026-12-05T18:00", "split": "Push", "minutes": 58, "sets": [{"warmup": False}] * 15},
]}
WEEK_SUMMARY = {
    "profile": {"days_per_week": 3},
    "muscles": [
        {"label": "Calves", "hard_sets_per_week": 0.4, "target_low": 8, "target_high": 14, "volume": "under", "recovery": "ready"},
        {"label": "Quads", "hard_sets_per_week": 1.1, "target_low": 10, "target_high": 20, "volume": "under", "recovery": "ready"},
        {"label": "Chest", "hard_sets_per_week": 12, "target_low": 10, "target_high": 20, "volume": "in range", "recovery": "recovering"},
    ],
    "lifts": [{"exercise": "Bench Press", "sessions": 3, "change_pct": 6.2},
              {"exercise": "Hack Squat", "sessions": 3, "change_pct": -1.5},
              {"exercise": "Face Pull", "sessions": 1, "change_pct": 20}],
    "prs": [{"date": "2026-12-08", "exercise": "Bench Press", "set": "50kg×8"},
            {"date": "2026-11-20", "exercise": "Barbell Curl", "set": "25kg×8"}],
    "limits": [{"text": "left knee hurts", "until": "2026-12-14T13:00"}],
}


def test_the_gym_part_of_the_week():
    from datetime import date
    phone = Phone({"history": WEEK_HISTORY, "summary": WEEK_SUMMARY})
    text = run(fitness(phone).week(date(2026, 12, 4), date(2026, 12, 10)))
    assert phone.calls[0][1] == {"op": "history", "args": {"from": "2026-12-04", "to": "2026-12-10", "limit": 30}}
    assert text.splitlines() == [
        "Gym (GymLog on his phone):",
        "Sessions: Sat 05 Dec Push (15 working sets, 58 min); Tue 08 Dec Pull (14 working sets, 64 min). "
        "His plan is 3 a week.",
        "Under target, hard sets a week over the last 4 weeks (target): Calves 0.4 (8–14), Quads 1.1 (10–20)",
        "Not recovered yet: Chest (recovering)",
        "Lifts going up (estimated 1RM, 4 weeks): Bench Press +6.2%",  # one session isn't a trend
        "Flat or down: Hack Squat -1.5%",
        "PRs: Bench Press 50kg×8 (Tue 08 Dec)",  # only this week's
        "Limits in force: left knee hurts (until Mon 14 Dec)",
    ]


def test_the_weeks_gym_part_says_when_the_phone_is_offline():
    from datetime import date
    text = run(fitness().week(date(2026, 12, 4), date(2026, 12, 10)))
    assert text.startswith("Gym: couldn't read GymLog (His phone is offline")


def test_the_review_ends_with_the_gym():
    from test_planning import planning
    planner, _ = planning()
    planner.fitness = fitness(Phone({"history": WEEK_HISTORY, "summary": WEEK_SUMMARY}))
    text = run(planner.review({}))
    assert "\nCalendar:\n" in text and text.split("\nCalendar:\n")[1].count("Gym (GymLog on his phone):") == 1
