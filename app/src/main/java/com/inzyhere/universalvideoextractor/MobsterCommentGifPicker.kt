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
    val label: String get() = if (provider == "klipy") "KLIPY" else "gifs.so"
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
    Text(if (gif.attribution.isBlank()) "GIF via ${gif.label}"
        else "${gif.attribution} · ${gif.label}",
        style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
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

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun MobsterCommentGifPicker(
    owner: String, loader: ImageLoader, onDismiss: () -> Unit, onSelect: (MobsterGif) -> Unit,
    onUseLocalFile: () -> Unit,
) {
    var providers by remember(owner) { mutableStateOf<List<Pair<String, String>>>(emptyList()) }
    var provider by remember(owner) { mutableStateOf("") }
    var typed by remember(owner) { mutableStateOf("") }
    var submitted by remember(owner) { mutableStateOf("") }
    var results by remember(owner) { mutableStateOf<List<MobsterGif>>(emptyList()) }
    var busy by remember(owner) { mutableStateOf(true) }
    var failed by remember(owner) { mutableStateOf(false) }
    var setupRetry by remember(owner) { mutableIntStateOf(0) }
    var searchRetry by remember(owner) { mutableIntStateOf(0) }
    var page by remember(owner) { mutableIntStateOf(0) }
    var nextPage by remember(owner) { mutableStateOf<Int?>(null) }
    val focus = LocalFocusManager.current
    fun submit() {
        focus.clearFocus()
        val q = typed.trim()
        if (q == submitted && page == 0 && !failed) return
        submitted = q
        page = 0
        searchRetry++
    }
    LaunchedEffect(owner, setupRetry) {
        busy = true
        failed = false
        try {
            val rows = MobsterSession.authenticated("GET", "$GifPath/providers", expectedId = owner)
                .getJSONArray("providers")
            providers = (0 until rows.length()).mapNotNull { index ->
                val row = rows.optJSONObject(index) ?: return@mapNotNull null
                val id = row.optString("id")
                if (id in GifHosts) id to row.optString("label", id) else null
            }
            provider = providers.firstOrNull()?.first.orEmpty()
            if (provider.isBlank()) busy = false
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            failed = true
            busy = false
        }
    }
    LaunchedEffect(owner, provider, submitted, page, searchRetry) {
        if (provider.isBlank()) return@LaunchedEffect
        busy = true
        failed = false
        if (page == 0) results = emptyList()
        nextPage = null
        try {
            val data = MobsterSession.authenticated("GET",
                "$GifPath/search?provider=${Uri.encode(provider)}&q=${Uri.encode(submitted)}&page=$page",
                expectedId = owner)
            val rows = data.getJSONArray("items")
            val batch = (0 until rows.length()).mapNotNull { rows.optJSONObject(it)?.gifOrNull() }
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
    ModalBottomSheet(onDismissRequest = onDismiss) {
        Column(Modifier.fillMaxWidth().padding(horizontal = 16.dp).imePadding().navigationBarsPadding(),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (providers.isNotEmpty()) {
                OutlinedTextField(value = typed, onValueChange = { if (it.length <= 100) typed = it },
                    modifier = Modifier.fillMaxWidth(), singleLine = true, placeholder = { Text("Search GIFs") },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = KeyboardActions(onSearch = { submit() }),
                    trailingIcon = { TextButton(onClick = { submit() }) { Text("Search") } })
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    providers.forEach { (key, name) ->
                        FilterChip(selected = provider == key, label = { Text(name) }, onClick = {
                            if (provider != key) {
                                results = emptyList()
                                page = 0
                                provider = key
                            }
                        })
                    }
                }
            }
            if (busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (failed) Row {
                Text("GIFs aren't available right now.", Modifier.weight(1f))
                TextButton(onClick = { if (provider.isBlank()) setupRetry++ else searchRetry++ }) {
                    Text("Retry")
                }
            } else if (!busy && results.isEmpty()) {
                Text(if (provider.isBlank()) "Online GIFs aren't available yet." else "No GIFs found.",
                    style = MaterialTheme.typography.bodyMedium)
            }
            if (results.isNotEmpty()) {
                LazyVerticalGrid(columns = GridCells.Adaptive(95.dp),
                    modifier = Modifier.fillMaxWidth().heightIn(max = 310.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    items(results, key = { "${it.provider}:${it.id}" }) { gif ->
                        Column {
                            MobsterGifImage(gif, loader, Modifier.aspectRatio(1.18f)
                                .clickable(onClickLabel = "Attach GIF") { onSelect(gif) }, preview = true)
                            if (gif.attribution.isNotBlank()) {
                                Text(gif.attribution, style = MaterialTheme.typography.labelSmall, maxLines = 1)
                            }
                        }
                    }
                }
                nextPage?.let { n ->
                    TextButton(enabled = !busy, onClick = { page = n }) { Text("More GIFs") }
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                if (provider.isNotBlank()) Text(
                    if (provider == "klipy") "GIFs by KLIPY" else "GIFs by gifs.so",
                    style = MaterialTheme.typography.labelSmall, modifier = Modifier.padding(top = 12.dp))
                TextButton(onClick = onUseLocalFile) { Text("Use a GIF file") }
            }
        }
    }
}
