plugins { id("com.android.application") version "9.5.3" }

android {
    namespace = "com.personalai"
    compileSdk = 36
    defaultConfig {
        applicationId = "com.personalai"
        minSdk = 30
        targetSdk = 36
        versionCode = 1
        versionName = "0.1"
    }
    // Signed with the key of whichever machine builds it, so that it can be installed without a store.
    buildTypes { release { signingConfig = signingConfigs.getByName("debug") } }
}

dependencies { implementation("com.google.android.gms:play-services-code-scanner:16.1.0") }
