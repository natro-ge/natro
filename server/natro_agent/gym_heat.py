"""The PC Gym panel's muscle heat map, worked out from the copy of GymLog kept on this server (gym_copy.py).

GymLog counts 16 muscles; the map shows 20, splitting four of them by what the exercise is:
  chest      -> upper chest (incline work) and lower chest (flat, decline, dips, flyes)
  upper back -> traps (shrugs, upright rows; half of every row) and rhomboids (rows, face pulls, reverse flyes)
  abs        -> obliques (twists, side bends, woodchops) and abs (the rest)
  glutes     -> abductors (hip abduction) and glutes (the rest)
Each split muscle's weekly target comes from its parent's (SPLIT_TARGETS), so the colours mean the same everywhere.

A set counts when it's hard: not a warm-up, and RIR 2 or less (GymLog's own rule, TrainingData.isHard). Each counts
for each muscle its exercise credits (1 for the main muscle, 0.5 for helpers, his overrides included), as the phone
does. The colour is the last 7 days against the weekly target: none, under (low or high half), in range, over.
"""
from datetime import datetime, timedelta

MUSCLES = {  # key: label, in the order the panel lists them
    "upper_chest": "Upper chest", "lower_chest": "Lower chest", "front_delts": "Front delts",
    "side_delts": "Side delts", "rear_delts": "Rear delts", "traps": "Traps", "rhomboids": "Rhomboids",
    "lats": "Lats", "lower_back": "Lower back", "triceps": "Triceps", "biceps": "Biceps", "forearms": "Forearms",
    "abs": "Abs", "obliques": "Obliques", "quads": "Quads", "hamstrings": "Hamstrings", "glutes": "Glutes",
    "abductors": "Outer hip", "adductors": "Inner thigh", "calves": "Calves",
}
PUSH = ("upper_chest", "lower_chest", "front_delts", "side_delts", "triceps")
PULL = ("lats", "rhomboids", "traps", "rear_delts", "biceps")
# A split muscle's target: its parent's, times this.
SPLIT_TARGETS = {"upper_chest": ("chest", 0.6), "lower_chest": ("chest", 0.6), "traps": ("upper_back", 0.5),
                 "rhomboids": ("upper_back", 1.0), "obliques": ("abs", 0.5), "abs": ("abs", 1.0),
                 "abductors": ("glutes", 0.5), "glutes": ("glutes", 1.0)}
DAY_MS = 86_400_000
UNTRAINED_DAYS = 10  # not trained this long: one to look out for
LOOKOUT = 3  # rows under the map


def has(name, *words):
    return any(word in name for word in words)


def split_credit(name, credit):
    """GymLog's credit for an exercise ({muscle: sets}, its 16 muscles) as the map's 20."""
    name = name.lower()
    out = {}

    def add(muscle, value):
        if value:
            out[muscle] = out.get(muscle, 0) + value

    for muscle, value in credit.items():
        if muscle == "chest":
            if has(name, "incline", "low to high", "low-to-high"):
                add("upper_chest", value)
                add("lower_chest", value * 0.3)
            elif has(name, "decline", "dip", "high to low", "high-to-low"):
                add("lower_chest", value)
            else:
                add("lower_chest", value)
                add("upper_chest", value * 0.3)
        elif muscle == "upper_back":
            if has(name, "shrug", "upright row"):
                add("traps", value)
            else:
                add("rhomboids", value)
                if has(name, "row"):
                    add("traps", value * 0.5)
        elif muscle == "abs":
            add("obliques" if has(name, "oblique", "twist", "side bend", "woodchop", "wood chop", "side plank") else "abs",
                value)
        elif muscle == "glutes":
            add("abductors" if has(name, "abduct") else "glutes", value)
        elif muscle in MUSCLES:
            add(muscle, value)
    return out


def targets(phone_targets):
    """{muscle: (low, high)} for the map's 20, from GymLog's 16."""
    out = {}
    for muscle in MUSCLES:
        parent, share = SPLIT_TARGETS.get(muscle, (muscle, 1.0))
        low, high = phone_targets.get(parent) or (0, 0)
        out[muscle] = (round(low * share, 1), round(high * share, 1))
    return out


def state(sets, low, high):
    if sets <= 0:
        return "none"
    if sets > high:
        return "over"
    if sets >= low:
        return "in"
    return "under_low" if sets < low / 2 else "under_high"


def r1(value):
    return round(value + 1e-9, 1)


def fmt(value):
    return f"{value:g}"


