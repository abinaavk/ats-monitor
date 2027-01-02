package com.abinaavk.atsmonitor

import android.Manifest
import android.annotation.SuppressLint
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.biometric.BiometricManager
import androidx.biometric.BiometricManager.Authenticators.BIOMETRIC_STRONG
import androidx.biometric.BiometricPrompt
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.consumeWindowInsets
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.Dns
import androidx.compose.material.icons.filled.Fingerprint
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.SpaceDashboard
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.RadioButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.core.content.ContextCompat
import androidx.fragment.app.FragmentActivity
import com.abinaavk.atsmonitor.core.AlertMode
import com.abinaavk.atsmonitor.core.AppLock
import com.abinaavk.atsmonitor.core.MonitorError
import com.abinaavk.atsmonitor.core.ServerSummary
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import javax.crypto.Cipher

private val Accent = Color(0xFFF2734A)
private val Ink = Color(0xFFF0F0F2)
private val Muted = Color(0xFFB8B8C0)
private val Good = Color(0xFF4ADE80)
private val Bad = Color(0xFFF87171)

private const val PAGE_WAIT_MS = 6_000L          // a page that has not said anything by then gets the app's bar

/** The places inside the app: the Monitor itself, and the app's own two screens. [page] is the name the Monitor's page calls a screen by. */
private enum class HomeTab(val label: String, val icon: ImageVector, val page: String?) {
    Monitor("Monitor", Icons.Filled.SpaceDashboard, null),
    Servers("Servers", Icons.Filled.Dns, "servers"),
    Settings("Settings", Icons.Filled.Settings, "settings"),
}

class MainActivity : FragmentActivity() {
    private val model get() = (application as AtsApp).model

    /** The pace chosen in Settings while Android asks whether this app may show notifications. */
    private var wantedAlerts: AlertMode? = null
    private val askForNotifications = registerForActivityResult(ActivityResultContracts.RequestPermission()) { allowed ->
        val mode = wantedAlerts
        wantedAlerts = null
        if (allowed && mode != null) turnAlertsOn(mode)
        else if (!allowed) model.say("Android doesn't let this app show notifications. Allow them in the phone's settings, then choose again.")
    }

    private fun chooseAlerts(mode: AlertMode) {
        when {
            mode == AlertMode.OFF -> model.setAlerts(mode)
            Alerts.allowed(this) -> turnAlertsOn(mode)
            Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED -> {
                wantedAlerts = mode
                askForNotifications.launch(Manifest.permission.POST_NOTIFICATIONS)
            }
            else -> model.say("Notifications from this app are switched off in the phone's settings. Allow them there, then choose again.")
        }
    }

    private fun turnAlertsOn(mode: AlertMode) = model.setAlerts(mode) { if (mode == AlertMode.NOW && !Alerts.unrestricted(this)) askToStayAwake() }

