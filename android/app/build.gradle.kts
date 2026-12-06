import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
}

// Release signing key lives OUTSIDE the repo. Point MY_INVENTORY_KEYSTORE_PROPERTIES at a
// keystore.properties file (storeFile, storePassword, keyAlias, keyPassword), or keep it at
// ~/.my-inventory-release/keystore.properties. storeFile is resolved relative to that file.
// When neither exists, release builds fall back to the debug key.
val releaseKeystoreProps: File? = (
    System.getenv("MY_INVENTORY_KEYSTORE_PROPERTIES")?.takeIf { it.isNotBlank() }?.let(::File)
        ?: File(System.getProperty("user.home"), ".my-inventory-release/keystore.properties")
    ).takeIf { it.isFile }

android {
    namespace = "app.myinventory"
    compileSdk = 34

    defaultConfig {
        applicationId = "app.myinventory"
        minSdk = 26
        targetSdk = 34
        // QA-only overrides (e.g. the throwaway v7 test APK): -PversionCodeOverride=7 -PversionNameOverride=7.0-test
        versionCode = (project.findProperty("versionCodeOverride") as String?)?.toInt() ?: 29
        versionName = (project.findProperty("versionNameOverride") as String?) ?: "12.7.0"
        // Release: the update check uses the saved server address, https only.
        buildConfigField("String", "UPDATE_BASE_URL", "\"\"")
        buildConfigField("String", "UPDATE_HTTP_HOST", "\"\"")
        // Biometric unlock (Phase 4 hypothesis) ships later; off until then.
        buildConfigField("boolean", "BIOMETRIC_UNLOCK", "false")
        // Native login/home talk to this origin only (no setup screen, no server-settings sheet).
        buildConfigField("String", "APP_BASE", "\"https://daraiito.ir\"")
        // Native settings tab (Compose). false sends the settings tab back to the web page.
        buildConfigField("boolean", "NATIVE_SETTINGS", "true")
        // Native خرج‌ها tab (Compose). false sends the spending tab back to the web page.
        buildConfigField("boolean", "NATIVE_SPENDS", "true")
        // Native دارایی‌ها tab (Compose). false sends the assets tab back to the web page.
        buildConfigField("boolean", "NATIVE_ASSETS", "true")
        // Native بدهی‌ها tab (Compose). false sends the debts tab back to the web page.
        buildConfigField("boolean", "NATIVE_DEBTS", "true")
        // Native اعلان‌ها + توکن MCP inside Settings (stop openWeb for those rows).
        buildConfigField("boolean", "NATIVE_NOTIFS_MCP", "true")
        // Native asset detail/chart (tap home/assets row → AssetDetailChartActivity).
        buildConfigField("boolean", "NATIVE_ASSET_DETAIL", "true")
        // A6: MainActivity WebView is admin-only (+ explicit force-web fallbacks); no general shell.
        buildConfigField("boolean", "WEBVIEW_ADMIN_ONLY", "true")
    }

    buildFeatures {
        buildConfig = true
        compose = true
    }

    // direct: the APK served from app/static/my-inventory.apk, with in-app updates.
    // store: Iranian app store build; the store delivers updates, so no in-app update
    // check/download/install and no REQUEST_INSTALL_PACKAGES (see src/store/AndroidManifest.xml).
    flavorDimensions += "dist"
    productFlavors {
        create("direct") {
            dimension = "dist"
            isDefault = true
            buildConfigField("boolean", "IN_APP_UPDATES", "true")
        }
        create("store") {
            dimension = "dist"
            buildConfigField("boolean", "IN_APP_UPDATES", "false")
        }
    }

    signingConfigs {
        if (releaseKeystoreProps != null) {
            create("release") {
                val props = Properties().apply { releaseKeystoreProps.inputStream().use(::load) }
                storeFile = releaseKeystoreProps.parentFile.resolve(props.getProperty("storeFile"))
                storePassword = props.getProperty("storePassword")
                keyAlias = props.getProperty("keyAlias")
                keyPassword = props.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            isDebuggable = false
            signingConfig = if (releaseKeystoreProps != null) {
                signingConfigs.getByName("release")
            } else {
                logger.warn("my-inventory: no release keystore.properties found; signing release with the debug key")
                signingConfigs.getByName("debug")
            }
        }
        // QA variant: same applicationId and key as release, but the update check talks to
        // a local test server (tools/qa_update_server.py). Never shipped in app/static.
        create("qa") {
            initWith(getByName("release"))
            matchingFallbacks += listOf("release")
            // -PqaDebuggable lets QA seed on-device prefs with run-as (e.g. an empty v5 SMS phrase).
            isDebuggable = project.hasProperty("qaDebuggable")
            val qaBase = (project.findProperty("qaUpdateBaseUrl") as String?) ?: "http://10.0.2.2:8765"
            buildConfigField("String", "UPDATE_BASE_URL", "\"$qaBase\"")
            buildConfigField("String", "UPDATE_HTTP_HOST", "\"10.0.2.2\"")
            // Local fake server for native login/home QA (never prod).
            val qaApp = (project.findProperty("qaAppBase") as String?) ?: "http://10.0.2.2:8810"
            buildConfigField("String", "APP_BASE", "\"$qaApp\"")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

// Keep the direct release file name as before (app-release.apk); store gets its own name.
androidComponents {
    onVariants { variant ->
        val name = when (variant.flavorName) {
            "direct" -> "app-${variant.buildType}.apk"
            "store" -> "my-inventory-store-${variant.buildType}.apk"
            else -> null
        } ?: return@onVariants
        variant.outputs.forEach { out ->
            (out as? com.android.build.api.variant.impl.VariantOutputImpl)?.outputFileName?.set(name)
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.core:core-splashscreen:1.0.1")
    implementation(platform("androidx.compose:compose-bom:2024.12.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")
    implementation(platform("com.google.firebase:firebase-bom:35.0.2"))
    implementation("com.google.firebase:firebase-messaging")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20231013")
}

val webStaticDir = file("../../app/static")
val assetWwwDir = file("src/main/assets/www/static")

tasks.register("syncWebAssets") {
    inputs.dir(webStaticDir)
    outputs.dir(assetWwwDir)
    doLast {
        val style = webStaticDir.resolve("style.css")
        val theme = webStaticDir.resolve("theme.js")
        val logo = webStaticDir.resolve("logo.svg")
        require(style.isFile) { "Missing ${style.path} — run from repo with app/static" }
        assetWwwDir.mkdirs()
        assetWwwDir.resolve("fonts").mkdirs()
        style.copyTo(assetWwwDir.resolve("style.css"), overwrite = true)
        theme.copyTo(assetWwwDir.resolve("theme.js"), overwrite = true)
        logo.copyTo(assetWwwDir.resolve("logo.svg"), overwrite = true)
        // Brand symbol for setup.html (same files as the web header)
        assetWwwDir.resolve("brand").mkdirs()
        listOf("daraiito-symbol-dark.svg", "daraiito-symbol-light.svg").forEach { n ->
            webStaticDir.resolve("brand/$n").copyTo(assetWwwDir.resolve("brand/$n"), overwrite = true)
        }
        val fonts = webStaticDir.resolve("fonts")
        if (fonts.isDirectory) {
            fonts.listFiles()?.filter { it.isFile }?.forEach { font ->
                font.copyTo(assetWwwDir.resolve("fonts/${font.name}"), overwrite = true)
            }
        }
        val css = assetWwwDir.resolve("style.css").readText()
        assetWwwDir.resolve("style.css").writeText(
            css.replace("url(\"/static/", "url(\"").replace("url('/static/", "url('"),
        )
    }
}

tasks.named("preBuild").configure {
    dependsOn("syncWebAssets")
}

