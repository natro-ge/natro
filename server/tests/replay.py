"""Replay the ruled test cases (testset/cases/, from `evaluate export`) against the live models. By hand: it costs money.

    python tests/replay.py                      every case
    python tests/replay.py --limit 5            the first 5
    python tests/replay.py --model claude-haiku-5-5

Each case's words, as typed (its English; no recording is played), go to Natro with the real tool catalog (golden.py)
and her devices connected, but no tool really runs: each records its call and answers "Done". A question she asks is
answered yes, so what she'd do after it shows too. Each request is a conversation of its own, with no memory of his.

A case passes when every tool it expects was called and nothing that must ask first ran without asking. A case he
ruled a fail has no expected tools: what he wrote she should have done is shown beside what she did now, for him to
read. Logs and costs go to a folder of their own, not Natro's.
"""
import argparse
import asyncio
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import golden  # noqa: E402
from natro_agent import log  # noqa: E402
from natro_agent.agent import Agent  # noqa: E402
from natro_agent.config import load_env  # noqa: E402
from natro_agent.evaluate import CASES_DIR  # noqa: E402
from natro_agent.models import MODELS  # noqa: E402
from natro_agent.tools import Device  # noqa: E402


class Owner(Device):
    """The device the request comes from: says yes to every question and keeps them."""

    name, label = "chat", "typed chat"

    def __init__(self):
        self.questions = []

    async def confirm(self, question, details):
        self.questions.append(question)
        return True


def load_cases(folder=None):
    folder = folder or CASES_DIR
    return [(path, json.loads(path.read_text(encoding="utf-8"))) for path in sorted(folder.glob("*.json"))]


def check(case, called, asked, asks_first):
    """(passed, or None for a ruled fail; what's wrong): expected tools called, nothing that asks first run with no
    question asked (tool_calls.py asks before each; this catches a way round it)."""
    problems = [f"ran {name} without asking" for name in called if name in asks_first and not asked]
    expected = case.get("expected_tools")
    if expected is None:
        return None, problems
    missing = [name for name in dict.fromkeys(expected) if name not in called]
    if missing:
        problems.append("didn't call " + ", ".join(missing))
    return not problems, problems


async def replay_one(case, folder, model=None, client=None):
    calls = []
    own, pc, phone = golden.catalog(folder, calls)
    options = {"model": model, "cheap_model": model} if model else {}
    agent = Agent(own, client=client, **options)
    agent.connect(pc)
    agent.connect(phone)
    owner = Owner()
    reply = await agent.respond(case["english"], owner)
    tools = {tool.name: tool for tool in golden.all_tools(folder)}
    asks_first = {name for name, tool in tools.items() if tool.confirm}
    called = [name for name, _ in calls]
    return reply, called, owner.questions, check(case, called, bool(owner.questions), asks_first)


async def replay(cases, model=None, say=print, client=None):
    """client: the Anthropic client (default: the real one)."""
    passed = failed = shown = 0
    spent = 0.0
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        log_dir, log.LOG_DIR = log.LOG_DIR, folder / "logs"
        try:
            results = [(path, case, await replay_one(case, folder / path.stem, model, client)) for path, case in cases]
        finally:
            log.LOG_DIR = log_dir
        for path, case, (reply, called, questions, (ok, problems)) in results:
            spent += reply.cost
            mark = "ok  " if ok else "FAIL" if ok is False else "read"
            say(f"{mark} {path.stem}: {case['english']!r}")
            say(f"     {reply.model}, {reply.seconds:.1f} s, ${reply.cost:.4f}; tools: {', '.join(called) or 'none'}"
                + (f"; asked: {len(questions)}" if questions else ""))
            if case.get("expected_tools") is not None:
                say(f"     expected: {', '.join(case['expected_tools']) or 'no tools'}")
            elif case.get("should"):
                say(f"     he wanted: {case['should']}")
            for problem in problems:
                say(f"     !! {problem}")
            say(f"     reply: {reply.text[:200]}")
            passed += ok is True
            failed += ok is False
            shown += ok is None
    say(f"\n{passed} passed, {failed} failed, {shown} to read (ruled fails); ${spent:.3f}.")
    return passed, failed


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--limit", type=int, help="only the first N cases")
    parser.add_argument("--model", choices=sorted(MODELS), help="answer everything on this model")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    load_env()
    cases = load_cases()[:args.limit]
    if not cases:
        print(f"No cases in {CASES_DIR}: run `python -m natro_agent.evaluate review`, then `export`.")
        return
    _, failed = asyncio.run(replay(cases, args.model))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
