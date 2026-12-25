// The Android Gradle plugin goes on the root build classpath (so the Kotlin Android plugin, loaded here, can see its classes),
// but only for a full build: a core-only build (-Pats.coreOnly=true) never needs Google's Maven repository or the Android SDK.
buildscript {
    if (project.findProperty("ats.coreOnly") != "true") {
        repositories {
            google()
            mavenCentral()
        }
        dependencies { classpath("com.android.tools.build:gradle:8.7.3") }
    }
}

plugins {
    kotlin("jvm") version "2.1.0" apply false
    kotlin("android") version "2.1.0" apply false
    kotlin("plugin.serialization") version "2.1.0" apply false
    kotlin("plugin.compose") version "2.1.0" apply false
}
