package com.abinaavk.atsmonitor.core

import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * Alerts without a push service: the phone asks its own Monitor what is new, with a key that can do nothing else.
 *
 * Everything that decides is here, on plain Kotlin: what a round of asking found, what to show, when to ask again, and when to say that
 * the Monitor itself does not answer. The app around it only keeps [AlertState], shows [Notice]s and runs the rounds.
 */
enum class AlertMode(val wire: String) {
    OFF("off"), QUARTER("quarter"), NOW("now");

    companion object {
        fun from(value: String?): AlertMode = entries.firstOrNull { it.wire == value } ?: OFF
    }
}

/** What the Monitor hands out when alerts are turned on: the key to ask with, and the place in its list to start from. */
@Serializable
data class AlertKey(val mode: String = "off", val key: String? = null, val last: Long = 0)

@Serializable
data class MonitorAlert(val id: Long, val at: Double = 0.0, val level: String = "info", val title: String = "", val message: String = "")

@Serializable
data class AlertNews(val ok: Boolean = false, val alerts: List<MonitorAlert> = emptyList(), val more: Int = 0, val last: Long = 0)

/** What one question came to. */
sealed interface AlertAnswer {
    data class News(val news: AlertNews) : AlertAnswer
    /** The Monitor does not know this key any more: signed out, revoked, or turned on again with a newer one. */
    data object Refused : AlertAnswer
    /** The Monitor answers but has no alerts to ask for: it went back to an older version. */
    data object Missing : AlertAnswer
    data object Failed : AlertAnswer
}

/** Ask the Monitor what is new. It uses no sign-in, so it works while the app is locked. */
class AlertFeed(private val address: MonitorAddress, private val http: HttpTransport) {
    private val json = Json { ignoreUnknownKeys = true }

    /** [wait]: the Monitor holds the question open (up to [HOLD_SECONDS]) until something happens. */
    fun ask(key: String, after: Long, wait: Boolean): AlertAnswer {
        val path = "/api/app/alerts/new?after=$after" + if (wait) "&wait=1" else ""
        val reply = try {
            http.send(HttpRequest("GET", address.url(path), mapOf(HEADER to key, "Accept" to "application/json", "User-Agent" to MonitorClient.USER_AGENT)))
        } catch (e: java.io.IOException) {
            return AlertAnswer.Failed
        }
        return when (reply.status) {
            200 -> try {
                json.decodeFromString(AlertNews.serializer(), reply.body).let { if (it.ok) AlertAnswer.News(it) else AlertAnswer.Failed }
            } catch (e: SerializationException) {
                AlertAnswer.Failed                                   // a Wi-Fi sign-in page, a proxy's notice
            }
            // Only the Monitor's own refusal counts. A proxy in front of it may answer 401 or 404 with a page of its own.
            401 -> if (reply.body.trimStart().startsWith("{")) AlertAnswer.Refused else AlertAnswer.Failed
            404 -> AlertAnswer.Missing
            else -> AlertAnswer.Failed
        }
    }

    companion object {
        const val HEADER = "X-ATS-Alerts"
        const val HOLD_SECONDS = 50
    }
}

/** What the app remembers between rounds. [failingSince] is 0 while the Monitor answers; [told] once the person was told it does not. */
data class AlertState(val last: Long = 0, val failingSince: Long = 0, val told: Boolean = false)

/** One notification. The same [id] shown twice is one notification, so a round that was cut off is simply done again. */
data class Notice(val id: Int, val title: String, val text: String, val level: Level, val at: Long) {
    enum class Level { PROBLEM, NEWS }

    companion object {
        /** Ids of the app's own notices; alerts use the numbers below these. */
        const val MONITOR = 2_000_000_001
        const val STOPPED = 2_000_000_002
        const val MORE = 2_000_000_003
        const val LISTENING = 2_000_000_004
    }
}

enum class Next { ASK_AGAIN, RETRY, STOP }

data class AlertStep(val state: AlertState, val notices: List<Notice>, val next: Next)

class AlertRounds(private val host: String, private val zone: ZoneId = ZoneId.systemDefault(), private val unreachableAfterMillis: Long = 14 * 60_000) {
    private val clock = DateTimeFormatter.ofPattern("HH:mm")

    /** [online]: Android checked that the phone has the internet. Without it, silence says nothing about the Monitor. */
    fun settle(state: AlertState, answer: AlertAnswer, now: Long, online: Boolean): AlertStep = when (answer) {
        is AlertAnswer.News -> {
            val news = answer.news
            val notices = news.alerts.filter { it.id > state.last }.map { alert ->
                Notice((alert.id % 2_000_000_000).toInt(), alert.title, alert.message,
                    if (alert.level == "down" || alert.level == "warn") Notice.Level.PROBLEM else Notice.Level.NEWS, (alert.at * 1000).toLong())
            }
            val more = if (news.more > 0 && notices.isNotEmpty()) listOf(Notice(Notice.MORE, "${news.more} earlier alerts", "Open the Monitor to see what happened.", Notice.Level.NEWS, now)) else emptyList()
            val back = if (state.told) listOf(Notice(Notice.MONITOR, "Your Monitor answers again", "$host is back. Alerts reach this phone again.", Notice.Level.NEWS, now)) else emptyList()
            // A smaller number than ours: the Monitor's list started again, and so does this phone.
            AlertStep(AlertState(news.last), more + notices + back, Next.ASK_AGAIN)
        }
        AlertAnswer.Refused -> AlertStep(AlertState(), listOf(Notice(Notice.STOPPED, "This phone gets no alerts any more",
            "$host no longer knows it. Open the app and sign in to get them again.", Notice.Level.PROBLEM, now)), Next.STOP)
        AlertAnswer.Missing -> AlertStep(state.copy(failingSince = 0), emptyList(), Next.RETRY)
        AlertAnswer.Failed -> {
            val since = when {
                !online -> 0                              // the phone's own gap never counts
                state.failingSince == 0L || state.failingSince > now -> now
                else -> state.failingSince
            }
            if (online && !state.told && now - since >= unreachableAfterMillis) {
                val at = clock.format(Instant.ofEpochMilli(since).atZone(zone))
                AlertStep(state.copy(failingSince = since, told = true), listOf(Notice(Notice.MONITOR, "Your Monitor does not answer",
                    "$host has not answered since $at. Until it does, no alerts reach this phone.", Notice.Level.PROBLEM, now)), Next.RETRY)
            } else AlertStep(state.copy(failingSince = since), emptyList(), Next.RETRY)
        }
    }

    companion object {
        /** How long to wait after the [tries]th failure in a row: 5 s, doubling, at most 5 minutes. A new network ends the wait early. */
        fun pauseMillis(tries: Int): Long = minOf(300_000L, 5_000L shl minOf(maxOf(tries - 1, 0), 6))
    }
}
