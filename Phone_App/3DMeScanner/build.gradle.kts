plugins {
    id("com.android.application") version "8.7.3" apply false
    id("org.jetbrains.kotlin.android") version "2.0.21" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.0.21" apply false
}

// Keep build output out of OneDrive: OneDrive locks files while syncing, which makes
// Gradle fail with "Unable to delete directory". Builds go to %LOCALAPPDATA%\3DMeScanner-build.
allprojects {
    val localRoot = System.getenv("LOCALAPPDATA")
    if (localRoot != null) {
        layout.buildDirectory.set(file("$localRoot/3DMeScanner-build/${project.name}"))
    }
}
