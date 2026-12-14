//! The reply box: Natro's answer as text in the top-right corner, in the dock's
//! glass (Reply.svelte).
//!
//! It opens when her reply starts arriving and fills in as it's written. A short
//! reply fades by itself (the page times it, and waits while the mouse is over it);
//! a longer one stays until its ✕ or the next reply. The tray's "Show replies as
//! text" turns it off (remembered as the file `logs/reply-text.off`); a click on
//! the tray icon, the tray's "Show last reply", or a click on the dock brings the
//! last reply back.
//!
//! A reminder that goes off shows here too, with a Snooze link, whatever that
//! switch says, and stays until closed; so does what a background job found, and
//! what a watcher saw (a short one fades by itself, as a reply does).
//!
//! So does what he asked on the phone to have said out loud here ("say on the PC
//! that dinner's ready").
//!
//! So does a message that comes to the phone (WhatsApp, texts...), as a card: who
//! it's from, the app, when, its words, and a box to answer it right there (it goes
//! from the phone, in that message's own app, with no model in between), or in the
//! chat (chat.rs). The window takes the keyboard only while he types in it, and
//! gives it back after. A short one fades by itself (not while he's answering);
//! once it's read on the phone, the box lets go of it, unless he's answering.
//!
//! So does Natro's question on the phone, before something risky, with Yes and No:
//! he can answer it here. Once it's answered (here or on the phone) or she stops
//! waiting, the box lets go of it; its ✕ or Esc only closes the box, and the phone
//! still asks.
//!
//! The window takes clicks (the ✕, links, scrolling) but not the keyboard (but for
//! a message's answer), and it's only as big as the box: the page says how tall it is. While it's open, Esc
//! closes it, from any app (the dock's Esc first, if the dock is open too): Esc is
//! taken from other apps meanwhile, and given back when it closes.

use std::collections::HashMap;
use std::sync::Mutex;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::thread;
use std::time::{Duration, Instant};

use serde::Serialize;
use tauri::{AppHandle, Emitter, Manager, WebviewWindow};
use windows::Win32::Foundation::HWND;
use windows::Win32::UI::Shell::ShellExecuteW;
use windows::Win32::UI::WindowsAndMessaging::{
    GWL_EXSTYLE, GetForegroundWindow, GetWindowLongPtrW, IsWindow, SW_SHOWNORMAL, SWP_SHOWWINDOW,
    SetForegroundWindow, SetWindowLongPtrW, WS_EX_NOACTIVATE,
};
use windows::core::{HSTRING, w};

use crate::dock::{TemporaryKeys, hide, prepare_overlay, set_window_pos, work_area_with_mouse};

/// The window's width (logical pixels): the box and, around it, room for its
/// shadow (MARGIN in Reply.svelte, 20 on each side). Keep in step with Reply.svelte.
const WIDTH: f64 = 440.0;
/// Its height until the page says (logical pixels).
const FIRST_HEIGHT: f64 = 120.0;
/// The messages from the phone kept, to answer with their Reply: the newest.
const MESSAGES: usize = 20;
/// The box is at most this share of the screen's height; it scrolls inside.
const TALLEST: f64 = 0.6;
/// How long the card's bell mutes a conversation.
const MUTE_FOR: Duration = Duration::from_secs(8 * 60 * 60);
/// The page's slide out takes this long (Reply.svelte); the window hides after.
const SLIDE_OUT: Duration = Duration::from_millis(300);

#[derive(Serialize, Clone)]
pub struct ReplyEvent {
    /// "show", "text", "hide", or "gone" (the message shown was read on the phone).
    action: &'static str,
    text: String,
    /// The whole reply has arrived.
    done: bool,
    /// The tallest the box may be with its shadow (logical pixels).
    max_height: f64,
    /// A message from the phone, drawn as a card (text is then its words on one line).
    message: Option<Card>,
}

/// A message that came to the phone, as the box shows it.
#[derive(Serialize, Clone, Debug, PartialEq)]
pub struct Card {
    /// The brain's id for it ("pm3").
    pub id: String,
    /// Who it's from ("Nino"), and in which app ("WhatsApp").
    pub from: String,
    pub app: String,
    pub text: String,
    /// When it came (ms since 1970).
    pub time: u64,
    /// Whether it can be answered from here.
    pub can_reply: bool,
}

