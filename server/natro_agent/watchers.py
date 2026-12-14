"""Watchers: Natro keeps an eye out for what he told her to, and speaks up when it happens, with cheap checks
and no model call.

Kinds:
  email          an unread email from someone (Gmail's from:, a name or an address), and if he said so about
                 something (words in it), checked every EMAIL_SECONDS: "Nino emailed: Dinner on Friday."
  notification   a notification on his phone, from an app and/or with words in it. The phone matches its own
                 notifications (it's sent the rules: watch_rules) and sends only those that match
                 (notification_matched): "Bank of Georgia: You received 500 GEL."
  meetings       a heads-up before each timed event in his calendar: "Dentist at City clinic in 10 minutes."
                 There's one from the start; cancelling it stops them. With travel time (travel.py), an event at a
                 place further away than that gives the heads-up as long before he has to leave instead: "Leave
                 in 10 minutes for Dentist at City clinic: about 25 minutes by car from where you are; it starts
                 at 15:00." Then "Time to leave for..." when it's time, and a word if the leave time moves
                 LEAVE_MOVED_MINUTES or more earlier after the heads-up: "Traffic: leave at 14:22, 8 minutes earlier,
                 for Dentist." Meetings are looked at MEETINGS_AHEAD ahead, so a long trip is warned about in time, and
                 their trips first looked up within TRIP_AHEAD of their start. By public transport the leave time is
                 from the timetable, by car the traffic expected then (Travel.leaving). The trip starts where his
                 phone is (its location tool, while it's online and allowed), else at his home address, and goes by
                 NATRO_TRAVEL_MODE unless the event says otherwise ("by car", "by bus", "on foot"...). A place that's
                 one of his (places.py) goes to its point. Nothing's said to leave when his phone is already there:
                 within its radius if it's one of his, else within THERE_KM. His On my way, on any of these, stops the
                 rest of that meeting's: going or not, he's dealt with it. So does leaving Home from LEFT_EARLY before
                 the leave time.

A watcher goes after its first match (once), at the end it was given (until: "for this week", "till Friday"), or
stays. In quiet hours (quiet.py) an alert that isn't urgent is held, and shown when they end. An urgent one (meetings always) is said out loud where he
is; the rest only show. An alert goes to every device that says "alerts" in its hello and into the chat; one
that no device could show waits for one until it's stale (an email's or a notification's after STALE_HOURS, a
meeting's once it starts). The next request a model answers hears of an email or a notification (Sonnet answers
it). Kept in watchers.json.

Natro to device:
  {"type": "alert", "id": "al3", "text": "Nino emailed: Dinner on Friday.", "kind": "email", "urgent": false,
   "speak": false}                   speak: on this device (an urgent one, on the device he used last)
                                     with "answers": [{"id": "going", "text": "On my way"}] on one he can answer
  {"type": "alert_answered", "id": "al3", "ok": true, "text": "OK, no more alerts for Dentist."}
  {"type": "watch_rules", "rules": [{"id": "w2", "app": "Bank of Georgia", "words": "transfer"}]}
                                     to devices that say "watch_notifications" in their hello: what to look
                                     for in its notifications (on connecting, and whenever they change)
Device to Natro:
  {"type": "notification_matched", "rule": "w2", "app": "Bank of Georgia", "title": "...", "text": "..."}
  {"type": "alert_answer", "id": "al3", "answer": "going"}
"""
import asyncio
import itertools
import json
import re
import time
from datetime import datetime, timedelta
from email.utils import parseaddr

from natro_agent import log, quiet
from natro_agent.config import timezone
from natro_agent.google_tools import as_moment, header_map, parse_when
from natro_agent.places import meters
from natro_agent.tools import Tool, ToolError
from natro_agent.travel import COORDINATES, MODE_WORDS, minutes_words

