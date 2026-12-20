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
) {
    fun reference() = JSONObject().put("provider", provider).put("id", id)
}

private fun JSONObject.gifOrNull(): MobsterGif? {
    val provider = optString("provider")
    val hosts = GifHosts[provider] ?: return null
    val id = optString("id").takeIf { it.matches(Regex("[A-Za-z0-9_-]{1,180}")) } ?: return null
    fun media(key: String): String? = optString(key).takeIf { value ->
        if (value.length !in 1..2048) return@takeIf false
        val url = Uri.parse(value)
        url.scheme == "https" && url.encodedAuthority in hosts && url.fragment == null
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
        modifier = modifier.clip(RoundedCornerShape(10.dp)))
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

@Composable
internal fun MobsterCommentGifReference(
    owner: String, reference: JSONObject, loader: ImageLoader,
) {
    val provider = reference.optString("provider")
    val id = reference.optString("id")
    var gif by remember(owner, provider, id) { mutableStateOf<MobsterGif?>(null) }
    var failed by remember(owner, provider, id) { mutableStateOf(false) }
    LaunchedEffect(owner, provider, id) {
        try {
            gif = MobsterSession.authenticated("GET",
                "$GifPath/item?provider=${Uri.encode(provider)}&id=${Uri.encode(id)}",
                expectedId = owner).optJSONObject("item")?.gifOrNull()
            failed = gif == null
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        }
    }
    gif?.let {
        MobsterGifImage(it, loader, Modifier.padding(top = 4.dp).size(150.dp, 108.dp))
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
            gif = MobsterSession.authenticated("GET",
                "$GifPath/item?provider=${Uri.encode(provider)}&id=${Uri.encode(id)}",
                expectedId = owner).optJSONObject("item")?.gifOrNull()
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
    var enabled by remember(owner) { mutableStateOf(true) }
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
    LaunchedEffect(owner, submitted, page, retry) {
        busy = true
        failed = false
        nextPage = null
        if (page == 0) {
            recent = emptyList()
            results = emptyList()
            resultSource = ""
        }
        try {
            if (submitted.isEmpty() && page == 0) {
                val history = MobsterSession.authenticated("GET", "$GifPath/recent", expectedId = owner)
                enabled = history.optBoolean("enabled")
                if (!enabled) return@LaunchedEffect
                val rows = history.getJSONArray("items")
                recent = (0 until minOf(rows.length(), 12)).mapNotNull { rows.optJSONObject(it) }
                if (recent.isNotEmpty()) return@LaunchedEffect
            }
            val data = MobsterSession.authenticated("GET",
                "$GifPath/search?q=${Uri.encode(submitted)}&page=$page", expectedId = owner)
            enabled = data.optBoolean("enabled")
            if (!enabled) { results = emptyList(); return@LaunchedEffect }
            val source = data.optString("source")
            // Never append a different provider's results after a server-side configuration change.
            if (page > 0 && source != resultSource) {
                page = 0
                return@LaunchedEffect
            }
            resultSource = source
            val rows = data.getJSONArray("items")
            val batch = (0 until rows.length()).mapNotNull { rows.optJSONObject(it)?.gifOrNull() }
                .filter { it.provider == source }
            results = (results + batch).distinctBy { it.id }
            nextPage = if (data.isNull("nextPage")) null else data.getInt("nextPage")
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
        } finally {
            busy = false
        }
    }
    ModalBottomSheet(onDismissRequest = { if (!postBusy) onDismiss() }) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).imePadding().navigationBarsPadding(),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (enabled) OutlinedTextField(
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
                placeholder = { Text("Search GIFs") },
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { submit() }),
                trailingIcon = { TextButton(enabled = !postBusy, onClick = { submit() }) { Text("Search") } })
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
                Text(if (recent.isNotEmpty()) "Recently used · Tap to post" else "Tap a GIF to post",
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
                        items(results, key = { "${it.provider}:${it.id}" }) { gif ->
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