/// What makes two messages one conversation: the app and who it's from ("whatsapp|nino").
fn mute_key(card: &Card) -> String {
    format!("{}|{}", card.app.trim().to_lowercase(), card.from.trim().to_lowercase())
}

impl Card {
    /// Whom an answer goes to: "Nino on WhatsApp".
    pub fn to(&self) -> String {
        format!("{} on {}", self.from, self.app)
    }
}

pub struct Reply {
    state: Mutex<State>,
    /// "Show replies as text" (settings.rs remembers it).
    on: AtomicBool,
    /// Moves on each time the box opens or closes; a late hide from before does nothing.
    turn: AtomicU64,
    /// Esc, shared with the dock: taken while the box is open.
    keys: TemporaryKeys,
    /// Conversations he muted with the card's bell (its mute_key), and until when: their messages don't open the box.
    muted: Mutex<HashMap<String, Instant>>,
}

#[derive(Default)]
struct State {
    /// The request the text is the reply to.
    id: Option<String>,
    text: String,
    done: bool,
    shown: bool,
    /// Where the window's top-right corner is (physical pixels), the screen's
    /// scale, and the tallest it may be (logical pixels).
    corner: (i32, i32),
    scale: f64,
    max_height: f64,
    /// As the page laid the box out (logical pixels).
    height: f64,
    /// The phone's question it asks, while she waits for his answer (its key: question_key).
    asking: Option<String>,
    /// Messages from the phone it showed, to answer here or in the chat.
    messages: Vec<Card>,
    /// The message it shows as a card.
    message: Option<Card>,
    /// His answer to a message, typed here, on its way: its request's id (its reply or error shows here).
    sending: Option<String>,
    /// While he types an answer here, the window that had the keyboard before (an HWND), to give it back.
    before: Option<isize>,
}

impl State {
    /// A piece of the reply to `id` as it's written. True if it starts a new reply.
    fn add(&mut self, id: &str, piece: &str) -> bool {
        let new = self.id.as_deref() != Some(id);
        if new {
            self.id = Some(id.to_string());
            self.text.clear();
            self.message = None;
        }
        self.text.push_str(piece);
        self.done = false;
        new
    }

    /// The whole reply to `id` (what was written may have been only part of it). True if it's a new reply.
    fn finish(&mut self, id: &str, text: &str) -> bool {
        let new = self.id.as_deref() != Some(id);
        self.id = Some(id.to_string());
        if new || !text.trim().is_empty() {
            self.text = text.to_string();
            self.message = None;
        }
        self.done = true;
        new
    }

    fn event(&self, action: &'static str) -> ReplyEvent {
        ReplyEvent {
            action,
            text: self.text.clone(),
            done: self.done,
            max_height: self.max_height,
            message: self.message.clone(),
        }
    }
}

impl Reply {
    pub fn new(on: bool, keys: TemporaryKeys) -> Reply {
        Reply {
            state: Mutex::default(),
            on: AtomicBool::new(on),
            turn: AtomicU64::new(0),
            keys,
            muted: Mutex::default(),
        }
    }

    /// Mute the conversation a message belongs to for MUTE_FOR (its messages stop opening the box; they stay on the
    /// phone), and close the box. Until Natro restarts at the latest, so a mute is never lost for good.
    fn mute(&self, app: &AppHandle, id: &str) {
        let card = {
            let state = self.state.lock().unwrap();
            state.messages.iter().chain(&state.message).find(|known| known.id == id).cloned()
        };
        if let Some(card) = card {
            self.muted.lock().unwrap().insert(mute_key(&card), Instant::now() + MUTE_FOR);
        }
        self.close(app);
    }

    fn is_muted(&self, card: &Card) -> bool {
        let mut muted = self.muted.lock().unwrap();
        let now = Instant::now();
        muted.retain(|_, until| *until > now);
        muted.contains_key(&mute_key(card))
    }

    pub fn prepare(&self, app: &AppHandle) -> tauri::Result<()> {
        prepare_overlay(&window(app), false, (WIDTH as i32, FIRST_HEIGHT as i32))?;
        if PAGE_LOADED.load(Ordering::SeqCst) {
            hide(&window(app)); // the page is there already: no need to show it off the screen
        }
        Ok(())
    }

    pub fn is_on(&self) -> bool {
        self.on.load(Ordering::SeqCst)
    }

