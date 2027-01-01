package com.abinaavk.atsmonitor.core

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** How the app unlocks on this phone. The Monitor stores it too, so the Devices tab can show it. */
enum class AppLock(val wire: String) {
    FINGERPRINT("fingerprint"), PASSWORD("password"), OFF("off");

    companion object {
        fun from(value: String?): AppLock = entries.firstOrNull { it.wire == value } ?: PASSWORD
    }
}

@Serializable
data class SignIn(
    val ok: Boolean = false,
    @SerialName("device_id") val deviceId: String = "",
    val session: String = "",
    @SerialName("expires_at") val expiresAt: Long = 0,
    @SerialName("app_lock") val appLock: String? = null,
    /** Present only when the Monitor registered this phone just now. Store it in the keystore. */
    val credential: String? = null,
)

@Serializable
data class ServerSummary(
    val id: String,
    val name: String,
    val domain: String? = null,
    val connected: Int = 0,
    val paired: Int = 0,
    val local: Int = 0,
    val connection: String? = null,
    @SerialName("last_seen") val lastSeen: Long? = null,
) {
    /** In words a person reads on the server list. */
    val state: String
        get() = when {
            paired == 0 -> "Waiting to join"
            connected == 0 -> "Disconnected"
            connection == "outbound" -> "Connected"
            connection == "inbound" -> "Connected by its address"
            connection == "waiting" -> "Not connected"
            local == 1 -> "This server"
            else -> "Paired"
        }
}

@Serializable
data class ServerList(
    val servers: List<ServerSummary> = emptyList(),
    @SerialName("primary_id") val primaryId: String? = null,
    val mode: String? = null,
)

/** A failure the person can act on. [status] is the HTTP status, or 0 when the Monitor could not be reached. */
class MonitorError(message: String, val status: Int = 0) : Exception(message) {
    val needsSignIn: Boolean get() = status == 401
}

/**
 * The Monitor's app API. It keeps the session and the phone credential and sends them as the same cookies the web
 * uses, so one sign-in serves both the native screens and the web view.
 */
