plugins {
    id("com.google.devtools.ksp")
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
    id("com.google.gms.google-services")
}


val mobsterSearchApiBaseUrl = providers.gradleProperty("MOBSTER_SEARCH_API_BASE_URL").orElse("").get().trim().trimEnd('/')
require(mobsterSearchApiBaseUrl.isEmpty() || mobsterSearchApiBaseUrl.matches(Regex("https://[A-Za-z0-9.-]+(:[0-9]+)?"))) {
    "MOBSTER_SEARCH_API_BASE_URL must be an HTTPS search API origin"
}
val mobsterAccountApi = providers.gradleProperty("MOBSTER_ACCOUNT_API_URL").orElse("").get().trimEnd('/')
require(mobsterAccountApi.isEmpty() || mobsterAccountApi.matches(Regex("https://[A-Za-z0-9.-]+(:[0-9]+)?"))) {
    "MOBSTER_ACCOUNT_API_URL must be an HTTPS origin"
}
// Passkey relying party can be hosted separately from the shared API.
val mobsterPasskeyRpId = providers.gradleProperty("MOBSTER_PASSKEY_RP_ID")
    .orElse(mobsterAccountApi.removePrefix("https://").substringBefore(':'))
    .get().trim().lowercase()
require(mobsterPasskeyRpId.isEmpty() || mobsterPasskeyRpId.matches(Regex("[a-z0-9.-]+")) && mobsterPasskeyRpId.contains('.')) {
    "MOBSTER_PASSKEY_RP_ID must be a DNS hostname matching the WebAuthn backend"
}
val mobsterAssetStatements = if (mobsterPasskeyRpId.isBlank()) "[]"
    else """[{\"include\":\"https://$mobsterPasskeyRpId/.well-known/assetlinks.json\"}]"""
// Optional, separately hosted protected Live media edge. Never default to the account API.
val mobsterLiveHlsOrigin = providers.gradleProperty("MOBSTER_LIVE_HLS_ORIGIN").orElse("").get().trim().trimEnd('/')
require(mobsterLiveHlsOrigin.isEmpty() || (mobsterLiveHlsOrigin.matches(Regex("https://[A-Za-z0-9.-]+(:[0-9]+)?")) &&
    mobsterLiveHlsOrigin != mobsterAccountApi)) {
    "MOBSTER_LIVE_HLS_ORIGIN must be a separate HTTPS origin"
}
// Debug-only publisher adapter. Default build needs neither this repository nor encoder.
val mobsterEncoderEnabled = providers.gradleProperty("MOBSTER_EXPERIMENTAL_CAMERA_PUBLISHER").orElse("false").get() == "true"
val mobsterRtmpsOrigin = providers.gradleProperty("MOBSTER_LIVE_RTMPS_ORIGIN").orElse("").get().trim().trimEnd('/')
val mobsterLiveWssOrigin = providers.gradleProperty("MOBSTER_LIVE_WSS_ORIGIN").orElse("").get().trim().trimEnd('/')
require(mobsterLiveWssOrigin.isEmpty() || (mobsterLiveWssOrigin.matches(Regex("wss://[A-Za-z0-9.-]+(:443)?")) &&
    mobsterLiveHlsOrigin.removeSuffix(":443") == mobsterLiveWssOrigin.replaceFirst("wss://","https://").removeSuffix(":443"))) {
    "WSS publisher must use the same fixed HTTPS HLS media origin"
}
require(!mobsterEncoderEnabled || ((mobsterRtmpsOrigin.matches(Regex("rtmps://[A-Za-z0-9.-]+:[0-9]{1,5}")) &&
    mobsterLiveWssOrigin.isEmpty()) || (mobsterRtmpsOrigin.isEmpty() && mobsterLiveWssOrigin.isNotEmpty()))) {
    "Experimental publisher requires exactly one explicit RTMPS or WSS media origin"
}
// Public, provider-issued direct-client app key only. Never embed a server credential.
android {
    val mobsterPublisherDir = if (mobsterEncoderEnabled) "src/livePublisher/java" else "src/noLivePublisher/java"
    sourceSets.getByName("main").apply {
        java.srcDir(mobsterPublisherDir)
        kotlin.srcDir(mobsterPublisherDir)
    }
    namespace = "com.inzyhere.universalvideoextractor"
    compileSdk = 37

    defaultConfig {
        applicationId = "online.mobster"
        minSdk = 29
        targetSdk = 36
        versionCode = 8
        versionName = "0.6.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("String", "MOBSTER_SEARCH_API_BASE_URL", "\"$mobsterSearchApiBaseUrl\"")

        buildConfigField("String", "MOBSTER_ACCOUNT_API_URL", "\"$mobsterAccountApi\"")
        resValue("string", "mobster_asset_statements", mobsterAssetStatements)
        buildConfigField("String", "MOBSTER_PASSKEY_RP_ID", "\"$mobsterPasskeyRpId\"")
        buildConfigField("String", "MOBSTER_LIVE_HLS_ORIGIN", "\"$mobsterLiveHlsOrigin\"")
        buildConfigField("String", "MOBSTER_LIVE_RTMPS_ORIGIN", "\"$mobsterRtmpsOrigin\"")
        buildConfigField("String", "MOBSTER_LIVE_WSS_ORIGIN", "\"$mobsterLiveWssOrigin\"")

        ndk {
            abiFilters += listOf("arm64-v8a")
        }
    }

    // Owner-only camera pilot uses the debug source variant, but must not expose
    // the owner's app data through a debuggable APK or use the SDK debug key.
    if (mobsterEncoderEnabled) {
        buildTypes.getByName("debug").apply {
            isDebuggable = false
            signingConfig = null
        }
    }

    buildFeatures {
        compose = true
        buildConfig = true
        resValues = true
    }

    // PlayerView handoff tests inflate Media3 layouts and require merged Android resources.
    testOptions {
        unitTests.isIncludeAndroidResources = true
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    packaging {
        jniLibs {
            useLegacyPackaging = true
        }
    }
}