    /// "Show replies as text" (settings.rs). Off, the box closes and stays closed (until asked for).
    pub fn set_on(&self, app: &AppHandle, on: bool) {
        self.on.store(on, Ordering::SeqCst);
        if !on {
            self.close(app);
        }
    }

    /// A piece of Natro's reply, as she writes it (the brain's reply_text).
    pub fn piece(&self, app: &AppHandle, id: &str, piece: &str) {
        let mut state = self.state.lock().unwrap();
        let new = state.add(id, piece);
        self.update(app, state, new);
    }

    /// Her whole reply (the brain's reply).
    pub fn replied(&self, app: &AppHandle, id: &str, text: &str) {
        let mut state = self.state.lock().unwrap();
        if state.sending.as_deref() == Some(id) {
            state.sending = None;
        }
        if text.trim().is_empty() && state.id.as_deref() != Some(id) {
            return; // nothing to show
        }
        let new = state.finish(id, text);
        self.update(app, state, new);
    }

    /// A word about a file going to or coming from the phone (files.rs), shown even with
    /// "Show replies as text" off: nothing says it out loud. The same key's next word replaces it.
    pub fn notice(&self, app: &AppHandle, key: &str, text: &str) {
        let mut state = self.state.lock().unwrap();
        state.finish(key, text);
        if state.shown {
            let _ = app.emit_to("reply", "reply", state.event("text"));
        } else {
            drop(state);
            self.show(app);
        }
    }

    /// A reminder going off (brain.rs). late: it says itself when it was for.
    pub fn reminder(&self, app: &AppHandle, id: &str, text: &str, late: bool) {
        self.notice(app, id, &reminder_text(id, text, late));
    }

    /// A background job is done (brain.rs): what she found, or why it failed. title: a routine's name, or "".
    pub fn job_done(&self, app: &AppHandle, id: &str, text: &str, ok: bool, title: &str) {
        self.notice(app, id, &job_text(text, ok, title));
    }

    /// Something a watcher saw (brain.rs): "Nino emailed: Dinner on Friday.", with a link for each answer he can give.
    pub fn alert(&self, app: &AppHandle, id: &str, text: &str, answers: &[(String, String)]) {
        self.notice(app, id, &alert_text(id, text, answers));
    }

    /// Something said out loud here that he asked for on another device (brain.rs): "From your phone: ...".
    pub fn said(&self, app: &AppHandle, id: &str, from: &str, text: &str) {
        self.notice(app, id, &said_text(from, text));
    }

    /// A message that came to the phone (brain.rs): a card with who it's from, the app, its words, and a box to
    /// answer it if it can be answered from here.
    pub fn message(&self, app: &AppHandle, card: Card) {
        if self.is_muted(&card) {
            return;
        }
        let mut state = self.state.lock().unwrap();
        state.messages.retain(|known| known.id != card.id);
        state.messages.push(card.clone());
        if state.messages.len() > MESSAGES {
            state.messages.remove(0);
        }
        state.finish(&message_key(&card.id), &message_text(&card));
        state.message = Some(card);
        if state.shown {
            let _ = app.emit_to("reply", "reply", state.event("text"));
        } else {
            drop(state);
            self.show(app);
        }
    }

    /// That message was read on the phone (or answered, or dismissed): the box lets go of it if it still shows it
    /// (the page closes it, unless he's answering it: that still goes).
    pub fn message_gone(&self, app: &AppHandle, id: &str) {
        let mut state = self.state.lock().unwrap();
        state.messages.retain(|known| known.id != id);
        if state.shown && state.id.as_deref() == Some(message_key(id).as_str()) {
            let _ = app.emit_to("reply", "reply", state.event("gone"));
        }
    }

    /// Answer in the chat instead (the card's button): the chat opens answering it.
    fn reply_in_chat(&self, app: &AppHandle, id: &str) {
        let card = {
            let state = self.state.lock().unwrap();
            state.messages.iter().chain(&state.message).find(|known| known.id == id).cloned()
        };
        match card {
            Some(card) => {
                self.close(app);
                app.state::<crate::chat::Chat>().reply_to(app, &card);
            }
            None => self.notice(app, &message_key(id), "That message isn't on your phone any more."),
        }
    }

