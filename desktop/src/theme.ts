// Light or dark (Settings, Dark): every page asks as it loads, follows the "theme" event Rust
// sends to all windows when the switch changes (src-tauri/src/settings.rs), and asks again each
// time its window is shown. The colours are app.css's, under data-theme="dark".
//
// Asking again matters for the windows that open with Natro (the dock, the reply box, the chat):
// the reply box hides itself the moment its page loads, and a hidden window can lose the answer it
// was waiting for, so it stayed light in dark mode.
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'

function show(dark: boolean) {
  if (dark) document.documentElement.dataset.theme = 'dark'
  else delete document.documentElement.dataset.theme
}

/** Asks again: the reply box does this each time it shows something (it never takes focus). */
export function ask() {
  invoke<boolean>('settings_dark').then(show, () => setTimeout(ask, 500))
}

listen<boolean>('theme', (event) => show(event.payload)).catch(() => {})
ask()
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState === 'visible') ask()
})
window.addEventListener('focus', ask)
