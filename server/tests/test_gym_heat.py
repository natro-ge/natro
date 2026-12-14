"""The Gym panel's heat map (gym_heat.py) and the copy of GymLog it's drawn from (gym_copy.py)."""
import json
from datetime import datetime, timedelta

from conftest import run
from natro_agent.config import timezone
from natro_agent.gym_copy import GymCopy
from natro_agent.gym_heat import heat, since_words, split_credit, targets
from natro_agent.panels import Panels
from natro_agent.tools import ToolError

NOW = datetime(2026, 12, 14, 20, tzinfo=timezone())
DAY = 86_400_000


def ms(days_ago):
    return int((NOW - timedelta(days=days_ago)).timestamp() * 1000)


TARGETS = {"chest": [10, 20], "front_delts": [6, 12], "side_delts": [10, 20], "rear_delts": [8, 16],
           "triceps": [8, 16], "biceps": [8, 16], "forearms": [4, 10], "lats": [10, 20], "upper_back": [8, 16],
           "lower_back": [4, 8], "abs": [6, 12], "quads": [10, 20], "hamstrings": [8, 16], "glutes": [8, 16],
           "adductors": [4, 10], "calves": [8, 14]}
EXERCISES = {
    "Incline_Dumbbell_Press": {"name": "Incline Dumbbell Press",
                               "credit": {"chest": 1, "front_delts": 0.5, "triceps": 0.5}},
    "Barbell_Bench_Press_-_Medium_Grip": {"name": "Barbell Bench Press - Medium Grip",
                                          "credit": {"chest": 1, "front_delts": 0.5, "triceps": 0.5}},
    "Seated_Cable_Rows": {"name": "Seated Cable Rows",
                          "credit": {"upper_back": 1, "lats": 0.5, "biceps": 0.5, "rear_delts": 0.5}},
    "Hack_Squat": {"name": "Hack Squat", "credit": {"quads": 1, "glutes": 0.5, "adductors": 0.5}},
}


def copy(sets, sessions=None):
    return {"sessions": sessions or [[1, ms(2), ms(2) + 3_600_000, "Push", None], [2, ms(20), None, "Pull", None]],
            "sets": sets, "exercises": EXERCISES, "targets": TARGETS, "fingerprint": "abc",
            "kept_at": NOW.isoformat()}


def test_split_muscles_follow_the_exercise():
    assert split_credit("Incline Dumbbell Press", {"chest": 1}) == {"upper_chest": 1, "lower_chest": 0.3}
    assert split_credit("Weighted Dips", {"chest": 0.5}) == {"lower_chest": 0.5}
    assert split_credit("Barbell Shrug", {"upper_back": 1}) == {"traps": 1}
    assert split_credit("Seated Cable Rows", {"upper_back": 1, "lats": 0.5}) == {"rhomboids": 1, "traps": 0.5,
                                                                                  "lats": 0.5}
    assert split_credit("Russian Twist", {"abs": 1}) == {"obliques": 1}
    assert split_credit("Hip Abduction Machine", {"glutes": 1}) == {"abductors": 1}
    assert targets(TARGETS)["traps"] == (4, 8)
    assert targets(TARGETS)["upper_chest"] == (6, 12)


def test_hard_sets_in_the_last_week_colour_each_muscle():
    sets = ([[1, "Incline_Dumbbell_Press", 30, 8, 1, 0, ms(2)]] * 3          # hard: 3 sets
            + [[1, "Incline_Dumbbell_Press", 20, 10, None, 1, ms(2)]]        # a warm-up: not counted
            + [[1, "Incline_Dumbbell_Press", 30, 8, 4, 0, ms(2)]]            # easy (RIR 4): not counted
            + [[1, "Hack_Squat", 100, 8, 2, 0, ms(2)]] * 22)                  # over the quads' 20
    data = heat(copy(sets), NOW)
    m = data["muscles"]
    assert m["upper_chest"]["sets"] == 3 and m["upper_chest"]["state"] == "under_high"  # 3 of 6
    assert m["lower_chest"]["sets"] == 0.9 and m["lower_chest"]["state"] == "under_low"
    assert m["quads"]["state"] == "over"
    assert m["calves"]["state"] == "none" and m["calves"]["days"] is None
    assert data["detail"]["upper_chest"]["exercises"] == [{"name": "Incline Dumbbell Press", "sets": 3, "day": "Sat"}]
    assert data["detail"]["upper_chest"]["weeks"] == [0, 0, 0, 3]
    assert data["week"] == "Last 7 days: 1 session, 25 hard sets, more push than pull."


