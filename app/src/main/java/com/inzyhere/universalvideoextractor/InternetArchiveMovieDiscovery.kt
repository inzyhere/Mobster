package com.inzyhere.universalvideoextractor

import android.net.Uri
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/** Public Internet Archive movie discovery; only records with an explicit open/public-domain rights marker are surfaced. */
internal object InternetArchiveMovieDiscovery {
    data class Item(
        val identifier: String,
        val title: String,
        val creator: String,
        val year: String,
        val description: String,
        val licenseUrl: String,
        val thumbnailUrl: String
    ) {
        val pageUrl: String get() = "https://archive.org/details/${identifier}"
    }

    suspend fun search(title: String, limit: Int = 12): List<Item> = withContext(Dispatchers.IO) {
        val term = title.trim().take(120)
        require(term.isNotBlank()) { "Enter a title to search the public archive." }
        val safeTerm = term.filter { it.isLetterOrDigit() || it.isWhitespace() || it in ".,'-" }.trim()
        require(safeTerm.isNotBlank()) { "Enter a searchable movie title." }
        val query = "mediatype:movies AND (title:\"$safeTerm\" OR description:\"$safeTerm\")"
        val url = Uri.parse("https://archive.org/advancedsearch.php").buildUpon()
            .appendQueryParameter("q", query)
            .appendQueryParameter("fl[]", "identifier")
            .appendQueryParameter("fl[]", "title")
            .appendQueryParameter("fl[]", "description")
            .appendQueryParameter("fl[]", "creator")
            .appendQueryParameter("fl[]", "year")
            .appendQueryParameter("fl[]", "date")
            .appendQueryParameter("fl[]", "licenseurl")
            .appendQueryParameter("fl[]", "rights")
            .appendQueryParameter("rows", limit.coerceIn(1, 24).toString())
            .appendQueryParameter("output", "json")
            .build().toString()
        val connection = URL(url).openConnection() as HttpURLConnection
        try {
            connection.requestMethod = "GET"
            connection.connectTimeout = 5000
            connection.readTimeout = 7000
            connection.instanceFollowRedirects = false
            connection.setRequestProperty("Accept", "application/json")
            connection.setRequestProperty("User-Agent", "Mobster/1.0 public-media-discovery")
            check(connection.responseCode == HttpURLConnection.HTTP_OK) {
                "Internet Archive search returned HTTP ${connection.responseCode}"
            }
            val bytes = connection.inputStream.use { input ->
                val output = java.io.ByteArrayOutputStream()
                val buffer = ByteArray(8192)
                var total = 0
                while (true) {
                    val count = input.read(buffer)
                    if (count < 0) break
                    total += count
                    require(total <= 1024 * 1024) { "Archive search response exceeded the size limit." }
                    output.write(buffer, 0, count)
                }
                output.toByteArray()
            }
            val docs = JSONObject(bytes.toString(Charsets.UTF_8))
                .optJSONObject("response")?.optJSONArray("docs") ?: return@withContext emptyList()
            buildList {
                for (index in 0 until docs.length()) {
                    val doc = docs.optJSONObject(index) ?: continue
                    val id = doc.optString("identifier").trim()
                    if (!Regex("[A-Za-z0-9._-]{1,120}").matches(id)) continue
                    val license = doc.optString("licenseurl").trim()
                    val rights = doc.optString("rights").trim()
                    val licenseUri = runCatching { Uri.parse(license) }.getOrNull()
                    val licensePath = licenseUri?.path.orEmpty().lowercase()
                    val trustedCreativeCommons = licenseUri?.scheme.equals("https", true) &&
                        licenseUri?.host.equals("creativecommons.org", true) &&
                        (
                            licensePath.startsWith("/publicdomain/") ||
                            licensePath.startsWith("/zero/") ||
                            licensePath.startsWith("/licenses/by/") ||
                            licensePath.startsWith("/licenses/by-sa/") ||
                            licensePath.startsWith("/licenses/by-nd/")
                        )
                    val openRights = trustedCreativeCommons || rights.contains("public domain", true)
                    if (!openRights) continue
                    val creatorValue = doc.opt("creator")
                    val creator = when (creatorValue) {
                        is org.json.JSONArray -> (0 until creatorValue.length())
                            .mapNotNull { creatorValue.optString(it).takeIf(String::isNotBlank) }
                            .take(3).joinToString(", ")
                        else -> creatorValue?.toString().orEmpty()
                    }
                    add(Item(
                        identifier = id,
                        title = doc.optString("title").ifBlank { id }.take(240),
                        creator = creator.take(160),
                        year = doc.optString("year").ifBlank { doc.optString("date") }.take(32),
                        description = doc.optString("description").take(1000),
                        licenseUrl = license,
                        thumbnailUrl = "https://archive.org/services/img/$id"
                    ))
                }
            }
        } finally {
            connection.disconnect()
        }
    }
}
