package com.abinaavk.atsmonitor

import android.os.Build
import android.webkit.CookieManager
import com.abinaavk.atsmonitor.core.AlertMode
import com.abinaavk.atsmonitor.core.AppLock
import com.abinaavk.atsmonitor.core.LockPolicy
import com.abinaavk.atsmonitor.core.MonitorAddress
import com.abinaavk.atsmonitor.core.MonitorClient
import com.abinaavk.atsmonitor.core.MonitorError
import com.abinaavk.atsmonitor.core.ServerList
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import javax.crypto.Cipher

/** Which screen the app shows. */
sealed interface Screen {
    /** First run, or after "Change Monitor": ask for the Monitor's address. */
    data object Setup : Screen
    /** Sign in with the Monitor password (first time on this phone, lock "password", or the credential was lost). */
    data object SignIn : Screen
    /** Fingerprint prompt, with the password as the other way in. */
    data object Unlock : Screen
    data object Home : Screen
}

/** [alertsChanged] starts or stops what the phone's alerts need, after they were turned on, off or to another pace. */
class AppModel(private val vault: Vault, private val alertsChanged: () -> Unit) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val policy = LockPolicy()

    private val _screen = MutableStateFlow(initialScreen())
    val screen: StateFlow<Screen> = _screen

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy

    private val _message = MutableStateFlow<String?>(null)
    val message: StateFlow<String?> = _message

    /** Bumped on every new session, so the web view reloads with fresh cookies. */
    private val _sessionId = MutableStateFlow(0)
    val sessionId: StateFlow<Int> = _sessionId

    private val _alertMode = MutableStateFlow(vault.alertMode)
    val alertMode: StateFlow<AlertMode> = _alertMode

    var client: MonitorClient? = vault.address?.let { MonitorClient(it) }
        private set

    val address: MonitorAddress? get() = vault.address
    val lock: AppLock get() = vault.lock
    val registered: Boolean get() = vault.registered

    private fun initialScreen(): Screen = when {
        vault.address == null -> Screen.Setup
        !vault.registered -> Screen.SignIn
        vault.lock == AppLock.OFF -> Screen.Home.also { scope.launch { refreshSilently() } }
        vault.lock == AppLock.FINGERPRINT && vault.credentialNeedsFingerprint -> Screen.Unlock
        else -> Screen.SignIn
    }

    fun clearMessage() { _message.value = null }

    /** Check the address answers like a Monitor, then remember it. Changing it signs this phone out of the old one. */
    fun chooseAddress(input: String) = work {
        val address = MonitorAddress.parse(input)
        val candidate = MonitorClient(address)
        if (!withContext(Dispatchers.IO) { candidate.probe() }) {
            throw MonitorError("${address.host} didn't answer like an ATS Monitor. Check the address.")
        }
        if (vault.address != address) {
            // Best effort and without waiting: the old Monitor may be gone, which can be why the address changes.
            client?.takeIf { it.session != null }?.let { old -> scope.launch(Dispatchers.IO) { old.signOut() } }
            CookieManager.getInstance().removeAllCookies(null)
            vault.forget()
            alertsStopped()
        }
        vault.address = address
        client = candidate
        _screen.value = Screen.SignIn
    }

    fun changeAddress() {
        _screen.value = Screen.Setup
    }

    /** Password sign-in. [wantLock] is used only when this phone registers for the first time. */
    fun signIn(password: String, wantLock: AppLock, username: String = "") = work {
        val c = client ?: throw MonitorError("Enter the Monitor's address first")
        c.credential = currentCredentialWithoutPrompt()
        val result = withContext(Dispatchers.IO) { c.signIn(password, Build.MODEL ?: "", wantLock, username, vault.deviceId) }
        vault.deviceId = result.deviceId
        // The Monitor may still say "fingerprint" when setting it up failed here: this phone then asks for the password, and Settings says so.
        val lock = AppLock.from(result.appLock).let {
            if (it == AppLock.FINGERPRINT && result.credential == null && !vault.credentialNeedsFingerprint) AppLock.PASSWORD else it
        }
        vault.lock = lock
        result.credential?.let { fresh ->
            if (lock != AppLock.FINGERPRINT) vault.storePlain(fresh)
            else pendingFingerprintCredential = fresh       // stored once the fingerprint prompt unlocks its key
        }
        if (result.credential == null && lock != AppLock.FINGERPRINT && vault.credentialNeedsFingerprint) {
            c.credential?.let { vault.storePlain(it) }
        }
        _sessionId.value += 1
        _screen.value = Screen.Home
        renewAlerts()
    }

    /** A credential waiting for the fingerprint prompt to protect it (first sign-in with lock "fingerprint"). */
    var pendingFingerprintCredential: String? = null
        private set

    fun fingerprintStored(cipher: Cipher) {
        val credential = pendingFingerprintCredential ?: client?.credential ?: return
        vault.storeWithFingerprint(cipher, credential)
        pendingFingerprintCredential = null
    }

    fun fingerprintSetupFailed() {
        // Keep working this session; the phone will ask for the password next time.
        pendingFingerprintCredential?.let { vault.storePlain(it) }
        pendingFingerprintCredential = null
        vault.lock = AppLock.PASSWORD
        _message.value = "Fingerprint wasn't set up, so the app will ask for the password next time."
    }

    /** The fingerprint prompt unlocked the credential: get a session with it. */
    fun unlockedWithFingerprint(cipher: Cipher) = work {
        val credential = vault.readWithFingerprint(cipher) ?: throw MonitorError("Couldn't read this phone's key. Sign in with the password.")
        val c = client ?: throw MonitorError("Enter the Monitor's address first")
        c.credential = credential
        vault.deviceId = withContext(Dispatchers.IO) { c.unlock() }.deviceId
        _sessionId.value += 1
        _screen.value = Screen.Home
        renewAlerts()
    }

    fun fingerprintUnavailable() {
        _message.value = "Fingerprint isn't available. Sign in with the password."
        _screen.value = Screen.SignIn
    }

    private suspend fun refreshSilently() {
        val c = client ?: return
        val credential = readStored() ?: run { _screen.value = Screen.SignIn; return }
        c.credential = credential
        try {
            vault.deviceId = withContext(Dispatchers.IO) { c.unlock() }.deviceId
            _sessionId.value += 1
            renewAlerts()
        } catch (e: MonitorError) {
            _message.value = e.message
            _screen.value = Screen.SignIn
        }
    }

    /** The credential stored without a fingerprint, or null when there is none or this phone can no longer read it. */
    private fun readStored(): String? = runCatching { vault.readPlain() }.getOrNull()

    /** Called when the app comes back to the front. */
    fun onResume(now: Long) {
        if (_screen.value != Screen.Home) return
        val c = client ?: return
        when (policy.onResume(vault.lock, vault.registered, c.expiresAt, vault.backgroundedAt, now)) {
            LockPolicy.Action.NONE -> Unit
            LockPolicy.Action.REFRESH_SILENTLY -> scope.launch { refreshSilently() }
            LockPolicy.Action.UNLOCK -> _screen.value = if (vault.credentialNeedsFingerprint) Screen.Unlock else Screen.SignIn
            LockPolicy.Action.SIGN_IN -> _screen.value = Screen.SignIn
        }
        vault.backgroundedAt = null
    }

    fun onBackground(now: Long) {
        vault.backgroundedAt = now
    }

    /** The web view or a native screen got "sign in again" from the Monitor. */
    fun sessionRejected() {
        when (policy.onSessionRejected(vault.lock, vault.registered)) {
            LockPolicy.Action.REFRESH_SILENTLY -> scope.launch { refreshSilently() }
            LockPolicy.Action.UNLOCK -> _screen.value = if (vault.credentialNeedsFingerprint) Screen.Unlock else Screen.SignIn
            else -> _screen.value = Screen.SignIn
        }
    }

    suspend fun loadServers(): ServerList {
        val c = client ?: throw MonitorError("Not signed in", 401)
        return try {
            withContext(Dispatchers.IO) { c.servers() }
        } catch (e: MonitorError) {
            if (e.needsSignIn) sessionRejected()
            throw e
        }
    }

    /** Change how the phone unlocks; the Monitor checks the password. Fingerprint needs a prompt afterwards. */
    fun setLock(lock: AppLock, password: String, onFingerprintNeeded: () -> Unit) = work {
        val c = client ?: throw MonitorError("Not signed in", 401)
        val saved = withContext(Dispatchers.IO) { c.setLock(lock, password) }
        vault.lock = saved
        val credential = c.credential ?: currentCredentialWithoutPrompt()
        when (saved) {
            AppLock.FINGERPRINT -> { pendingFingerprintCredential = credential; onFingerprintNeeded() }
            else -> credential?.let { vault.storePlain(it) }
        }
        _message.value = when (saved) {
            AppLock.FINGERPRINT -> "The app will unlock with your fingerprint."
            AppLock.PASSWORD -> "The app will ask for the password."
            AppLock.OFF -> "The app will open without asking. Anyone holding this phone unlocked can use the Monitor."
        }
    }

    /** When this phone gets alerts. The Monitor makes a new key each time, and an earlier one stops working. */
    fun setAlerts(mode: AlertMode, done: () -> Unit = {}) = work {
        turnAlerts(mode)
        done()
        _message.value = when (mode) {
            AlertMode.OFF -> "This phone gets no alerts."
            AlertMode.QUARTER -> "This phone looks for alerts every 15 minutes."
            AlertMode.NOW -> "Alerts come to this phone right away."
        }
    }

    private suspend fun turnAlerts(mode: AlertMode) {
        val c = client ?: throw MonitorError("Not signed in", 401)
        val key = withContext(Dispatchers.IO) { c.setAlerts(mode) }
        if (mode == AlertMode.OFF) vault.forgetAlertKey() else key.key?.let { vault.storeAlertKey(it, key.last) }
        vault.alertMode = mode
        _alertMode.value = mode
        alertsChanged()
    }

    /** The Monitor ended this phone's key (signed out from Devices, password changed): signing in again brings the alerts back as they were. */
    private fun renewAlerts() {
        if (vault.alertMode == AlertMode.OFF || vault.readAlertKey() != null) return
        scope.launch { try { turnAlerts(vault.alertMode) } catch (e: MonitorError) { _message.value = "Alerts: ${e.message}" } }
    }

    private fun alertsStopped() {
        _alertMode.value = AlertMode.OFF
        alertsChanged()
    }

    fun say(text: String) { _message.value = text }

    fun changePassword(current: String, new: String) = work {
        val c = client ?: throw MonitorError("Not signed in", 401)
        withContext(Dispatchers.IO) { c.changePassword(current, new) }
        _message.value = "Password changed. Other devices must sign in again; this phone stays signed in."
    }

    fun signOut() = work {
        client?.let { withContext(Dispatchers.IO) { it.signOut() } }
        CookieManager.getInstance().removeAllCookies(null)
        vault.forget()
        alertsStopped()
        _screen.value = Screen.SignIn
    }

    private fun currentCredentialWithoutPrompt(): String? = client?.credential ?: readStored()

    private fun work(block: suspend () -> Unit) {
        scope.launch {
            _busy.value = true
            try {
                block()
            } catch (e: MonitorError) {
                _message.value = e.message
            } catch (e: IllegalArgumentException) {
                _message.value = e.message
            } catch (e: Exception) {
                _message.value = "Something went wrong: ${e.javaClass.simpleName}"
            } finally {
                _busy.value = false
            }
        }
    }
}
