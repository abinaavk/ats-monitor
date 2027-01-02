package com.abinaavk.atsmonitor

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.app.Service
import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.text.format.DateFormat
import com.abinaavk.atsmonitor.core.AlertFeed
import com.abinaavk.atsmonitor.core.AlertMode
import com.abinaavk.atsmonitor.core.AlertRounds
import com.abinaavk.atsmonitor.core.Next
import com.abinaavk.atsmonitor.core.Notice
import com.abinaavk.atsmonitor.core.UrlConnectionTransport
import java.util.Date
import kotlin.concurrent.thread

/**
 * Alerts on this phone. The app asks the Monitor itself (see core/Alerts.kt); there is no push service and no other account.
 *
 *  - "every 15 minutes": a job that Android runs, whether the app is open or not;
 *  - "right away": [AlertService] keeps one question open at the Monitor. The job runs then too, and starts the service again if Android
 *    or the phone's maker ended it.
 */
object Alerts {
    private const val PROBLEMS = "problems"
    private const val NEWS = "news"
    private const val RUNNING = "running"
    private const val JOB = 1
    private const val QUARTER_MILLIS = 15 * 60_000L
    private val settling = Any()

    private fun notifications(context: Context) = context.getSystemService(NotificationManager::class.java)

    /** False when Android shows no notifications from this app: not allowed yet, or switched off in the phone's settings. */
    fun allowed(context: Context): Boolean = notifications(context).areNotificationsEnabled()

    /** False while Android may put the app to sleep with the screen off, which holds "right away" back. */
    fun unrestricted(context: Context): Boolean =
        context.getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(context.packageName)

    private fun channels(context: Context) = notifications(context).createNotificationChannels(listOf(
        NotificationChannel(PROBLEMS, "Problems", NotificationManager.IMPORTANCE_HIGH).apply { description = "A server, a site or a backup needs a look" },
        NotificationChannel(NEWS, "Good news", NotificationManager.IMPORTANCE_LOW).apply { description = "Something works again, or changed as planned" },
        NotificationChannel(RUNNING, "Listening", NotificationManager.IMPORTANCE_MIN).apply { description = "Shown while alerts come right away. You can turn this one off; the alerts stay on." },
    ))

    /** Start or stop what the chosen mode needs. Safe to call at any time and as often as you like. */
    fun apply(context: Context) {
        val vault = Vault(context)
        val scheduler = context.getSystemService(JobScheduler::class.java)
        val on = vault.alertMode != AlertMode.OFF && vault.readAlertKey() != null
        if (!on) {
            scheduler.cancel(JOB)
        } else {
            channels(context)
            if (scheduler.getPendingJob(JOB) == null) {          // scheduling it again would start its 15 minutes again
                scheduler.schedule(JobInfo.Builder(JOB, ComponentName(context, AlertJob::class.java)).setPeriodic(QUARTER_MILLIS)
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPersisted(true).build())
            }
        }
        val service = Intent(context, AlertService::class.java)
        if (on && vault.alertMode == AlertMode.NOW) {
            // Android refuses this from the background on some phones; the job then still brings the alerts, and tries again.
            runCatching { context.startForegroundService(service) }
        } else {
            context.stopService(service)
        }
    }

    /** Ask once and show what is new. [wait] keeps the question open at the Monitor until something happens; [answered] runs the moment it ends. */
    fun round(context: Context, wait: Boolean, answered: () -> Unit = {}): Next {
        val vault = Vault(context)
        val address = vault.address ?: return Next.STOP
        val key = vault.readAlertKey() ?: return Next.STOP
        val feed = AlertFeed(address, UrlConnectionTransport(20_000, if (wait) (AlertFeed.HOLD_SECONDS + 25) * 1000 else 20_000))
        val answer = feed.ask(key, vault.alertState.last, wait)
        answered()
        synchronized(settling) {                                 // the job and the service may come back at the same moment
            if (vault.readAlertKey() != key) return if (vault.readAlertKey() == null) Next.STOP else Next.ASK_AGAIN     // turned off or on again meanwhile
            val step = AlertRounds(address.host) { DateFormat.getTimeFormat(context).format(Date(it)) }.settle(vault.alertState, answer, System.currentTimeMillis(), online(context))
            step.notices.forEach { show(context, it) }
            vault.alertState = step.state
            if (step.next == Next.STOP) vault.forgetAlertKey()
            return step.next
        }
    }

