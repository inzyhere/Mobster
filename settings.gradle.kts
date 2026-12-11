pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        mavenCentral()
        if (providers.gradleProperty("MOBSTER_EXPERIMENTAL_CAMERA_PUBLISHER").orElse("false").get() == "true") {
            val local = providers.gradleProperty("MOBSTER_ENCODER_REPOSITORY").orNull
                ?: error("Set MOBSTER_ENCODER_REPOSITORY to the reviewed local Maven repository")
            require(file(local).isDirectory) { "Local encoder repository missing" }
            exclusiveContent {
                forRepository { maven { url = uri(file(local)) } }
                filter { includeGroup("com.github.pedroSG94") }
            }
        }
    }
}
rootProject.name = "UniversalVideoExtractor"
include(":app")