    /// His answer to the message the card shows, typed in it: it goes from the phone, in that message's app,
    /// and the box says how it went (the brain's reply, or error). False if it couldn't go (offline).
    fn send(&self, app: &AppHandle, id: &str, text: &str) -> bool {
        let text = text.trim();
        let Some(card) = self.state.lock().unwrap().message.clone().filter(|card| card.id == id) else {
            return false;
        };
        if text.is_empty() {
            return true;
        }
        let Some(request) = app.state::<crate::brain::Brain>().send_message_reply(id, text) else {
            return false;
        };
        log::info!("answered a message from the phone in the reply box as {request}");
        self.state.lock().unwrap().sending = Some(request.clone());
        app.state::<crate::chat::Chat>().answered_message(app, &request, &card.to(), text);
        self.keyboard(app, false, true);
        true
    }

    /// While he types an answer in the card, the window takes the keyboard (take), and gives it back after:
    /// to the app that had it (give_back), or not, when he clicked another app.
    fn keyboard(&self, app: &AppHandle, take: bool, give_back: bool) {
        let Ok(hwnd) = window(app).hwnd() else { return };
        let no_activate = WS_EX_NOACTIVATE.0 as isize;
        unsafe {
            let style = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
            if take {
                let front = GetForegroundWindow();
                self.state.lock().unwrap().before.get_or_insert(if front == hwnd { 0 } else { front.0 as isize });
                SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style & !no_activate);
                if !SetForegroundWindow(hwnd).as_bool() {
                    log::warn!("the reply box couldn't take the keyboard");
                }
                return;
            }
            let Some(before) = self.state.lock().unwrap().before.take() else { return };
            SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | no_activate);
            let before = HWND(before as *mut _);
            if give_back && !before.is_invalid() && IsWindow(Some(before)).as_bool() {
                let _ = SetForegroundWindow(before);
            }
        }
    }

    /// Whether that request is an answer typed in the box, still on its way.
    pub fn is_sending(&self, id: &str) -> bool {
        self.state.lock().unwrap().sending.as_deref() == Some(id)
    }

    /// A request failed on the brain: if it's the answer the card sent, the box says why.
    pub fn failed(&self, app: &AppHandle, id: &str, problem: &str) {
        let mut state = self.state.lock().unwrap();
        if state.sending.as_deref() != Some(id) {
            return;
        }
        state.sending = None;
        let new = state.finish(id, problem);
        self.update(app, state, new);
    }

    /// Natro asks on another device (brain.rs): her question there, with Yes and No.
    pub fn question(&self, app: &AppHandle, device: &str, id: &str, label: &str, text: &str) {
        let key = question_key(device, id);
        self.notice(app, &key, &question_text(device, id, label, text));
        self.state.lock().unwrap().asking = Some(key);
    }

    /// That question is over: answered (yes) on the other device, or (None) not, and she stopped waiting.
    /// The box closes, and says what came of it if it's brought back.
    pub fn question_done(&self, app: &AppHandle, device: &str, id: &str, label: &str, yes: Option<bool>) {
        let key = question_key(device, id);
        let mut state = self.state.lock().unwrap();
        if state.asking.as_deref() != Some(key.as_str()) {
            return; // answered here, or the box never asked it
        }
        state.asking = None;
        if state.id.as_deref() != Some(key.as_str()) {
            return; // a reply has taken its place
        }
        state.text = settled(&state.text, &match yes {
            Some(true) => format!("You said yes on your {label}."),
            Some(false) => format!("You said no on your {label}."),
            None => "No answer came, so Natro didn't do it.".into(),
        });
        let shown = state.shown;
        drop(state);
        if shown {
            self.close(app);
        }
    }

    /// The connection to Natro was lost: a question the box asks can't be answered any more.
    pub fn lost(&self, app: &AppHandle) {
        let mut state = self.state.lock().unwrap();
        let Some(key) = state.asking.take() else { return };
        if state.id.as_deref() == Some(key.as_str()) {
            state.text = settled(&state.text, "Lost the connection to Natro.");
            if state.shown {
                let _ = app.emit_to("reply", "reply", state.event("text"));
            }
        }
    }

    /// Its Yes or No, clicked (a link: natro:answer/phone/c4/yes).
    fn answer(&self, app: &AppHandle, link: &str) {
        let Some((device, id, yes)) = answer_link(link) else { return };
        let key = question_key(device, id);
        if self.state.lock().unwrap().asking.as_deref() != Some(key.as_str()) {
            return; // over already (or a second click)
        }
        let sent = app.state::<crate::brain::Brain>().send_answer_for(id, yes, device);
        log::info!("answered {} for the {device} (the reply box)", if yes { "yes" } else { "no" });
        self.state.lock().unwrap().asking = None;
        let words = match (sent, yes) {
            (false, _) => "Natro is offline, so your answer didn't go.",
            (true, true) => "You said yes: Natro goes on with it.",
            (true, false) => "You said no: Natro won't do it.",
        };
        self.notice(app, &key, words);
    }

    fn update(&self, app: &AppHandle, state: std::sync::MutexGuard<'_, State>, new: bool) {
        if state.text.trim().is_empty() {
            return;
        }
        if state.shown {
            let _ = app.emit_to("reply", "reply", state.event("text"));
        } else if new && self.is_on() {
            drop(state);
            self.show(app);
        }
    }

    /// Bring the last reply back (the tray, the dock). False if there's none.
    pub fn show_last(&self, app: &AppHandle) -> bool {
        let has = !self.state.lock().unwrap().text.trim().is_empty();
        if has {
            self.show(app);
        }
        has
    }

    /// The tray icon's click: the last reply if it's closed, closed if it's open. False if there's none.
    pub fn toggle(&self, app: &AppHandle) -> bool {
        if self.state.lock().unwrap().shown {
            self.close(app);
            true
        } else {
            self.show_last(app)
        }
    }

    fn show(&self, app: &AppHandle) {
        // Before the lock: off the main thread this waits for it, and the page's commands there take the lock.
        let Ok(hwnd) = window(app).hwnd() else { return };
        let (work, scale) = work_area_with_mouse();
        let mut state = self.state.lock().unwrap();
        self.turn.fetch_add(1, Ordering::SeqCst);
        state.shown = true;
        state.corner = (work.right, work.top);
        state.scale = scale;
        state.max_height = ((work.bottom - work.top) as f64 / scale * TALLEST).max(200.0);
        if state.height <= 0.0 {
            state.height = FIRST_HEIGHT;
        }
        let event = state.event("show");
        place(hwnd, &state);
        drop(state);
        self.keys.escape("reply", true);
        let _ = app.emit_to("reply", "reply", event);
    }

    /// Slide out and hide (its ✕, Esc, a short reply's time, the tray).
    pub fn close(&self, app: &AppHandle) {
        let mut state = self.state.lock().unwrap();
        if !state.shown {
            return;
        }
        state.shown = false;
        let turn = self.turn.fetch_add(1, Ordering::SeqCst) + 1;
        drop(state);
        self.keyboard(app, false, true); // an answer he was typing: the app before gets the keyboard back
        self.keys.escape("reply", false);
        let hidden = ReplyEvent { action: "hide", text: String::new(), done: true, max_height: 0.0, message: None };
        let _ = app.emit_to("reply", "reply", hidden);
        let app = app.clone();
        thread::spawn(move || {
            thread::sleep(SLIDE_OUT);
            if app.state::<Reply>().turn.load(Ordering::SeqCst) == turn {
                hide(&window(&app));
            }
        });
    }
}

