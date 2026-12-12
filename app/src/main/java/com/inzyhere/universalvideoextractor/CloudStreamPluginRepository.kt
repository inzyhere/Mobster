package com.inzyhere.universalvideoextractor

import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.FileInputStream
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest
import java.util.zip.ZipFile

/**
 * CloudStream repository metadata reader and .cs3 integrity verifier.
 *
 * This layer deliberately does not execute plugin code. Loading a verified package
 * requires a separate, explicit user-consent step and the pinned CloudStream runtime.
 */
internal object CloudStreamPluginRepository {
    private const val MAX_REPOSITORY_BYTES = 2 * 1024 * 1024
    private const val MAX_PLUGIN_LIST_BYTES = 8 * 1024 * 1024
    private const val MAX_PLUGIN_PACKAGE_BYTES = 64L * 1024L * 1024L
    private const val MAX_PLUGIN_MANIFEST_BYTES = 64 * 1024
    private const val USER_AGENT = "Mobster/0.7 CloudStreamPluginRepository"

    data class RepositoryManifest(
        val name: String,
        val description: String,
        val pluginLists: List<String>
    )

    data class PluginEntry(
        val name: String,
        val internalName: String,
        val version: Int,
        val apiVersion: Int?,
        val pluginClassName: String,
        val downloadUrl: String,
        val repositoryUrl: String,
        val language: String?,
        val authors: List<String>,
        val tvTypes: List<String>,
        val status: Int,
        val fileSize: Long?,
        val sha256: String?,
        val description: String?,
        val iconUrl: String?
    )

    data class VerifiedPackage(
        val file: File,
        val sha256: String,
        val pluginName: String,
        val pluginClassName: String,
        val pluginVersion: Int,
        val requiresResources: Boolean
    )

    fun parseRepositoryManifest(json: String): RepositoryManifest {
        require(json.toByteArray(Charsets.UTF_8).size <= MAX_REPOSITORY_BYTES) {
            "Repository manifest is too large"
        }
        val root = JSONObject(json)
        val pluginListsJson = root.optJSONArray("pluginLists")
            ?: throw IllegalArgumentException("Repository manifest has no pluginLists")
        val pluginLists = pluginListsJson.toStringList()
            .map(::requireHttpsUrl)
            .distinct()
        require(pluginLists.isNotEmpty()) { "Repository has no plugin lists" }
        return RepositoryManifest(
            name = root.optString("name").takeIf { it.isNotBlank() } ?: "Plugin repository",
            description = root.optString("description"),
            pluginLists = pluginLists
        )
    }

    fun parsePluginList(json: String, repositoryUrl: String): List<PluginEntry> {
        require(json.toByteArray(Charsets.UTF_8).size <= MAX_PLUGIN_LIST_BYTES) {
            "Plugin list is too large"
        }
        val repo = requireHttpsUrl(repositoryUrl)
        val array = JSONArray(json)
        val seen = HashSet<String>()
        return buildList {
            for (index in 0 until array.length()) {
                val item = array.optJSONObject(index) ?: continue
                val internalName = item.optString("internalName").trim()
                val name = item.optString("name").trim()
                val className = item.optString("pluginClassName").trim()
                val downloadUrl = item.optString("url").trim()
                val version = item.optInt("version", -1)
                if (internalName.isBlank() || name.isBlank() || className.isBlank() ||
                    version < 0 || downloadUrl.isBlank()
                ) continue
                if (!internalName.matches(Regex("[A-Za-z0-9_. -]{1,100}"))) continue
                if (!className.matches(Regex("[A-Za-z_$][A-Za-z0-9_$.]{0,240}"))) continue
                val safeUrl = runCatching { requireHttpsUrl(downloadUrl) }.getOrNull() ?: continue
                if (!seen.add(internalName.lowercase())) continue

                val authorsJson = item.optJSONArray("authors") ?: JSONArray()
                val typesJson = item.optJSONArray("tvTypes") ?: JSONArray()
                val size = item.optLong("fileSize", -1L).takeIf { it >= 0L }
                val hash = item.optString("fileHash").trim().takeIf { it.isNotBlank() }
                add(
                    PluginEntry(
                        name = name,
                        internalName = internalName,
                        version = version,
                        apiVersion = item.optInt("apiVersion", -1).takeIf { it >= 0 },
                        pluginClassName = className,
                        downloadUrl = safeUrl,
                        repositoryUrl = repo,
                        language = item.optString("language").takeIf { it.isNotBlank() },
                        authors = authorsJson.toStringList(),
                        tvTypes = typesJson.toStringList(),
                        status = item.optInt("status", 1),
                        fileSize = size,
                        sha256 = hash?.let(::normalizeSha256),
                        description = item.optString("description").takeIf { it.isNotBlank() },
                        iconUrl = item.optString("iconUrl").takeIf { it.isNotBlank() }
                            ?.let { runCatching { requireHttpsUrl(it) }.getOrNull() }
                    )
                )
            }
        }
    }