    private fun online(context: Context): Boolean {
        val network = context.getSystemService(ConnectivityManager::class.java)
        return network.getNetworkCapabilities(network.activeNetwork ?: return false)?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true
    }

    private fun opensTheApp(context: Context): PendingIntent = PendingIntent.getActivity(context, 0,
        Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE)

    private fun show(context: Context, notice: Notice) {
        val problem = notice.level == Notice.Level.PROBLEM
        notifications(context).notify(notice.id, Notification.Builder(context, if (problem) PROBLEMS else NEWS)
            .setSmallIcon(R.drawable.ic_alert)
            .setColor(if (problem) 0xFFF87171.toInt() else 0xFF4ADE80.toInt())
            .setContentTitle(notice.title)
            .setContentText(notice.text)
            .setStyle(Notification.BigTextStyle().bigText(notice.text))
            .setWhen(notice.at).setShowWhen(true)
            .setCategory(if (problem) Notification.CATEGORY_ERROR else Notification.CATEGORY_STATUS)
            .setContentIntent(opensTheApp(context))
            .setAutoCancel(true)
            .build())
    }

    internal fun running(context: Context): Notification {
        channels(context)
        return Notification.Builder(context, RUNNING)
            .setSmallIcon(R.drawable.ic_alert)
            .setContentTitle("Listening for alerts")
            .setContentText("Your Monitor can reach this phone right away.")
            .setContentIntent(opensTheApp(context))
            .setOngoing(true)
            .build()
    }
}

/** Every 15 minutes, by Android's own clock: it may come later while the phone sleeps. */
class AlertJob : JobService() {
    override fun onStartJob(params: JobParameters): Boolean {
        thread(name = "alerts-job") {
            val next = runCatching { Alerts.round(this, wait = false) }.getOrDefault(Next.RETRY)
            runCatching { if (next != Next.STOP && Vault(this).alertMode == AlertMode.NOW) Alerts.apply(this) }
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = false          // the next one comes by itself
}

/** "Right away": one question held open at the Monitor, asked again as soon as it is answered. */
class AlertService : Service() {
    private val signal = Object()
    @Volatile private var stopped = false
    private var worker: Thread? = null

    private val network = object : ConnectivityManager.NetworkCallback() {
        override fun onAvailable(network: Network) = synchronized(signal) { signal.notifyAll() }          // ask again now, not at the end of the wait
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        getSystemService(ConnectivityManager::class.java).registerDefaultNetworkCallback(network)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val notification = Alerts.running(this)
        if (Build.VERSION.SDK_INT >= 34) startForeground(Notice.LISTENING, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        else startForeground(Notice.LISTENING, notification)
        if (worker == null) worker = thread(name = "alerts", isDaemon = true) { listen() }
        return START_STICKY
    }

    private fun listen() {
        // The processor sleeps while the question is open; the answer wakes the phone. This keeps it up just long enough to show what came and ask again.
        val awake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "atsmonitor:alerts").apply { setReferenceCounted(false) }
        var tries = 0
        while (!stopped) {
            val next = runCatching { Alerts.round(this, wait = true) { awake.acquire(10_000) } }.getOrDefault(Next.RETRY)
            if (stopped) break
            when (next) {
                Next.ASK_AGAIN -> { tries = 0; pause(1_000) }              // never a storm of questions, whatever answers them
                Next.STOP -> { stopSelf(); break }
                Next.RETRY -> { tries += 1; pause(AlertRounds.pauseMillis(tries)) }
            }
        }
        if (awake.isHeld) awake.release()
    }

    private fun pause(millis: Long) = synchronized(signal) { if (!stopped) signal.wait(millis) }

    override fun onDestroy() {
        stopped = true
        synchronized(signal) { signal.notifyAll() }
        getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(network)
        super.onDestroy()
    }
}

/** After the phone restarted or the app was updated. */
class AlertStart : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        if (intent.action == Intent.ACTION_BOOT_COMPLETED || intent.action == Intent.ACTION_MY_PACKAGE_REPLACED) Alerts.apply(context)
    }
}
