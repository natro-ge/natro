# Natro's protocol

The messages between Natro's server (`server/natro_agent/server.py`) and the devices, over one
WebSocket each: the contract the desktop app (`desktop/src-tauri/src/brain.rs`) and the phone app
(`android/app/src/main/java/dev/natro/Natro.kt`, with `NatroConnection.kt` and `NatroMessages.kt`) implement. A device connects to `NATRO_LISTEN`
(over Tailscale) and sends its hello first. The files named below (`chats.py`, `pending.py`,
`tools.device_tools`...) are in `server/natro_agent/`.

## Messages

Protocol: JSON text messages, plus one binary message right after each "audio" message (the
recording, 16 kHz mono 16-bit PCM) and each "file_part" message (the next piece of a file).

```
Device to Natro:
  {"type": "hello", "device": "pc", "label": "PC", "token": "...", "tools": [...], "files": true,
   "chat": true, "queue": true, "reminders": true, "jobs": true,
   "alerts": true, "watch_notifications": true, "questions": true, "places": true, "cards": true, "version": 300,
   "phone_messages": true, "say": true, "clipboard": true, "works_on": "pc"}
                                                                    first; tools as in tools.device_tools;
                                                                    files: it can send and receive files;
                                                                    chat: it shows the shared chat (chats.py);
                                                                    queue: it asks about requests kept for
                                                                    it while it was offline (pending.py);
                                                                    reminders: it shows them (reminders.py);
                                                                    jobs: it shows background jobs that are
                                                                    done (jobs.py); alerts: it shows what
                                                                    watchers saw; watch_notifications: it
                                                                    matches its notifications to the rules
                                                                    it's sent (watchers.py); questions: it
                                                                    asks Natro's questions that are asked on
                                                                    another device too, to answer them there;
                                                                    phone_messages: it shows the messages that
                                                                    come to the phone (below); say: it says
                                                                    what it's told to out loud (aloud.py);
                                                                    clipboard: it shares its clipboard's text
                                                                    (below);
                                                                    places: it checks where it is against the
                                                                    places it's sent (places.py); cards: it
                                                                    shows his cards full screen (cards.py);
                                                                    version: its app's build (app_updates.py);
                                                                    works_on: where its switch says its
                                                                    requests work, itself or the other
                                                                    device (works_on.py; none: no switch)
  {"type": "text", "id": "r1", "text": "open Chrome"}               a typed request, in English
  {"type": "audio", "id": "r2"} + recording                         a spoken request, in Georgian; with
                                                                    "dictate": true, only its words come back
                                                                    (dictated: text, georgian), for the chat box
  {"type": "text", "id": "r4", "text": "as Word", "files": ["C:\\...\\a.pdf"]}
                                                                    files: (a text or audio request, optional) ones
                                                                    he attached for Natro, by their full paths on
                                                                    this device: she asks for them (file_request,
                                                                    to "Natro") as she needs them
  {"type": "audio", "id": "r3", "answer_to": "q1"} + recording      a spoken yes or no to a question
  {"type": "audio", "id": "r6", "follow_up": true} + recording      said in the seconds after a reply with "listen"
                                                                    (follow_ups.py): a spoken request, or, with
                                                                    no words she can use, nothing_heard and no reply
  "locked": true                                                    on a text or audio request: the phone's screen
                                                                    is locked, so anyone may have made it, and what
                                                                    only he should see (his money) isn't given
  {"type": "answer", "id": "q1", "yes": true, "all": true, "device": "phone"}    a yes or no by key or tap (all: Yes to all); device: whose
                                                                    question it is, when it's the other's
                                                                    ("natro": a background job's, in the chat)
  {"type": "tool_result", "id": "c1", "ok": true, "result": "...",
   "picture": {"mime": "image/jpeg", "name": "...", "data": "<base64>"}}
                                                                    the result of a tool_call; picture
                                                                    (optional): for the chat, and Claude
                                                                    sees it with the result
  {"type": "picture", "id": "p1", "mime": "image/jpeg", "name": "..."} + its bytes
                                                                    a picture he sent, for the chat; Claude
                                                                    sees it with his next request
  {"type": "chat_clear"}                                            New chat: on both devices, and Natro
                                                                    starts a new conversation
  {"type": "cancel", "id": "r2"}                                    stop a request: no more tool calls, no reply
  {"type": "spoken", "id": "r2", "seconds": 1.2}                    it started saying that request's reply this
                                                                    long after the reply came (for the dashboard:
                                                                    timing.py)
Natro to device:
  {"type": "welcome", "spent": 0.42, "budget": 15}                  hello accepted; this month's spending (USD)
  {"type": "english", "id": "r2", "text": "..."}                    the translation, in pieces as it's written;
                                                                    all of them come before its "heard"
  {"type": "heard", "id": "r2", "georgian": "...", "english": "..."}  what the voice pipeline heard
  {"type": "reply_text", "id": "r1", "text": "..."}                 the reply, in pieces as it's written
  {"type": "step", "id": "r1", "text": "Opening Spotify", "icon": "app", "app": "Spotify"}
                                                                    what she's doing (steps.py; "app" optional)
  {"type": "reply", "id": "r1", "text": "...", "model": "...", "cost": 0.004, "seconds": 2.1,
   "spent": 0.43, "budget": 15, "tools": [...], "said": true, "listen": 6}
                                                                    show and speak it; tools: what ran, for
                                                                    the PC app's verbose records; said (only
                                                                    when true): it was said out loud already
                                                                    (say), so don't speak it again; listen (only
                                                                    after a spoken request, and not always): once
                                                                    she's quiet he can go on by just talking, for
                                                                    this many seconds before he starts
  {"type": "nothing_heard", "id": "r6", "spent": 0.43, "budget": 15}
                                                                    a follow_up with no words she can use: the
                                                                    request is over, with no reply
  {"type": "confirm", "id": "q1", "question": "...", "details": "...", "request": "pc:r3"}
                                                                    ask the owner yes or no; request: the chat
                                                                    entry it's for ("natro:jb1": a background
                                                                    job's, shown there); many: it may offer Yes to all
  {"type": "tool_call", "id": "c1", "name": "open_app", "args": {...}, "request": "pc:r3"}
                                                                    run one of the device's tools; request:
                                                                    the chat entry it's for
  {"type": "answered", "id": "q1", "yes": true}                     his answer, given on the other device
  {"type": "question_elsewhere", "id": "q1", "device": "phone", "label": "phone", "question": "...",
   "details": "..."}                                                Natro asks on another device (its confirm):
                                                                    ask here too; answer as answer with device.
                                                                    A device that connects is sent those still
                                                                    waiting
  {"type": "question_done", "id": "q1", "device": "phone", "label": "phone", "yes": true}
                                                                    that question is over: answered (anywhere),
                                                                    or (yes: null) not, and given up on
  The shared chat (chats.py): chat_entry, chat_all, chat_picture + bytes, chat_cleared. Requests kept
  for this device while it was offline (pending.py): queued. Reminders (reminders.py): reminder, and
  reminder_snoozed after the device's reminder_snooze. Background jobs (jobs.py): job_done, titled for a
  routine's run (routines.py), and kept for a device that shows jobs when none is online. Watchers
  (watchers.py): alert, with answers on one he can answer, and alert_answered after the device's
  alert_answer; watch_rules; from the device, notification_matched. An alert with private (his money,
  finance_events.py) shows only "A money notice" on a locked screen. What's open (open_items.py): open, after
  the device's open_get. The panels beside it (panels.py): panel (name, title, summary, groups, link;
  off when there's none), after the device's panel_get with a name (money: the PC only; gym). The Settings window's keys
  (keys.py): keys, both ways. Saying something out loud when he asks, whatever "Speak replies" says
  (aloud.py): say. Where a device's requests work, its switch (works_on.py): works_on, both ways, and online
  (which of the owner's devices are), to the devices that have it.
  His places (places.py), for a device that checks them itself; where it is otherwise stays on it:
  {"type": "place_rules", "places": [{"id": "pl1", "name": "Gym", "lat": 41.54, "lng": 45.0, "radius": 150,
   "cards": [{"id": "ct1", "card": "cd1", "name": "Carrefour", "on": "arrived", "every": false}]}]}
                                                                    (Natro to device) all of them, when it
                                                                    connects and whenever they change; cards
                                                                    (if any): what it shows itself when it
                                                                    gets there or leaves, even with no signal
  {"type": "place_event", "id": "pl1", "event": "arrived", "at": 1761000000000}
                                                                    (device to Natro) it got to one ("arrived")
                                                                    or left it ("left"); at: when, in ms, as one
                                                                    from while it was offline is sent later
  The phone's app, updated over the air (app_updates.py):
  {"type": "app_update", "version": 301, "size": 69000000, "sha256": "...", "path": "/app/natro.apk"}
                                                                    (Natro to device) a newer build: fetched
                                                                    over HTTP from Natro's address, with the
                                                                    device token as X-Natro-Token
  {"type": "app_update_check"}                                      (device to Natro) he asked, in Settings:
                                                                    app_update if there's a newer build, else
  {"type": "app_current", "version": 301}                           (Natro to device) this is the newest
  His cards (cards.py), pictures to show full screen at the till:
  {"type": "card", "id": "cd1", "name": "Carrefour", "mime": "image/jpeg", "show": true, "ended": ""} + bytes
                                                                    (Natro to device) show: now, else keep a
                                                                    copy; ended: the day it ended, if it has
  {"type": "card_get", "id": "cd1", "show": false}                  (device to Natro) a copy of one a place
                                                                    names (show: it's needed now, and missing)
  A chat on Instagram or Messenger wrote (people.py): person, for Natro's address book, which send_message
  (sending.py) finds people in.
  Messages that come to the phone (WhatsApp, texts...), for the devices that show them, to answer there
  (phone_messages.py); the phone answers in the message's own app (its reply_message tool), from its notification or, once that's gone, a
  Reply it kept:
  {"type": "phone_message", "key": "...", "app": "WhatsApp", "title": "Nino", "text": "...", "reply": true}
                                                                    (phone to Natro) a message came; reply: it
                                                                    can be answered from its notification
  {"type": "phone_message_gone", "key": "..."}                     (phone to Natro) its notification went
  {"type": "phone_message", "id": "pm1", "app": "WhatsApp", "title": "Nino", "text": "...", "reply": true,
   "device": "phone", "label": "phone"}                            (Natro to device) show it
  {"type": "phone_message_gone", "id": "pm1"}                       (Natro to device) it's read or gone (his
                                                                    answer typed meanwhile still goes)
  {"type": "message_reply", "id": "r5", "to": "pm1", "text": "..."}  (device to Natro) his answer, typed: a
                                                                    request answered with reply or error
  {"type": "error", "id": "r2", "message": "..."}
  {"type": "cancelled", "id": "r2"}                                 the request is stopped: any tool_call
                                                                    before this was still for it
```