    /** Downloads a bounded HTTPS response to a temporary file. */
    fun downloadPlugin(entry: PluginEntry, destination: File): File {
        val expectedSize = entry.fileSize
        require(expectedSize == null || expectedSize in 1..MAX_PLUGIN_PACKAGE_BYTES) {
            "Plugin package size is outside the supported limit"
        }
        val parent = destination.absoluteFile.parentFile
        require(parent != null && (parent.isDirectory || parent.mkdirs())) {
            "Could not create plugin storage directory"
        }
        val connection = (URL(requireHttpsUrl(entry.downloadUrl)).openConnection() as HttpURLConnection).apply {
            instanceFollowRedirects = false
            connectTimeout = 15_000
            readTimeout = 30_000
            requestMethod = "GET"
            setRequestProperty("User-Agent", USER_AGENT)
            setRequestProperty("Accept", "application/octet-stream")
        }
        val temp = File.createTempFile("mobster-plugin-", ".cs3", parent)
        try {
            connection.connect()
            require(connection.responseCode in 200..299) {
                "Plugin download failed with HTTP ${connection.responseCode}"
            }
            val contentLength = connection.contentLengthLong
            require(contentLength <= MAX_PLUGIN_PACKAGE_BYTES) { "Plugin package is too large" }
            require(expectedSize == null || contentLength < 0L || contentLength == expectedSize) {
                "Plugin package size does not match repository metadata"
            }
            connection.inputStream.use { input ->
                temp.outputStream().buffered().use { output ->
                    val buffer = ByteArray(16 * 1024)
                    var total = 0L
                    while (true) {
                        val read = input.read(buffer)
                        if (read < 0) break
                        total += read
                        require(total <= MAX_PLUGIN_PACKAGE_BYTES) { "Plugin package exceeded size limit" }
                        output.write(buffer, 0, read)
                    }
                }
            }
            require(temp.length() > 0L) { "Downloaded plugin package is empty" }
            if (expectedSize != null) require(temp.length() == expectedSize) {
                "Downloaded plugin size does not match repository metadata"
            }
            if (destination.exists()) require(destination.delete()) {
                "Could not replace the previous plugin package"
            }
            require(temp.renameTo(destination)) { "Could not finalize plugin package download" }
            return destination
        } catch (error: Throwable) {
            temp.delete()
            throw error
        } finally {
            connection.disconnect()
        }
    }

    /**
     * Validates the advertised SHA-256 and the embedded CloudStream manifest.
     * This verifies package integrity/shape only; it does not establish trust or safety.
     */
    fun verifyPackage(file: File, entry: PluginEntry): VerifiedPackage {
        require(file.isFile && file.length() in 1..MAX_PLUGIN_PACKAGE_BYTES) {
            "Plugin package is missing or outside the supported size limit"
        }
        entry.fileSize?.let { require(file.length() == it) { "Plugin package size mismatch" } }
        val expectedHash = entry.sha256
            ?: throw IllegalArgumentException("Repository did not provide a SHA-256 hash")
        val actualHash = sha256(file)
        require(actualHash.equals(expectedHash, ignoreCase = true)) {
            "Plugin package SHA-256 verification failed"
        }

        val manifestText = ZipFile(file).use { zip ->
            val manifestEntry = zip.getEntry("manifest.json")
                ?: throw IllegalArgumentException("Plugin archive has no manifest.json")
            require(!manifestEntry.isDirectory &&
                manifestEntry.size in 1..MAX_PLUGIN_MANIFEST_BYTES.toLong()
            ) { "Plugin manifest is missing or too large" }
            zip.getInputStream(manifestEntry).bufferedReader(Charsets.UTF_8).use { it.readText() }
                .also { require(it.toByteArray(Charsets.UTF_8).size <= MAX_PLUGIN_MANIFEST_BYTES) }
        }
        val manifest = JSONObject(manifestText)
        val pluginClass = manifest.optString("pluginClassName").trim()
        val pluginName = manifest.optString("name").trim()
        val pluginVersion = manifest.optInt("version", -1)
        require(pluginClass == entry.pluginClassName) {
            "Plugin class does not match repository metadata"
        }
        require(pluginName.isNotBlank() && pluginVersion >= 0) {
            "Plugin manifest is missing required identity fields"
        }
        require(pluginVersion == entry.version) {
            "Plugin version does not match repository metadata"
        }
        return VerifiedPackage(
            file = file,
            sha256 = actualHash,
            pluginName = pluginName,
            pluginClassName = pluginClass,
            pluginVersion = pluginVersion,
            requiresResources = manifest.optBoolean("requiresResources", false)
        )
    }

    private fun sha256(file: File): String {
        val digest = MessageDigest.getInstance("SHA-256")
        FileInputStream(file).use { input ->
            val buffer = ByteArray(32 * 1024)
            while (true) {
                val read = input.read(buffer)
                if (read < 0) break
                digest.update(buffer, 0, read)
            }
        }
        return digest.digest().joinToString("") { "%02x".format(it) }
    }

    private fun normalizeSha256(raw: String): String {
        val value = raw.removePrefix("sha256-").removePrefix("SHA256-")
        require(value.matches(Regex("[A-Fa-f0-9]{64}"))) {
            "Repository contains an invalid SHA-256 hash"
        }
        return value.lowercase()
    }

    private fun requireHttpsUrl(raw: String): String {
        val parsed = URL(raw)
        require(parsed.protocol.equals("https", true) && !parsed.host.isNullOrBlank() &&
            parsed.userInfo == null
        ) { "Only HTTPS repository URLs are supported" }
        return parsed.toString()
    }

    private fun JSONArray.toStringList(): List<String> =
        (0 until length()).mapNotNull { optString(it).takeIf { value -> value.isNotBlank() } }
}