class MonitorClient(
    val address: MonitorAddress,
    private val http: HttpTransport = UrlConnectionTransport(),
) {
    var session: String? = null
        private set
    var expiresAt: Long = 0
        private set
    var credential: String? = null

    private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }

    /** Cookies for the web view, as Set-Cookie style strings for [address]. */
    fun webCookies(): List<String> = buildList {
        session?.let { add("${COOKIE_SESSION}=$it; Path=/; Secure; HttpOnly; SameSite=Lax") }
        credential?.let { add("${COOKIE_DEVICE}=$it; Path=/; Secure; HttpOnly; SameSite=Lax") }
    }

    /** True when [address] answers like an ATS Monitor (its API asks for sign-in). */
    fun probe(): Boolean {
        val reply = try {
            http.send(HttpRequest("GET", address.url("/api/auth/status"), headers = baseHeaders()))
        } catch (e: java.io.IOException) {
            throw MonitorError("Couldn't reach ${address.host}. Check the address and your connection.")
        }
        return reply.status == 401 && reply.body.contains("unauthorized")
    }

    /**
     * Sign in with a password, and a [username] when this is not the owner's phone. Reuses this phone's registration when [credential] is set.
     * Without it (the password instead of the fingerprint), [deviceId] says which earlier entry in Devices this phone takes the place of.
     */
    fun signIn(password: String, model: String, lock: AppLock, username: String = "", deviceId: String = ""): SignIn {
        val body = buildString {
            append("{\"password\":").append(quote(password))
            append(",\"model\":").append(quote(model))
            append(",\"lock\":").append(quote(lock.wire))
            if (username.isNotBlank()) append(",\"username\":").append(quote(username.trim()))
            credential?.let { append(",\"credential\":").append(quote(it)) }
            if (credential == null && deviceId.isNotEmpty()) append(",\"device_id\":").append(quote(deviceId))
            append("}")
        }
        val reply = post("/api/app/login", body)
        val result = decode(SignIn.serializer(), reply)
        result.credential?.let { credential = it }
        adopt(result)
        return result
    }

    /** A new session from the stored credential (after the fingerprint unlocked it, or with the lock off). */
    fun unlock(): SignIn {
        val stored = credential ?: throw MonitorError("This phone isn't registered yet. Sign in with the password.", 401)
        val reply = post("/api/app/session", "{\"credential\":${quote(stored)}}")
        return decode(SignIn.serializer(), reply).also { adopt(it) }
    }

    fun setLock(lock: AppLock, password: String): AppLock {
        val reply = post("/api/app/lock", "{\"lock\":${quote(lock.wire)},\"password\":${quote(password)}}")
        return AppLock.from(field(reply, "app_lock"))
    }

    /** Turn this phone's alerts on or off at the Monitor. On gives the key [AlertFeed] asks with; an earlier key stops working. */
    fun setAlerts(mode: AlertMode): AlertKey {
        val reply = try {
            post("/api/app/alerts", "{\"mode\":${quote(mode.wire)}}")
        } catch (e: MonitorError) {
            throw if (e.status == 404 || e.status == 405) MonitorError("This Monitor is older than the app. Update the Monitor, then turn alerts on.", e.status) else e
        }
        val key = decode(AlertKey.serializer(), reply)
        if (mode != AlertMode.OFF && key.key.isNullOrEmpty()) throw MonitorError("The Monitor didn't turn alerts on. Try again.")
        return key
    }

    fun servers(): ServerList = decode(ServerList.serializer(), get("/api/servers"))

    /** Change the Monitor password: the same check as the web (current password, CSRF token, same origin). */
    fun changePassword(current: String, new: String) {
        val token = field(get("/api/settings"), "csrf_token") ?: throw MonitorError("The Monitor didn't send a security token")
        send("POST", "/api/settings/password", "{\"password\":${quote(current)},\"new_password\":${quote(new)}}",
            mapOf("X-CSRF-Token" to token, "Origin" to address.origin))
    }

    fun signOut() {
        runCatching { send("POST", "/logout", "", mapOf("Origin" to address.origin)) }
        session = null
        expiresAt = 0
        credential = null            // "this phone forgets its key": the next sign-in registers it again
    }

    /** A page instead of an answer (a proxy's notice, a Wi-Fi sign-in page) is a failure to show, never a crash. */
    private fun <T> decode(serializer: KSerializer<T>, body: String): T = try {
        json.decodeFromString(serializer, body)
    } catch (e: SerializationException) {
        throw MonitorError("${address.host} sent an unexpected answer. Try again, or check the address.")
    }

    private fun adopt(result: SignIn) {
        if (!result.ok || result.session.isEmpty()) throw MonitorError("The Monitor didn't sign this phone in")
        session = result.session
        expiresAt = result.expiresAt
    }

    private fun get(path: String) = send("GET", path, null, emptyMap())
    private fun post(path: String, body: String) = send("POST", path, body, mapOf("X-ATS-App" to "1"))

    private fun send(method: String, path: String, body: String?, extra: Map<String, String>): String {
        val headers = baseHeaders() + extra + (if (body != null) mapOf("Content-Type" to "application/json") else emptyMap())
        val reply = try {
            http.send(HttpRequest(method, address.url(path), headers, body))
        } catch (e: java.io.IOException) {
            throw MonitorError("Couldn't reach ${address.host}. Check the address and your connection.")
        }
        if (reply.status in 300..399) throw MonitorError("${address.host} redirected the app; check the address", reply.status)
        if (reply.status !in 200..299) {
            val message = field(reply.body, "error") ?: when (reply.status) {
                401 -> "Sign in again"
                403 -> "Not allowed"
                else -> "The Monitor answered ${reply.status}"
            }
            throw MonitorError(message, reply.status)
        }
        return reply.body
    }

    private fun baseHeaders(): Map<String, String> {
        val cookies = listOfNotNull(session?.let { "$COOKIE_SESSION=$it" }, credential?.let { "$COOKIE_DEVICE=$it" })
        return buildMap {
            put("Accept", "application/json")
            put("User-Agent", USER_AGENT)
            if (cookies.isNotEmpty()) put("Cookie", cookies.joinToString("; "))
        }
    }

    private fun field(body: String, name: String): String? = runCatching {
        (json.parseToJsonElement(body) as JsonObject)[name]?.jsonPrimitive?.contentOrNull
    }.getOrNull()

    companion object {
        const val COOKIE_SESSION = "ats_session"
        const val COOKIE_DEVICE = "ats_device"
        const val USER_AGENT = "ATS-Monitor-Android/1 (Android; Mobile)"

        fun quote(value: String): String = kotlinx.serialization.json.JsonPrimitive(value).toString()
    }
}
