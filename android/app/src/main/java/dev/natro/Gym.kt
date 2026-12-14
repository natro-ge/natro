package dev.natro

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.net.Uri
import org.json.JSONObject

/**
 * GymLog, his workout app (natro-ge/natro-fitness): its connector, content://app.gymlog.connect, answers
 * call(op, argsJson) with a "result" (JSON) or an "error". It lets in only apps signed with its key, which Natro is
 * (app.gymlog.permission.CONNECT in the manifest). The server's fitness.py calls this through the hidden "gym" tool.
 * Runs off the main thread (tools do), as the connector may take a few seconds.
 */
object Gym {
    private val CONNECTOR: Uri = Uri.parse("content://app.gymlog.connect")

    fun installed(context: Context): Boolean =
        context.packageManager.resolveContentProvider("app.gymlog.connect", 0) != null

    fun call(context: Context, args: JSONObject): String {
        val op = args.optString("op").ifBlank { throw ToolFailure("Say which GymLog operation.") }
        if (!installed(context)) throw ToolFailure("GymLog isn't installed on the phone.")
        val out = try {
            context.contentResolver.call(CONNECTOR, op, (args.optJSONObject("args") ?: JSONObject()).toString(), null)
        } catch (e: SecurityException) {
            throw ToolFailure("GymLog won't let Natro in: reinstall Natro after GymLog, both built on the same PC.")
        } catch (e: Exception) {
            throw ToolFailure("GymLog didn't answer: ${e.message ?: e.javaClass.simpleName}")
        } ?: throw ToolFailure("GymLog didn't answer.")
        out.getString("error")?.let { throw ToolFailure(it) }
        return out.getString("result") ?: throw ToolFailure("GymLog sent nothing back.")
    }
}

/**
 * GymLog says its workout log changed (its connect/Changes.kt, a burst of writes 20 s after the last): passed on to
 * the brain, which keeps a copy of the log (fitness.py) for the PC's Gym panel. Only GymLog can send it: it needs
 * GymLog's signature permission.
 */
class GymChanged : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        Natro.init(context)
        Natro.gymChanged()
    }
}