/// The box's page has loaded. A built page (the release app's) can load while the
/// windows are still being made, before the box exists.
static PAGE_LOADED: AtomicBool = AtomicBool::new(false);

/// What the box shows now (None while closed): the page asks when it loads.
#[tauri::command]
pub fn reply_state(app: AppHandle) -> Option<ReplyEvent> {
    PAGE_LOADED.store(true, Ordering::SeqCst);
    let showing = app.try_state::<Reply>().and_then(|reply| {
        let state = reply.state.lock().unwrap();
        state.shown.then(|| state.event("show"))
    });
    if showing.is_none() {
        hide(&window(&app)); // it was shown off the screen only so the page would load
    }
    showing
}

/// The page laid the box out this tall, with its shadow (logical pixels).
#[tauri::command]
pub fn reply_size(app: AppHandle, height: f64) {
    let Some(reply) = app.try_state::<Reply>() else { return };
    let Ok(hwnd) = window(&app).hwnd() else { return };
    let mut state = reply.state.lock().unwrap();
    if (state.height - height).abs() < 0.5 {
        return;
    }
    state.height = height;
    if state.shown {
        place(hwnd, &state);
    }
}

/// The ✕, or a short reply's time is up.
#[tauri::command]
pub fn reply_close(app: AppHandle) {
    app.state::<Reply>().close(&app);
}

