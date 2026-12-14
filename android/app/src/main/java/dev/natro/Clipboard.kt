package dev.natro

import android.app.PendingIntent
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.graphics.drawable.Icon
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.widget.Toast
import androidx.activity.ComponentActivity
import org.json.JSONObject

/**
 * Text between the phone's clipboard and the PC's (server/natro_agent/clipboard.py). Sent from here by the quick
 * settings tile "Clipboard to PC" or by sharing text to "Send to PC"; what comes from the PC (or that Natro puts here)
 * goes on the clipboard with a toast. Android lets an app read the clipboard only while it's in front: the tile opens
 * a see-through screen for a moment to read it, and the brain asking for it in the background is told why it can't.
 * Text only.
 */
object PhoneClipboard {
    /** What the brain takes at most (MAX_CHARS there). */
    private const val MAX_CHARS = 100_000
    private val main = Handler(Looper.getMainLooper())

    /** His text, for the PC's clipboard. False (and a toast says why) if it can't go. */
    fun sendToPc(context: Context, text: String?): Boolean {
        val problem = when {
            text.isNullOrBlank() -> "There's no text on the clipboard to send."
            text.length > MAX_CHARS -> "That's too much text to send (at most $MAX_CHARS characters)."
            !Prefs.power.value -> "Natro is off: turn her on to send the clipboard to your PC."
            !Natro.sendMessage(JSONObject().put("type", "clipboard").put("to", WorksOn.PC).put("text", text)) ->
                "Natro is offline: the clipboard wasn't sent."
            else -> return true  // clipboard_sent says how it went
        }
        toast(context, problem)
        return false
    }

    /** The brain's clipboard messages. */
    fun handle(context: Context, data: JSONObject) {
        when (data.optString("type")) {
            "clipboard" -> main.post {
                val text = data.optString("text")
                val from = data.optString("from")
                context.getSystemService(ClipboardManager::class.java)
                    .setPrimaryClip(ClipData.newPlainText("From your ${label(from)}", text))
                // Natro's own says so in her reply.
                if (from != "Natro") toast(context, "Copied from your ${label(from)}: ${preview(text)}")
            }
            "clipboard_request" -> main.post { answer(context, data.optString("id")) }
            "clipboard_sent" -> toast(context,
                if (data.optBoolean("waiting")) "Your PC is offline: it gets the clipboard if it's back within the hour."
                else "Sent to your PC's clipboard.")
            "clipboard_failed" -> toast(context, "The clipboard wasn't sent: ${data.optString("message")}")
        }
    }

    /** The clipboard's text, if Android lets Natro see it now (her app is in front); null if it doesn't, or none. */
    fun read(context: Context): String? {
        val clip = context.getSystemService(ClipboardManager::class.java).primaryClip ?: return null
        if (clip.itemCount == 0) return null
        return clip.getItemAt(0).coerceToText(context)?.toString()
    }

    private fun answer(context: Context, id: String) {
        val text = read(context)
        val message = JSONObject().put("type", "clipboard_text").put("id", id)
        when {
            text != null -> message.put("text", text)
            Natro.onScreen.value -> message.put("text", "")
            else -> message.put("error", "Android lets Natro read the phone's clipboard only while her app is in " +
                "front. The \"Clipboard to PC\" tile in the phone's quick settings sends it.")
        }
        Natro.sendMessage(message)
    }

    private fun toast(context: Context, text: String) =
        main.post { Toast.makeText(context.applicationContext, text, Toast.LENGTH_SHORT).show() }

    private fun label(device: String) = when (device) {
        WorksOn.PC -> "PC"
        "" -> "other device"
        else -> device
    }

    private fun preview(text: String): String {
        val flat = text.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")
        return if (flat.length <= 60) flat else flat.take(59) + "…"
    }
}

/** "Clipboard to PC" in the notification shade's quick settings: the clipboard's text goes to the PC's. */
class ClipboardTile : TileService() {
    override fun onStartListening() {
        val tile = qsTile ?: return
        tile.state = Tile.STATE_INACTIVE
        tile.label = "Clipboard to PC"
        tile.icon = Icon.createWithResource(this, R.drawable.ic_tile_clipboard)
        tile.updateTile()
    }

    override fun onClick() {
        startActivityAndCollapse(PendingIntent.getActivity(this, 0,
            Intent(this, ClipboardActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE))
    }
}

/** A see-through screen, there only so Android lets Natro read the clipboard: it sends it to the PC and closes. */
class ClipboardActivity : ComponentActivity() {
    private var sent = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Prefs.power.value) NatroService.start(this)
    }

    // The clipboard can be read once the window has the focus, not before.
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (!hasFocus || sent) return
        sent = true
        PhoneClipboard.sendToPc(this, PhoneClipboard.read(this))
        finish()
    }
}
