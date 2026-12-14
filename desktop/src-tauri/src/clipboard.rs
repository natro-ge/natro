//! Text between the PC's clipboard and the phone's (server/natro_agent/clipboard.py): the tray's "Send
//! clipboard to the phone", what comes from the phone (or that Natro puts here) going on the clipboard
//! with a word in the reply box, and the clipboard's text when the brain asks for it. Text only.

use serde_json::{Value, json};
use tauri::{AppHandle, Manager};

use crate::brain::Brain;
use crate::reply::Reply;

/// What the brain takes at most (MAX_CHARS there).
const MAX_CHARS: usize = 100_000;

/// The tray's "Send clipboard to the phone".
pub fn send_to_phone(app: &AppHandle) {
    let said = match read() {
        Ok(text) if text.trim().is_empty() => "There's no text on the clipboard to send.".to_string(),
        Ok(text) if text.chars().count() > MAX_CHARS => {
            format!("The clipboard has too much text to send (at most {MAX_CHARS} characters).")
        }
        Ok(text) => {
            if app.state::<Brain>().send_json(json!({"type": "clipboard", "to": "phone", "text": text})) {
                return; // clipboard_sent says how it went
            }
            "Natro is offline: the clipboard wasn't sent.".to_string()
        }
        Err(problem) => format!("Couldn't read the clipboard: {problem}"),
    };
    notice(app, &said);
}

/// The brain's clipboard messages.
pub fn handle(app: &AppHandle, message: &Value) {
    let text = |key: &str| message[key].as_str().unwrap_or_default().to_string();
    match message["type"].as_str().unwrap_or_default() {
        "clipboard" => {
            let (from, came) = (text("from"), text("text"));
            log::info!("clipboard from the {from}: {} characters", came.chars().count());
            match write(&came) {
                // Natro's own says so in her reply.
                Ok(()) if from == "Natro" => {}
                Ok(()) => notice(app, &format!("**Copied from your {}:** {}", label(&from), preview(&came))),
                Err(problem) => notice(app, &format!("Couldn't copy what came from your {}: {problem}", label(&from))),
            }
        }
        "clipboard_request" => {
            let answer = match read() {
                Ok(text) => json!({"type": "clipboard_text", "id": message["id"], "text": text}),
                Err(problem) => json!({"type": "clipboard_text", "id": message["id"],
                                       "error": format!("The PC couldn't read its clipboard: {problem}")}),
            };
            app.state::<Brain>().send_json(answer);
        }
        "clipboard_sent" if message["waiting"].as_bool().unwrap_or(false) => notice(
            app,
            &format!("Your {} is offline: it gets the clipboard if it's back within the hour.", label(&text("to"))),
        ),
        "clipboard_sent" => notice(app, &format!("Sent to your {}'s clipboard.", label(&text("to")))),
        "clipboard_failed" => notice(app, &format!("The clipboard wasn't sent: {}", text("message"))),
        _ => {}
    }
}

fn notice(app: &AppHandle, text: &str) {
    app.state::<Reply>().notice(app, "clipboard", text);
}

fn label(device: &str) -> &str {
    match device {
        "pc" => "PC",
        "" => "other device",
        other => other,
    }
}

/// One short line of it.
fn preview(text: &str) -> String {
    let flat = text.split_whitespace().collect::<Vec<_>>().join(" ");
    if flat.chars().count() <= 80 {
        flat
    } else {
        flat.chars().take(79).collect::<String>() + "…"
    }
}

#[cfg(windows)]
mod win {
    use std::thread;
    use std::time::Duration;

    use windows::Win32::Foundation::{GlobalFree, HANDLE, HGLOBAL};
    use windows::Win32::System::DataExchange::{
        CloseClipboard, EmptyClipboard, GetClipboardData, IsClipboardFormatAvailable, OpenClipboard, SetClipboardData,
    };
    use windows::Win32::System::Memory::{GMEM_MOVEABLE, GlobalAlloc, GlobalLock, GlobalUnlock};
    use windows::Win32::System::Ole::CF_UNICODETEXT;

