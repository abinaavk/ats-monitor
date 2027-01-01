package com.abinaavk.atsmonitor.core

import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNull
import kotlin.test.assertTrue

class AlertFeedTest {
    private val sent = mutableListOf<HttpRequest>()
    private val monitor = MonitorAddress.parse("monitor.example.com")
    private fun feed(reply: () -> HttpReply) = AlertFeed(monitor, HttpTransport { sent += it; reply() })

    @Test
    fun `it asks with its own key only, never with the sign-in`() {
        val answer = feed { HttpReply(200, """{"ok":true,"alerts":[{"id":8,"at":1800000000.5,"level":"down","title":"home does not answer","message":"no","later":1}],"more":0,"last":8}""") }.ask("k1", 7, wait = true)
        assertEquals("https://monitor.example.com/api/app/alerts/new?after=7&wait=1", sent.single().url)
        assertEquals("k1", sent.single().headers["X-ATS-Alerts"])
        assertNull(sent.single().headers["Cookie"])
        assertEquals("home does not answer", (answer as AlertAnswer.News).news.alerts.single().title)
        feed { HttpReply(200, """{"ok":true,"last":8}""") }.ask("k1", 8, wait = false)
        assertEquals("https://monitor.example.com/api/app/alerts/new?after=8", sent.last().url)
    }

    @Test
    fun `only the Monitor's own refusal ends the alerts`() {
        assertEquals(AlertAnswer.Refused, feed { HttpReply(401, """{"error":"no"}""") }.ask("k", 0, false))
        for (reply in listOf(HttpReply(401, "<html>Sign in to the Wi-Fi</html>"), HttpReply(200, "<html>"), HttpReply(200, "{}"), HttpReply(302, ""), HttpReply(502, "x"), HttpReply(530, "x"), HttpReply(429, "x"))) {
            assertEquals(AlertAnswer.Failed, feed { reply }.ask("k", 0, false), reply.toString())
        }
        assertEquals(AlertAnswer.Missing, feed { HttpReply(404, "") }.ask("k", 0, false))
        assertEquals(AlertAnswer.Failed, feed { throw java.io.IOException("x") }.ask("k", 0, false))
    }

    @Test
    fun `turning alerts on returns the key, and an older Monitor says so`() {
        val client = MonitorClient(monitor, HttpTransport { sent += it; HttpReply(200, """{"ok":true,"mode":"now","key":"abc","last":41}""") })
        assertEquals(AlertKey("now", "abc", 41), client.setAlerts(AlertMode.NOW))
        assertEquals("""{"mode":"now"}""", sent.single().body)
        assertEquals("1", sent.single().headers["X-ATS-App"])
        assertTrue(assertFailsWith<MonitorError> { MonitorClient(monitor, HttpTransport { HttpReply(404, "") }).setAlerts(AlertMode.NOW) }.message!!.contains("older"))
        assertFailsWith<MonitorError> { MonitorClient(monitor, HttpTransport { HttpReply(200, """{"ok":true}""") }).setAlerts(AlertMode.NOW) }
        assertNull(MonitorClient(monitor, HttpTransport { HttpReply(200, """{"ok":true,"mode":"off","key":null}""") }).setAlerts(AlertMode.OFF).key)
    }
}

class AlertRoundsTest {
    private val rounds = AlertRounds("monitor.example.com") { DateTimeFormatter.ofPattern("h:mm a", Locale.US).format(Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC)) }
    private val now = 1_800_000_000_000L
    private val minute = 60_000L
    private fun news(vararg ids: Long, last: Long = ids.lastOrNull() ?: 0, more: Int = 0) =
        AlertAnswer.News(AlertNews(true, ids.map { MonitorAlert(it, 1.0, if (it % 2 == 0L) "down" else "recovered", "t$it", "m") }, more, last))

    @Test
    fun `each alert is shown once and the place in the list moves on`() {
        val step = rounds.settle(AlertState(5), news(4, 5, 6, 7), now, true)
        assertEquals(listOf("t6", "t7"), step.notices.map { it.title })
        assertEquals(listOf(Notice.Level.PROBLEM, Notice.Level.NEWS), step.notices.map { it.level })
        assertEquals(AlertState(7), step.state)
        assertEquals(Next.ASK_AGAIN, step.next)
        assertEquals(listOf("3 earlier alerts", "t8"), rounds.settle(AlertState(4), news(8, more = 3), now, true).notices.map { it.title })
    }

    @Test
    fun `a list that started again starts the phone again`() {
        assertEquals(AlertState(2), rounds.settle(AlertState(900), news(last = 2), now, true).state)
    }

    @Test
    fun `a Monitor that stays silent is reported once, and once more when it is back`() {
        var state = AlertState(7)
        val shown = mutableListOf<String>()
        fun step(answer: AlertAnswer, at: Long, online: Boolean = true) = rounds.settle(state, answer, at, online).also { state = it.state; shown += it.notices.map { n -> n.title } }
        assertEquals(Next.RETRY, step(AlertAnswer.Failed, now).next)
        step(AlertAnswer.Failed, now + 10 * minute)
        assertTrue(shown.isEmpty())
        val told = step(AlertAnswer.Failed, now + 15 * minute)
        assertTrue(told.notices.single().text.contains("since 8:00 AM"), told.notices.single().text)
        step(AlertAnswer.Failed, now + 60 * minute)
        step(news(8), now + 61 * minute)
        step(news(8), now + 62 * minute)
        assertEquals(listOf("Your Monitor does not answer", "t8", "Your Monitor answers again"), shown)
        assertEquals(AlertState(8), state)
    }

    @Test
    fun `a phone without internet blames nobody`() {
        var state = AlertState(7)
        for (at in 0..100 step 20) state = rounds.settle(state, AlertAnswer.Failed, now + at * minute, false).also { assertTrue(it.notices.isEmpty()) }.state
        // Back online: the silence is counted from here, not from when the phone lost its connection.
        assertTrue(rounds.settle(state, AlertAnswer.Failed, now + 101 * minute, true).notices.isEmpty())
    }

    @Test
    fun `a refused key stops and says what to do, an older Monitor is asked again later`() {
        val refused = rounds.settle(AlertState(7), AlertAnswer.Refused, now, true)
        assertEquals(Next.STOP, refused.next)
        assertEquals(Notice.STOPPED, refused.notices.single().id)
        assertEquals(AlertStep(AlertState(7), emptyList(), Next.RETRY), rounds.settle(AlertState(7, now), AlertAnswer.Missing, now, true))
    }

    @Test
    fun `it waits longer after each failure, at most five minutes`() {
        assertEquals(listOf(5L, 10, 20, 40, 80, 160, 300, 300), (1..8).map { AlertRounds.pauseMillis(it) / 1000 })
        assertEquals(300_000, AlertRounds.pauseMillis(1_000_000))
    }
}
