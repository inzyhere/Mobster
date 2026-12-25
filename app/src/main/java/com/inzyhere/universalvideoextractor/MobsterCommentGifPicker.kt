package com.inzyhere.universalvideoextractor

import android.net.Uri
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import coil.ImageLoader
import coil.compose.AsyncImage
import coil.request.CachePolicy
import coil.request.ImageRequest
import java.io.IOException
import kotlinx.coroutines.CancellationException
import org.json.JSONObject

private const val GifPath = "/community/comment-gifs"
private val GifHosts = mapOf(
    "klipy" to setOf("static.klipy.com", "static1.klipy.com", "static2.klipy.com"),
    "gifs_so" to setOf("media.gifs.so"),
)

internal data class MobsterGif(
    val provider: String,
    val id: String,
    val title: String,
    val url: String,
    val previewUrl: String,
    val attribution: String,
    val searchQuery: String = "",
) {
    fun reference() = JSONObject().put("provider", provider).put("id", id)
}

internal fun JSONObject.gifOrNull(): MobsterGif? {
    val provider = optString("provider")
    val hosts = GifHosts[provider] ?: return null
    val id = optString("id").takeIf { it.matches(Regex("[A-Za-z0-9_-]{1,180}")) } ?: return null
    fun media(key: String): String? = optString(key).takeIf { value ->
        if (value.length !in 1..2048 || value.any { it.code < 33 }) return@takeIf false
        val url = Uri.parse(value)
        val path = url.path.orEmpty().lowercase(java.util.Locale.ROOT)
        val extensions = if (key == "url") setOf(".gif", ".webp") else setOf(".gif", ".webp", ".jpg", ".jpeg", ".png")
        url.scheme == "https" && url.encodedAuthority in hosts && url.fragment == null &&
            extensions.any { path.endsWith(it) }
    }
    val full = media("url") ?: return null
    return MobsterGif(provider, id, optString("title", "Reaction GIF"),
        full, media("previewUrl") ?: full, optString("attribution"))
}

@Composable
internal fun rememberCommentGifLoader(): ImageLoader {
    val context = LocalContext.current.applicationContext
    val loader = remember(context) {
        val client = okhttp3.OkHttpClient.Builder()
            .followRedirects(false)
            .followSslRedirects(false)
            .addInterceptor { chain ->
                val url = chain.request().url
                if (!url.isHttps || url.port != 443 || GifHosts.values.none { url.host in it }) {
                    throw IOException("Unsupported GIF source")
                }
                chain.proceed(chain.request())
            }.build()
        ImageLoader.Builder(context)
            .okHttpClient(client)
            .components { add(coil.decode.ImageDecoderDecoder.Factory()) }
            .build()
    }
    DisposableEffect(loader) { onDispose { loader.shutdown() } }
    return loader
}

@Composable
internal fun MobsterGifImage(
    gif: MobsterGif, loader: ImageLoader, modifier: Modifier = Modifier, preview: Boolean = false,
    onLoaded: (() -> Unit)? = null,
) {
    val context = LocalContext.current
    val model = remember(context, gif, preview) {
        ImageRequest.Builder(context).data(if (preview) gif.previewUrl else gif.url)
            .diskCachePolicy(CachePolicy.DISABLED)
            .memoryCachePolicy(CachePolicy.DISABLED)
            .size(if (preview) 192 else 360)
            .build()
    }
    AsyncImage(model = model, imageLoader = loader, contentDescription = gif.title,
        contentScale = if (preview) ContentScale.Crop else ContentScale.Fit,
        modifier = modifier.clip(RoundedCornerShape(10.dp)), onSuccess = { onLoaded?.invoke() })
}

