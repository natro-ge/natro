//! The connection to Natro's brain (server/natro_agent/server.py, on the VPS over
//! Tailscale), as the device "pc", with the same messages as the Python PC app,
//! and files to and from the phone (files.rs). It reconnects whenever the
//! connection is lost, which pinging the brain notices after the PC slept too.
//!
//! What goes out is queued in bundles sent whole, so a message and the bytes that
//! belong to it (a recording, a piece of a file, a picture) are never split by another.
//!
//! The chat is shared with the phone (chat.rs): the brain sends its entries and
//! pictures, and the requests kept for the PC while it was off. Reminders that go
//! off show in the reply box, and are spoken when the brain picks the PC to say them;
//! so does what a background job found when it's done, and what a watcher saw. So do
//! messages that come to the phone, to answer from here (chat.rs). The hello says where Natro
//! works for what's asked here (works_on.rs), and the brain says when that changes. Text goes between
//! the clipboards too (clipboard.rs).

use std::path::PathBuf;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::thread;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use futures_util::{SinkExt, StreamExt};
use serde_json::{Value, json};
use tauri::{AppHandle, Manager};
use tokio::io::{AsyncRead, AsyncWrite};
use tokio::sync::mpsc;
use tokio::time::{Instant, MissedTickBehavior};
use tokio_tungstenite::WebSocketStream;
use tokio_tungstenite::tungstenite::Message;
use tokio_tungstenite::tungstenite::protocol::frame::coding::CloseCode;

use crate::chat::Chat;
use crate::config::Config;
use crate::dock::Dock;
use crate::files::Files;
use crate::icons::Icons;
use crate::keys::Keys;
use crate::reply::Reply;
use crate::settings::{self, Settings};
use crate::tools::Tools;
use crate::tray;
use crate::verbose::Verbose;
use crate::voice::Voice;
use crate::works_on;

const DEFAULT_SERVER: &str = "ws://127.0.0.1:8700";
const RETRY: Duration = Duration::from_secs(5);
/// After the brain refused the device token, try again less often.
const RETRY_REFUSED: Duration = Duration::from_secs(60);
const WELCOME_WAIT: Duration = Duration::from_secs(15);
/// Recordings are sent whole; the brain takes up to 16 MB.
const MAX_MESSAGE_BYTES: usize = 16 << 20;

/// Messages sent one after the other, with nothing in between.
type Bundle = Vec<Message>;

pub struct Brain {
    outgoing: mpsc::UnboundedSender<Bundle>,
    online: Arc<AtomicBool>,
    ids: AtomicU64,
    /// Ids are unique across restarts (the shared chat outlives the app): they start with this.
    run: String,
    verbose: Arc<Verbose>,
}

