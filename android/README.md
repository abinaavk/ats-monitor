# ATS Monitor for Android

A native Android app for your ATS Monitor. On first launch it asks for the Monitor's address (change it any time in
Settings, no reinstall). Every Monitor feature works in the app: the Monitor tab is the full Monitor, and native screens
handle sign-in, unlocking, the server list and the app's own settings.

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

Then build with these set in your shell (or as GitHub Actions secrets for `.github/workflows/android.yml`):
`ATS_ANDROID_KEYSTORE` (path), `ATS_ANDROID_KEYSTORE_PASSWORD`, `ATS_ANDROID_KEY_ALIAS`, `ATS_ANDROID_KEY_PASSWORD`, and run
`./gradlew :app:assembleRelease`.

## Layout

- `core/`: Monitor address rules, the app API client, lock policy and navigation rules, with unit tests.
- `app/`: the Android app (Compose screens, fingerprint unlock, keystore vault, the Monitor web view).