@Composable
internal fun MobsterGifAttribution(gif: MobsterGif) {
    val credit = when {
        gif.provider == "klipy" && gif.attribution.isBlank() -> "GIF via KLIPY"
        gif.provider == "klipy" -> "${gif.attribution} · KLIPY"
        else -> gif.attribution
    }
    if (credit.isNotBlank()) Text(credit, maxLines = 1,
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

private suspend fun resolveCommentGif(owner: String, provider: String, id: String): MobsterGif? {
    return if (provider == "klipy") {
        if (MobsterKlipyClient.available) MobsterKlipyClient.lookup(listOf(id)).singleOrNull() else null
    } else MobsterSession.authenticated("GET",
        "$GifPath/item?provider=${Uri.encode(provider)}&id=${Uri.encode(id)}",
        expectedId = owner).optJSONObject("item")?.gifOrNull()
}

@Composable
internal fun MobsterCommentGifReference(
    owner: String, reference: JSONObject, loader: ImageLoader,
    onLoaded: (() -> Unit)? = null,
) {
    val activeOwner by MobsterSession.accountId.collectAsState()
    val provider = reference.optString("provider")
    val id = reference.optString("id")
    var gif by remember(owner, provider, id) { mutableStateOf<MobsterGif?>(null) }
    var failed by remember(owner, provider, id) { mutableStateOf(false) }
    LaunchedEffect(owner, provider, id, activeOwner) {
        gif = null
        failed = false
        if (activeOwner != owner) return@LaunchedEffect
        try {
            gif = resolveCommentGif(owner, provider, id).takeIf { MobsterSession.accountId.value == owner }
            failed = gif == null
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        }
    }
    if (activeOwner != owner) return
    gif?.let {
        MobsterGifImage(it, loader, Modifier.padding(top = 4.dp).size(150.dp, 108.dp), onLoaded = onLoaded)
        MobsterGifAttribution(it)
    } ?: Text(if (failed) "GIF unavailable" else "Loading GIF…",
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun RecentGifTile(
    owner: String, reference: JSONObject, loader: ImageLoader, postBusy: Boolean,
    onPost: (MobsterGif) -> Unit,
) {
    val provider = reference.optString("provider")
    val id = reference.optString("id")
    var gif by remember(owner, provider, id) { mutableStateOf<MobsterGif?>(null) }
    var loaded by remember(owner, provider, id) { mutableStateOf(false) }
    LaunchedEffect(owner, provider, id) {
        try {
            gif = resolveCommentGif(owner, provider, id).takeIf { MobsterSession.accountId.value == owner }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            gif = null
        } finally {
            loaded = true
        }
    }
    gif?.let { GifTile(it, loader, postBusy, onPost) }
        ?: Text(if (loaded) "GIF unavailable" else "Loading GIF…",
            style = MaterialTheme.typography.labelSmall, modifier = Modifier.aspectRatio(1.18f).padding(6.dp))
}

@Composable
private fun GifTile(gif: MobsterGif, loader: ImageLoader, postBusy: Boolean, onPost: (MobsterGif) -> Unit) {
    Column {
        MobsterGifImage(gif, loader, Modifier.aspectRatio(1.18f)
            .clickable(enabled = !postBusy, onClickLabel = "Post GIF comment") { onPost(gif) }, preview = true)
        MobsterGifAttribution(gif)
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterCommentGifPicker(
    owner: String, loader: ImageLoader, postBusy: Boolean, postError: String,
    onDismiss: () -> Unit, onPost: (MobsterGif) -> Unit, onUseLocalFile: () -> Unit,
) {
    var typed by remember(owner) { mutableStateOf("") }
    var submitted by remember(owner) { mutableStateOf("") }
    var recent by remember(owner) { mutableStateOf<List<JSONObject>>(emptyList()) }
    var results by remember(owner) { mutableStateOf<List<MobsterGif>>(emptyList()) }
    var resultSource by remember(owner) { mutableStateOf("") }
    var directRecent by remember(owner) { mutableStateOf(false) }
    val activeOwner by MobsterSession.accountId.collectAsState()
    var enabled by remember(owner) { mutableStateOf(false) }
    var busy by remember(owner) { mutableStateOf(true) }
    var failed by remember(owner) { mutableStateOf(false) }
    var retry by remember(owner) { mutableIntStateOf(0) }
    var page by remember(owner) { mutableIntStateOf(0) }
    var nextPage by remember(owner) { mutableStateOf<Int?>(null) }
    val focus = LocalFocusManager.current
    fun submit() {
        if (postBusy) return
        focus.clearFocus()
        val q = typed.trim()
        if (q == submitted && page == 0 && !failed) return
        recent = emptyList()
        results = emptyList()
        submitted = q
        page = 0
        retry++
    }
    LaunchedEffect(owner, submitted, page, retry, activeOwner) {
        if (activeOwner != owner) return@LaunchedEffect
        busy = true
        failed = false
        nextPage = null
        if (page == 0) {
            recent = emptyList()
            results = emptyList()
            resultSource = ""
            directRecent = false
        }
        try {
            // Mobster sends IDs and rollout state only. Every KLIPY API call
            // (search, trending, lookup) originates directly on this client.
            val history = MobsterSession.authenticated("GET", "$GifPath/recent", expectedId = owner)
            enabled = history.optBoolean("enabled")
            if (!enabled) { results = emptyList(); return@LaunchedEffect }
            val source = history.optString("source")
            if (source == "klipy" && !MobsterKlipyClient.available) {
                enabled = false
                results = emptyList()
                return@LaunchedEffect
            }
            if (page > 0 && source != resultSource) { page = 0; return@LaunchedEffect }
            resultSource = source
            if (submitted.isEmpty() && page == 0) {
                val rows = history.getJSONArray("items")
                val refs = (0 until minOf(rows.length(), 12)).mapNotNull { rows.optJSONObject(it) }
                    .filter { it.optString("provider") == source }
                if (refs.isNotEmpty()) {
                    if (source == "klipy") {
                        results = MobsterKlipyClient.lookup(refs.map { it.optString("id") })
                        if (results.isNotEmpty()) { directRecent = true; return@LaunchedEffect }
                    } else {
                        recent = refs
                        return@LaunchedEffect
                    }
                }
            }
            if (source == "klipy") {
                val data = MobsterKlipyClient.search(owner, submitted, page)
                results = results + data.items
                nextPage = data.nextPage
            } else {
                val data = MobsterSession.authenticated("GET",
                    "$GifPath/search?q=${Uri.encode(submitted)}&page=$page", expectedId = owner)
                enabled = data.optBoolean("enabled")
                if (!enabled) { results = emptyList(); return@LaunchedEffect }
                if (data.optString("source") != source) { page = 0; retry++; return@LaunchedEffect }
                val rows = data.getJSONArray("items")
                val batch = (0 until rows.length()).mapNotNull { rows.optJSONObject(it)?.gifOrNull() }
                    .filter { it.provider == source }
                results = (results + batch).distinctBy { it.id }
                nextPage = if (data.isNull("nextPage")) null else data.getInt("nextPage")
            }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        } finally {
            busy = false
        }
    }
    if (activeOwner != owner) return
    ModalBottomSheet(onDismissRequest = { if (!postBusy) onDismiss() },
        containerColor = MaterialTheme.colorScheme.surface.copy(alpha = .96f)) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).imePadding().navigationBarsPadding(),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("GIF", style = MaterialTheme.typography.titleLarge)
            if (enabled) TextField(
                value = typed,
                onValueChange = {
                    if (it.length <= 100) {
                        typed = it
                        if (it.isBlank() && submitted.isNotEmpty()) {
                            submitted = ""
                            page = 0
                            results = emptyList()
                        }
                    }
                },
                enabled = !postBusy, modifier = Modifier.fillMaxWidth(), singleLine = true,
                placeholder = { Text(if (resultSource == "klipy") "Search KLIPY" else "Search GIFs") },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { submit() }),
                trailingIcon = { TextButton(enabled = !postBusy, onClick = { submit() }) { Text("Search") } })
            if (enabled && resultSource == "klipy") Text("Powered by KLIPY · search and GIF delivery are provided by KLIPY",
                style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (busy || postBusy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (postError.isNotBlank()) Text(postError, color = MaterialTheme.colorScheme.error)
            if (failed) Row {
                Text("GIFs aren't available right now.", Modifier.weight(1f))
                TextButton(enabled = !postBusy, onClick = { retry++ }) { Text("Retry") }
            } else if (!busy && results.isEmpty() && recent.isEmpty()) {
                Text(if (!enabled) "Online GIFs aren't available yet." else "No GIFs found.",
                    style = MaterialTheme.typography.bodyMedium)
            }
            if (recent.isNotEmpty() || results.isNotEmpty()) {
                Text(if (recent.isNotEmpty() || directRecent) "Recently used · Tap to post" else "Tap a GIF to post",
                    style = MaterialTheme.typography.labelLarge)
                LazyVerticalGrid(columns = GridCells.Adaptive(95.dp),
                    modifier = Modifier.fillMaxWidth().heightIn(max = 310.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (recent.isNotEmpty()) {
                        items(recent, key = { "${it.optString("provider")}:${it.optString("id")}" }) { ref ->
                            RecentGifTile(owner, ref, loader, postBusy, onPost)
                        }
                    } else {
                        // KLIPY search/trending order and duplicates are provider-owned.
                        items(results) { gif ->
                            GifTile(gif, loader, postBusy, onPost)
                        }
                    }
                }
                nextPage?.let { n ->
                    TextButton(enabled = !busy && !postBusy, onClick = { page = n }) { Text("More GIFs") }
                }
            }
            TextButton(enabled = !postBusy, onClick = onUseLocalFile) { Text("Use a GIF file") }
        }
    }
}
