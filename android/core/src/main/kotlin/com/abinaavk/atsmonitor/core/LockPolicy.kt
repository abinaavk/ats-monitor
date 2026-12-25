package com.abinaavk.atsmonitor.core

/**
 * When the app asks for the fingerprint or password again.
 *
 * - On every cold start, unless the lock is off.
 * - After the app has been in the background for [backgroundGraceMillis] (one minute by default), so switching to the
 *   browser to copy a token doesn't lock it, but leaving the phone does.
 * - When the Monitor session has expired or was revoked (signed out from another device, password changed).
 *
 * With the lock off the app still needs a valid session: it gets one silently from the stored credential.
 */
class LockPolicy(private val backgroundGraceMillis: Long = 60_000) {
    enum class Action { NONE, UNLOCK, REFRESH_SILENTLY, SIGN_IN }

    fun onResume(lock: AppLock, registered: Boolean, sessionExpiresAtSeconds: Long, backgroundedAtMillis: Long?, nowMillis: Long): Action {
        if (!registered) return Action.SIGN_IN
        val expired = sessionExpiresAtSeconds * 1000 <= nowMillis + 30_000
        val away = backgroundedAtMillis == null || nowMillis - backgroundedAtMillis >= backgroundGraceMillis
        return when {
            lock == AppLock.OFF -> if (expired) Action.REFRESH_SILENTLY else Action.NONE
            away || expired -> Action.UNLOCK
            else -> Action.NONE
        }
    }

    /** What to do when the Monitor answers 401 to the web view or a native screen. */
    fun onSessionRejected(lock: AppLock, registered: Boolean): Action = when {
        !registered -> Action.SIGN_IN
        lock == AppLock.OFF -> Action.REFRESH_SILENTLY
        else -> Action.UNLOCK
    }
}

/** Which pages the web view may show. Anything else opens in the phone's browser. */
object Navigation {
    fun staysInApp(address: MonitorAddress, url: String): Boolean = runCatching {
        val uri = java.net.URI(url)
        uri.scheme == "https" && uri.userInfo == null && MonitorAddress.parse("https://${uri.rawAuthority}") == address
    }.getOrDefault(false)

    /** The web page that shows the sign-in form means the session ended. */
    fun isSignInPage(address: MonitorAddress, url: String): Boolean =
        staysInApp(address, url) && java.net.URI(url).rawPath.trimEnd('/') == "/login"
}
