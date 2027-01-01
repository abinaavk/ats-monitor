package com.abinaavk.atsmonitor.core

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class MonitorAddressTest {
    @Test
    fun `what people type becomes an https origin`() {
        assertEquals("https://monitor.example.com", MonitorAddress.parse("monitor.example.com").origin)
        assertEquals("https://monitor.example.com", MonitorAddress.parse("  HTTPS://Monitor.Example.com/  ").origin)
        assertEquals("https://monitor.example.com", MonitorAddress.parse("https://monitor.example.com/#settings/devices".substringBefore('#')).origin)
        assertEquals("https://monitor.example.com:8443", MonitorAddress.parse("https://monitor.example.com:8443").origin)
        assertEquals("https://monitor.example.com", MonitorAddress.parse("https://monitor.example.com:443/").origin)
        assertEquals("https://monitor.example.com", MonitorAddress.parse("monitor.example.com/settings").origin)
    }

    @Test
    fun `unsafe or broken addresses are refused with a readable reason`() {
        assertTrue(assertFailsWith<InvalidAddress> { MonitorAddress.parse("http://monitor.example.com") }.message!!.contains("https"))
        assertFailsWith<InvalidAddress> { MonitorAddress.parse("") }
        assertFailsWith<InvalidAddress> { MonitorAddress.parse("https://user:pw@monitor.example.com") }
        assertFailsWith<InvalidAddress> { MonitorAddress.parse("ftp://monitor.example.com") }
        assertFailsWith<InvalidAddress> { MonitorAddress.parse("https://monitor.example.com/?x=1") }
        assertFailsWith<InvalidAddress> { MonitorAddress.parse("localhost") }
        assertFailsWith<InvalidAddress> { MonitorAddress.parse("https://bad_host.example.com") }
        assertNull(MonitorAddress.parseOrNull("not a url at all"))
    }
}

class NavigationTest {
    private val monitor = MonitorAddress.parse("monitor.example.com")

    @Test
    fun `only the Monitor's own https pages stay in the app`() {
        assertTrue(Navigation.staysInApp(monitor, "https://monitor.example.com/"))
        assertTrue(Navigation.staysInApp(monitor, "https://monitor.example.com/#settings/devices"))
        assertFalse(Navigation.staysInApp(monitor, "http://monitor.example.com/"))
        assertFalse(Navigation.staysInApp(monitor, "https://monitor.example.com.evil.com/"))
        assertFalse(Navigation.staysInApp(monitor, "https://evil.com/?https://monitor.example.com/"))
        assertFalse(Navigation.staysInApp(monitor, "https://user@monitor.example.com/"))
        assertFalse(Navigation.staysInApp(monitor, "javascript:alert(1)"))
        assertTrue(Navigation.isSignInPage(monitor, "https://monitor.example.com/login"))
        assertFalse(Navigation.isSignInPage(monitor, "https://monitor.example.com/"))
    }
}

class LockPolicyTest {
    private val policy = LockPolicy(backgroundGraceMillis = 60_000)
    private val now = 1_800_000_000_000L
    private val valid = now / 1000 + 3600

    @Test
    fun `fingerprint and password lock after a minute away or on a cold start`() {
        for (lock in listOf(AppLock.FINGERPRINT, AppLock.PASSWORD)) {
            assertEquals(LockPolicy.Action.UNLOCK, policy.onResume(lock, true, valid, null, now))
            assertEquals(LockPolicy.Action.NONE, policy.onResume(lock, true, valid, now - 10_000, now))
            assertEquals(LockPolicy.Action.UNLOCK, policy.onResume(lock, true, valid, now - 61_000, now))
            assertEquals(LockPolicy.Action.UNLOCK, policy.onResume(lock, true, now / 1000, now - 1_000, now))
        }
    }

    @Test
    fun `with the lock off the app only refreshes its session silently`() {
        assertEquals(LockPolicy.Action.NONE, policy.onResume(AppLock.OFF, true, valid, null, now))
        assertEquals(LockPolicy.Action.REFRESH_SILENTLY, policy.onResume(AppLock.OFF, true, now / 1000, null, now))
        assertEquals(LockPolicy.Action.REFRESH_SILENTLY, policy.onSessionRejected(AppLock.OFF, true))
    }

    @Test
    fun `an unregistered phone always signs in with the password`() {
        assertEquals(LockPolicy.Action.SIGN_IN, policy.onResume(AppLock.OFF, false, valid, null, now))
        assertEquals(LockPolicy.Action.SIGN_IN, policy.onSessionRejected(AppLock.FINGERPRINT, false))
    }
}

class MonitorClientTest {
    private val sent = mutableListOf<HttpRequest>()

    private fun client(reply: (HttpRequest) -> HttpReply) =
        MonitorClient(MonitorAddress.parse("monitor.example.com"), HttpTransport { sent += it; reply(it) })

