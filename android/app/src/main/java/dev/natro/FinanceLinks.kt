package dev.natro

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri

/**
 * Links in her replies. natrofinance://… (a money answer's payment, budget or goal: Finance Planner's
 * docs/CONNECT.md) opens that screen in the Finance app, behind its own lock; without the app, the same page on
 * the web. Any other link opens as usual.
 */
object FinanceLinks {
    private const val WEB = "https://fin.tuxa.ge"

    /** The web page for a natrofinance:// link, or null for one it doesn't know. */
    fun web(link: String): String? {
        val rest = link.removePrefix("natrofinance://").trim('/').split('/')
        val id = rest.getOrNull(1)?.toLongOrNull()
        val path = when (rest[0]) {
            "transaction", "activity" -> "/transactions"
            "merchant" -> id?.let { "/merchants/$it" } ?: return null
            "overview" -> "/"
            "budgets", "goals", "subscriptions", "networth", "owed" -> "/${rest[0]}"
            else -> return null
        }
        return WEB + path
    }

    fun open(context: Context, link: String) {
        fun view(uri: String) =
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(uri)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        try {
            view(link)
        } catch (e: ActivityNotFoundException) {
            if (link.startsWith("natrofinance://")) web(link)?.let { view(it) }
        }
    }
}
