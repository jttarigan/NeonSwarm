import java.time.Instant

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Build provenance for result attribution (summary.json "build"): git state of the tree this APK was built from.
fun git(vararg args: String): String = runCatching {
    providers.exec { commandLine("git", *args); isIgnoreExitValue = true }.standardOutput.asText.get().trim()
}.getOrDefault("")
val gitSha = git("rev-parse", "HEAD")
val gitBranch = git("rev-parse", "--abbrev-ref", "HEAD")
val gitDirty = git("status", "--porcelain", "--untracked-files=no").isNotEmpty()
val buildTimeUtc: String = Instant.now().toString()
// `-PvkValidation`: bundle the Khronos validation layer (tools/fetch_vk_validation.sh → build/vk-validation/jniLibs) so
// `--ez vkValidation true` can enable it. Correctness runs only — never benchmark or measure energy with such an APK.
val vkValidation = project.hasProperty("vkValidation")
val vkValidationLibs = file("../../build/vk-validation/jniLibs")
if (vkValidation) check(file("$vkValidationLibs/arm64-v8a/libVkLayer_khronos_validation.so").exists()) { "-PvkValidation: run tools/fetch_vk_validation.sh first" }

android {
    namespace = "com.neonswarm.research"
    compileSdk = 35
    ndkVersion = "27.2.12479018"

    defaultConfig {
        applicationId = "com.neonswarm.research"
        minSdk = 30                       // Vulkan 1.1 + ANativeWindow_setFrameRate
        targetSdk = 35
        versionCode = 1
        versionName = "0.2.0"
        ndk { abiFilters += listOf("arm64-v8a") }
        buildConfigField("String", "GIT_SHA", "\"$gitSha\"")
        buildConfigField("String", "GIT_BRANCH", "\"$gitBranch\"")
        buildConfigField("boolean", "GIT_DIRTY", "$gitDirty")
        buildConfigField("String", "BUILD_TIME_UTC", "\"$buildTimeUtc\"")
        buildConfigField("String", "NDK_VERSION", "\"27.2.12479018\"")
        buildConfigField("String", "CPP_FLAGS", "\"-std=c++17 -ffp-contract=off -fno-fast-math\"")
        buildConfigField("boolean", "VK_VALIDATION_BUNDLED", "$vkValidation")
        externalNativeBuild {
            cmake {
                cppFlags += listOf("-std=c++17", "-ffp-contract=off", "-fno-fast-math")
                arguments += listOf("-DANDROID_STL=c++_shared", "-DANDROID_PLATFORM=android-30")
            }
        }
    }
    buildTypes {
        release { isMinifyEnabled = false; signingConfig = signingConfigs.getByName("debug") }
        debug { }
    }
    externalNativeBuild { cmake { path = file("src/main/cpp/CMakeLists.txt"); version = "3.22.1" } }
    // bench-*.json ship as assets; models/fg (tools/deploy_fg_model.sh) → assets fg/fusion_core.{json,bin} + fusion_core_source.json
    sourceSets["main"].assets.srcDirs("../../configs", "../../models")
    if (vkValidation) sourceSets["main"].jniLibs.srcDirs(vkValidationLibs)
    androidResources { ignoreAssetsPattern = "!.svn:!.git:!.ds_store:!*.scc:.*:<dir>_*:!CVS:!thumbs.db:!picasa.ini:!*~:<dir>*.mlpackage:!*_testvec.bin:!*.md" }
    compileOptions { sourceCompatibility = JavaVersion.VERSION_17; targetCompatibility = JavaVersion.VERSION_17 }
    kotlinOptions { jvmTarget = "17" }
    packaging { jniLibs.useLegacyPackaging = false }
    buildFeatures { buildConfig = true }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.7.0")
}