    /// The clipboard, open until this is dropped. Another program may hold it for a moment: tried a few times.
    struct Open;

    impl Open {
        fn new() -> Result<Open, String> {
            for _ in 0..10 {
                if unsafe { OpenClipboard(None) }.is_ok() {
                    return Ok(Open);
                }
                thread::sleep(Duration::from_millis(30));
            }
            Err("another program is holding it".into())
        }
    }

    impl Drop for Open {
        fn drop(&mut self) {
            let _ = unsafe { CloseClipboard() };
        }
    }

    pub fn read() -> Result<String, String> {
        let format = u32::from(CF_UNICODETEXT.0);
        let _open = Open::new()?;
        if unsafe { IsClipboardFormatAvailable(format) }.is_err() {
            return Ok(String::new()); // a picture, files, or nothing
        }
        let handle = unsafe { GetClipboardData(format) }.map_err(|e| e.message())?;
        let memory = HGLOBAL(handle.0);
        let pointer = unsafe { GlobalLock(memory) } as *const u16;
        if pointer.is_null() {
            return Err("its text couldn't be read".into());
        }
        let mut length = 0;
        while unsafe { *pointer.add(length) } != 0 {
            length += 1;
        }
        let text = String::from_utf16_lossy(unsafe { std::slice::from_raw_parts(pointer, length) });
        let _ = unsafe { GlobalUnlock(memory) };
        Ok(text)
    }

    pub fn write(text: &str) -> Result<(), String> {
        let wide: Vec<u16> = text.encode_utf16().chain(std::iter::once(0)).collect();
        let _open = Open::new()?;
        unsafe { EmptyClipboard() }.map_err(|e| e.message())?;
        let memory = unsafe { GlobalAlloc(GMEM_MOVEABLE, wide.len() * 2) }.map_err(|e| e.message())?;
        let pointer = unsafe { GlobalLock(memory) } as *mut u16;
        if pointer.is_null() {
            let _ = unsafe { GlobalFree(Some(memory)) };
            return Err("no memory for it".into());
        }
        unsafe { std::ptr::copy_nonoverlapping(wide.as_ptr(), pointer, wide.len()) };
        let _ = unsafe { GlobalUnlock(memory) };
        // The clipboard owns the memory once this works; not if it doesn't.
        if let Err(e) = unsafe { SetClipboardData(u32::from(CF_UNICODETEXT.0), Some(HANDLE(memory.0))) } {
            let _ = unsafe { GlobalFree(Some(memory)) };
            return Err(e.message());
        }
        Ok(())
    }
}

#[cfg(windows)]
use win::{read, write};

#[cfg(not(windows))]
fn read() -> Result<String, String> {
    Err("only on Windows".into())
}

#[cfg(not(windows))]
fn write(_text: &str) -> Result<(), String> {
    Err("only on Windows".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_preview_is_one_short_line() {
        assert_eq!(preview("  a\n\nb  "), "a b");
        let long = "x".repeat(200);
        assert_eq!(preview(&long).chars().count(), 80);
        assert!(preview(&long).ends_with('…'));
    }

    /// This PC's real clipboard, put back as it was: `cargo test -- --ignored clipboard_round_trip`.
    #[test]
    #[ignore]
    fn clipboard_round_trip() {
        let before = read().expect("read");
        let text = "Natro's clipboard test: ქართული, emoji 🙂, \"quotes\"\r\nand a second line";
        write(text).expect("write");
        let after = read().expect("read again");
        write(&before).expect("put it back");
        assert_eq!(after, text);
    }

    #[test]
    fn devices_are_named_as_he_calls_them() {
        assert_eq!(label("pc"), "PC");
        assert_eq!(label("phone"), "phone");
    }
}