    /** Android's own question whether the app may keep running with the screen off. */
    @SuppressLint("BatteryLife")          // the app holds one quiet connection, which is what this setting is for
    private fun askToStayAwake() {
        runCatching { startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.parse("package:$packageName"))) }
            .onFailure { model.say("Open the phone's settings for this app and turn battery saving off for it.") }
    }

    private fun openNotificationSettings() {
        runCatching { startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName)) }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme(primary = Accent, background = Color(0xFF0F1115), surface = Color(0xFF16181D))) {
                Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { App() }
            }
        }
    }

    private fun fingerprintReady(): Boolean =
        BiometricManager.from(this).canAuthenticate(BIOMETRIC_STRONG) == BiometricManager.BIOMETRIC_SUCCESS

    /** Show the system fingerprint prompt for [cipher]; [onUnlocked] gets the cipher the keystore unlocked. */
    private fun prompt(title: String, cipher: Cipher, onUnlocked: (Cipher) -> Unit, onFailed: (String) -> Unit) {
        val prompt = BiometricPrompt(this, ContextCompat.getMainExecutor(this), object : BiometricPrompt.AuthenticationCallback() {
            override fun onAuthenticationSucceeded(result: BiometricPrompt.AuthenticationResult) {
                result.cryptoObject?.cipher?.let(onUnlocked) ?: onFailed("The fingerprint check didn't unlock the key")
            }

            override fun onAuthenticationError(errorCode: Int, errString: CharSequence) = onFailed(errString.toString())
        })
        val info = BiometricPrompt.PromptInfo.Builder()
            .setTitle(title)
            .setSubtitle(model.address?.host ?: "")
            .setNegativeButtonText("Use password")
            .setAllowedAuthenticators(BIOMETRIC_STRONG)
            .build()
        prompt.authenticate(info, BiometricPrompt.CryptoObject(cipher))
    }

    private fun setUpFingerprint() {
        if (!fingerprintReady()) return model.fingerprintSetupFailed()
        val cipher = runCatching { Vault(this).fingerprintEncryptCipher() }.getOrNull()
            ?: return model.fingerprintSetupFailed()
        prompt("Unlock ATS Monitor with your fingerprint", cipher, { model.fingerprintStored(it) }, { model.fingerprintSetupFailed() })
    }

    private fun unlockWithFingerprint() {
        val cipher = Vault(this).fingerprintDecryptCipher()
        if (cipher == null || !fingerprintReady()) return model.fingerprintUnavailable()
        prompt("Unlock ATS Monitor", cipher, { model.unlockedWithFingerprint(it) }, { /* the password stays on screen */ })
    }

    @Composable
    private fun App() {
        val screen by model.screen.collectAsState()
        val busy by model.busy.collectAsState()
        val message by model.message.collectAsState()
        val snackbar = remember { SnackbarHostState() }
        LaunchedEffect(message) {
            message?.let { snackbar.showSnackbar(it); model.clearMessage() }
        }
        Scaffold(snackbarHost = { SnackbarHost(snackbar) }, containerColor = MaterialTheme.colorScheme.background) { inner ->
            Box(Modifier.padding(inner).consumeWindowInsets(inner).fillMaxSize()) {        // used here once: the screens inside add no second margin
                when (screen) {
                    Screen.Setup -> SetupScreen(busy)
                    Screen.SignIn -> SignInScreen(busy)
                    Screen.Unlock -> UnlockScreen(busy)
                    Screen.Home -> HomeScreen()
                }
            }
        }
    }

    @Composable
    private fun Centered(content: @Composable () -> Unit) {
        Column(
            Modifier.fillMaxSize().verticalScroll(rememberScrollState()).imePadding().padding(24.dp),
            verticalArrangement = Arrangement.Center,
        ) { content() }
    }

    @Composable
    private fun SetupScreen(busy: Boolean) {
        var address by rememberSaveable { mutableStateOf(model.address?.origin ?: "") }
        Centered {
            Text("ATS Monitor", color = Accent, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.headlineMedium)
            Spacer(Modifier.height(8.dp))
            Text("Enter your Monitor's address. You can change it later in Settings.", color = Muted)
            Spacer(Modifier.height(24.dp))
            OutlinedTextField(address, { address = it }, label = { Text("Monitor address") }, placeholder = { Text("monitor.example.com") },
                singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri), modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(16.dp))
            Button({ model.chooseAddress(address) }, enabled = !busy && address.isNotBlank(), modifier = Modifier.fillMaxWidth()) {
                if (busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp) else Text("Connect")
            }
            Spacer(Modifier.height(24.dp))
            Text("New to ATS? Install it from ats.abinaavk.com.", color = Muted, style = MaterialTheme.typography.bodySmall)
        }
    }

    @Composable
    private fun SignInScreen(busy: Boolean) {
        var username by rememberSaveable { mutableStateOf("") }
        var password by rememberSaveable { mutableStateOf("") }
        var useFingerprint by rememberSaveable { mutableStateOf(fingerprintReady()) }
        Centered {
            Text("Sign in", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.headlineSmall, color = Ink)
            Spacer(Modifier.height(4.dp))
            Text(model.address?.host ?: "", color = Muted)
            Spacer(Modifier.height(20.dp))
            OutlinedTextField(username, { username = it }, label = { Text("Username, if you were given one") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Ascii), modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            OutlinedTextField(password, { password = it }, label = { Text("Monitor password") }, singleLine = true,
                visualTransformation = PasswordVisualTransformation(), keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                modifier = Modifier.fillMaxWidth())
            Text("The same as on the Monitor on the web. The owner needs only the password.", color = Muted, style = MaterialTheme.typography.bodySmall)
            if (fingerprintReady() && !model.registered) {            // a phone that is known keeps what Settings says
                Row(verticalAlignment = Alignment.CenterVertically) {
                    RadioButton(useFingerprint, { useFingerprint = !useFingerprint })
                    Text("Unlock with fingerprint next time", color = Ink)
                }
            }
            Spacer(Modifier.height(16.dp))
            Button({
                model.signIn(password, if (useFingerprint) AppLock.FINGERPRINT else AppLock.PASSWORD, username)
                password = ""
            }, enabled = !busy && password.isNotEmpty(), modifier = Modifier.fillMaxWidth()) {
                if (busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp) else Text("Sign in")
            }
            TextButton({ model.changeAddress() }) { Text("Use a different Monitor") }
        }
    }

    @Composable
    private fun UnlockScreen(busy: Boolean) {
        LaunchedEffect(Unit) { unlockWithFingerprint() }
        Centered {
            Box(Modifier.size(72.dp).clip(CircleShape), contentAlignment = Alignment.Center) {
                Icon(Icons.Filled.Fingerprint, contentDescription = null, tint = Accent, modifier = Modifier.size(56.dp))
            }
            Spacer(Modifier.height(16.dp))
            Text("ATS Monitor is locked", fontWeight = FontWeight.Bold, color = Ink, style = MaterialTheme.typography.headlineSmall)
            Text(model.address?.host ?: "", color = Muted)
            Spacer(Modifier.height(20.dp))
            Button({ unlockWithFingerprint() }, enabled = !busy, modifier = Modifier.fillMaxWidth()) { Text("Unlock with fingerprint") }
            OutlinedButton({ model.fingerprintUnavailable() }, modifier = Modifier.fillMaxWidth()) { Text("Use password") }
        }
    }

    @Composable
    private fun HomeScreen() {
        var tab by rememberSaveable { mutableStateOf(HomeTab.Monitor) }
        val sessionId by model.sessionId.collectAsState()
        // The Monitor's page has a bar at the bottom already. Once it says that this app's screens are in its menu, the app's own bar goes;
        // it stays for an older Monitor, and while there is no page. Null: not known yet.
        var pageMenu by remember { mutableStateOf<Boolean?>(null) }
        LaunchedEffect(pageMenu) { if (pageMenu == null) { delay(PAGE_WAIT_MS); pageMenu = false } }
        LaunchedEffect(Unit) { if (model.pendingFingerprintCredential != null) setUpFingerprint() }
        Scaffold(
            containerColor = MaterialTheme.colorScheme.background,
            bottomBar = {
                if (pageMenu == false) NavigationBar {
                    HomeTab.entries.forEach { entry -> NavigationBarItem(tab == entry, { tab = entry }, { Icon(entry.icon, null) }, label = { Text(entry.label) }) }
                }
            },
        ) { inner ->
            val client = model.client
            Box(Modifier.padding(inner).fillMaxSize()) {
                // The web view stays alive behind the native tabs, so a terminal or a running deploy keeps its page.
                if (client != null) {
                    MonitorWeb(client, sessionId, null, onSignInNeeded = { model.sessionRejected() }, onLeave = { finish() }, say = { model.say(it) },
                        onPageMenu = { pageMenu = it }, onOpen = { name -> HomeTab.entries.find { it.page == name }?.let { tab = it } }, modifier = Modifier.fillMaxSize())
                }
                if (tab != HomeTab.Monitor) {
                    val back = { tab = HomeTab.Monitor }
                    BackHandler(onBack = back)                 // after the web view's own, so it is the one that answers
                    Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
                        if (tab == HomeTab.Servers) ServersScreen(back) else SettingsScreen(back)
                    }
                }
            }
        }
    }

    /** The name of one of the app's own screens, with the way back to the Monitor. */
    @Composable
    private fun ScreenTitle(title: String, onBack: () -> Unit, action: @Composable () -> Unit = {}) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            IconButton(onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back to the Monitor", tint = Ink) }
            Text(title, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleLarge, color = Ink, modifier = Modifier.weight(1f))
            action()
        }
    }

    @Composable
    private fun ServersScreen(onBack: () -> Unit) {
        val scope = rememberCoroutineScope()
        var servers by remember { mutableStateOf<List<ServerSummary>?>(null) }
        var error by remember { mutableStateOf<String?>(null) }
        fun load() = scope.launch {
            error = null
            try { servers = model.loadServers().servers } catch (e: MonitorError) { error = e.message }
        }
        LaunchedEffect(Unit) { load() }
        Column(Modifier.fillMaxSize().padding(16.dp)) {
            ScreenTitle("Servers", onBack) { TextButton({ load() }) { Text("Refresh") } }
            error?.let { Text(it, color = Bad) }
            val list = servers
            when {
                list == null && error == null -> CircularProgressIndicator()
                list != null && list.isEmpty() -> Text("No servers yet. In the Monitor, open Settings → Servers → Add a server.", color = Muted)
                list != null -> LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(list, key = { it.id }) { server ->
                        Card(Modifier.fillMaxWidth()) {
                            Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                                val ok = server.paired == 1 && server.connected == 1 && server.connection != "waiting"
                                Box(Modifier.size(10.dp).clip(CircleShape)) {
                                    Surface(Modifier.fillMaxSize(), color = if (ok) Good else Bad) {}
                                }
                                Spacer(Modifier.size(12.dp))
                                Column(Modifier.weight(1f)) {
                                    Text(server.name, fontWeight = FontWeight.SemiBold, color = Ink)
                                    Text(server.state, color = Muted, style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    @Composable
    private fun SettingsScreen(onBack: () -> Unit) {
        val busy by model.busy.collectAsState()
        var askLock by remember { mutableStateOf<AppLock?>(null) }
        var changing by remember { mutableStateOf(false) }
        var confirmSignOut by remember { mutableStateOf(false) }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp)) {
            ScreenTitle("App settings", onBack)
            Spacer(Modifier.height(16.dp))
            Text("Monitor", color = Muted, style = MaterialTheme.typography.labelLarge)
            Text(model.address?.origin ?: "Not set", color = Ink)
            TextButton({ model.changeAddress() }) { Text("Change Monitor address") }
            HorizontalDivider()
            Spacer(Modifier.height(12.dp))
            AlertsChoice(busy)
            HorizontalDivider()
            Spacer(Modifier.height(12.dp))
            Text("Unlock this phone with", color = Muted, style = MaterialTheme.typography.labelLarge)
            val current = model.lock
            listOf(
                AppLock.FINGERPRINT to "Fingerprint",
                AppLock.PASSWORD to "Monitor password",
                AppLock.OFF to "Don't ask (lock off)",
            ).forEach { (lock, label) ->
                val available = lock != AppLock.FINGERPRINT || fingerprintReady()
                Row(verticalAlignment = Alignment.CenterVertically) {
                    RadioButton(current == lock, { if (current != lock) askLock = lock }, enabled = available && !busy)
                    Text(label + if (!available) " (no fingerprint set up on this phone)" else "", color = if (available) Ink else Muted)
                }
            }
            Text("This phone shows in the Monitor's Devices list as an Android app. Trusted devices are a browser setting.",
                color = Muted, style = MaterialTheme.typography.bodySmall)
            Spacer(Modifier.height(12.dp))
            HorizontalDivider()
            TextButton({ changing = true }) { Text("Change Monitor password") }
            Text("The password is shared with the web: changing it here changes it there, and signs out other devices.",
                color = Muted, style = MaterialTheme.typography.bodySmall)
            HorizontalDivider()
            TextButton({ confirmSignOut = true }) { Text("Sign out of this phone", color = Bad) }
            Spacer(Modifier.height(24.dp))
            Text("ATS Monitor ${BuildConfigValues.versionName(this@MainActivity)} · made by Abinaav K · ats.abinaavk.com",
                color = Muted, style = MaterialTheme.typography.bodySmall)
        }

        askLock?.let { wanted ->
            PasswordDialog(
                title = when (wanted) {
                    AppLock.FINGERPRINT -> "Unlock with fingerprint"
                    AppLock.PASSWORD -> "Unlock with password"
                    AppLock.OFF -> "Turn the lock off?"
                },
                note = if (wanted == AppLock.OFF) "Anyone who can open this phone could then use the Monitor. Enter the password to confirm." else "Enter the Monitor password to confirm.",
                onDismiss = { askLock = null },
                onConfirm = { pw -> askLock = null; model.setLock(wanted, pw) { setUpFingerprint() } },
            )
        }
        if (changing) ChangePasswordDialog(onDismiss = { changing = false }, onConfirm = { a, b -> changing = false; model.changePassword(a, b) })
        if (confirmSignOut) AlertDialog(
            onDismissRequest = { confirmSignOut = false },
            title = { Text("Sign out of this phone?") },
            text = { Text("This phone forgets its key and signs out. You'll need the password to sign in again.") },
            confirmButton = { TextButton({ confirmSignOut = false; model.signOut() }) { Text("Sign out") } },
            dismissButton = { TextButton({ confirmSignOut = false }) { Text("Cancel") } },
        )
    }

    @Composable
    private fun AlertsChoice(busy: Boolean) {
        val mode by model.alertMode.collectAsState()
        // Both are changed outside the app, so they are read again each time it comes back to the front.
        var allowed by remember { mutableStateOf(true) }
        var awake by remember { mutableStateOf(true) }
        LifecycleResumeEffect(mode) {
            allowed = Alerts.allowed(this@MainActivity)
            awake = Alerts.unrestricted(this@MainActivity)
            onPauseOrDispose { }
        }
        Text("Alerts on this phone", color = Muted, style = MaterialTheme.typography.labelLarge)
        listOf(
            AlertMode.OFF to "Off",
            AlertMode.QUARTER to "Every 15 minutes",
            AlertMode.NOW to "Right away",
        ).forEach { (value, label) ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                RadioButton(mode == value, { if (mode != value) chooseAlerts(value) }, enabled = !busy)
                Text(label, color = Ink)
            }
        }
        Text(when (mode) {
            AlertMode.OFF -> "Get a notification when a server goes down, a site fails or a backup goes wrong. Your Monitor sends it itself: no other app or account is needed."
            AlertMode.QUARTER -> "Uses very little battery. While the phone sleeps, Android may look less often."
            AlertMode.NOW -> "Keeps one quiet connection to your Monitor, and Android shows a small notice while it does. You can hide that notice: hold it and turn \"Listening\" off."
        }, color = Muted, style = MaterialTheme.typography.bodySmall)
        if (mode != AlertMode.OFF && !allowed) {
            Text("Android hides this app's notifications, so you would not see any alert.", color = Bad, style = MaterialTheme.typography.bodySmall)
            TextButton({ openNotificationSettings() }) { Text("Allow notifications") }
        }
        if (mode == AlertMode.NOW && allowed && !awake) {
            Text("Android may put this app to sleep to save battery. Alerts could then come late.", color = Bad, style = MaterialTheme.typography.bodySmall)
            TextButton({ askToStayAwake() }) { Text("Let it keep running") }
        }
        Spacer(Modifier.height(12.dp))
    }

    @Composable
    private fun PasswordDialog(title: String, note: String, onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
        var pw by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = onDismiss,
            title = { Text(title) },
            text = {
                Column {
                    Text(note)
                    Spacer(Modifier.height(8.dp))
                    OutlinedTextField(pw, { pw = it }, label = { Text("Monitor password") }, singleLine = true,
                        visualTransformation = PasswordVisualTransformation())
                }
            },
            confirmButton = { TextButton({ onConfirm(pw) }, enabled = pw.isNotEmpty()) { Text("Confirm") } },
            dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
        )
    }

    @Composable
    private fun ChangePasswordDialog(onDismiss: () -> Unit, onConfirm: (String, String) -> Unit) {
        var current by remember { mutableStateOf("") }
        var new by remember { mutableStateOf("") }
        var again by remember { mutableStateOf("") }
        AlertDialog(
            onDismissRequest = onDismiss,
            title = { Text("Change Monitor password") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(current, { current = it }, label = { Text("Current password") }, singleLine = true, visualTransformation = PasswordVisualTransformation())
                    OutlinedTextField(new, { new = it }, label = { Text("New password") }, singleLine = true, visualTransformation = PasswordVisualTransformation())
                    OutlinedTextField(again, { again = it }, label = { Text("New password again") }, singleLine = true, visualTransformation = PasswordVisualTransformation(),
                        isError = again.isNotEmpty() && again != new)
                }
            },
            confirmButton = { TextButton({ onConfirm(current, new) }, enabled = current.isNotEmpty() && new.isNotEmpty() && new == again) { Text("Change") } },
            dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
        )
    }
}

/** The installed version, read from the package (no generated BuildConfig needed). */
object BuildConfigValues {
    fun versionName(activity: FragmentActivity): String =
        runCatching { activity.packageManager.getPackageInfo(activity.packageName, 0).versionName }.getOrNull() ?: ""
}