CHECK_SECONDS = 30
EMAIL_SECONDS = 120
# Meetings are looked up this far ahead, this often.
MEETINGS_AHEAD = timedelta(hours=24)
MEETINGS_SECONDS = 300
MEETING_MINUTES = 10
# Time to spare when saying when to leave; the trip is first looked up this long before the meeting, then again this
# often (more often once it's near the time to leave, as he may have moved), and where his phone is, at most this often.
LEAVE_SPARE_MINUTES = 5
TRIP_AHEAD = timedelta(hours=12)
TRIP_SECONDS = 1800
TRIP_NEAR_SECONDS = 600
NEAR = timedelta(minutes=45)
PLACE_SECONDS = 300
# How much earlier the leave time moves, after the heads-up, for him to hear of it.
LEAVE_MOVED_MINUTES = 5
# A trip this short from where his phone is: he's there.
THERE_KM = 0.3
GOING = "going"
ANSWERS = [{"id": GOING, "text": "On my way"}]
# Leaving Home from this long before the leave time is leaving for the meeting.
LEFT_EARLY = timedelta(minutes=30)
# How he goes, when the event says so. Only clear words, as a place's name may be "Metro City" or "Bus station".
MODE_WORDS_IN_EVENT = (("walk", re.compile(r"\b(?:on foot|walking|walk there)\b", re.IGNORECASE)),
                       ("bicycle", re.compile(r"\b(?:by bike|by bicycle|cycling)\b", re.IGNORECASE)),
                       ("transit", re.compile(r"\bby (?:bus|metro|subway|train|public transport)\b", re.IGNORECASE)),
                       ("drive", re.compile(r"\b(?:by car|by taxi|driving)\b", re.IGNORECASE)))
# A meeting's "place" that's a link or a call, not somewhere to go.
ONLINE = re.compile(r"https?://|www\.|zoom|meet\.google|teams|skype|webex|online|discord|phone call", re.IGNORECASE)
STALE_HOURS = 12
MOST = 50
MOST_SEEN = 50
ALERT_CHARS = 240
KINDS = ("email", "notification", "meetings")


def ms(moment):
    return int(moment.timestamp() * 1000)


def short(text, length=ALERT_CHARS):
    text = " ".join(str(text or "").split())
    return text if len(text) <= length else text[:length - 1].rstrip() + "…"


def sender(from_header):
    """"Nino Beridze <nino@example.com>" -> "Nino Beridze"; a bare address stays itself."""
    name, address = parseaddr(from_header or "")
    return name or address or "Someone"


def describe(item):
    """A watcher in words, for the list and for her reply."""
    if item["kind"] == "email":
        about = f" about \"{item['about']}\"" if item.get("about") else ""
        return f"an email from {item['from']}{about}"
    if item["kind"] == "notification":
        return f"a notification on his phone {notification_words(item)}"
    return f"a heads-up {item['minutes']} minutes before each meeting"


def notification_words(item):
    """"from Bank of Georgia with "transfer"", or either half."""
    parts = [f"from {item['app']}" if item.get("app") else "", f"with \"{item['words']}\"" if item.get("words") else ""]
    return " ".join(part for part in parts if part)


