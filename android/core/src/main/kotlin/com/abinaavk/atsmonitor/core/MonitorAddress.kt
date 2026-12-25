package com.abinaavk.atsmonitor.core

import java.net.URI

/**
 * The address of an ATS Monitor, as the app stores it: an HTTPS origin with no path, user or query.
 *
 * People type what they have ("monitor.example.com", "https://monitor.example.com/", "Monitor.Example.com/settings"),
 * so a bare host gets https:// and a trailing slash is dropped. Plain http is refused: the app sends the Monitor
 * password and a long-lived phone credential, which must never travel unencrypted.
 */
@JvmInline
value class MonitorAddress private constructor(val origin: String) {
    val host: String get() = URI(origin).host

    fun url(path: String): String = origin + (if (path.startsWith("/")) path else "/$path")

    override fun toString(): String = origin

    companion object {
        private val LABEL = Regex("^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

        /** The normalised address, or an [InvalidAddress] whose message can be shown to the person as it is. */
        fun parse(input: String): MonitorAddress {
            var text = input.trim()
            if (text.isEmpty()) throw InvalidAddress("Enter your Monitor's address, for example monitor.example.com")
            if (!text.contains("://")) text = "https://$text"
            val uri = try {
                URI(text)
            } catch (e: Exception) {
                throw InvalidAddress("That doesn't look like a web address")
            }
            when (uri.scheme?.lowercase()) {
                "https" -> Unit
                "http" -> throw InvalidAddress("The app only connects over https, so your password stays encrypted")
                else -> throw InvalidAddress("Use an https:// address")
            }
            val host = uri.host?.lowercase() ?: throw InvalidAddress("That address has no host name")
            if (uri.userInfo != null) throw InvalidAddress("Leave the user name and password out of the address")
            if (!uri.rawQuery.isNullOrEmpty() || !uri.rawFragment.isNullOrEmpty()) throw InvalidAddress("Use just the address, without ? or #")
            // A copied link to a page inside the Monitor keeps the Monitor and drops the page.
            if (host.length > 253 || host.split('.').any { !LABEL.matches(it) } || !host.contains('.')) {
                throw InvalidAddress("That host name isn't valid")
            }
            val port = uri.port
            if (port != -1 && port !in 1..65535) throw InvalidAddress("That port isn't valid")
            return MonitorAddress("https://$host" + if (port != -1 && port != 443) ":$port" else "")
        }

        fun parseOrNull(input: String?): MonitorAddress? = input?.let { runCatching { parse(it) }.getOrNull() }
    }
}

class InvalidAddress(message: String) : IllegalArgumentException(message)