    @Test
    fun `sign in stores the new credential and sends the session as the web cookies`() {
        val c = client { req ->
            when (req.url) {
                "https://monitor.example.com/api/app/login" ->
                    HttpReply(200, """{"ok":true,"device_id":"d1","session":"s1","expires_at":9999999999,"app_lock":"fingerprint","credential":"c1"}""")
                else -> HttpReply(200, """{"servers":[{"id":"a","name":"web-1","connected":1,"paired":1,"connection":"outbound"}],"mode":"monitor"}""")
            }
        }
        val result = c.signIn("pa\"ss", "Pixel 9", AppLock.FINGERPRINT)
        assertEquals("c1", c.credential)
        assertEquals("s1", c.session)
        assertEquals(AppLock.FINGERPRINT, AppLock.from(result.appLock))
        val login = sent.first()
        assertEquals("1", login.headers["X-ATS-App"])
        assertTrue(login.body!!.contains("\"password\":\"pa\\\"ss\""))       // JSON-escaped, never concatenated raw
        assertFalse(login.body!!.contains("username"))                        // the owner signs in with the password alone
        val servers = c.servers()
        assertEquals("Connected", servers.servers.single().state)
        assertEquals("ats_session=s1; ats_device=c1", sent.last().headers["Cookie"])
        assertEquals(2, c.webCookies().size)
        assertTrue(c.webCookies().all { it.contains("Secure") && it.contains("HttpOnly") })
    }

    @Test
    fun `someone with an account of their own signs in with its name`() {
        val c = client { HttpReply(200, """{"ok":true,"device_id":"d2","session":"s2","expires_at":9999999999,"app_lock":"password","credential":"c2"}""") }
        c.signIn("pw", "Pixel 9", AppLock.PASSWORD, " ravi ")
        assertTrue(sent.first().body!!.contains("\"username\":\"ravi\""))
    }

    @Test
    fun `errors carry the Monitor's own words and the status`() {
        val c = client { HttpReply(401, """{"error":"Password incorrect or too many attempts. Try again later."}""") }
        val error = assertFailsWith<MonitorError> { c.signIn("x", "m", AppLock.PASSWORD) }
        assertTrue(error.needsSignIn)
        assertEquals("Password incorrect or too many attempts. Try again later.", error.message)
        val redirect = client { HttpReply(302, "") }
        assertFailsWith<MonitorError> { redirect.servers() }
        val down = MonitorClient(MonitorAddress.parse("monitor.example.com"), HttpTransport { throw java.io.IOException("x") })
        assertTrue(assertFailsWith<MonitorError> { down.servers() }.message!!.contains("Couldn't reach"))
    }

    @Test
    fun `a page instead of an answer is a failure to show, not a crash`() {
        val c = client { HttpReply(200, "<html>Sign in to this Wi-Fi</html>") }
        assertTrue(assertFailsWith<MonitorError> { c.signIn("x", "m", AppLock.PASSWORD) }.message!!.contains("unexpected answer"))
        assertFailsWith<MonitorError> { c.servers() }
        val down = MonitorClient(MonitorAddress.parse("monitor.example.com"), HttpTransport { throw java.io.IOException("x") })
        assertTrue(assertFailsWith<MonitorError> { down.probe() }.message!!.contains("Couldn't reach"))
    }

    @Test
    fun `signing out forgets the phone's key, so the next sign-in registers it again`() {
        val c = client { HttpReply(200, """{"ok":true,"session":"s1","expires_at":9999999999,"credential":"c1"}""") }
        c.signIn("x", "m", AppLock.FINGERPRINT)
        c.signOut()
        assertNull(c.credential)
        assertNull(c.session)
        c.signIn("x", "m", AppLock.FINGERPRINT)
        assertFalse(sent.last().body!!.contains("credential"))
    }

    @Test
    fun `a phone that uses the password instead of its key says which entry in Devices it replaces`() {
        val c = client { HttpReply(200, """{"ok":true,"device_id":"d2","session":"s1","expires_at":9999999999,"credential":"c2"}""") }
        c.signIn("x", "m", AppLock.FINGERPRINT, deviceId = "d1")
        assertTrue(sent.last().body!!.contains("\"device_id\":\"d1\""))
        c.signIn("x", "m", AppLock.FINGERPRINT, deviceId = "d2")              // with its key the Monitor knows the phone already
        assertFalse(sent.last().body!!.contains("device_id"))
    }

    @Test
    fun `unlock needs a stored credential`() {
        val c = client { HttpReply(200, """{"ok":true,"session":"s2","expires_at":1}""") }
        assertTrue(assertFailsWith<MonitorError> { c.unlock() }.needsSignIn)
        c.credential = "c1"
        assertEquals("s2", c.unlock().session)
        assertEquals("""{"credential":"c1"}""", sent.last().body)
    }

    @Test
    fun `change password sends the token and the Monitor as origin`() {
        val c = client { req ->
            if (req.url.endsWith("/api/settings")) HttpReply(200, """{"csrf_token":"tok"}""") else HttpReply(200, """{"ok":true}""")
        }
        c.changePassword("old", "new")
        val change = sent.last()
        assertEquals("tok", change.headers["X-CSRF-Token"])
        assertEquals("https://monitor.example.com", change.headers["Origin"])
    }
}
