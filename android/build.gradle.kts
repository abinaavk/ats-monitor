// The Android Gradle plugin is declared in app/build.gradle.kts, so a core-only build (-Pats.coreOnly=true) never needs
// Google's Maven repository or the Android SDK.
plugins {
    kotlin("jvm") version "2.1.0" apply false
    kotlin("android") version "2.1.0" apply false
    kotlin("plugin.serialization") version "2.1.0" apply false
    kotlin("plugin.compose") version "2.1.0" apply false
}
