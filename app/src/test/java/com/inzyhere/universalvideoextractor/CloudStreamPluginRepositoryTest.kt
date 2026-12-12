package com.inzyhere.universalvideoextractor

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import java.io.File
import java.security.MessageDigest
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], manifest = Config.NONE)
class CloudStreamPluginRepositoryTest {
    @Test
    fun parsesAllForURepositoryManifest() {
        val manifest = CloudStreamPluginRepository.parseRepositoryManifest(
            """{"name":"AllForU","pluginLists":["https://raw.githubusercontent.com/RVRBEAST76/allforu-repo/builds/plugins.json"]}"""
        )
        assertEquals("AllForU", manifest.name)
        assertEquals(1, manifest.pluginLists.size)
    }

    @Test
    fun parsesPluginMetadataAndNormalizesHash() {
        val hash = "a".repeat(64)
        val plugins = CloudStreamPluginRepository.parsePluginList(
            """[{"name":"M3U Player","internalName":"M3UPlayer","version":35,"apiVersion":1,"pluginClassName":"com.allforu.M3uPlayerPlugin","url":"https://example.com/M3UPlayer-v35.cs3","repositoryUrl":"https://example.com","fileHash":"sha256-$hash","fileSize":1234,"status":1,"authors":["AllForU"],"tvTypes":["Movie","TvSeries"]}]""",
            "https://example.com/repo.json"
        )
        assertEquals(1, plugins.size)
        assertEquals("M3UPlayer", plugins.single().internalName)
        assertEquals(hash, plugins.single().sha256)
        assertEquals(listOf("Movie", "TvSeries"), plugins.single().tvTypes)
    }

    @Test
    fun rejectsInsecureRepositoryUrls() {
        assertThrows(IllegalArgumentException::class.java) {
            CloudStreamPluginRepository.parseRepositoryManifest(
                """{"pluginLists":["http://example.com/plugins.json"]}"""
            )
        }
    }

    @Test
    fun verifiesPackageHashAndEmbeddedManifest() {
        val manifest = JSONObject()
            .put("name", "M3U Player")
            .put("pluginClassName", "com.allforu.M3uPlayerPlugin")
            .put("version", 35)
        val file = File.createTempFile("mobster-plugin-test", ".cs3")
        try {
            ZipOutputStream(file.outputStream()).use { zip ->
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write(manifest.toString().toByteArray(Charsets.UTF_8))
                zip.closeEntry()
                zip.putNextEntry(ZipEntry("classes.dex"))
                zip.write(byteArrayOf(0x64, 0x65, 0x78, 0x0a))
                zip.closeEntry()
            }
            val hash = MessageDigest.getInstance("SHA-256").digest(file.readBytes())
                .joinToString("") { "%02x".format(it) }
            val entry = CloudStreamPluginRepository.PluginEntry(
                name = "M3U Player",
                internalName = "M3UPlayer",
                version = 35,
                apiVersion = 1,
                pluginClassName = "com.allforu.M3uPlayerPlugin",
                downloadUrl = "https://example.com/M3UPlayer-v35.cs3",
                repositoryUrl = "https://example.com/repo.json",
                language = "en",
                authors = listOf("AllForU"),
                tvTypes = listOf("Movie", "TvSeries"),
                status = 1,
                fileSize = file.length(),
                sha256 = hash,
                description = null,
                iconUrl = null
            )
            val verified = CloudStreamPluginRepository.verifyPackage(file, entry)
            assertEquals("com.allforu.M3uPlayerPlugin", verified.pluginClassName)
            assertEquals(35, verified.pluginVersion)
        } finally {
            file.delete()
        }
    }

    @Test
    fun rejectsManifestClassMismatch() {
        val file = File.createTempFile("mobster-plugin-test", ".cs3")
        try {
            ZipOutputStream(file.outputStream()).use { zip ->
                zip.putNextEntry(ZipEntry("manifest.json"))
                zip.write("""{"name":"Wrong","pluginClassName":"evil.Plugin","version":35}""".toByteArray())
                zip.closeEntry()
            }
            val hash = MessageDigest.getInstance("SHA-256").digest(file.readBytes())
                .joinToString("") { "%02x".format(it) }
            val entry = CloudStreamPluginRepository.PluginEntry(
                "M3U Player", "M3UPlayer", 35, 1, "com.allforu.M3uPlayerPlugin",
                "https://example.com/p.cs3", "https://example.com/repo.json",
                "en", emptyList(), emptyList(), 1, file.length(), hash, null, null
            )
            assertThrows(IllegalArgumentException::class.java) {
                CloudStreamPluginRepository.verifyPackage(file, entry)
            }
        } finally {
            file.delete()
        }
    }
}
