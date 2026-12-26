// -Pats.coreOnly=true builds and tests only the plain-Kotlin core: no Android SDK and no Google Maven repository needed.
val coreOnly = providers.gradleProperty("ats.coreOnly").orNull == "true"

pluginManagement {
    repositories {
        gradlePluginPortal()
        if (providers.gradleProperty("ats.coreOnly").orNull != "true") google()
        mavenCentral()
    }
}
dependencyResolutionManagement {
    repositories {
        if (providers.gradleProperty("ats.coreOnly").orNull != "true") google()
        mavenCentral()
    }
}
rootProject.name = "ats-monitor-android"
include(":core")
if (!coreOnly) include(":app")