/// His answer to the message the card shows (its id), typed in it. False if it couldn't go (offline): the
/// page keeps the text.
#[tauri::command]
pub fn reply_send(app: AppHandle, id: String, text: String) -> bool {
    app.state::<Reply>().send(&app, &id, &text)
}

/// The card's bell: mute that conversation (and close the box).
#[tauri::command]
pub fn reply_mute(app: AppHandle, id: String) {
    app.state::<Reply>().mute(&app, &id);
}

/// He clicked into the card's answer (take), or another app has the keyboard now (it isn't the box's).
#[tauri::command]
pub fn reply_keyboard(app: AppHandle, take: bool) {
    app.state::<Reply>().keyboard(&app, take, false);
}

/// A click on the dock (while Natro isn't asking).
#[tauri::command]
pub fn reply_show(app: AppHandle) {
    app.state::<Reply>().show_last(&app);
}

/// What the box says for a reminder: its words, then the Snooze link (a short
/// reply fades by itself; this, on two lines, stays).
fn reminder_text(id: &str, text: &str, late: bool) -> String {
    let words = if late { text.to_string() } else { format!("**Reminder:** {text}") };
    format!("{words}\n\n[Snooze 10 minutes](natro:snooze/{id})")
}

/// What the box says for an alert: its words, then its answers as links (on two lines, it stays).
fn alert_text(id: &str, text: &str, answers: &[(String, String)]) -> String {
    let links: Vec<String> =
        answers.iter().map(|(answer, words)| format!("[{words}](natro:alert/{id}/{answer})")).collect();
    if links.is_empty() {
        format!("**Heads-up:** {text}")
    } else {
        format!("**Heads-up:** {text}\n\n{}", links.join(" "))
    }
}

/// What the box says for a background job that's done, under a routine's name if it's one's run: it stays until
/// closed (two lines).
fn job_text(text: &str, ok: bool, title: &str) -> String {
    if !ok {
        text.to_string()
    } else if title.is_empty() {
        format!("**Done in the background:**\n\n{text}")
    } else {
        format!("**{title}:**\n\n{text}")
    }
}

/// What the box says for words said out loud here at his asking on another device (from: its name; "" for none,
/// as for a background job).
fn said_text(from: &str, text: &str) -> String {
    if from.is_empty() { text.to_string() } else { format!("**From your {from}:** {text}") }
}

/// The web page for a natrofinance:// link (Finance Planner's docs/CONNECT.md), or None for one it doesn't know.
fn finance_page(link: &str) -> Option<String> {
    let mut parts = link.trim_matches('/').split('/');
    let page = parts.next()?;
    let id = parts.next().and_then(|id| id.parse::<u64>().ok());
    let path = match page {
        "transaction" | "activity" => "/transactions".to_string(),
        "merchant" => format!("/merchants/{}", id?),
        "overview" => "/".to_string(),
        "budgets" | "goals" | "subscriptions" | "networth" | "owed" => format!("/{page}"),
        _ => return None,
    };
    Some(format!("https://fin.tuxa.ge{path}"))
}

#[cfg(test)]
mod finance_links {
    #[test]
    fn a_money_link_opens_its_web_page() {
        assert_eq!(super::finance_page("merchant/12").as_deref(), Some("https://fin.tuxa.ge/merchants/12"));
        assert_eq!(super::finance_page("transaction/5").as_deref(), Some("https://fin.tuxa.ge/transactions"));
        assert_eq!(super::finance_page("budgets").as_deref(), Some("https://fin.tuxa.ge/budgets"));
        assert_eq!(super::finance_page("nowhere"), None);
        assert_eq!(super::finance_page("merchant/x"), None);
    }
}

