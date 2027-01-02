import java.util.Properties

plugins {
    id("com.android.application")
    kotlin("android")
    kotlin("plugin.compose")
}

val versions = Properties().apply { rootProject.file("version.properties").inputStream().use { load(it) } }

android {
    namespace = "com.abinaavk.atsmonitor"
    compileSdk = 35

    defaultConfig {
        applicationId = "com.abinaavk.atsmonitor"
        minSdk = 26
        targetSdk = 35
        versionCode = versions.getProperty("versionCode").toInt()
        versionName = versions.getProperty("versionName")
    }

    signingConfigs {
        // Release signing comes from the environment (see android/README.md); the key never lives in the repository.
        create("release") {
            val store = System.getenv("ATS_ANDROID_KEYSTORE")
            if (store != null) {
                storeFile = file(store)
                storePassword = System.getenv("ATS_ANDROID_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("ATS_ANDROID_KEY_ALIAS")
                keyPassword = System.getenv("ATS_ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            if (System.getenv("ATS_ANDROID_KEYSTORE") != null) signingConfig = signingConfigs.getByName("release")
        }
    }

    buildFeatures { compose = true }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}

dependencies {
    implementation(project(":core"))
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-process:2.8.7")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation("androidx.biometric:biometric:1.1.0")
    implementation("androidx.fragment:fragment:1.8.5")          // biometric brings 1.2.5, which loses the answer to the question for notifications
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.9.0")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
}
