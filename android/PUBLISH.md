# Sign the app and put it into Gaia Store

For whoever publishes a version: a person, or an agent such as Claude Code. Run everything on a computer that has the release key. The app is
`com.abinaavk.atsmonitor`; its version is in `android/version.properties`.

## The key

- **Every version needs the same key.** Android and Gaia Store both refuse an update that was signed with another one, and a lost key cannot
  be replaced: people would have to remove the app and install it anew. Keep a copy of the key in a second safe place.
- The key, its base64 text and its passwords never go into this repository, a log, a command line or a chat. `.gitignore` leaves out `*.jks`
  and `*.keystore` in this folder. Keep them outside the repository all the same.
- No key yet? [README.md](README.md#release-signing) has the command that makes one. Do that once, and only when no version was published.

## 1. Get the release APK

From GitHub, the build of `main` (signed in with `gh`; builds are kept for 90 days):

```sh
run=$(gh run list -R abinaavk/ats-monitor -w android -b main -s success -L 1 --json databaseId -q '.[0].databaseId')
gh run download "$run" -R abinaavk/ats-monitor -n ats-monitor-release-unsigned -D unsigned
cd unsigned && sha256sum -c *.sha256
```

Or build it here. That needs JDK 17 or 21, Gradle 8.9 or newer and the Android SDK (platform 35). Leave `ATS_ANDROID_KEYSTORE` unset:

```sh
cd android && gradle :core:test :app:assembleRelease
# app/build/outputs/apk/release/app-release-unsigned.apk
```

## 2. Align, sign and check it

`zipalign` and `apksigner` come with the SDK's build tools (35.0.0 or newer), in `$ANDROID_HOME/build-tools/<version>/`. Align first: a file that
is changed after signing is not valid any more. `apksigner` asks for the password itself.

```sh
version=1.2.0
zipalign -P 16 -f 4 ats-monitor-$version-unsigned.apk aligned.apk
apksigner sign --ks /path/to/ats-monitor-release.jks --ks-key-alias <alias> --out ats-monitor-$version.apk aligned.apk
rm aligned.apk

zipalign -c -P 16 4 ats-monitor-$version.apk && echo aligned
apksigner verify --verbose --print-certs ats-monitor-$version.apk
aapt2 dump badging ats-monitor-$version.apk | head -1          # package, versionCode and versionName
sha256sum ats-monitor-$version.apk
```

The certificate's SHA-256 has to be the one of the key:

```sh
keytool -list -v -keystore /path/to/ats-monitor-release.jks -alias <alias> | grep SHA256
```

Write that fingerprint down with the first version. It is public, and every later version has to show the same one.

## 3. Try it on a phone

```sh
adb install -r ats-monitor-$version.apk
```

**A test build has to be removed first.** The APKs called `debug` have the same name as the app and another key, so Android answers
`INSTALL_FAILED_UPDATE_INCOMPATIBLE`. Uninstall the old app, then install this one. Nothing on the Monitor is lost. On the phone, enter the
Monitor's address, sign in, and turn on fingerprint and alerts again. The old entry under Settings > Devices can be revoked.

Look at: signing in, unlocking with a fingerprint, the one bar at the bottom, a service's log saved as a file, the terminal, and a test alert.

## 4. Put it into Gaia Store

What the store wants ([its rules](https://store.gaiake.com/developers)):

| | |
| --- | --- |
| APK | signed, at most 200 MB, with the package name of the entry |
| Version code | higher than that of the newest version in the store, every time |
| Key | the first version fixes the certificate for good; any other is refused |
| Name | at most 50 characters |
| Tagline | at most 80 characters |
| Description | at most 4,000 characters |
| Release notes | at most 3,000 characters, shown to people as "What's new" |
| Category | one of `productivity`, `finance`, `music`, `notes`, `tools`, `home`, `education`, `health`, `social`, `photo`, `travel`, `developer`, `games` |
| Icon | square PNG, JPEG or WebP, 128 pixels or more, best 512 × 512: `static/icons/icon-512.png` |
| Screenshots | up to 8, each side 240 pixels or more. Use a Monitor with made-up data: names, domains and addresses in a picture are public |

An API key comes from the store's developer console and can be limited to this app. Keep it in `GAIA_STORE_KEY`. Errors are JSON with a
readable reason. An entry of a developer whom the store does not trust yet waits for an admin once; updates go live at once.

The first time, from the folder of this repository:

```sh
store=https://store.gaiake.com/api/v1
curl -fsS -H "Authorization: Bearer $GAIA_STORE_KEY" -H 'Content-Type: application/json' "$store/apps" -d '{
  "package": "com.abinaavk.atsmonitor", "name": "ATS Monitor", "category": "developer",
  "tagline": "Your servers, services and alerts on your phone",
  "website": "https://ats.abinaavk.com",
  "description": "The whole ATS Monitor as an app: services, logs, backups, databases, Docker, the terminal and settings of every server.\n\nSign in with your Monitor password and unlock with your fingerprint. Alerts arrive right away or every 15 minutes, straight from your own Monitor, with no other account.\n\nYou need an ATS Monitor of your own that is reached over https."
}'
curl -fsS -X PUT -H "Authorization: Bearer $GAIA_STORE_KEY" -F icon=@static/icons/icon-512.png "$store/apps/com.abinaavk.atsmonitor/icon"
```

Every version, the first one too:

```sh
curl -fsS "$store/apps/com.abinaavk.atsmonitor/releases"          # the newest version code so far; "not found" before the first one
curl -fsS -H "Authorization: Bearer $GAIA_STORE_KEY" -F apk=@ats-monitor-$version.apk \
  -F changelog="One bar at the bottom, new pages, and every page shows a change by itself." "$store/apps/com.abinaavk.atsmonitor/releases"
curl -fsSL "$store/apps/com.abinaavk.atsmonitor/download" | sha256sum          # the same as the file that was sent
```

A version with a mistake is withdrawn in the console. The next one needs a higher version code.

## The next version

Raise both lines of `android/version.properties`, merge it to `main`, wait for the `android` build, and start again at step 1.