class Watchers:
    """path: watchers.json. devices: name -> device, while connected (the agent's). google: a
    google_tools.Google, or None (then no email or meeting watchers work). travel: a travel.Travel, for when
    to leave for a meeting (None, or one without a key or a home address: only the heads-up).

    The server sets deliver(alert) -> whether any device showed it."""

    def __init__(self, path, devices, google=None, travel=None):
        self.path = path
        self.devices = devices
        self.google = google
        self.travel = travel
        self._trips = {}  # a meeting's key -> (its trip, or None; when it was looked up)
        self._place = (None, 0.0)  # where his phone is ("lat,lng", or None), and when (monotonic) it was asked
        self.deliver = lambda alert: False
        self.now = lambda: datetime.now(timezone())
        self._ids = itertools.count(1)
        self._events = []  # the meetings ahead, as Google gave them
        self._events_at = 0.0  # when (monotonic) they were looked up
        self._mail_at = 0.0
        self.items, self.waiting, self.told = self._load()
        if getattr(travel, "places", None):
            travel.places.listeners.append(self.place_event)

    def tools(self):
        return [
            Tool("watch",
                 "Keep an eye out for something and tell him when it happens, with no need to ask again: an email "
                 "from someone (kind email: from, and about if he said what it's about), a notification on his "
                 "phone (kind notification: app and/or words in it), or heads-ups before his meetings (kind "
                 "meetings: minutes; for one at a place he has to travel to, the heads-up comes that long before "
                 "he has to leave, with the trip from where his phone is). once: only the next time (\"tell me when Nino's email comes\"); otherwise "
                 "every time (\"always tell me when Nino emails\"). urgent: he wants it said out loud right away; "
                 "otherwise it's only shown.",
                 {"type": "object", "properties": {
                     "kind": {"type": "string", "enum": list(KINDS)},
                     "from": {"type": "string", "description": "Email: who it's from, a name or an address."},
                     "about": {"type": "string", "description": "Email: words it must have, if he said."},
                     "app": {"type": "string", "description": "Notification: the app's name (\"Bank of Georgia\", "
                                                             "\"WhatsApp\", \"Messages\")."},
                     "words": {"type": "string", "description": "Notification: words it must have (a sender's "
                                                               "name, \"transfer\")."},
                     "minutes": {"type": "integer", "description": "Meetings: how long before; default 10."},
                     "once": {"type": "boolean"},
                     "urgent": {"type": "boolean"},
                     "until": {"type": "string", "description": "When to stop, if he said (\"this week\", \"till "
                                                               "Friday\"): 2026-10-06 (through that day) or "
                                                               "2026-10-06T15:00."},
                 }, "required": ["kind"]},
                 self.watch, "natro", changes=True, final=True),
            Tool("watchers_list",
                 "What you're watching for him (with ids), and what you told him lately.",
                 {"type": "object", "properties": {}}, self.list, "natro"),
            Tool("watchers_cancel",
                 "Stop watching for something, by its id (from watchers_list).",
                 {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]},
                 self.cancel, "natro", changes=True),
        ]

    # Tools

    async def watch(self, args):
        kind = args.get("kind")
        if kind not in KINDS:
            raise ToolError(f"kind is one of: {', '.join(KINDS)}.")
        if len(self.items) >= MOST:
            raise ToolError(f"There are already {MOST} watchers: cancel some first.")
        now = self.now()
        item = {"id": f"w{int(time.time() * 1000):x}{next(self._ids)}", "kind": kind, "once": bool(args.get("once")),
                "urgent": bool(args.get("urgent")), "made": ms(now)}
        later = ""
        if str(args.get("until") or "").strip():
            end = parse_when(str(args["until"]))
            end = as_moment(end) + timedelta(days=1) if not isinstance(end, datetime) else end  # through that day
            if end <= now:
                raise ToolError("until is already past.")
            item["until"] = ms(end)
        if kind == "email":
            if not self.google:
                raise ToolError("His Google account isn't signed in, so you can't watch his email.")
            item["from"] = short(args.get("from"), 100)
            item["about"] = short(args.get("about"), 100)
            if not item["from"]:
                raise ToolError("Say who the email is from (from).")
            item["seen"] = []
            when = "the next time" if item["once"] else "whenever"
            said = f"OK, I'll tell you {when} {item['from']} emails" + (f" about {item['about']}." if item["about"] else ".")
        elif kind == "notification":
            item["app"] = short(args.get("app"), 60)
            item["words"] = short(args.get("words"), 100)
            if not item["app"] and not item["words"]:
                raise ToolError("Give the app, the words in it, or both.")
            when = "the next time" if item["once"] else "whenever"
            said = f"OK, I'll tell you {when} your phone gets a notification {notification_words(item)}."
            if not any(getattr(device, "watch_notifications", False) for device in self.devices.values()):
                later = " (His phone isn't connected: it starts watching when it's back.)"
        else:
            if not self.google:
                raise ToolError("His Google account isn't signed in, so you can't watch his calendar.")
            try:
                minutes = int(args.get("minutes") or MEETING_MINUTES)
            except (TypeError, ValueError):
                raise ToolError("minutes is a number.")
            if not 1 <= minutes <= 120:
                raise ToolError("minutes is from 1 to 120.")
            item.update(minutes=minutes, urgent=True, once=False)
            self.items = [old for old in self.items if old["kind"] != "meetings"]  # one is enough
            said = f"OK, I'll give you a heads-up {minutes} minutes before each meeting."
        if item.get("until"):
            said = f"{said[:-1]}, until {until_words(item, now)}."
        self.items.append(item)
        self._save()
        if kind == "notification":
            self._push_rules()
        log.write("watcher", event="set", id=item["id"], what=describe(item))
        return f"{said}\nWatcher {item['id']}: {describe(item)}.{later}"

    async def list(self, args):
        lines = []
        for item in self.items:
            how = ", once" if item["once"] else ""
            how += ", said out loud" if item["urgent"] else ""
            how += f", until {until_words(item, self.now())}" if item.get("until") else ""
            lines.append(f"- {item['id']}: {describe(item)}{how}")
        lines = ["Watching for:", *lines] if lines else ["Not watching for anything."]
        recent = [alert for alert in self.told if isinstance(alert, dict) and alert.get("text")]
        if recent:
            lines.append("Told him lately:")
            lines += [f"- {datetime.fromtimestamp(alert['due'] / 1000, timezone()):%a %H:%M}: {alert['text']}"
                      for alert in recent[-10:]]
        return "\n".join(lines)

    async def cancel(self, args):
        wanted = str(args.get("id") or "").strip()
        for item in self.items:
            if item["id"] == wanted:
                self._remove(item)
                log.write("watcher", event="cancelled", id=wanted)
                return f"Stopped watching for {describe(item)}."
        raise ToolError(f"There's no watcher {wanted!r}: watchers_list has their ids.")

    def _remove(self, item):
        self.items.remove(item)
        self._save()
        if item["kind"] == "notification":
            self._push_rules()

    # Checking

    async def run(self):
        """Check, forever (the server runs it as a task)."""
        while True:
            try:
                await self.check()
            except Exception as e:  # one bad check must not stop the others
                log.write("error", step="watchers", error=repr(e))
            await asyncio.sleep(CHECK_SECONDS)

    async def check(self):
        now = self.now()
        self._expire(now)
        self._unhold(now)
        if not self.google:
            return
        if any(item["kind"] == "meetings" for item in self.items):
            await self._meetings(now)
        if any(item["kind"] == "email" for item in self.items) and (
                not self._mail_at or time.monotonic() - self._mail_at >= EMAIL_SECONDS):  # the first at once
            self._mail_at = time.monotonic()
            await self._email(now)

    async def _meetings(self, now):
        watcher = next(item for item in self.items if item["kind"] == "meetings")
        if not self._events_at or time.monotonic() - self._events_at >= MEETINGS_SECONDS:
            self._events = await self.google.event_items(now, now + MEETINGS_AHEAD)
            self._events_at = time.monotonic()
        told = {alert.get("key"): alert for alert in self.told if isinstance(alert, dict)}
        going = {str(alert.get("key")).split("#")[0] for alert in self.told if isinstance(alert, dict) and alert.get(GOING)}
        ahead = set()
        for event in self._events:
            start = event.get("start", {}).get("dateTime")
            if not start or declined(event):
                continue
            start = datetime.fromisoformat(start).astimezone(timezone())
            key = f"{event.get('id')}@{start.isoformat()}"
            ahead.add(key)
            left = (start - now).total_seconds()
            if key in going or left <= 0:
                continue
            what = short(event.get("summary") or "A meeting", 80)
            where = f" at {event['location']}" if event.get("location") else ""
            trip = await self._trip(event, key, start, now)
            if trip and trip["leaves"] < start - timedelta(minutes=watcher["minutes"]):
                # Further than the heads-up gives time for: the heads-up comes before he has to leave instead.
                self._leaving(watcher, trip, key, what, where, start, now, told)
                continue
            if key in told or left > watcher["minutes"] * 60:
                continue
            minutes = max(1, round(left / 60))
            text = f"{what}{where} in {minutes} minute{'s' if minutes > 1 else ''}."
            self._alert(watcher, text, now, until=start, key=key)
        for gone in set(self._trips) - ahead:
            del self._trips[gone]

    def _leaving(self, watcher, trip, key, what, where, start, now, told):
        """What's due to be said about leaving for a meeting: each once, under a key of its own."""
        if trip.get("there"):
            return
        leave, headed = trip["leaves"], told.get(key)
        if now >= leave:
            if f"{key}#leave" not in told:
                self._alert(watcher, leave_words(what, where, trip, start, leave, now), now, until=start,
                            key=f"{key}#leave", answers=ANSWERS)
        elif headed is None:
            if now >= leave - timedelta(minutes=watcher["minutes"]):
                self._alert(watcher, leave_words(what, where, trip, start, leave, now), now, until=start, key=key,
                            answers=ANSWERS, leave=ms(leave))
        elif f"{key}#moved" not in told and headed.get("leave"):
            earlier = round((headed["leave"] - ms(leave)) / 60000)
            if earlier >= LEAVE_MOVED_MINUTES:
                word = "Traffic" if trip["mode"] == "drive" else "It's changed"
                self._alert(watcher, f"{word}: leave at {leave:%H:%M}, {earlier} minutes earlier, for {what}{where}.", now,
                            until=start, key=f"{key}#moved", answers=ANSWERS)

    async def first_leaving(self, now):
        """When to leave for today's first meeting at a place he has to go to, in a line, for the briefing; "" if none."""
        if not self.google:
            return ""
        end = now.replace(hour=23, minute=59, second=59, microsecond=0)
        for event in await self.google.event_items(now, end):
            start = event.get("start", {}).get("dateTime")
            if not start or declined(event):
                continue
            start = datetime.fromisoformat(start).astimezone(timezone())
            trip = await self._trip(event, f"{event.get('id')}@{start.isoformat()}", start, now) if start > now else None
            if not trip or trip.get("there"):
                continue
            where = f" at {event['location']}" if event.get("location") else ""
            return (f"Leave at {trip['leaves']:%H:%M} for {short(event.get('summary') or 'A meeting', 80)}{where}: "
                    f"{trip_words(trip)}; it starts at {start:%H:%M}.")
        return ""

    async def _trip(self, event, key, start, now):
        """The trip to a meeting's place from where he is (or home), looked up now and then; None if it has no
        place, it's too far ahead yet, or no trip can be found."""
        place = (event.get("location") or "").strip()
        travel = self.travel
        if not place or ONLINE.search(place) or not travel or not travel.available or start - now > TRIP_AHEAD:
            return None
        known = self._trips.get(key)
        near_from = known[0]["leaves"] if known and known[0] else start
        again = TRIP_NEAR_SECONDS if near_from - now <= NEAR else TRIP_SECONDS
        if known and time.monotonic() - known[1] < again:
            return known[0]
        here = await self._where_he_is()
        if not here and not travel.home:
            return None
        try:
            trip = await travel.leaving(place, here, start - timedelta(minutes=LEAVE_SPARE_MINUTES), mode_of(event),
                                        known[0]["leaves"] if known and known[0] else None, now)
            trip["here"] = bool(here)
            trip["there"] = self._there(here, place, trip)
        except ToolError as e:
            if not known:  # once is enough
                log.write("watcher", event="no_trip", place=place, error=str(e))
            trip = None
        self._trips[key] = (trip, time.monotonic())
        return trip

    def _there(self, here, place, trip):
        """Whether his phone is at the meeting's place: within its radius if it's one of his, else a very short trip."""
        if not here:
            return False
        places = getattr(self.travel, "places", None)
        saved = places.named(place) if places else None
        if saved is None:
            return trip["km"] <= THERE_KM
        found = COORDINATES.fullmatch(here)
        return bool(found) and meters(float(found[1]), float(found[2]), saved["lat"], saved["lng"]) <= saved["radius"]

    def place_event(self, place, event, at, late):
        """He left Home (places.py): if that's for a meeting, he's on his way, and its alerts stop. The next one he
        could be leaving for: from LEFT_EARLY before its leave time until it starts."""
        places = getattr(self.travel, "places", None)
        home = places.named("home") if places else None
        if event != "left" or home is None or home["id"] != place["id"]:
            return
        left = datetime.fromtimestamp(at / 1000, timezone())
        for key, (trip, _) in sorted(self._trips.items(), key=lambda known: known[0].rsplit("@", 1)[1]):
            start = datetime.fromisoformat(key.rsplit("@", 1)[1])
            if trip and trip["leaves"] - LEFT_EARLY <= left < start:
                self.told = (self.told + [{"id": f"al{int(time.time() * 1000):x}{next(self._ids)}", "key": f"{key}#left",
                                           GOING: True, "due": at, "until": ms(start)}])[-MOST:]
                self._save()
                log.write("watcher", event="going", by="left_home", key=key)
                return

    async def _where_he_is(self):
        """Where his phone is, as "lat,lng" (asked at most every PLACE_SECONDS); None when it's offline, or
        can't say."""
        place, asked = self._place
        if asked and time.monotonic() - asked < PLACE_SECONDS:
            return place
        phone = self.devices.get("phone")
        tool = next((tool for tool in phone.tools() if tool.name == "phone_location"), None) if phone else None
        place = None
        if tool:
            try:
                found = COORDINATES.search(str(await asyncio.wait_for(tool.run({}), 30)))
                place = f"{found.group(1)},{found.group(2)}" if found else None
            except Exception as e:  # off, not allowed, no fix: from home
                log.write("watcher", event="no_place", error=str(e)[:200])
        self._place = (place, time.monotonic())
        return place

    async def _email(self, now):
        for watcher in [item for item in self.items if item["kind"] == "email"]:
            since = int(watcher["made"] / 1000) - 60
            query = f"in:inbox is:unread after:{since} from:({watcher['from']})"
            if watcher.get("about"):
                query += f" {watcher['about']}"
            messages, _ = await self.google.mail_items(query, max_results=5)
            alerted = False
            for message in reversed(messages):  # oldest first
                if message["id"] in watcher["seen"]:
                    continue
                watcher["seen"] = (watcher["seen"] + [message["id"]])[-MOST_SEEN:]
                headers = header_map(message)
                self._alert(watcher, f"{sender(headers.get('from'))} emailed: "
                                     f"{short(headers.get('subject') or '(no subject)', 140)}", now)
                alerted = True
                if watcher["once"]:
                    break
            if alerted and watcher["once"]:
                self._remove(watcher)

    def messages(self):
        return {"notification_matched": self._notification, "alert_answer": self._answered}

    def _answered(self, device, data):
        """His On my way: the rest of that meeting's alerts stop."""
        id = str(data.get("id") or "")
        alert = next((alert for alert in self.told if isinstance(alert, dict) and alert.get("id") == id), None)
        if alert is None or not alert.get("key") or data.get("answer") != GOING:
            device.post(type="alert_answered", id=id, ok=False, text="That's gone.")
            return
        alert[GOING] = True
        self._save()
        log.write("watcher", event="going", id=id)
        device.post(type="alert_answered", id=id, ok=True, text="OK, no more alerts for that one.")

    def _notification(self, device, data):
        self.matched(str(data.get("rule", "")), str(data.get("app") or ""), str(data.get("title") or ""),
                     str(data.get("text") or ""))

    def matched(self, rule_id, app, title, text):
        """The phone saw a notification that fits a rule."""
        watcher = next((item for item in self.items if item["id"] == rule_id and item["kind"] == "notification"), None)
        if watcher is None:
            return  # cancelled meanwhile
        said = ": ".join(part for part in (short(title, 80), short(text, 160)) if part)
        self._alert(watcher, f"{short(app, 40) or 'Your phone'}: {said}" if said else f"A notification from {app}.",
                    self.now())
        if watcher["once"]:
            self._remove(watcher)

    def _expire(self, now):
        """Watchers past their end go, without a word: he chose when."""
        ended = [item for item in self.items if item.get("until") and item["until"] <= ms(now)]
        for item in ended:
            log.write("watcher", event="ended", id=item["id"])
            self._remove(item)

    def _unhold(self, now):
        """Quiet hours over: the alerts held in them, to his devices (those no device shows keep waiting)."""
        held = [alert for alert in self.waiting if alert.get("held") and alert["held"] <= ms(now)]
        if not held:
            return
        for alert in held:
            self.waiting.remove(alert)
            alert.pop("held")
            if alert["until"] <= ms(now):
                log.write("watcher", event="stale", id=alert["id"])
            elif self.deliver(alert):
                log.write("watcher", event="alert", id=alert["id"], watcher=alert.get("watcher"), held=True)
            else:
                self.waiting.append(alert)
        self._save()

    def _alert(self, watcher, text, now, until=None, key=None, **more):
        alert = {"id": f"al{int(time.time() * 1000):x}{next(self._ids)}", "watcher": watcher["id"],
                 "kind": watcher["kind"], "text": text, "urgent": watcher["urgent"], "due": ms(now),
                 "until": ms(until or now + timedelta(hours=STALE_HOURS)), "key": key, **more}
        self.told = (self.told + [alert])[-MOST:]
        morning = None if watcher["urgent"] else quiet.until(now)
        if morning:
            # Held till the quiet hours end, and stale STALE_HOURS after that rather than after it came.
            alert.update(held=ms(morning), until=max(alert["until"], ms(morning + timedelta(hours=STALE_HOURS))))
            self.waiting.append(alert)
            log.write("watcher", event="held", id=alert["id"], watcher=watcher["id"])
        elif self.deliver(alert):
            log.write("watcher", event="alert", id=alert["id"], watcher=watcher["id"], text=text)
        else:
            self.waiting.append(alert)
            log.write("watcher", event="waiting", id=alert["id"], watcher=watcher["id"])
        self._save()

    # Devices

    def connected(self, device):
        """A device came online: the alerts waiting for one, and (a phone) the notification rules."""
        if getattr(device, "watch_notifications", False):
            device.post(type="watch_rules", rules=self.rules())
        if not getattr(device, "alerts", False) or not self.waiting:
            return
        now = ms(self.now())
        waiting, self.waiting = self.waiting, []
        for alert in waiting:
            if alert.get("held", 0) > now:  # quiet hours: not yet
                self.waiting.append(alert)
            elif alert["until"] <= now:
                log.write("watcher", event="stale", id=alert["id"])
            elif not self.deliver(alert):
                self.waiting.append(alert)
        self._save()

    def rules(self):
        return [{"id": item["id"], "app": item.get("app", ""), "words": item.get("words", "")}
                for item in self.items if item["kind"] == "notification"]

    def _push_rules(self):
        for device in list(self.devices.values()):
            if getattr(device, "watch_notifications", False):
                device.post(type="watch_rules", rules=self.rules())

    # On disk

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # The first time: heads-ups before meetings, as he asked (2026-10-18).
            return [{"id": "w1", "kind": "meetings", "minutes": MEETING_MINUTES, "once": False, "urgent": True,
                     "made": ms(self.now())}], [], []

        def kept(key):
            return [item for item in data.get(key, []) if isinstance(item, dict) and item.get("id")]
        return [item for item in kept("watchers") if item.get("kind") in KINDS], kept("waiting"), kept("told")

    def _save(self):
        partial = self.path.with_suffix(".part")
        partial.write_text(json.dumps({"watchers": self.items, "waiting": self.waiting, "told": self.told},
                                      ensure_ascii=False, indent=1), encoding="utf-8")
        partial.replace(self.path)


