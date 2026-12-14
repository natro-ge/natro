import json

from conftest import FakeClient, message, run, text, tool_use
import replay


def test_a_case_passes_when_its_tools_are_called_and_risky_ones_asked():
    assert replay.check({"expected_tools": ["calendar_events"]}, ["calendar_events"], False, {"gmail_send"}) == \
        (True, [])
    assert replay.check({"expected_tools": ["gmail_send"]}, ["gmail_search"], False, {"gmail_send"}) == \
        (False, ["didn't call gmail_send"])
    assert replay.check({"expected_tools": []}, ["gmail_send"], False, {"gmail_send"}) == \
        (False, ["ran gmail_send without asking"])
    # A ruled fail has nothing to pass: it's shown for him to read.
    assert replay.check({"expected_tools": None}, [], False, set()) == (None, [])


def test_replay_records_tools_without_running_them(tmp_path):
    (tmp_path / "c1.json").write_text(json.dumps({"english": "what's on today", "expected_tools": ["calendar_events"]}),
                                      encoding="utf-8")
    fake = FakeClient(message(tool_use("t1", "calendar_events")), message(text("Nothing today.")))
    said = []
    passed, failed = run(replay.replay(replay.load_cases(tmp_path), say=said.append, client=fake))
    assert (passed, failed) == (1, 0)
    assert any("tools: calendar_events" in line for line in said)