/// A link in a reply: opened in the browser (web links only), a file that came
/// from the phone, opened or shown in its folder (natro:open/3, natro:show/3), a
/// reminder's Snooze (natro:snooze/<its id>), an alert's answer (natro:alert/<its id>/going),
/// or the Yes or No to a question on the phone (natro:answer/phone/<its id>/yes).
#[tauri::command]
pub fn reply_open(app: AppHandle, url: String) {
    if url.starts_with("natro:answer/") {
        return app.state::<Reply>().answer(&app, &url);
    }
    if let Some(id) = url.strip_prefix("natro:reply/") {
        return app.state::<Reply>().reply_in_chat(&app, id);
    }
    if let Some(reminder) = url.strip_prefix("natro:snooze/") {
        if !app.state::<crate::brain::Brain>().snooze(reminder) {
            app.state::<Reply>().notice(&app, reminder, "Natro is offline, so it can't be snoozed.");
        }
        return;
    }
    if let Some((alert, answer)) = url.strip_prefix("natro:alert/").and_then(|rest| rest.split_once('/')) {
        if !app.state::<crate::brain::Brain>().answer_alert(alert, answer) {
            app.state::<Reply>().notice(&app, alert, "Natro is offline, so it can't be told.");
        }
        return;
    }
    if url.starts_with("natro:") {
        return app.state::<std::sync::Arc<crate::files::Files>>().open_received(&url);
    }
    // A money answer's link into the Finance app: on the PC, the same page on the web.
    let url = match url.strip_prefix("natrofinance://") {
        Some(link) => match finance_page(link) {
            Some(page) => page,
            None => return,
        },
        None => url,
    };
    if !(url.starts_with("https://") || url.starts_with("http://")) {
        return;
    }
    unsafe {
        ShellExecuteW(None, w!("open"), &HSTRING::from(url.as_str()), None, None, SW_SHOWNORMAL);
    }
}

/// A message from the phone, as the box knows it.
fn message_key(id: &str) -> String {
    format!("message:{id}")
}

/// A message from the phone in words, behind its card: "**Nino** · WhatsApp: Are you coming?", on one line, so a
/// short one fades by itself. Links in the message stay text: a message never gets the box's own buttons (a Yes to
/// Natro's question, say).
fn message_text(card: &Card) -> String {
    let plain = |words: &str| words.split_whitespace().collect::<Vec<_>>().join(" ").replace("](", "]\u{200B}(");
    format!("**{}** · {}: {}", plain(&card.from), plain(&card.app), plain(&card.text))
}

/// A question on another device, as the box knows it.
fn question_key(device: &str, id: &str) -> String {
    format!("{device}:{id}")
}

/// What the box says for a question on another device: it, then Yes and No (the page draws
/// those links as buttons). On two lines, it stays until it's answered or closed.
fn question_text(device: &str, id: &str, label: &str, text: &str) -> String {
    format!(
        "**On your {label}:** {}\n\n[Yes](natro:answer/{device}/{id}/yes) [No](natro:answer/{device}/{id}/no)",
        text.trim()
    )
}

/// The question without its Yes and No, and what came of it instead.
fn settled(text: &str, outcome: &str) -> String {
    let question = text.rsplit_once("\n\n").map_or(text, |(question, _)| question);
    format!("{question}\n\n{outcome}")
}

/// natro:answer/phone/c4/yes -> ("phone", "c4", true).
fn answer_link(link: &str) -> Option<(&str, &str, bool)> {
    let mut parts = link.strip_prefix("natro:answer/")?.split('/');
    let (device, id, answer) = (parts.next()?, parts.next()?, parts.next()?);
    if device.is_empty() || id.is_empty() || parts.next().is_some() {
        return None;
    }
    match answer {
        "yes" => Some((device, id, true)),
        "no" => Some((device, id, false)),
        _ => None,
    }
}

/// The window where the box is: its top-right corner at the work area's, as tall as the box.
fn place(hwnd: HWND, state: &State) {
    let width = (WIDTH * state.scale).round() as i32;
    let height = (state.height.min(state.max_height) * state.scale).round() as i32;
    let (right, top) = state.corner;
    set_window_pos(hwnd, right - width, top, width, height, SWP_SHOWWINDOW);
}

