plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

android {
    namespace = "ru.smartstudent.app"
    compileSdk = 36
    defaultConfig {
        applicationId = "ru.smartstudent.app"
        minSdk = 26
        targetSdk = 36
        versionCode = 12
        versionName = "0.7.2"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildFeatures { compose = true; buildConfig = true }
    buildTypes {
        getByName("release") {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
        create("lite") {
            initWith(getByName("release"))
            signingConfig = signingConfigs.getByName("debug")
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    lint { abortOnError = true }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.03.01"))
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.core:core-ktx:1.18.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.10.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("io.noties.markwon:ext-latex:4.6.2")
    implementation("io.noties.markwon:ext-tables:4.6.2")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test:runner:1.7.0")
    androidTestImplementation("androidx.test.ext:junit:1.3.0")
    androidTestImplementation("androidx.test:rules:1.7.0")
}

// Keep the license texts inside the APK and in the source distribution identical.
abstract class LicenseAssets : DefaultTask() {
    @get:InputFiles
    abstract val texts: ConfigurableFileCollection

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun writeNotices() {
        val folder = outputDir.get().dir("licenses").asFile
        folder.mkdirs()
        texts.files.forEach { file ->
            val name = if (file.name == "LICENSE") "GPL-3.0.txt" else file.name
            file.copyTo(folder.resolve(name), overwrite = true)
        }
    }
}

androidComponents.onVariants { variant ->
    val notices = tasks.register<LicenseAssets>("${variant.name}LicenseAssets") {
        texts.from(rootProject.file("LICENSE"), rootProject.file("../NOTICE.md"),
            rootProject.fileTree("third-party") { include("*.txt") })
    }
    variant.sources.assets?.addGeneratedSourceDirectory(notices, LicenseAssets::outputDir)
}
