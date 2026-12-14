"""Outside text can inform her, but only he can make her act: the house rule in NATRO.md, kept by the server too, as
a line in a prompt can be talked around.

- A tool READS (on the READS list: it looks something up, changes nothing, sends nothing he didn't ask for) or ACTS
  (everything else, so a new tool is on the safe side until it's listed here).
- A tool on the OUTSIDE list returns text other people wrote (email, web pages, search results, documents, his
  notifications and texts). Once one has run in a conversation, it's tainted until the conversation ends: every
  tool that acts asks him first, and the question is the server's words for the very call (tool_calls
  .plain_question), never her sentence, which the outside text might have written.
- In a routine nobody is there to answer: a tool that asks first isn't run at all (she says in her reply what she
  would have done), and neither is one that acts once the routine has read outside text. A background job he asked
  for still asks him, as he's about.

Left out on purpose: what's on his screens (pc_screen, phone_screen, screenshots, "this"), as he's looking at it and
screen control would ask at every step, with risky taps, clicks and keys asking already; his calendar (events he has);
his own files, notes, memory and history. web_page reads freely after a search, though its address could carry what
she knows out: the common "search, then read the page" would ask every time otherwise.
"""
from natro_agent.jobs import RUNNING

READS = frozenset({
    "briefing", "calendar_events", "cards_list", "drive_read", "drive_search", "finance_now",
    "financist", "gmail_labels", "gmail_read", "gmail_search", "gym_coach", "gym_log", "history_search", "jobs_list",
    "notes_list", "notes_read", "notes_search", "pc_browser_page", "pc_browser_tabs", "pc_find", "pc_list_open_apps",
    "pc_read_file", "pc_screen", "pc_screenshot", "pc_search_file_contents", "pc_search_files", "pc_this",
    "pc_wait_for", "phone_contacts", "phone_location", "phone_next_alarm", "phone_notifications", "phone_read_sms",
    "phone_screen", "phone_screenshot", "phone_search_files", "phone_this", "places_list", "reminders_list",
    "routines_list", "sheets_read", "spotify_library", "spotify_now_playing", "tasks_list", "travel_plan",
    "travel_routes", "travel_time", "watchers_list", "weather", "web_page", "web_search", "week_plan", "week_review",
    "whats_open",
})

OUTSIDE = frozenset({
    "gmail_read", "gmail_search", "web_search", "web_page", "drive_read", "drive_search", "sheets_read",
    "pc_browser_page", "phone_notifications", "phone_read_sms",
})

TAINTED = ("This conversation has read text from outside (an email, a web page, a message), so I'm asking before "
           "anything that acts. ")
UNATTENDED = ("Not done: this is a routine, and nobody is there to say yes. Say in your reply what you would have "
              "done, so he can ask for it.")
UNATTENDED_TAINTED = ("Not done: this routine has read text from outside (an email, a web page), and nobody is "
                      "there to say yes to what acts after that. Say in your reply what you would have done.")


def acts(tool):
    return tool.name not in READS


def outside(tool):
    """Its result is text others wrote. An MCP server's tools count (Tool.outside), as nothing here knows what they
    return."""
    return tool.outside or tool.name in OUTSIDE


def unattended():
    """In a routine's run: nobody is there to answer."""
    job = RUNNING.get()
    return bool(job is not None and job.routine)


def check(tool, tainted):
    """Before a call: (refused, must_ask). refused is the text Claude gets instead of a result, or "".
    must_ask: ask him first even if the tool doesn't, in the server's words."""
    if unattended():
        if tool.confirm:
            return UNATTENDED, False
        if tainted and acts(tool):
            return UNATTENDED_TAINTED, False
        return "", False
    return "", bool(tainted and acts(tool))