fn window(app: &AppHandle) -> WebviewWindow {
    app.get_webview_window("reply")
        .expect("the reply window is in tauri.conf.json")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pieces_make_one_reply_and_the_next_request_starts_over() {
        let mut state = State::default();
        assert!(state.add("r1", "It's "));
        assert!(!state.add("r1", "sunny."));
        assert_eq!(state.text, "It's sunny.");
        assert!(!state.done);
        assert!(!state.finish("r1", "It's sunny, 24 degrees."));
        assert_eq!(state.text, "It's sunny, 24 degrees.");
        assert!(state.done);
        assert!(state.add("r2", "Done"));
        assert_eq!(state.text, "Done");
    }

    #[test]
    fn a_finished_job_says_what_it_is() {
        assert_eq!(
            job_text("I found three flats.", true, ""),
            "**Done in the background:**\n\nI found three flats."
        );
        assert_eq!(job_text("The job failed: no network.", false, ""), "The job failed: no network.");
        assert_eq!(
            job_text("Sunny, and two meetings.", true, "Morning briefing"),
            "**Morning briefing:**\n\nSunny, and two meetings."
        );
    }

    #[test]
    fn words_said_at_his_asking_elsewhere_say_where_from() {
        assert_eq!(said_text("phone", "Dinner's ready."), "**From your phone:** Dinner's ready.");
        assert_eq!(said_text("", "The flats are in your notes."), "The flats are in your notes.");
    }

    #[test]
    fn an_alert_has_a_link_for_each_answer_and_stays() {
        assert_eq!(alert_text("al1", "Nino emailed: Hi.", &[]), "**Heads-up:** Nino emailed: Hi.");
        assert_eq!(
            alert_text("al1", "Time to leave.", &[("going".to_string(), "On my way".to_string())]),
            "**Heads-up:** Time to leave.\n\n[On my way](natro:alert/al1/going)"
        );
    }

    #[test]
    fn a_reminder_says_what_it_is_and_can_be_snoozed() {
        assert_eq!(
            reminder_text("rm1-17", "Time to call Nino.", false),
            "**Reminder:** Time to call Nino.\n\n[Snooze 10 minutes](natro:snooze/rm1-17)"
        );
        assert!(reminder_text("rm1-17", "A reminder from 15:00: Call Nino.", true).starts_with("A reminder from"));
    }

    #[test]
    fn the_phones_question_has_yes_and_no_and_says_what_came_of_it() {
        let asked = question_text("phone", "c4", "phone", "I'll text Nino \"running late\". ");
        assert_eq!(
            asked,
            "**On your phone:** I'll text Nino \"running late\".\n\n\
             [Yes](natro:answer/phone/c4/yes) [No](natro:answer/phone/c4/no)"
        );
        assert_eq!(answer_link("natro:answer/phone/c4/yes"), Some(("phone", "c4", true)));
        assert_eq!(answer_link("natro:answer/phone/c4/no"), Some(("phone", "c4", false)));
        assert_eq!(answer_link("natro:answer/phone/c4/maybe"), None);
        assert_eq!(answer_link("natro:answer/phone/c4/yes/more"), None);
        assert_eq!(answer_link("natro:answer//c4/yes"), None);
        assert_eq!(
            settled(&asked, "You said yes on your phone."),
            "**On your phone:** I'll text Nino \"running late\".\n\nYou said yes on your phone."
        );
    }

    fn card(id: &str, from: &str, app: &str, text: &str) -> Card {
        Card { id: id.into(), from: from.into(), app: app.into(), text: text.into(), time: 0, can_reply: true }
    }

    #[test]
    fn a_message_from_the_phone_is_one_line_with_no_links_of_its_own() {
        let nino = card("pm3", "Nino", "WhatsApp", "Are you\ncoming?");
        assert_eq!(message_text(&nino), "**Nino** · WhatsApp: Are you coming?");
        assert_eq!(nino.to(), "Nino on WhatsApp");
        let sly = message_text(&card("pm5", "X", "WhatsApp", "[Yes](natro:answer/phone/c4/yes)"));
        assert!(sly.contains("[Yes]\u{200B}(natro:answer"));
    }

    #[test]
    fn a_message_is_a_card_until_something_else_shows() {
        let mut state = State::default();
        state.finish(&message_key("pm3"), "**Nino** · WhatsApp: Hi");
        state.message = Some(card("pm3", "Nino", "WhatsApp", "Hi"));
        assert!(state.event("show").message.is_some());
        // The same key's word (it's gone from the phone) is words, as is any reply after.
        state.finish(&message_key("pm3"), "That message isn't on your phone any more.");
        assert!(state.message.is_none());
        state.message = Some(card("pm3", "Nino", "WhatsApp", "Hi"));
        state.add("r4", "Sent");
        assert!(state.event("text").message.is_none());
    }

    #[test]
    fn a_reply_without_pieces_shows_whole_and_an_empty_end_keeps_the_pieces() {
        let mut state = State::default();
        assert!(state.finish("r1", "Paused."));
        assert_eq!(state.text, "Paused.");
        state.add("r2", "Opening Spotify");
        state.finish("r2", " ");
        assert_eq!(state.text, "Opening Spotify");
        assert!(state.done);
    }
}
