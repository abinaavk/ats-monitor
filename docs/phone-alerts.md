# Alerts on your phone

The Android app shows a notification when a server goes down or comes back, a site or health check fails, a backup fails, a site moves, a
push is not live, and so on: everything that also goes to ntfy, Telegram or the webhook. Nothing else is needed for it, no account and no
push service: the phone asks your own Monitor.

## Turn it on

In the app: **More > App settings > Alerts on this phone**.

| Choice | What it does |
| --- | --- |
| **Off** | No alerts. |
| **Every 15 minutes** | Android asks the Monitor about four times an hour, also while the app is closed. Very little battery. While the phone sleeps, Android may ask less often. |
| **Right away** | The app keeps one question open at the Monitor, and it is answered the moment something happens. Android shows a small "Listening" notice for that, which you can hide. The phone asks once whether the app may keep running with the screen off: say yes, or alerts can come late. |

Android asks once whether the app may show notifications. Then **Send test** in the Monitor, under Settings > Alerts, sends one. The
same place lists the phones and when each last asked.

Which problems count is chosen there too ("When to alert", "What to tell me about"). Muted issues send nothing.

## What to know

- **The Monitor must be reachable.** When the phone has internet and the Monitor has not answered for about 15 minutes, the app says so once,
  and once more when it is back. For a message within minutes, use the [outside check](outside-check.md).
- Some phone makers end apps in the background even so. Right away then falls back to every 15 minutes. Turn battery saving off for the app
  in the phone's settings.
- Alerts are for administrators. They name servers and sites, and show on the lock screen unless the phone hides them there.
- Signing out of the app, or logging the phone out or revoking it under Devices, ends its alerts. After a log-out or a new password, signing
  in on the phone brings them back.

## How it works

`phone_alerts.py` keeps the last 500 alerts, 30 days at most, in the registry (`phone_alerts`). `tell()` puts one there and sends it to the
other channels; the fleet watcher does the same for what it finds.

| Call | Who | What |
| --- | --- | --- |
| `POST /api/app/alerts` `{"mode": "now" \| "quarter" \| "off"}` | the signed-in app of an administrator | A new key for this phone and the place in the list to start from. An earlier key stops working. |
| `GET /api/app/alerts/new?after=ID&wait=1` | a phone, with its key in `X-ATS-Alerts` | What is new since that alert, at most 20. With `wait` the answer may take up to 50 seconds. |

The key reads this list and nothing else, so it works while the app is locked; the sign-in stays behind the fingerprint or the password. The
Monitor stores only its SHA-256 digest, the phone keeps it encrypted with a key from Android's keystore. An open question costs the Monitor
one look at its own list every two seconds.

In the app, `core/.../Alerts.kt` decides (what is new, what to show, when to ask again, when to say the Monitor is silent) and is tested on its
own; `app/.../Alerts.kt` is the job, the service and the notifications around it.