// Keep the existing runtime default; allow an explicit local compatibility build.
val mobsterPythonVersion = providers.gradleProperty("MOBSTER_PYTHON_VERSION").orElse("3.11").get()
require(mobsterPythonVersion in setOf("3.11", "3.14")) {
    "MOBSTER_PYTHON_VERSION must be 3.11 or the opt-in 3.14 compatibility runtime"
}
val mobsterBuildPython = providers.gradleProperty("MOBSTER_BUILD_PYTHON").orNull

chaquopy {
    defaultConfig {
        version = mobsterPythonVersion
        if (!mobsterBuildPython.isNullOrBlank()) {
            buildPython(mobsterBuildPython)
        }
        pip {
            // ytdlp_bridge imports requests unconditionally; do not rely on
            // yt-dlp's optional extras to supply an application dependency.
            install("requests==2.32.5")
            install("ytmusicapi==1.12.4") // Anonymous music catalogue metadata only
            install("yt-dlp==2026.10.26")
            // Python 3.14 is a compile-review compatibility target. Keep its
            // existing core-only profile because Android wheels are limited.
            // For 3.11 retain the upstream default extra's dependencies except
            // GPL-licensed Mutagen (optional thumbnail embedding).
            // Explicit requirements avoid silently adding new default extras.
            if (mobsterPythonVersion == "3.11") {
                install("brotli")
                install("certifi>=2026.10.19")
                install("pycryptodomex")
                install("urllib3>=2.0.2,<3")
                install("websockets>=13.0")
                install("yt-dlp-ejs==0.8.0")
            }
        }
    }
}