def test_look_out_for_untrained_then_behind_then_over():
    sets = ([[2, "Seated_Cable_Rows", 50, 10, 1, 0, ms(20)]] * 4    # rows 20 days ago: back untrained since
            + [[1, "Hack_Squat", 100, 8, 2, 0, ms(2)]] * 22)
    data = heat(copy(sets), NOW)
    titles = [x["title"] for x in data["lookout"]]
    # Trained before, not for 20 days: first (in the panel's order); never-trained ones only after the rest.
    assert titles == ["Rear delts", "Traps", "Rhomboids"]
    assert data["lookout"][0]["detail"] == "0 of 8 sets · last trained 20 days ago"
    quiet = heat(copy([[1, "Hack_Squat", 100, 8, 2, 0, ms(2)]] * 22), NOW)
    assert quiet["lookout"][0]["title"] == "Quads" and "ease off" in quiet["lookout"][0]["detail"]
    assert quiet["lookout"][1]["title"] == "Inner thigh"  # half credit from each hack squat: 11 of 10
    assert quiet["lookout"][2]["detail"].endswith("not in your log")


def test_how_old_the_copy_is():
    assert since_words(NOW.isoformat(), NOW + timedelta(minutes=20)) is None
    assert since_words(NOW.isoformat(), NOW + timedelta(hours=5)) == "as of 5 h ago"
    assert since_words(NOW.isoformat(), NOW + timedelta(days=3)) == "as of 3 days ago"


class Fitness:
    def __init__(self, answers):
        self.answers, self.asked = list(answers), []

    async def call(self, op, args=None):
        self.asked.append((op, args))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return json.dumps(answer)


def test_the_copy_is_kept_and_skipped_when_unchanged(tmp_path):
    path = tmp_path / "gym" / "gymlog.json"
    export = copy([[1, "Hack_Squat", 100, 8, 2, 0, ms(2)]])
    fitness = Fitness([export, {"same": True, "fingerprint": "abc"}, ToolError("His phone is offline")])
    kept = GymCopy(fitness, path, now=lambda: NOW)
    run(kept.refresh())
    assert json.loads(path.read_text(encoding="utf-8"))["sets"] == export["sets"]
    run(kept.refresh())  # unchanged: asked with the fingerprint, nothing written
    assert fitness.asked[1] == ("export", {"known": "abc"})
    run(kept.refresh())  # offline: the copy stays
    assert GymCopy(fitness, path).copy["fingerprint"] == "abc"


class Device:
    def __init__(self, name="pc"):
        self.name, self.posted = name, []

    def post(self, **message):
        self.posted.append(message)


class Kept:
    def __init__(self, data):
        self.copy = data


def test_the_gym_panel_comes_from_the_copy():
    pc = Device()
    data = copy([[1, "Hack_Squat", 100, 8, 2, 0, ms(2)]] * 3)
    run(Panels(None, None, now=lambda: NOW, gym_copy=Kept(data))._get(pc, {"name": "gym"}))
    [panel] = pc.posted
    assert panel["title"] == "Gym" and panel["summary"].startswith("Last 7 days: 1 session, 3 hard sets")
    assert panel["heat"]["muscles"]["quads"]["sets"] == 3
    assert panel["groups"][0]["title"] == "Look out for"