def until_words(item, now):
    """When a watcher ends, as "Friday 18 Dec" (through that day) or "Friday 18 Dec 15:00"."""
    end = datetime.fromtimestamp(item["until"] / 1000, now.tzinfo)
    if (end.hour, end.minute) == (0, 0):
        return f"{end - timedelta(days=1):%A %d %b}"
    return f"{end:%A %d %b %H:%M}"


def leave_words(what, where, trip, start, leave, now):
    """"Leave in 10 minutes for Dentist at City clinic: about 25 minutes by car from where you are; it starts at
    15:00." ("Time to leave for ..." once it's time.)"""
    minutes = round((leave - now).total_seconds() / 60)
    when = f"Leave in {minutes} minute{'s' if minutes > 1 else ''} for" if minutes >= 1 else "Time to leave for"
    return f"{when} {what}{where}: {trip_words(trip)}; it starts at {start:%H:%M}."


def trip_words(trip):
    """"about 25 minutes by car from where you are", with the first line to take by public transport."""
    start_from = "where you are" if trip.get("here") else trip["from"]
    first = f", {trip['lines'][0]}" if trip.get("lines") else ""
    return f"about {minutes_words(trip['minutes'])} {MODE_WORDS[trip['mode']]} from {start_from}{first}"


def mode_of(event):
    """How he goes to this meeting, if it says (its title, place or description); None: his usual way."""
    said = " ".join(str(event.get(field) or "") for field in ("summary", "location", "description"))
    return next((mode for mode, words in MODE_WORDS_IN_EVENT if words.search(said)), None)


def declined(event):
    """Whether he said no to the event."""
    return any(person.get("self") and person.get("responseStatus") == "declined"
               for person in event.get("attendees", []))