## Files

Files, between devices that said "files" in their hello (files.py). Either way, a file goes as
file_offer (up) or file_incoming (down), then file_part + its bytes (at most 512 KB) again and again,
then file_end; whoever gets it answers each part with file_got, and the sender sends on only while
less than 2 MB is unanswered. Ids are made by whoever starts the file and are unique across devices
and restarts ("pc-...", "phone-...", "natro-...").

```
Device to Natro:
  {"type": "file_offer", "id": "pc-1", "to": "phone", "name": "report.pdf", "size": 120000}
                                                                    a file for the other device: its parts follow
  {"type": "file_part", "id": "pc-1"} + bytes                       (either way) the next piece
  {"type": "file_end", "id": "pc-1"}                                (either way) that was all of it
  {"type": "file_got", "id": "pc-1", "bytes": 1048576}             (either way) this much has arrived
  {"type": "file_saved", "id": "pc-1", "name": "report (1).pdf"}    the file that came down is saved, as name
  {"type": "file_failed", "id": "pc-1", "message": "..."}           (either way) giving up on it: sending it,
                                                                    saving it, or a file_request
Natro to device:
  {"type": "file_request", "id": "natro-1", "path": "C:\\...", "to": "phone"}  send this file (the owner asked
                                                                    Natro): file_offer with this id, or file_failed
  {"type": "file_sent", "id": "pc-1", "waiting": false}             all of it is on the server; waiting: the
                                                                    other device is offline and gets it when it's back
  {"type": "file_delivered", "id": "pc-1", "to": "phone", "name": "report (1).pdf"}  the other device saved it
  {"type": "file_incoming", "id": "pc-1", "from": "pc", "name": "report.pdf", "size": 120000}
                                                                    a file from the other device: its parts follow
```

## The clipboard

Text between the clipboards of devices that said "clipboard" in their hello (clipboard.py). Never kept on
disk; for a device that's offline, the latest waits in memory for an hour.

```
Device to Natro:
  {"type": "clipboard", "to": "phone", "text": "..."}               his clipboard, for the other device's
  {"type": "clipboard_text", "id": "cb1", "text": "..."}            its clipboard, as asked; or with
                                                                    "error": "..." instead of text, why it can't
                                                                    say (the phone, with its app not in front)
Natro to device:
  {"type": "clipboard", "from": "pc", "text": "..."}                put this on the clipboard and say so
                                                                    briefly; from "Natro": text she put there
                                                                    (her reply says so)
  {"type": "clipboard_sent", "to": "phone", "waiting": false}       his clipboard went on; waiting: that
                                                                    device is offline, and gets it if it's
                                                                    back within the hour
  {"type": "clipboard_failed", "to": "phone", "message": "..."}     it didn't
  {"type": "clipboard_request", "id": "cb1"}                        say what's on the clipboard
                                                                    (clipboard_text)
```