impl Brain {
    pub fn start(
        app: AppHandle,
        config: &Config,
        voice: Arc<Voice>,
        verbose: Arc<Verbose>,
    ) -> Brain {
        let (outgoing, mut to_send) = mpsc::unbounded_channel();
        let online = Arc::new(AtomicBool::new(false));
        let url = config.get("NATRO_SERVER").unwrap_or_else(|| {
            log::warn!("NATRO_SERVER isn't set (.env in {}): trying {DEFAULT_SERVER}", config.home.display());
            DEFAULT_SERVER.into()
        });
        let token = config.get("NATRO_DEVICE_TOKEN").unwrap_or_default();
        let (flag, replies) = (online.clone(), outgoing.clone());
        tauri::async_runtime::spawn(async move {
            loop {
                let ended =
                    connect(&app, &url, &token, &voice, &flag, &replies, &mut to_send).await;
                flag.store(false, Ordering::SeqCst);
                tray::show_connection(&app, false);
                settings::show_connection(&app, false);
                app.state::<Arc<Files>>().lost();
                app.state::<Chat>().lost(&app);
                app.state::<Reply>().lost(&app);
                works_on::lost(&app);
                let wait = match ended {
                    Ended::Refused => {
                        log::error!("Natro refused this device: check NATRO_DEVICE_TOKEN in .env");
                        RETRY_REFUSED
                    }
                    Ended::Lost(why) => {
                        log::warn!("no connection to Natro at {url}: {why}");
                        RETRY
                    }
                };
                tokio::time::sleep(wait).await;
                while to_send.try_recv().is_ok() {} // not for the next connection
            }
        });
        let started = SystemTime::now().duration_since(UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or_default();
        Brain {
            outgoing,
            online,
            ids: AtomicU64::new(1),
            run: format!("{started:x}"),
            verbose,
        }
    }

    fn new_id(&self, kind: char) -> String {
        format!("{kind}{}-{}", self.run, self.ids.fetch_add(1, Ordering::SeqCst))
    }

    pub fn online(&self) -> bool {
        self.online.load(Ordering::SeqCst)
    }

    /// Send a recording: a request (with the files he attached for Natro), or the spoken answer to the
    /// brain's question. The request's id, or None when offline.
    pub fn send_audio(&self, pcm: &[i16], answer_to: Option<&str>, files: &[PathBuf]) -> Option<String> {
        self.send_recording(pcm, answer_to, files, false)
    }

    /// What he said in the seconds after a reply (dock.rs): with nothing she can use in it, the brain says
    /// nothing_heard and doesn't reply. The request's id, or None when offline.
    pub fn send_follow_up(&self, pcm: &[i16]) -> Option<String> {
        self.send_recording(pcm, None, &[], true)
    }

    /// What he said into the chat's microphone, for its words only ("dictated"), not a request.
    pub fn send_dictation(&self, pcm: &[i16]) -> Option<String> {
        if !self.online() {
            return None;
        }
        let id = self.new_id('d');
        self.verbose.sent(&id, Some(pcm), None, None);
        let bytes: Vec<u8> = pcm.iter().flat_map(|s| s.to_le_bytes()).collect();
        let message = json!({"type": "audio", "id": id, "dictate": true});
        let _ = self.outgoing.send(vec![json_message(message), Message::Binary(bytes.into())]);
        Some(id)
    }

    fn send_recording(
        &self,
        pcm: &[i16],
        answer_to: Option<&str>,
        files: &[PathBuf],
        follow_up: bool,
    ) -> Option<String> {
        if !self.online() {
            return None;
        }
        let id = self.new_id('r');
        let mut message = json!({"type": "audio", "id": id});
        if let Some(question) = answer_to {
            message["answer_to"] = json!(question);
        }
        if follow_up {
            message["follow_up"] = json!(true);
        }
        with_files(&mut message, files);
        self.verbose.sent(&id, Some(pcm), None, answer_to);
        let bytes: Vec<u8> = pcm.iter().flat_map(|s| s.to_le_bytes()).collect();
        let _ = self
            .outgoing
            .send(vec![json_message(message), Message::Binary(bytes.into())]);
        Some(id)
    }

    /// A typed request (English), with the files he attached for Natro. The request's id, or None when offline.
    pub fn send_text(&self, text: &str, files: &[PathBuf]) -> Option<String> {
        if !self.online() {
            return None;
        }
        let id = self.new_id('r');
        self.verbose.sent(&id, None, Some(text), None);
        let mut message = json!({"type": "text", "id": id, "text": text});
        with_files(&mut message, files);
        let _ = self.outgoing.send(vec![json_message(message)]);
        Some(id)
    }

    /// A yes or no to the brain's question, by key.
    pub fn send_answer(&self, question: &str, yes: bool) {
        self.send_answer_all(question, yes, false);
    }

    /// A yes or no; all: his Yes to all, the rest of that request's questions answered yes without asking.
    pub fn send_answer_all(&self, question: &str, yes: bool, all: bool) {
        let _ = self.outgoing.send(vec![json_message(
            json!({"type": "answer", "id": question, "yes": yes, "all": yes && all}),
        )]);
    }

    /// A yes or no to a question about the phone's request, given here. False when offline.
    pub fn send_answer_for(&self, question: &str, yes: bool, device: &str) -> bool {
        self.send_answer_for_all(question, yes, false, device)
    }

    pub fn send_answer_for_all(&self, question: &str, yes: bool, all: bool, device: &str) -> bool {
        self.send_json(json!({"type": "answer", "id": question, "yes": yes, "all": yes && all, "device": device}))
    }

    /// A picture he sent into the shared chat. False when offline.
    pub fn send_picture(&self, mime: &str, name: &str, bytes: Vec<u8>) -> bool {
        let id = self.new_id('p');
        self.send_piece(json!({"type": "picture", "id": id, "mime": mime, "name": name}), bytes)
    }

    /// His answer to a message from the phone (the brain's id for it), typed in the chat: it goes from the
    /// phone, in that message's own app. The request's id, or None when offline.
    pub fn send_message_reply(&self, to: &str, text: &str) -> Option<String> {
        let id = self.new_id('r');
        self.send_json(json!({"type": "message_reply", "id": id, "to": to, "text": text}))
            .then_some(id)
    }

    /// A reminder that went off comes back in 10 minutes (the reply box's Snooze). False when offline.
    pub fn snooze(&self, reminder: &str) -> bool {
        self.send_json(json!({"type": "reminder_snooze", "id": reminder, "minutes": 10}))
    }

    /// His answer to an alert (the reply box's On my way). False when offline.
    pub fn answer_alert(&self, alert: &str, answer: &str) -> bool {
        self.send_json(json!({"type": "alert_answer", "id": alert, "answer": answer}))
    }

    /// Any other message (files.rs). False when offline.
    pub fn send_json(&self, message: Value) -> bool {
        self.online() && self.outgoing.send(vec![json_message(message)]).is_ok()
    }

    /// A message and the bytes after it (a file_part and its piece). False when offline.
    pub fn send_piece(&self, message: Value, bytes: Vec<u8>) -> bool {
        self.online()
            && self
                .outgoing
                .send(vec![json_message(message), Message::Binary(bytes.into())])
                .is_ok()
    }
}

enum Ended {
    Lost(String),
    Refused,
}

/// A request's "files": the full paths of those he attached for Natro, if any.
fn with_files(message: &mut Value, files: &[PathBuf]) {
    if !files.is_empty() {
        message["files"] = json!(files.iter().map(|path| path.display().to_string()).collect::<Vec<_>>());
    }
}

fn json_message(value: Value) -> Message {
    Message::Text(value.to_string().into())
}

async fn connect(
    app: &AppHandle,
    url: &str,
    token: &str,
    voice: &Arc<Voice>,
    online: &AtomicBool,
    replies: &mpsc::UnboundedSender<Bundle>,
    to_send: &mut mpsc::UnboundedReceiver<Bundle>,
) -> Ended {
    let config = tokio_tungstenite::tungstenite::protocol::WebSocketConfig::default()
        .max_message_size(Some(MAX_MESSAGE_BYTES))
        .max_frame_size(Some(MAX_MESSAGE_BYTES));
    let (mut ws, _) =
        match tokio_tungstenite::connect_async_with_config(url, Some(config), false).await {
            Ok(connected) => connected,
            Err(e) => return Ended::Lost(e.to_string()),
        };
    let pc_tools = app.state::<Arc<Tools>>().inner().clone();
    let tools = pc_tools.specs();
    let hello = json!({"type": "hello", "device": "pc", "label": "PC", "token": token, "tools": tools,
                       "files": true, "chat": true, "queue": true, "reminders": true, "jobs": true,
                       "alerts": true, "questions": true, "phone_messages": true, "say": true, "clipboard": true,
                       "works_on": app.state::<Settings>().works_on().name()});
    if let Err(e) = ws.send(json_message(hello)).await {
        return Ended::Lost(e.to_string());
    }
    match tokio::time::timeout(WELCOME_WAIT, ws.next()).await {
        Ok(Some(Ok(Message::Text(text)))) => {
            let welcome: Value = serde_json::from_str(&text).unwrap_or_default();
            if welcome["type"] != "welcome" {
                return Ended::Lost("Natro didn't welcome this device".into());
            }
            online.store(true, Ordering::SeqCst);
            log::info!("connected to Natro at {url} with {} PC tools", tools.len());
            tray::show_connection(app, true);
            settings::show_connection(app, true);
            tray::show_spending(app, &welcome);
            app.state::<Arc<Files>>().online(app);
        }
        Ok(Some(Ok(Message::Close(Some(frame))))) if frame.code == CloseCode::Policy => {
            return Ended::Refused;
        }
        Ok(Some(Err(e))) => return Ended::Lost(e.to_string()),
        _ => return Ended::Lost("no welcome".into()),
    }
    // A chat_picture's message, until its bytes come next.
    let mut picture: Option<Value> = None;
    listen(&mut ws, to_send, KEEPALIVE, |message| match message {
        Message::Text(text) => {
            if let Ok(message) = serde_json::from_str::<Value>(&text) {
                if message["type"] == "chat_picture" {
                    picture = Some(message);
                } else {
                    handle(app, voice, replies, message);
                }
            }
        }
        Message::Binary(bytes) => match picture.take() {
            Some(message) => app.state::<Chat>().picture(app, &message, &bytes),
            None => app.state::<Arc<Files>>().piece(app, &bytes),
        },
        _ => {}
    })
    .await
}

/// How often the brain is pinged, and how long it may say nothing before the connection counts as gone.
struct Keepalive {
    every: Duration,
    silence: Duration,
}

/// The brain pings every 20 s too (websockets' default), and answers a ping at once.
const KEEPALIVE: Keepalive = Keepalive {
    every: Duration::from_secs(20),
    silence: Duration::from_secs(45),
};

/// The brain's messages to on_message, and what's queued to it, until the connection ends. A connection that
/// ended while the PC slept still looks open when it wakes, and the brain's pings ended with it: the ping sent
/// then is refused, or (if nothing answers it) the silence ends it.
async fn listen<S>(
    ws: &mut WebSocketStream<S>,
    to_send: &mut mpsc::UnboundedReceiver<Bundle>,
    keepalive: Keepalive,
    mut on_message: impl FnMut(Message),
) -> Ended
where
    S: AsyncRead + AsyncWrite + Unpin,
{
    let mut ping = tokio::time::interval_at(Instant::now() + keepalive.every, keepalive.every);
    ping.set_missed_tick_behavior(MissedTickBehavior::Delay);
    // When the brain last said anything, less the time spent sending since (nothing is read meanwhile).
    let mut heard = Instant::now();
    loop {
        tokio::select! {
            incoming = ws.next() => {
                heard = Instant::now();
                match incoming {
                    Some(Ok(Message::Close(frame))) => {
                        if frame.is_some_and(|f| f.code == CloseCode::Policy) {
                            return Ended::Refused;
                        }
                        return Ended::Lost("closed".into());
                    }
                    Some(Ok(message)) => on_message(message),
                    Some(Err(e)) => return Ended::Lost(e.to_string()),
                    None => return Ended::Lost("closed".into()),
                }
            }
            Some(bundle) = to_send.recv() => {
                let sending = Instant::now();
                for message in bundle {
                    if let Err(e) = ws.send(message).await {
                        return Ended::Lost(e.to_string());
                    }
                }
                heard += sending.elapsed();
            }
            _ = ping.tick() => {
                if heard.elapsed() > keepalive.silence {
                    return Ended::Lost(format!("nothing from Natro for {} s", heard.elapsed().as_secs()));
                }
                if let Err(e) = ws.send(Message::Ping(Default::default())).await {
                    return Ended::Lost(e.to_string());
                }
            }
        }
    }
}

/// A message from the brain (see the protocol, shared/PROTOCOL.md).
fn handle(
    app: &AppHandle,
    voice: &Arc<Voice>,
    replies: &mpsc::UnboundedSender<Bundle>,
    message: Value,
) {
    let id = message["id"].as_str().unwrap_or_default().to_string();
    let text = |key: &str| message[key].as_str().unwrap_or_default().to_string();
    let dock = app.state::<Dock>();
    let chat = app.state::<Chat>();
    let verbose = app.state::<Arc<Verbose>>();
    match message["type"].as_str().unwrap_or_default() {
        "dictated" => app.state::<Chat>().dictated(app, &id, &text("text")),
        "heard" => {
            log::info!("heard: {} / {}", text("georgian"), text("english"));
            verbose.event(
                &id,
                "heard",
                json!({"georgian": text("georgian"), "english": text("english")}),
            );
            chat.heard(app, &id, &text("georgian"), &text("english"));
        }
        "reply" => {
            log::info!(
                "reply ({}, ${}): {}",
                text("model"),
                message["cost"],
                text("text")
            );
            verbose.event(
                &id,
                "reply",
                json!({"text": text("text"), "model": text("model"), "cost": message["cost"],
                       "seconds": message["seconds"], "tools": message["tools"]}),
            );
            // The chat's own requests are answered in writing only; one he asked to have said out loud was
            // (said, below).
            if !chat.mine(&id) && !message["said"].as_bool().unwrap_or(false) {
                // How long its first sound took, for the dashboard.
                let (replies, reply) = (replies.clone(), id.clone());
                voice.say_reply(&text("text"), move |seconds| {
                    let spoken = json!({"type": "spoken", "id": reply, "seconds": seconds});
                    let _ = replies.send(vec![json_message(spoken)]);
                });
            }
            tray::show_spending(app, &message);
            // He can go on by just talking, if this is the dock's and it says so (dock.rs).
            if dock.replied(app, &id)
                && let Some(seconds) = message["listen"].as_f64()
                && app.state::<Settings>().switches().keep_listening
            {
                dock.follow_up_after(app, voice, seconds);
            }
            // While the chat is open, it shows her replies; else the reply box does. An answer typed in the
            // box: the box says how it went either way.
            let reply = app.state::<Reply>();
            if !chat.is_open() || reply.is_sending(&id) {
                reply.replied(app, &id, &text("text"));
            }
            chat.replied(app, &id, &text("text"));
        }
        // What he said after a reply had nothing in it she can use: no reply comes.
        "nothing_heard" => {
            log::info!("nothing she can use in what was heard after the reply");
            verbose.event(&id, "nothing_heard", json!({}));
            tray::show_spending(app, &message);
            dock.nothing_heard(app, &id);
        }
        "step" => {
            let (label, icon) = (text("text"), text("icon"));
            log::info!("step: {label}");
            verbose.event(&id, "step", json!({"text": label, "app": message["app"]}));
            // The app's own icon: at once if it's known, else once it's found.
            let app_name = message["app"].as_str().map(str::to_string);
            let known = app_name
                .as_deref()
                .and_then(|name| app.state::<Icons>().known(name));
            let image = known.clone().flatten();
            let docked = dock.step(app, &id, &label, &icon, image.clone());
            let chatted = chat.step(app, &id, &label, &icon, image);
            if let (true, None, Some(name)) = (docked || chatted, known, app_name) {
                let app = app.clone();
                thread::spawn(move || {
                    if let Some(image) = app.state::<Icons>().find(&name) {
                        app.state::<Dock>().step_image(&app, &id, &label, image.clone());
                        app.state::<Chat>().step_image(&app, &id, &label, image);
                    }
                });
            }
        }
        "confirm" => {
            log::info!("asking: {} ({})", text("question"), text("details"));
            verbose.event(
                &id,
                "asked",
                json!({"question": text("question"), "details": text("details")}),
            );
            // About one of the chat's requests, while it's open: a bubble there. A background job's, while the
            // chat is open: its entry shows the question (the brain sends it). Else the dock asks, out loud.
            let in_chat = if text("request").starts_with("natro:") {
                chat.is_open()
            } else {
                chat.asked(app, &id, &text("question"), dock.waiting())
            };
            if !in_chat {
                voice.say(&text("question"));
                dock.asked(app, &id, &text("question"));
            }
        }
        "tool_call" => {
            let (tools, replies) = (app.state::<Arc<Tools>>().inner().clone(), replies.clone());
            let (name, args) = (text("name"), message["args"].clone());
            let verbose = verbose.inner().clone();
            tauri::async_runtime::spawn(async move {
                let (ok, result, picture) = tools.run(&name, &args).await;
                log::info!(
                    "PC tool {name}: {}",
                    result.lines().next().unwrap_or_default()
                );
                verbose.event(
                    &id,
                    "tool",
                    json!({"name": name, "args": args, "ok": ok, "result": result}),
                );
                let mut message = json!({"type": "tool_result", "id": id, "ok": ok, "result": result});
                if !picture.is_null() {
                    message["picture"] = picture; // a screenshot, for the chat
                }
                let _ = replies.send(vec![json_message(message)]);
            });
        }
        "error" => {
            log::warn!("Natro: {}", text("message"));
            verbose.event(&id, "error", json!({"message": text("message")}));
            dock.failed(app, &id);
            chat.failed(app, &id, &text("message"));
            app.state::<Reply>().failed(app, &id, &text("message")); // an answer typed in the box
        }
        "reply_text" => {
            if !chat.is_open() {
                app.state::<Reply>().piece(app, &id, &text("text"));
            }
            chat.piece(app, &id, &text("text"));
        }
        // The translation of what was said, in pieces as it's written.
        "english" => chat.english(app, &id, &text("text")),
        // The shared chat (server/natro_agent/chats.py).
        "chat_entry" => chat.entry(app, &message["entry"]),
        "chat_all" => chat.all(app, message["entries"].as_array().map(Vec::as_slice).unwrap_or_default()),
        "chat_cleared" => chat.cleared(app),
        "open" => chat.open_items(app, &message),
        "panel" => chat.panel(app, &message),
        // The PC's question, answered on the phone.
        "answered" => {
            let yes = message["yes"].as_bool().unwrap_or(false);
            log::info!("answered {} on the phone", if yes { "yes" } else { "no" });
            verbose.event(&id, "answered", json!({"yes": yes, "how": "on the phone"}));
            dock.answered_elsewhere(app, &id);
            chat.answered_elsewhere(app, &id, yes);
        }
        // Natro asks on the phone: the reply box asks too, with Yes and No, so he can answer here. While the
        // chat is open, its entry shows the question with them (the brain sends it).
        "question_elsewhere" => {
            log::info!("asking on the {}: {}", text("device"), text("question"));
            if !chat.is_open() {
                app.state::<Reply>().question(app, &text("device"), &id, &text("label"), &text("question"));
            }
        }
        // That question is answered (on the phone, or here) or she stopped waiting: the reply box lets go of it.
        "question_done" => app.state::<Reply>().question_done(
            app,
            &text("device"),
            &id,
            &text("label"),
            message["yes"].as_bool(),
        ),
        // A reminder going off (server/natro_agent/reminders.py): in the reply box, even with "Show replies
        // as text" off; spoken only on the device the brain picks (and if "Speak replies" is on).
        "reminder" => {
            log::info!("reminder: {}", text("text"));
            if message["speak"].as_bool().unwrap_or(false) {
                voice.say(&text("text"));
            }
            let late = message["late"].as_bool().unwrap_or(false);
            app.state::<Reply>().reminder(app, &id, &text("text"), late);
        }
        "reminder_snoozed" => app.state::<Reply>().notice(app, &id, &text("text")),
        // A background job is done (server/natro_agent/jobs.py): in the reply box as a reminder is, spoken only
        // on the device the brain picks. The chat shows it in the job's own entry.
        "job_done" => {
            log::info!("job done: {}", text("text"));
            if message["speak"].as_bool().unwrap_or(false) {
                // Its first paragraph: the answer. The rest is for reading.
                let said = Some(text("say")).filter(|s| !s.is_empty()).unwrap_or_else(|| text("text"));
                voice.say(&said);
            }
            let ok = message["ok"].as_bool().unwrap_or(true);
            // A routine's run (server/natro_agent/routines.py) comes under the routine's name.
            app.state::<Reply>().job_done(app, &id, &text("text"), ok, &text("title"));
        }
        // Something a watcher saw (server/natro_agent/watchers.py): in the reply box; an urgent one is spoken
        // on the device the brain picks.
        "alert" => {
            log::info!("alert: {}", text("text"));
            if message["speak"].as_bool().unwrap_or(false) {
                voice.say(&text("text"));
            }
            let answers: Vec<(String, String)> = message["answers"].as_array().map_or(Vec::new(), |answers| {
                answers.iter().map(|answer| (
                    answer["id"].as_str().unwrap_or_default().to_string(),
                    answer["text"].as_str().unwrap_or_default().to_string(),
                )).collect()
            });
            app.state::<Reply>().alert(app, &id, &text("text"), &answers);
        }
        "alert_answered" => app.state::<Reply>().notice(app, &id, &text("text")),
        // Something he asked to have said out loud (server/natro_agent/aloud.py): said even with "Speak replies"
        // off, and for the chat's own requests. Asked for on the phone, the reply box shows it too.
        "say" => {
            log::info!("saying out loud (asked on the {}): {}", text("from"), text("text"));
            voice.say_anyway(&text("text"));
            if text("from") != "pc" {
                app.state::<Reply>().said(app, &id, &text("from"), &text("text"));
            }
        }
        // A message that came to the phone (WhatsApp, texts...): in the reply box, with a Reply if it can be
        // answered from here; never spoken.
        "phone_message" => {
            log::info!("a message on the {} ({})", text("label"), text("app"));
            let time = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .map_or(0, |since| since.as_millis() as u64);
            let card = crate::reply::Card {
                id,
                from: text("title"),
                app: text("app"),
                text: text("text"),
                time,
                can_reply: message["reply"].as_bool().unwrap_or(false),
            };
            app.state::<Reply>().message(app, card);
        }
        // That message was read (or answered, or dismissed) on the phone.
        "phone_message_gone" => app.state::<Reply>().message_gone(app, &id),
        // Requests he made on the phone while the PC was off.
        "queued" => chat.queued(app, message["items"].as_array().map(Vec::as_slice).unwrap_or_default()),
        // The Settings window's keys (keys.rs): the server's answers.
        "keys" => app.state::<Keys>().answered(&message),
        "works_on" => works_on::from_brain(app, &message),
        "online" => works_on::online(app, &message),
        // Text between the clipboards (clipboard.rs).
        kind if kind.starts_with("clipboard") => crate::clipboard::handle(app, &message),
        kind if kind.starts_with("file_") => app.state::<Arc<Files>>().handle(app, &message),
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use tokio::net::TcpListener;

    const QUICK: Keepalive = Keepalive {
        every: Duration::from_millis(100),
        silence: Duration::from_millis(350),
    };

    /// How listen ended against a brain on this PC that takes the connection and then answers on it (reads it,
    /// so it answers pings), or doesn't, and how long that took; None if it was still listening after a second.
    fn listened(answers: bool) -> Option<(Ended, Duration)> {
        tauri::async_runtime::block_on(async move {
            let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
            let url = format!("ws://{}", listener.local_addr().unwrap());
            tauri::async_runtime::spawn(async move {
                let (stream, _) = listener.accept().await.unwrap();
                let mut ws = tokio_tungstenite::accept_async(stream).await.unwrap();
                if answers {
                    while let Some(Ok(_)) = ws.next().await {}
                } else {
                    tokio::time::sleep(Duration::from_secs(5)).await;
                }
            });
            let (mut ws, _) = tokio_tungstenite::connect_async(&url).await.unwrap();
            let (_queue, mut to_send) = mpsc::unbounded_channel();
            let started = Instant::now();
            let ended = listen(&mut ws, &mut to_send, QUICK, |_| {});
            let ended = tokio::time::timeout(Duration::from_secs(1), ended).await.ok()?;
            Some((ended, started.elapsed()))
        })
    }

    #[test]
    fn a_connection_nothing_answers_on_is_lost() {
        // As one that ended while the PC slept, if the brain's side doesn't refuse the ping either.
        let (ended, took) = listened(false).expect("still listening");
        assert!(matches!(&ended, Ended::Lost(why) if why.starts_with("nothing from Natro for")));
        assert!(took >= QUICK.silence, "{took:?}");
    }

    #[test]
    fn a_brain_that_answers_pings_stays_connected() {
        assert!(listened(true).is_none());
    }
}