// Debug APKs may remain guest-only for device review. A release APK must not
// silently ship without its own account and web search origins.
val validateMobsterReleaseConfiguration = tasks.register("validateMobsterReleaseConfiguration") {
    inputs.property("accountOriginConfigured", mobsterAccountApi.isNotBlank())
    inputs.property("searchOriginConfigured", mobsterSearchApiBaseUrl.isNotBlank())
    inputs.property("productionPythonRuntime", mobsterPythonVersion == "3.11")
    inputs.property("experimentalPublisher", mobsterEncoderEnabled)
    doLast {
        check(inputs.properties["experimentalPublisher"] == false) { "Experimental camera publisher is debug only." }
        check(inputs.properties["accountOriginConfigured"] == true) {
            "Release requires MOBSTER_ACCOUNT_API_URL."
        }
        check(inputs.properties["searchOriginConfigured"] == true) {
            "Release requires MOBSTER_SEARCH_API_BASE_URL."
        }
        check(inputs.properties["productionPythonRuntime"] == true) {
            "Python 3.14 is a debug compatibility configuration, not a verified production runtime."
        }
    }
}
tasks.matching { it.name == "preReleaseBuild" }.configureEach {
    dependsOn(validateMobsterReleaseConfiguration)
}

ksp { arg("room.schemaLocation", "$projectDir/schemas") }

dependencies {
    implementation("androidx.room:room-runtime:2.8.5")
    implementation("androidx.room:room-ktx:2.8.5")
    implementation("androidx.room:room-paging:2.8.5")
    implementation("androidx.paging:paging-runtime:3.5.3")
    implementation("androidx.paging:paging-compose:3.5.3")
    ksp("androidx.room:room-compiler:2.8.5")
    if (mobsterEncoderEnabled) implementation("com.github.pedroSG94:library:2.8.2-mobster-1")
    implementation(platform("com.google.firebase:firebase-bom:35.2.0"))
    implementation("com.google.firebase:firebase-auth")
    implementation("com.google.firebase:firebase-firestore")
    implementation("com.google.firebase:firebase-storage")
    implementation("com.google.firebase:firebase-messaging")
    implementation("androidx.credentials:credentials:1.5.0")
    implementation("androidx.credentials:credentials-play-services-auth:1.5.0")
    implementation("com.google.android.libraries.identity.googleid:googleid:1.1.1")
    implementation(platform("androidx.compose:compose-bom:2025.11.00"))
    implementation("com.google.android.gms:play-services-auth:21.5.0")
    implementation("com.google.android.gms:play-services-auth-api-phone:17.4.0")
    implementation("androidx.webkit:webkit:1.14.0")
    implementation("androidx.activity:activity-compose:1.11.0")
    implementation("androidx.compose.animation:animation")
    implementation("dev.chrisbanes.haze:haze:1.7.0")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.documentfile:documentfile:1.0.1")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.9.4")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.4")
    // Local creator camera preview only. No encoder transport or extra repository.
    implementation("androidx.camera:camera-camera2:1.4.2")
    implementation("androidx.camera:camera-lifecycle:1.4.2")
    implementation("androidx.camera:camera-view:1.4.2")
    implementation("androidx.work:work-runtime-ktx:2.12.0")
    implementation("androidx.core:core-ktx:1.17.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.mediarouter:mediarouter:1.7.0")
    implementation("androidx.browser:browser:1.8.0")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("io.coil-kt:coil-gif:2.7.0")
    implementation("androidx.media3:media3-datasource-cronet:1.6.1")
    implementation("com.google.android.gms:play-services-cronet:18.1.1")
    // Pin beyond the 141.x duplicate-namespace artifacts pulled by Play services Cronet.
    implementation("org.chromium.net:cronet-api:143.7445.0")
    implementation("org.libtorrent4j:libtorrent4j-android-arm64:2.1.0-39")
    implementation("androidx.media3:media3-exoplayer:1.6.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.6.1")
    implementation("androidx.media3:media3-datasource-okhttp:1.6.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("androidx.media3:media3-exoplayer-dash:1.6.1")
    implementation("androidx.media3:media3-ui:1.6.1")
    implementation("androidx.media3:media3-transformer:1.6.1")
    implementation("androidx.media3:media3-effect:1.6.1")
    implementation("org.matrix.rustcomponents:crypto-android:26.12.17")
    implementation("androidx.media3:media3-session:1.6.1")
    implementation("dev.ffmpegkit-maintained:ffmpeg-kit-full:8.1.9")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-play-services:1.10.2")
    testImplementation("junit:junit:4.13.2")
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
    testImplementation("org.robolectric:robolectric:4.18.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    debugImplementation("androidx.compose.ui:ui-tooling")
}

