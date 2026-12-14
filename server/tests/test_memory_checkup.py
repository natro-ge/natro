"""The memory check-up (memory.py): old and doubled facts, talked-through lines kept a month, the monthly nudge."""
from datetime import date, datetime

from conftest import run
from natro_agent.memory import Memory, monthly_checkup


def memory(tmp_path):
    (tmp_path / "told.md").write_text(
        "# Told\n\n- Tuxa works at Acme. (2026-01-02)\n- Tuxa works at Acme in Tbilisi. (2026-11-02)\n- Tuxa likes tea.\n",
        encoding="utf-8")
    (tmp_path / "talked.md").write_text("- The flight is booked. (2026-10-01)\n- The gym moved to 7. (2026-12-10)\n",
                                        encoding="utf-8")
    return Memory(tmp_path)


def test_the_checkup_finds_old_and_doubled_and_drops_old_talk(tmp_path):
    m = memory(tmp_path)
    said = m.checkup(date(2026, 12, 13))
    assert "3 facts remembered, 1 older than 6 months" in said
    assert "[told, 11 months ago, old] Tuxa works at Acme." in said
    assert "same fact twice" in said and "[told, undated] Tuxa likes tea." in said
    assert m.facts("talked") == ["The gym moved to 7. (2026-12-10)"]


def test_talked_through_is_in_her_instructions_for_a_month(tmp_path):
    m = memory(tmp_path)
    section = m.prompt_section()
    assert "don't bring these up as news" in section
    assert m.talked(date(2026, 12, 13)) == ["The gym moved to 7. (2026-12-10)"]
    assert m.remember("We went over the December budget.", "talked") == "Remembered."


def test_the_nudge_comes_once_on_the_first(tmp_path, monkeypatch):
    monkeypatch.setenv("NATRO_QUIET_HOURS", "23:00-08:00")
    m, told = memory(tmp_path), []
    days = iter([datetime(2026, 12, 31, 12), datetime(2027, 1, 1, 9), datetime(2027, 1, 1, 11),
                 datetime(2027, 1, 1, 12)])

    async def sleep(seconds):
        pass

    def now():
        try:
            return next(days)
        except StopIteration:
            raise SystemExit

    try:
        run(monthly_checkup(m, lambda line: told.append(line) or True, tmp_path / "month.txt", now, sleep))
    except SystemExit:
        pass
    assert len(told) == 1 and "memory check-up" in told[0]
