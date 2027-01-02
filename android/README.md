# ATS Monitor for Android

A native Android app for your ATS Monitor. On first launch it asks for the Monitor's address (change it any time in
App settings, no reinstall). Every Monitor feature works in the app: it shows the full Monitor, and native screens handle
sign-in, unlocking, the server list and the app's own settings. Those last two are in the Monitor's **More** menu, so there
is one bar at the bottom. With an older Monitor, or while its page cannot be loaded, the app shows a bar of its own.

Made by Abinaav K · https://ats.abinaavk.com · MIT licensed.

## Sign-in and unlocking

- **Same password as the web.** The app signs in with the Monitor password. Changing it in the app changes it on the web,
  and the other way round.
- **Fingerprint.** After the first sign-in the phone can unlock with a fingerprint instead of the password. The phone's key
  from the Monitor is encrypted with an Android keystore key that only a fingerprint check can use; a newly enrolled
  fingerprint invalidates it, and the app asks for the password once.
- **Lock off.** You can turn the lock off on a phone you trust (it asks for the password to confirm). The app then opens
  straight away and only refreshes its session in the background.
- **Not "trusted devices".** In the Monitor's Devices list the phone appears as *Android app* with its unlock method. Trusted
  devices remain a browser setting, and the web works exactly as before. Revoking the phone in Devices signs it out.
- The app locks after a minute in the background, on every cold start, and whenever the Monitor ends its session.

## Alerts

Settings > Alerts on this phone: off, every 15 minutes or right away. The app asks your Monitor itself, with a key that reads alerts and
nothing else; there is no push service and no other account. See [docs/phone-alerts.md](../docs/phone-alerts.md).

Only https Monitors are accepted, nothing is backed up or moved to a new phone, and links outside the Monitor open in
the phone's browser.

## Build

```sh
cd android
./gradlew :app:assembleDebug                 # needs the Android SDK (Android Studio installs it)
./gradlew -Pats.coreOnly=true :core:test     # the plain-Kotlin core: no Android SDK needed
```

Use Gradle 8.9 or newer and JDK 17 or 21. Open the `android` folder in Android Studio to run it on a phone.

## Release signing

The release key never goes in the repository. Create one on your own computer:

```sh
keytool -genkeypair -v -keystore ats-monitor-release.jks -alias ats-monitor -keyalg RSA -keysize 4096 -validity 10000
```

To build on your own computer, set `ATS_ANDROID_KEYSTORE` (path), `ATS_ANDROID_KEYSTORE_PASSWORD`,
`ATS_ANDROID_KEY_ALIAS` and `ATS_ANDROID_KEY_PASSWORD`, then run `gradle :app:assembleRelease`.

To have GitHub build a signed release APK on every push to `main`, add these four repository secrets under
Settings → Secrets and variables → Actions → New repository secret:

| Secret | Value |
| --- | --- |
| `ATS_ANDROID_KEYSTORE_BASE64` | the keystore file as base64 (below) |
| `ATS_ANDROID_KEYSTORE_PASSWORD` | the keystore password |
| `ATS_ANDROID_KEY_ALIAS` | the key alias, for example `ats-monitor` |
| `ATS_ANDROID_KEY_PASSWORD` | the key password |

Base64 the keystore as one line: `base64 -w0 ats-monitor-release.jks` on Linux, `base64 -i ats-monitor-release.jks` on
macOS, or `[Convert]::ToBase64String([IO.File]::ReadAllBytes("ats-monitor-release.jks"))` in PowerShell. The `release`
job in `.github/workflows/android.yml` then uploads `ats-monitor-release-apk`; it can also be run by hand from the
Actions tab. Without the secrets the job only leaves a notice.

Every build also has the release APK without a signature (`ats-monitor-release-unsigned`). [PUBLISH.md](PUBLISH.md) says how to sign it and
put it into Gaia Store.

## Layout

- `core/`: Monitor address rules, the app API client, lock policy, navigation rules and what decides about alerts, with unit tests.
- `app/`: the Android app (Compose screens, fingerprint unlock, keystore vault, the Monitor web view, the job and the service for alerts).