def heat(copy, now):
    """The heat map's data from the kept copy (GymLog's export), as of now (an aware datetime): each muscle's sets in
    the last 7 days and its state, what to look out for, the week in one line, and each muscle's detail for a tap."""
    now_ms = int(now.timestamp() * 1000)
    started = {s[0]: s[1] for s in copy.get("sessions", [])}
    exercises = copy.get("exercises", {})
    goal = targets(copy.get("targets", {}))
    credits = {ex: split_credit(info.get("name", ex), info.get("credit", {})) for ex, info in exercises.items()}
    week = {m: 0.0 for m in MUSCLES}
    weeks = {m: [0.0] * 4 for m in MUSCLES}  # 7-day windows ending now, a week ago, two and three weeks ago
    last = {}
    this_week = {m: {} for m in MUSCLES}  # muscle -> exercise -> [hard sets, last day]
    for session_id, exercise, _kg, _reps, rir, warmup, logged in copy.get("sets", []):
        if warmup or rir is None or rir > 2:
            continue
        at = started.get(session_id, logged)
        ago = (now_ms - at) // DAY_MS
        if ago < 0:
            ago = 0
        for muscle, value in credits.get(exercise, {}).items():
            last[muscle] = max(last.get(muscle, 0), at)
            if ago < 28:
                weeks[muscle][ago // 7] += value
            if ago < 7:
                week[muscle] += value
                done = this_week[muscle].setdefault(exercise, [0, at])
                done[0] += 1
                done[1] = max(done[1], at)
    muscles = {}
    for muscle, label in MUSCLES.items():
        low, high = goal[muscle]
        sets = r1(week[muscle])
        days = (now_ms - last[muscle]) // DAY_MS if muscle in last else None
        muscles[muscle] = {"label": label, "sets": sets, "low": low, "high": high, "state": state(sets, low, high),
                           "days": days}
    look = []
    for muscle, m in muscles.items():
        low = m["low"]
        if not low:
            continue
        behind = weeks[muscle][0] < low and weeks[muscle][1] < low
        if m["days"] is None:  # last: what he doesn't train at all is likely on purpose
            look.append((3, 0, {"muscle": muscle, "title": m["label"],
                                "detail": f"0 of {fmt(low)} sets · not in your log"}))
        elif m["days"] >= UNTRAINED_DAYS:
            look.append((0, -m["days"], {"muscle": muscle, "title": m["label"],
                                         "detail": f"{fmt(m['sets'])} of {fmt(low)} sets · last trained {m['days']} days ago"}))
        elif behind:
            look.append((1, m["sets"] / low, {"muscle": muscle, "title": m["label"],
                                              "detail": f"{fmt(m['sets'])} of {fmt(low)} sets · under for 2 weeks"}))
        elif m["state"] == "over":
            look.append((2, 0, {"muscle": muscle, "title": m["label"],
                                "detail": f"{fmt(m['sets'])} sets · over {fmt(m['high'])}, ease off"}))
    look.sort(key=lambda item: (item[0], item[1]))
    session_count = sum(1 for at in started.values() if 0 <= now_ms - at < 7 * DAY_MS)
    hard = sum(1 for s in copy.get("sets", []) if not s[5] and s[4] is not None and s[4] <= 2
               and 0 <= now_ms - started.get(s[0], s[6]) < 7 * DAY_MS)
    push, pull = sum(week[m] for m in PUSH), sum(week[m] for m in PULL)
    balance = ("push and pull even" if abs(push - pull) <= 0.2 * max(push, pull, 1)
               else "more push than pull" if push > pull else "more pull than push")
    line = (f"Last 7 days: {session_count} session{'s' if session_count != 1 else ''}, {hard} hard sets"
            + (f", {balance}." if hard else "."))
    detail = {}
    for muscle in MUSCLES:
        done = sorted(this_week[muscle].items(), key=lambda item: -item[1][0])
        detail[muscle] = {
            "exercises": [{"name": exercises.get(ex, {}).get("name", ex), "sets": n,
                           "day": datetime.fromtimestamp(at / 1000, now.tzinfo).strftime("%a")} for ex, (n, at) in done],
            "weeks": [r1(v) for v in reversed(weeks[muscle])],  # oldest first, this week last
        }
    return {"muscles": muscles, "lookout": [item[2] for item in look[:LOOKOUT]], "week": line, "detail": detail,
            "as_of": copy.get("kept_at")}


def since_words(kept_at, now):
    """How old the copy is, for the panel's summary, or None when it's fresh (under an hour)."""
    try:
        age = now - datetime.fromisoformat(kept_at)
    except (TypeError, ValueError):
        return None
    if age < timedelta(hours=1):
        return None
    if age < timedelta(days=1):
        return f"as of {int(age.total_seconds() // 3600)} h ago"
    return f"as of {age.days} days ago"
